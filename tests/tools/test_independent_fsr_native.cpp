// Standalone MSVC smoke test. Run outside the game with the pinned DLL beside this executable.
// Link Fsr.cpp, SkinMotion.cpp, d3d12.lib, d3d11.lib, dxgi.lib and user32.lib. Pass "fg" to test a hidden swap chain.
#include "../../engine/src/Layers/RayLinkFsr/Temporal.h"
#include "../../engine/src/Layers/RayLinkFsr/Settings.h"
#include <d3d11on12.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstring>

using Microsoft::WRL::ComPtr;
using namespace RayLinkFsr;
#define REQUIRE(x) do { if (!(x)) { std::printf("FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define DX(x) REQUIRE(SUCCEEDED(x))

int main(int argc, char** argv)
{
    const bool fg = argc > 1 && !std::strcmp(argv[1], "fg");
    const bool warp = argc > 1 && !std::strcmp(argv[1], "warp");
    const bool missing = argc > 1 && !std::strcmp(argv[1], "missing");
    for (unsigned scale = 0; scale <= 2; ++scale)
    {
        for (unsigned generate = 0; generate <= 2; ++generate)
        {
            upscaler = scale;
            framegen = generate;
            REQUIRE(RequestedGeneration() == ((!scale || scale == generate) ? generate : 0));
        }
    }
    upscaler = framegen = Off;
    Camera camera{};
    camera.forward[2] = camera.right[0] = camera.up[1] = 1;
    camera.nearPlane = 0.1f;
    camera.farPlane = 400;
    camera.verticalFov = 1.f;
    camera.milliseconds = 16.f;
    for (int i = 0; i < 16; i += 5) camera.viewProjection[i] = 1;
    Camera next = camera;
    ++next.frame;
    REQUIRE(!CameraCut(camera, next));
    next.position[0] = 10.f;
    REQUIRE(CameraCut(camera, next));
    next.position[0] = 0;
    next.alternateView = true;
    REQUIRE(CameraCut(camera, next));
    next.alternateView = false;
    next.scopeActive = true;
    REQUIRE(CameraCut(camera, next));
    next.scopeActive = false;
    next.scopeOverlay = true;
    REQUIRE(CameraCut(camera, next));
    next.scopeOverlay = false;
    ++next.frame;
    REQUIRE(CameraCut(camera, next));

    ComPtr<IDXGIFactory4> factory;
    DX(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    ComPtr<IDXGIAdapter> adapter;
    if (warp) DX(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    ComPtr<ID3D12Device> device;
    DX(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    ComPtr<IDXGIAdapter1> selected;
    DX(factory->EnumAdapterByLuid(device->GetAdapterLuid(), IID_PPV_ARGS(&selected)));
    DXGI_ADAPTER_DESC1 details{};
    DX(selected->GetDesc1(&details));
    REQUIRE(warp || !(details.Flags & DXGI_ADAPTER_FLAG_SOFTWARE));
    std::printf("Adapter %ls (%04x:%04x)\n", details.Description, details.VendorId, details.DeviceId);
    D3D12_COMMAND_QUEUE_DESC desc{};
    ComPtr<ID3D12CommandQueue> queue;
    DX(device->CreateCommandQueue(&desc, IID_PPV_ARGS(&queue)));
    IUnknown* queues[] = {queue.Get()};
    ComPtr<ID3D11Device> scene;
    ComPtr<ID3D11DeviceContext> ctx;
    DX(D3D11On12CreateDevice(device.Get(), 0, nullptr, 0, queues, 1, 0, &scene, &ctx, nullptr));
    constexpr DXGI_FORMAT format = DXGI_FORMAT_R8G8B8A8_UNORM;
    constexpr unsigned w = 960, h = 540;
    HWND window{};
    ComPtr<IDXGISwapChain4> chain;
    if (fg)
    {
        framegen = Fsr;
        window = CreateWindowW(L"STATIC", L"FidelityFX test", WS_OVERLAPPEDWINDOW, 0, 0, w, h,
            nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
        REQUIRE(window);
        DXGI_SWAP_CHAIN_DESC1 swap{};
        swap.Width = w;
        swap.Height = h;
        swap.Format = format;
        swap.SampleDesc.Count = 1;
        swap.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        swap.BufferCount = 2;
        swap.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
        DXGI_SWAP_CHAIN_FULLSCREEN_DESC full{};
        full.Windowed = TRUE;
        REQUIRE(CreateSwapChain(factory.Get(), window, swap, &full, queue.Get(), &chain));
        REQUIRE(chain);
    }
    D3D11_TEXTURE2D_DESC texture{};
    texture.Width = w;
    texture.Height = h;
    texture.MipLevels = texture.ArraySize = texture.SampleDesc.Count = 1;
    texture.Format = format;
    texture.BindFlags = D3D11_BIND_RENDER_TARGET;
    ComPtr<ID3D11Texture2D> display, readback;
    ComPtr<ID3D11RenderTargetView> target;
    DX(scene->CreateTexture2D(&texture, nullptr, &display));
    DX(scene->CreateRenderTargetView(display.Get(), nullptr, &target));
    texture.Usage = D3D11_USAGE_STAGING;
    texture.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    texture.BindFlags = 0;
    DX(scene->CreateTexture2D(&texture, nullptr, &readback));
    ComPtr<ID3D11Texture2D> displayDepth, depthReadback;
    ComPtr<ID3D11DepthStencilView> depthTarget;
    texture.Format = DXGI_FORMAT_D24_UNORM_S8_UINT;
    texture.BindFlags = D3D11_BIND_DEPTH_STENCIL;
    texture.Usage = D3D11_USAGE_DEFAULT;
    texture.CPUAccessFlags = 0;
    DX(scene->CreateTexture2D(&texture, nullptr, &displayDepth));
    DX(scene->CreateDepthStencilView(displayDepth.Get(), nullptr, &depthTarget));
    texture.Format = DXGI_FORMAT_R24G8_TYPELESS;
    texture.BindFlags = 0;
    texture.Usage = D3D11_USAGE_STAGING;
    texture.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    DX(scene->CreateTexture2D(&texture, nullptr, &depthReadback));
    for (unsigned mode = 0; mode < (fg ? 2u : 5u); ++mode)
    {
        const auto initial = GeneratedFrameDispatches();
        quality = mode;
        upscaler = !fg || mode != 0 ? Fsr : Off;
        auto t = Initialize(scene.Get(), ctx.Get(), device.Get(), queue.Get(), w, h, format,
            [](const char* message) { std::puts(message); });
        if (missing)
        {
            REQUIRE(!t.color && !upscaleActive);
            DX(Shutdown());
            return 0;
        }
        std::printf("mode %u, %ux%u\n", mode, t.width, t.height);
        REQUIRE(t.color && t.depth && upscaleActive == upscaler);
        REQUIRE(mode == 0 ? t.width == w : t.width < w);
        float previousX{}, previousY{};
        for (int i = 0; i < 5; ++i)
        {
            ++camera.frame;
            float x, y;
            Start(camera, x, y);
            if (i && upscaler) REQUIRE(x != previousX || y != previousY);
            previousX = x;
            previousY = y;
            const float color[] = {0.8f, 0.2f, 0.05f, 1.f};
            ctx->ClearRenderTargetView(t.color, color);
            ctx->ClearDepthStencilView(t.depth, D3D11_CLEAR_DEPTH | D3D11_CLEAR_STENCIL, 0.8f, 7);
            ctx->ClearDepthStencilView(depthTarget.Get(), D3D11_CLEAR_DEPTH | D3D11_CLEAR_STENCIL, 0.f, 255);
            REQUIRE(Resolve(target.Get(), true));
            REQUIRE(ResolveDepth(depthTarget.Get(), true));
            ctx->CopyResource(depthReadback.Get(), displayDepth.Get());
            D3D11_MAPPED_SUBRESOURCE depthMap{};
            DX(ctx->Map(depthReadback.Get(), 0, D3D11_MAP_READ, 0, &depthMap));
            const auto packed = *static_cast<const unsigned*>(depthMap.pData);
            ctx->Unmap(depthReadback.Get(), 0);
            REQUIRE((packed & 0xffffff) > 0xcc0000 && (packed & 0xffffff) < 0xcd0000);
            REQUIRE((packed >> 24) == (mode == 0 ? 7u : 0u));
            REQUIRE(upscaleActive == upscaler);
            DX(BeforePresent());
            if (fg)
            {
                if (i) REQUIRE(generationActive);
                ComPtr<ID3D12Resource> buffer;
                DX(chain->GetBuffer(chain->GetCurrentBackBufferIndex(), IID_PPV_ARGS(&buffer)));
                ComPtr<ID3D11On12Device> bridge;
                DX(scene.As(&bridge));
                ComPtr<ID3D11Resource> wrapped;
                D3D11_RESOURCE_FLAGS flags{};
                DX(bridge->CreateWrappedResource(buffer.Get(), &flags, D3D12_RESOURCE_STATE_PRESENT,
                    D3D12_RESOURCE_STATE_PRESENT, IID_PPV_ARGS(&wrapped)));
                ctx->CopyResource(wrapped.Get(), display.Get());
                auto* resource = wrapped.Get();
                bridge->ReleaseWrappedResources(&resource, 1);
                ctx->Flush();
            }
            ctx->CopyResource(readback.Get(), display.Get());
            D3D11_MAPPED_SUBRESOURCE map{};
            DX(ctx->Map(readback.Get(), 0, D3D11_MAP_READ, 0, &map));
            auto* pixel = static_cast<unsigned char*>(map.pData) + h / 2 * map.RowPitch + w / 2 * 4;
            std::printf("frame %d rgb %u %u %u jitter %.3f %.3f\n", i, pixel[0], pixel[1], pixel[2], x, y);
            REQUIRE(pixel[0] > pixel[1] && pixel[1] > pixel[2]);
            ctx->Unmap(readback.Get(), 0);
            if (fg) DX(chain->Present(0, 0));
        }
        REQUIRE(Resolve(target.Get(), false));
        DX(BeforePresent());
        REQUIRE(!generationActive);
        DX(Suspend());
        if (fg)
        {
            std::printf("generated dispatches %llu\n", GeneratedFrameDispatches() - initial);
            REQUIRE(GeneratedFrameDispatches() > initial);
        }
        ctx->Flush();
        ComPtr<ID3D12Fence> fence;
        DX(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence)));
        DX(queue->Signal(fence.Get(), 1));
        DX(fence->SetEventOnCompletion(1, nullptr));
        DX(BeforeResize());
        if (fg && mode == 0)
            DX(chain->ResizeBuffers(2, w, h, format, 0));
    }
    chain.Reset();
    DX(Shutdown());
    if (window) DestroyWindow(window);
    std::puts("PASS");
}
