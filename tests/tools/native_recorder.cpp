#include "Recorder.h"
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
    std::puts("Native submission, slot reuse and discard passed");
}
