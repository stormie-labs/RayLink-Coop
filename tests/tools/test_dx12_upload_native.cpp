// Standalone hardware probe. No engine or game data required.
#include <windows.h>
#include <d3d11_1.h>
#include <d3d11on12.h>
#include <d3d11sdklayers.h>
#include <d3d12.h>
#include <d3d12sdklayers.h>
#include <d3dcompiler.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <vector>
#include <future>
#include <chrono>

using Microsoft::WRL::ComPtr;
static void check(HRESULT hr, const char* operation)
{
    if (FAILED(hr)) {
        std::fprintf(stderr, "%s: HRESULT %08lx\n", operation, static_cast<unsigned long>(hr));
        throw std::runtime_error("API failure");
    }
}
#define CHECK(call) check((call), #call)

constexpr UINT frames = 12, samples = 4, bytes = 256 * 1024;
constexpr UINT offsets[] = {0, 256, 65536};
struct Page {
    ComPtr<ID3D12Resource> native;
    ComPtr<ID3D11Buffer> wrapped;
    unsigned char* cpu = nullptr;
    UINT64 last = 0;
};
struct Value { UINT index, changing, stable, tail; };
static Value expected(UINT frame, UINT slot)
{
    return {frame * samples + slot, frame * 123 + slot, 0x12345678, 0xcafe0000 + slot};
}
static void waitFor(ID3D12Fence* fence, UINT64 value)
{
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(10);
    for (;;) {
        const auto done = fence->GetCompletedValue();
        if (done == UINT64_MAX) throw std::runtime_error("device removed");
        if (done >= value) return;
        if (std::chrono::steady_clock::now() >= deadline) throw std::runtime_error("GPU timeout");
        Sleep(1);
    }
}
template<class Queue, class Message>
static void inspect(Queue* queue)
{
    if (!queue) return;
    bool errors = false;
    for (UINT64 i = 0; i < queue->GetNumStoredMessages(); ++i) {
        SIZE_T size = 0;
        CHECK(queue->GetMessage(i, nullptr, &size));
        std::vector<unsigned char> data(size);
        auto* msg = reinterpret_cast<Message*>(data.data());
        CHECK(queue->GetMessage(i, msg, &size));
        if (msg->Severity <= 2) std::fprintf(stderr, "%s\n", msg->pDescription);
        errors |= msg->Severity <= 1;
    }
    if (errors) throw std::runtime_error("debug layer errors");
}

