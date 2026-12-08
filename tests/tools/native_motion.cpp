// Check float depth from D24S8 and RG16 motion, including a partial thread group.
#include "Motion.h"
#include "Frames.h"
#include "Texture.h"
#include <dxgi1_6.h>
#include <cmath>
#include <cstdio>
#include <cstring>
using namespace dx12::native;
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define DX(x) CHECK(SUCCEEDED(x))

int main(int argc, char** argv)
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    DX(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    if (argc > 1 && std::strcmp(argv[1], "--hardware") == 0) DX(factory->EnumAdapters(0, &adapter));
    else DX(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    ComPtr<ID3D12Device> device;
    DX(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    D3D12_COMMAND_QUEUE_DESC q{};
    ComPtr<ID3D12CommandQueue> queue;
    DX(device->CreateCommandQueue(&q, IID_PPV_ARGS(&queue)));
    Frames frames;
    DX(frames.Initialize(device.Get(), queue.Get(), 2));
    constexpr UINT w = 13, h = 9;
    constexpr auto read = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
    D3D12_RESOURCE_DESC d{};
    d.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    d.Width = w;
    d.Height = h;
    d.MipLevels = d.DepthOrArraySize = 1;
    d.SampleDesc.Count = 1;
    d.Format = DXGI_FORMAT_R24G8_TYPELESS;
    d.Flags = D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL;
    Texture depth, skin, z, motion;
    DX(depth.Create(device.Get(), d, D3D12_RESOURCE_STATE_DEPTH_WRITE));
    D3D12_DESCRIPTOR_HEAP_DESC hd{D3D12_DESCRIPTOR_HEAP_TYPE_DSV, 1};
    ComPtr<ID3D12DescriptorHeap> heap;
    DX(device->CreateDescriptorHeap(&hd, IID_PPV_ARGS(&heap)));
    const auto handle = heap->GetCPUDescriptorHandleForHeapStart();
    D3D12_DEPTH_STENCIL_VIEW_DESC dv{};
    dv.Format = DXGI_FORMAT_D24_UNORM_S8_UINT;
    dv.ViewDimension = D3D12_DSV_DIMENSION_TEXTURE2D;
    device->CreateDepthStencilView(depth.Get(), &dv, handle);
    d.Format = DXGI_FORMAT_R16G16_FLOAT;
    d.Flags = D3D12_RESOURCE_FLAG_NONE;
    DX(skin.Create(device.Get(), d, read));
    d.Flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
    DX(motion.Create(device.Get(), d, read));
    d.Format = DXGI_FORMAT_R32_FLOAT;
    DX(z.Create(device.Get(), d, read));
    RayLinkFsr::Motion pass;
    DX(pass.Initialize(device.Get(), depth.Get(), skin.Get(), z.Get(), motion.Get(), nullptr));
    for (UINT i = 0; i < 4; ++i)
    {
        if (i == 3) DX(pass.Initialize(device.Get(), depth.Get(), nullptr, z.Get(), motion.Get(), nullptr));
        DX(frames.Begin(i % 2));
        auto* list = frames.List();
        DX(depth.Transition(frames, D3D12_RESOURCE_STATE_DEPTH_WRITE));
        const float value = i == 2 ? 0.01f : 0.625f;
        list->ClearDepthStencilView(handle, D3D12_CLEAR_FLAG_DEPTH, value, 0, 0, nullptr);
        DX(depth.Transition(frames, read));
        unsigned pixels[w*h]{};
        pixels[w*h-1] = 0x3800b800; // (-0.5, 0.5)
        ComPtr<ID3D12Resource> upload, readZ, readMotion;
        DX(skin.Upload(frames, 0, pixels, sizeof(pixels), w*4, 0, &upload));
        DX(skin.Transition(frames, read));
        RayLinkFsr::MotionCamera camera{};
        for (unsigned k = 0; k < 4; ++k) camera.currentToPrevious.m[k][k] = 1;
        camera.currentToPrevious.m[3][0] = 0.5f;
        camera.jitterX = 0.25f;
        camera.hasSkin = i == 1;
        pass.Record(list, camera);
        DX(z.Readback(frames, 0, &readZ));
        DX(motion.Readback(frames, 0, &readMotion));
        DX(z.Transition(frames, read));
        DX(motion.Transition(frames, read));
        DX(frames.Submit());
        DX(frames.WaitIdle());
        float depths[w*h]{};
        DX(Texture::ReadPixels(readZ.Get(), z.Get()->GetDesc(), 0, depths, sizeof(depths), w*4, 0));
        DX(Texture::ReadPixels(readMotion.Get(), motion.Get()->GetDesc(), 0, pixels, sizeof(pixels), w*4, 0));
        CHECK(std::abs(depths[w*h-1] - value) < 0.00001f);
        CHECK(pixels[w*h-1] == (i == 0 || i == 3 ? 0x3400u : i == 1 ? 0x3800b800u : 0u));
    }
    CHECK(!GetModuleHandleW(L"d3d11on12.dll"));
    std::puts("Native temporal depth, camera, skin and near plane passed");
}
