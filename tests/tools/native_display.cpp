#include "Display.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

using Microsoft::WRL::ComPtr;
using namespace dx12::native;
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "failed line %d: %s\n", __LINE__, #x); std::abort(); } } while (false)
#define OK(x) CHECK(SUCCEEDED(x))

static void Exercise(Display& display, IDXGISwapChain3* chain, UINT width, UINT height)
{
    UINT seen = 0;
    for (UINT i = 0; i < 4; ++i)
    {
        const UINT index = chain->GetCurrentBackBufferIndex();
        seen |= 1u << index;
        OK(display.Begin());
        CHECK(FAILED(display.Begin()) && FAILED(display.Detach()));
        ComPtr<ID3D12Resource> expected;
        OK(chain->GetBuffer(index, IID_PPV_ARGS(&expected)));
        CHECK(display.Target()->Get() == expected.Get());
        const auto desc = expected->GetDesc();
        CHECK(desc.Width == width && desc.Height == height);
        const float color[] = {float(i & 1), float((i >> 1) & 1), 1.f, 1.f};
        display.List()->ClearRenderTargetView(display.Rtv(), color, 0, nullptr);
        ComPtr<ID3D12Resource> pixels;
        OK(display.Target()->Readback(*display.FrameQueue(), 0, &pixels));
        OK(display.End());
        CHECK(!display.List() && !display.Target() && FAILED(display.End()));
        OK(display.FrameQueue()->WaitIdle());
        std::vector<UINT> values(size_t(width) * height);
        OK(Texture::ReadPixels(pixels.Get(), desc, 0, values.data(), values.size() * sizeof(UINT),
            size_t(width) * sizeof(UINT), 0));
        const UINT rgba = 0xffff0000u | ((i & 1) ? 255u : 0u) | ((i & 2) ? 65280u : 0u);
        for (const UINT value : values) CHECK(value == rgba);
        OK(chain->Present(0, 0));
    }
    CHECK(seen == 3);
    OK(display.Detach());
}

int main(int argc, char** argv)
{
    const bool hardware = argc == 2 && std::strcmp(argv[1], "--hardware") == 0;
    CHECK(argc == 1 || hardware);
    HWND window = CreateWindowExW(0, L"STATIC", L"Native display test", WS_OVERLAPPEDWINDOW,
        0, 0, 128, 128, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    CHECK(window);
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    if (!hardware) OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    D3D12_COMMAND_QUEUE_DESC direct{};
    OK(device->CreateCommandQueue(&direct, IID_PPV_ARGS(&queue)));
    DXGI_SWAP_CHAIN_DESC1 desc{};
    desc.Width = 73;
    desc.Height = 51;
    desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount = 2;
    desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
    ComPtr<IDXGISwapChain1> base;
    ComPtr<IDXGISwapChain3> chain;
    OK(factory->CreateSwapChainForHwnd(queue.Get(), window, &desc, nullptr, nullptr, &base));
    OK(base.As(&chain));
    Display display;
    CHECK(FAILED(display.Begin()));
    OK(display.Attach(chain.Get(), device.Get(), queue.Get()));
    Exercise(display, chain.Get(), 73, 51);
    OK(chain->ResizeBuffers(2, 91, 67, DXGI_FORMAT_UNKNOWN, 0));
    OK(display.Attach(chain.Get(), device.Get(), queue.Get()));
    Exercise(display, chain.Get(), 91, 67);
    chain.Reset();
    base.Reset();
    CHECK(DestroyWindow(window));
    std::puts("Direct flip targets and resize passed");
}