int main() try {
    ComPtr<ID3D12Debug> debug;
    if (SUCCEEDED(D3D12GetDebugInterface(IID_PPV_ARGS(&debug)))) debug->EnableDebugLayer();
    ComPtr<IDXGIFactory6> factory;
    CHECK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    ComPtr<IDXGIAdapter1> adapter;
    CHECK(factory->EnumAdapterByGpuPreference(0, DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,
        IID_PPV_ARGS(&adapter)));
    DXGI_ADAPTER_DESC1 desc{};
    CHECK(adapter->GetDesc1(&desc));
    std::printf("adapter=%ls PCI=%04x:%04x\n", desc.Description, desc.VendorId, desc.DeviceId);
    if (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) throw std::runtime_error("software adapter");
    ComPtr<ID3D12Device> device;
    CHECK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    D3D12_COMMAND_QUEUE_DESC qd{};
    ComPtr<ID3D12CommandQueue> queue;
    CHECK(device->CreateCommandQueue(&qd, IID_PPV_ARGS(&queue)));
    IUnknown* queues[] = {queue.Get()};
    ComPtr<ID3D11Device> d;
    ComPtr<ID3D11DeviceContext> immediate;
    auto create = [&](UINT flags) {
        return D3D11On12CreateDevice(device.Get(), flags, nullptr, 0, queues, 1, 0,
            d.ReleaseAndGetAddressOf(), immediate.ReleaseAndGetAddressOf(), nullptr);
    };
    HRESULT hr = create(D3D11_CREATE_DEVICE_DEBUG);
    if (hr == DXGI_ERROR_SDK_COMPONENT_MISSING) hr = create(0);
    CHECK(hr);
    ComPtr<ID3D11InfoQueue> log11;
    ComPtr<ID3D12InfoQueue> log12;
    d.As(&log11);
    device.As(&log12);
    std::printf("debug11=%d debug12=%d\n", !!log11.Get(), !!log12.Get());
    ComPtr<ID3D11On12Device> bridge;
    ComPtr<ID3D11DeviceContext1> ctx;
    CHECK(d.As(&bridge));
    CHECK(immediate.As(&ctx));
    D3D11_FEATURE_DATA_D3D11_OPTIONS options{};
    CHECK(d->CheckFeatureSupport(D3D11_FEATURE_D3D11_OPTIONS, &options, sizeof(options)));
    if (!options.ConstantBufferOffsetting) throw std::runtime_error("no CB offsetting");

    Page pages[2];
    for (auto& page : pages) {
        D3D12_HEAP_PROPERTIES heap{};
        heap.Type = D3D12_HEAP_TYPE_UPLOAD;
        D3D12_RESOURCE_DESC rd{};
        rd.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        rd.Width = bytes;
        rd.Height = 1;
        rd.DepthOrArraySize = 1;
        rd.MipLevels = 1;
        rd.SampleDesc.Count = 1;
        rd.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        constexpr auto state = D3D12_RESOURCE_STATE_GENERIC_READ;
        CHECK(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &rd, state,
            nullptr, IID_PPV_ARGS(&page.native)));
        D3D12_RANGE empty{};
        void* ptr = nullptr;
        CHECK(page.native->Map(0, &empty, &ptr));
        page.cpu = static_cast<unsigned char*>(ptr);
        D3D11_RESOURCE_FLAGS flags{};
        flags.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
        CHECK(bridge->CreateWrappedResource(page.native.Get(), &flags, state, state,
            IID_PPV_ARGS(&page.wrapped)));
    }

    constexpr char shader[] =
        "cbuffer C : register(b0) { uint4 value; };"
        "RWStructuredBuffer<uint4> result : register(u0);"
        "[numthreads(1,1,1)] void main(){result[value.x].xyz=value.xyz; InterlockedAdd(result[value.x].w,value.w);}";
    ComPtr<ID3DBlob> code, errors;
    hr = D3DCompile(shader, sizeof(shader)-1, nullptr, nullptr, nullptr, "main", "cs_5_0",
        0, 0, &code, &errors);
    if (errors) std::fprintf(stderr, "%s\n", static_cast<char*>(errors->GetBufferPointer()));
    CHECK(hr);
    ComPtr<ID3D11ComputeShader> cs;
    CHECK(d->CreateComputeShader(code->GetBufferPointer(), code->GetBufferSize(), nullptr, &cs));
    D3D11_BUFFER_DESC bd{};
    bd.ByteWidth = frames * samples * sizeof(Value);
    bd.BindFlags = D3D11_BIND_UNORDERED_ACCESS;
    bd.MiscFlags = D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;
    bd.StructureByteStride = sizeof(Value);
    ComPtr<ID3D11Buffer> result, staging;
    CHECK(d->CreateBuffer(&bd, nullptr, &result));
    ComPtr<ID3D11UnorderedAccessView> view;
    CHECK(d->CreateUnorderedAccessView(result.Get(), nullptr, &view));
    bd.BindFlags = bd.MiscFlags = bd.StructureByteStride = 0;
    bd.Usage = D3D11_USAGE_STAGING;
    bd.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    CHECK(d->CreateBuffer(&bd, nullptr, &staging));
    const UINT zero[4]{};
    ctx->ClearUnorderedAccessViewUint(view.Get(), zero);
    ctx->CSSetShader(cs.Get(), nullptr, 0);
    ctx->CSSetUnorderedAccessViews(0, 1, view.GetAddressOf(), nullptr);
    ComPtr<ID3D12Fence> done, gate;
    CHECK(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&done)));
    CHECK(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&gate)));
    // A bounded independent CPU signal prevents a deadlock even if the runtime blocks.
    auto release = std::async(std::launch::async, [gate] { Sleep(350); return gate->Signal(1); });
    CHECK(queue->Wait(gate.Get(), 1));
    bool pending = false;
    for (UINT f = 0; f < frames; ++f) {
        auto& page = pages[f % 2];
        if (f == 2) pending = done->GetCompletedValue() < page.last;
        waitFor(done.Get(), page.last);
        ID3D11Resource* resource = page.wrapped.Get();
        if (page.last) bridge->AcquireWrappedResources(&resource, 1);
        for (UINT i = 0; i < samples; ++i) {
            // Fourth dispatch reuses an unchanged snapshot at offset zero.
            const UINT slot = i % 3;
            const UINT offset = offsets[slot];
            if (i < 3) {
                const Value value = expected(f, slot);
                std::memcpy(page.cpu + offset, &value, sizeof(value));
            }
            const UINT first = offset / 16, count = 16;
            ctx->CSSetConstantBuffers1(0, 1, page.wrapped.GetAddressOf(), &first, &count);
            ctx->Dispatch(1, 1, 1);
        }
        ID3D11Buffer* none = nullptr;
        ctx->CSSetConstantBuffers(0, 1, &none);
        bridge->ReleaseWrappedResources(&resource, 1);
        ctx->Flush();
        page.last = f + 1;
        CHECK(queue->Signal(done.Get(), page.last));
    }
    CHECK(release.get());
    waitFor(done.Get(), frames);
    ctx->ClearState();
    ctx->CopyResource(staging.Get(), result.Get());
    D3D11_MAPPED_SUBRESOURCE mapped{};
    CHECK(ctx->Map(staging.Get(), 0, D3D11_MAP_READ, 0, &mapped));
    unsigned mismatches = 0;
    for (UINT f = 0; f < frames; ++f) {
        for (UINT i = 0; i < 3; ++i) {
            Value want = expected(f, i);
            if (i == 0) want.tail *= 2;
            const auto got = static_cast<const Value*>(mapped.pData)[want.index];
            if (std::memcmp(&want, &got, sizeof(want))) {
                ++mismatches;
                std::fprintf(stderr, "frame=%u offset=%u got=%u,%u,%u,%u\n",
                    f, offsets[i], got.index, got.changing, got.stable, got.tail);
            }
        }
    }
    ctx->Unmap(staging.Get(), 0);
    inspect<ID3D11InfoQueue, D3D11_MESSAGE>(log11.Get());
    inspect<ID3D12InfoQueue, D3D12_MESSAGE>(log12.Get());
    std::printf("frames=%u pages=2 offsets=0,256,65536 pending_at_reuse=%d mismatches=%u\n",
        frames, pending, mismatches);
    if (mismatches || !pending) return 1;
    std::puts("PASS");
    return 0;
} catch (const std::exception& e) {
    std::fprintf(stderr, "FAIL: %s\n", e.what());
    return 1;
}
