#include "Recorder.h"
#include "../PipelineTimings.h"
#include <cstring>
#include <dxgi1_4.h>
#include <cstdio>
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed %d: %s\n", __LINE__, #x); return 1; } } while (false)
int main()
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    CHECK(SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))));
    CHECK(SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))));
    CHECK(SUCCEEDED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device))));
    D3D12_COMMAND_QUEUE_DESC desc{};
    CHECK(SUCCEEDED(device->CreateCommandQueue(&desc, IID_PPV_ARGS(&queue))));
    dx12::scene::Recorder rec;
    CHECK(FAILED(rec.Begin()));
    CHECK(SUCCEEDED(rec.Initialize(device.Get(), queue.Get(), 2)));
    UINT64 previous = 0;
    D3D12_GPU_VIRTUAL_ADDRESS addresses[2]{};
    for (UINT i = 0; i < 12; ++i)
    {
        CHECK(SUCCEEDED(rec.Begin()));
        CHECK(rec.List() && rec.Generation() > previous);
        previous = rec.Generation();
        CHECK(SUCCEEDED(rec.Begin()) && rec.Generation() == previous);
        D3D12_GPU_VIRTUAL_ADDRESS addr{};
        CHECK(SUCCEEDED(rec.Bindings().Upload(&i, sizeof(i), 256, &addr)));
        if (i >= 2) CHECK(addr == addresses[i%2]);
        addresses[i%2] = addr;
        CHECK(SUCCEEDED(rec.Submit(false)) && !rec.List());
    }
    CHECK(SUCCEEDED(rec.Begin()) && SUCCEEDED(rec.Discard()));
    CHECK(SUCCEEDED(rec.Submit(true)));
    CHECK(SUCCEEDED(rec.Begin()) && SUCCEEDED(rec.Submit(true)));
    using namespace dx12::pipeline_time;
    CHECK(stats.submitted == (enabled ? 13u : 0u));
    stats = {};
    D3D12_DESCRIPTOR_HEAP_DESC heap{D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER, 1, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
    ComPtr<ID3D12DescriptorHeap> samplers;
    CHECK(SUCCEEDED(device->CreateDescriptorHeap(&heap, IID_PPV_ARGS(&samplers))));
    auto handle = samplers->GetCPUDescriptorHandleForHeapStart();
    D3D12_SAMPLER_DESC filter{};
    filter.AddressU = filter.AddressV = filter.AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
    filter.ComparisonFunc = D3D12_COMPARISON_FUNC_ALWAYS;
    filter.MaxAnisotropy = 1;
    device->CreateSampler(&filter, handle);
    D3D12_CONSTANT_BUFFER_VIEW_DESC views[3]{};
    D3D12_GPU_DESCRIPTOR_HANDLE table{};
    CHECK(SUCCEEDED(rec.Begin()));
    CHECK(SUCCEEDED(rec.Bindings().ConstantTable(views, 3, &table)));
    CHECK(SUCCEEDED(rec.Discard()));
    CHECK(stats.submitted == 0 && stats.peakResources == 0);
    CHECK(SUCCEEDED(rec.Begin()));
    CHECK(SUCCEEDED(rec.Bindings().ConstantTable(views, 1, &table)));
    CHECK(SUCCEEDED(rec.Bindings().Table(heap.Type, &handle, 1, &table)));
    CHECK(SUCCEEDED(rec.RotateBindings()));
    CHECK(SUCCEEDED(rec.Bindings().ConstantTable(views, 2, &table)));
    CHECK(SUCCEEDED(rec.Submit(true)));
    CHECK(stats.submitted == unsigned(enabled));
    CHECK(stats.peakResources == (enabled ? 3u : 0u) && stats.peakSamplers == unsigned(enabled));
    CHECK(stats.peakPairs == (enabled ? 2u : 0u));
    CHECK(stats.retainedPairs == (enabled ? 3u : 0u));
    CHECK(stats.retainedUploadBytes == (enabled ? 2u * 1024 * 1024 : 0u));
    char line[2048]{};
    const auto write = [&](const char* format, auto... args) { std::snprintf(line, sizeof(line), format, args...); };
    Report(write, 1);
    CHECK(bool(std::strstr(line, "lists=1 peak_resources=3 peak_samplers=1 peak_pairs=2")) == enabled);
    CHECK(bool(std::strstr(line, "retained_pairs=3 retained_upload_bytes=2097152")) == enabled);
    CHECK(stats.submitted == 0 && stats.peakResources == 0);
    for (unsigned i = 0; i < 2; ++i)
    {
        CHECK(SUCCEEDED(rec.Begin()));
        CHECK(SUCCEEDED(rec.Bindings().ConstantTable(views, 1, &table)));
        CHECK(SUCCEEDED(rec.Submit(true)));
    }
    CHECK(stats.peakPairs == unsigned(enabled) && stats.peakResources == unsigned(enabled));
    CHECK(stats.peakSamplers == 0 && stats.retainedPairs == (enabled ? 3u : 0u));
    std::puts("Native submission, slot reuse and discard passed");
}
