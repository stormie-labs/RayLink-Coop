#include "Frames.h"
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstdlib>
#include <thread>
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "failed line %d: %s\n", __LINE__, #x); std::abort(); } } while (false)
#define OK(x) CHECK(SUCCEEDED(x))

// Stack-owned probes make the recorder's references observable without relying
// on implementation-specific return values from a D3D12 object's AddRef.
struct Lease final : IUnknown
{
    ULONG refs = 1;
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id, void** out) override
    {
        if (!out) return E_POINTER;
        *out = nullptr;
        if (id != __uuidof(IUnknown)) return E_NOINTERFACE;
        *out = static_cast<IUnknown*>(this);
        AddRef();
        return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return ++refs; }
    ULONG STDMETHODCALLTYPE Release() override { return --refs; }
};

static void Retention(dx12::native::Frames& frames)
{
    Lease leases[1024];
    auto& first = leases[0];
    OK(frames.Begin(0));
    for (UINT i = 0; i < 256; ++i) OK(frames.KeepAlive(&first));
    CHECK(first.refs == 2);
    for (auto& lease : leases) OK(frames.KeepAlive(&lease));
    for (auto& lease : leases) CHECK(lease.refs >= 2);
    OK(frames.Discard());
    for (auto& lease : leases) CHECK(lease.refs == 1);

    // A new list needs its own reference even if the pointer was just cached.
    OK(frames.Begin(0));
    OK(frames.KeepAlive(&leases[1023]));
    CHECK(leases[1023].refs == 2);
    OK(frames.Submit());
    CHECK(leases[1023].refs == 2);
    OK(frames.Begin(1));
    const ULONG previous = leases[1023].refs;
    OK(frames.KeepAlive(&leases[1023]));
    CHECK(leases[1023].refs == previous + 1);
    OK(frames.Discard());
    OK(frames.WaitIdle());
    CHECK(leases[1023].refs == 1);
}

static void PassSamples(dx12::native::Frames& frames)
{
    using dx12::native::Pass;
    CHECK(!frames.LastPasses().submission);
    static UINT64 tickets[2]{}, fences[2]{};
    static unsigned received = 0;
    auto collect = [](UINT64 ticket, const dx12::native::PassTimings& timing) noexcept {
        CHECK(received < 2 && timing.submission && timing.markedUs >= 0);
        tickets[received] = ticket;
        fences[received++] = timing.submission;
    };
    OK(frames.Begin(1));
    frames.MarkPass(Pass::Opaque, true);
    frames.MarkPass(Pass::Opaque, false);
    frames.MarkPass(Pass::Sun, true);
    OK(frames.Submit());
    OK(frames.Begin(0));
    frames.MarkPass(Pass::Sun, false); // split across lists
    frames.MarkPass(Pass::Combine, true);
    for (auto part : {Pass::Ambient, Pass::Indirect, Pass::Water, Pass::Contact, Pass::LocalContact, Pass::Antialias, Pass::Post})
    {
        frames.MarkPass(part, true);
        frames.MarkPass(part, false);
    }
    frames.MarkPass(Pass::Blur, true);
    frames.MarkPass(Pass::Blur, false);
    frames.MarkPass(Pass::Combine, false);
    frames.FinishPasses(101, collect);
    OK(frames.Submit());
    const auto first = frames.LastSubmission();
    OK(frames.WaitIdle());
    auto sample = frames.LastPasses();
    CHECK(received == 1 && tickets[0] == 101 && fences[0] == first);
    CHECK(sample.markedUs >= sample.Us(Pass::Opaque) + sample.Us(Pass::Combine) - 0.001);
    CHECK(sample.submission == first && sample.Us(Pass::Opaque) >= 0 && sample.Us(Pass::Combine) >= 0);
    CHECK(sample.Us(Pass::Sun) < 0 && sample.Us(Pass::Lights) < 0);
    CHECK(sample.Us(Pass::Blur) >= 0 && sample.Us(Pass::Blur) <= sample.Us(Pass::Combine));
    CHECK(sample.Us(Pass::Final) < 0);
    for (auto part : {Pass::Ambient, Pass::Indirect, Pass::Water, Pass::Contact, Pass::LocalContact, Pass::Antialias, Pass::Post})
        CHECK(sample.Us(part) >= 0 && sample.Us(part) <= sample.Us(Pass::Combine));

    OK(frames.Begin(1));
    frames.MarkPass(Pass::Lights, true);
    frames.MarkPass(Pass::Lights, false);
    OK(frames.Submit());
    OK(frames.Begin(0));
    frames.FinishPasses(102, collect);
    OK(frames.Discard());
    OK(frames.WaitIdle());
    CHECK(frames.LastPasses().submission == first);
    OK(frames.Begin(0));
    for (int i = 0; i < 2; ++i)
    {
        frames.MarkPass(Pass::Opaque, true);
        frames.MarkPass(Pass::Opaque, false);
    }
    frames.MarkPass(Pass::Details, true);
    frames.MarkPass(Pass::Details, false);
    frames.FinishPasses(103, collect);
    OK(frames.Submit());
    OK(frames.WaitIdle());
    sample = frames.LastPasses();
    CHECK(sample.submission > first && sample.Us(Pass::Details) >= 0);
    CHECK(sample.Us(Pass::Opaque) < 0 && sample.Us(Pass::Lights) < 0 && sample.Us(Pass::Combine) < 0);
    OK(frames.Begin(1));
    frames.MarkPass(Pass::Lights, true);
    frames.MarkPass(Pass::Lights, false);
    OK(frames.Submit());
    OK(frames.Begin(0));
    OK(frames.Discard()); // abandon an output before its final list
    OK(frames.Begin(0));
    frames.FinishPasses(); // menu or skipped scene
    OK(frames.Submit());
    OK(frames.WaitIdle());
    CHECK(frames.LastPasses().Us(Pass::Details) < 0);
    CHECK(frames.LastPasses().Us(Pass::Lights) < 0);
    CHECK(received == 2 && tickets[1] == 103 && fences[1] == sample.submission);
}

static ComPtr<ID3D12Resource> Buffer(ID3D12Device* device, D3D12_HEAP_TYPE type)
{
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = type;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = 65536;
    desc.Height = desc.SampleDesc.Count = 1;
    desc.DepthOrArraySize = desc.MipLevels = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    ComPtr<ID3D12Resource> result;
    OK(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc,
        type == D3D12_HEAP_TYPE_UPLOAD ? D3D12_RESOURCE_STATE_GENERIC_READ : D3D12_RESOURCE_STATE_COPY_DEST,
        nullptr, IID_PPV_ARGS(&result)));
    return result;
}

int main()
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    D3D12_COMMAND_QUEUE_DESC desc{};
    OK(device->CreateCommandQueue(&desc, IID_PPV_ARGS(&queue)));
    dx12::native::Frames frames;
    CHECK(FAILED(frames.Begin(0)));
    CHECK(FAILED(frames.Initialize(device.Get(), queue.Get(), 0)));
    OK(frames.Initialize(device.Get(), queue.Get(), 2));
    Retention(frames);
    PassSamples(frames);
    CHECK(FAILED(frames.Begin(2)));
    CHECK(FAILED(frames.Discard()));
    OK(frames.Begin(0));
    OK(frames.Discard());
    CHECK(!frames.List() && FAILED(frames.Submit()));
    auto output = Buffer(device.Get(), D3D12_HEAP_TYPE_READBACK);
    for (UINT i = 0; i < 12; ++i)
    {
        OK(frames.Begin(i % 2));
        CHECK(FAILED(frames.Begin(0)));
        auto source = Buffer(device.Get(), D3D12_HEAP_TYPE_UPLOAD);
        void* data = nullptr;
        OK(source->Map(0, nullptr, &data));
        *static_cast<UINT*>(data) = i + 1;
        source->Unmap(0, nullptr);
        OK(frames.KeepAlive(source.Get()));
        for (UINT j = 0; j < 64; ++j)
            frames.List()->CopyBufferRegion(output.Get(), i * 4096, source.Get(), 0, 4096);
        source.Reset();
        OK(frames.Submit());
        CHECK(!frames.List() && FAILED(frames.Submit()));
    }
    OK(frames.WaitIdle());
    void* data = nullptr;
    OK(output->Map(0, nullptr, &data));
    for (UINT i = 0; i < 12; ++i)
        CHECK(static_cast<UINT*>(data)[i * 1024] == i + 1);
    output->Unmap(0, nullptr);
    CHECK(frames.LastGpuMs() > 0 && frames.LastWaitMs() >= 0);
    std::printf("GPU %.6f ms, wait %.6f ms\n", frames.LastGpuMs(), frames.LastWaitMs());

    using dx12::native::FenceWait;
    ComPtr<ID3D12Fence> gate;
    OK(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&gate)));
    UINT64 gateValue = 0;
    const auto testWait = [&](FenceWait reason)
    {
        OK(frames.Begin(0));
        OK(queue->Wait(gate.Get(), ++gateValue));
        OK(frames.Submit());
        const auto before = frames.WaitTotals();
        {
            std::thread release([fence = gate.Get(), gateValue] {
                Sleep(100);
                OK(fence->Signal(gateValue));
            });
            switch (reason)
            {
            case FenceWait::Allocator: OK(frames.Begin(0)); break;
            case FenceWait::Readback: OK(frames.WaitFor(frames.LastSubmission(), reason)); break;
            case FenceWait::Synchronize: OK(frames.WaitFor(frames.LastSubmission())); break;
            case FenceWait::Drain: OK(frames.WaitIdle()); break;
            default: std::abort();
            }
            release.join();
        }
        const auto after = frames.WaitTotals();
        for (UINT i = 0; i < static_cast<UINT>(FenceWait::Count); ++i)
        {
            const auto group = static_cast<FenceWait>(i);
            CHECK(after.For(group).calls == before.For(group).calls + (group == reason ? 1 : 0));
        }
        CHECK(after.For(reason).milliseconds > before.For(reason).milliseconds);
        if (reason == FenceWait::Allocator) OK(frames.Discard());
    };
    for (auto reason : {FenceWait::Allocator, FenceWait::Readback, FenceWait::Synchronize, FenceWait::Drain})
        testWait(reason);
    const auto afterWaits = frames.WaitTotals();
    CHECK(frames.CompletedSubmission() >= frames.LastSubmission());
    OK(frames.WaitFor(frames.LastSubmission()));
    CHECK(!frames.LastWaitMs());
    CHECK(frames.WaitTotals().For(FenceWait::Synchronize).calls == afterWaits.For(FenceWait::Synchronize).calls);

    OK(frames.Initialize(device.Get(), queue.Get(), 1));
    CHECK(!frames.LastPasses().submission);
    CHECK(!frames.WaitTotals().For(FenceWait::Allocator).calls);
    OK(frames.Begin(0));
    OK(frames.Submit());
    ComPtr<ID3D12Device5> removable;
    OK(device.As(&removable));
    removable->RemoveDevice();
    CHECK(FAILED(frames.Begin(0)));
    CHECK(FAILED(frames.WaitIdle()));
}
