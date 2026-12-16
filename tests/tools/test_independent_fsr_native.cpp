// Standalone MSVC smoke test. Run outside the game with the pinned DLL beside this executable.
// Pass "fg" to exercise a hidden swap chain.
#include "../../engine/src/Layers/RayLinkFsr/Temporal.h"
#include "../../engine/src/Layers/RayLinkFsr/Settings.h"
#ifdef RAYLINK_INTEL
#include "../../engine/src/Layers/RayLinkFsr/XeFrameGeneration.h"
#endif
#include "../../engine/src/Layers/xrRenderDX12/Scene/Context.h"
#include <wrl/client.h>
#include <cstdio>
#include <cstring>

using Microsoft::WRL::ComPtr;
using namespace RayLinkFsr;
using namespace dx12::scene;
#define REQUIRE(x) do { if (!(x)) { std::printf("FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define DX(x) REQUIRE(SUCCEEDED(x))

static const char* lastMessage{};
int main(int argc, char** argv)
{
    const bool intel = argc > 1 && !std::strcmp(argv[1], "xess");
    const int modeIndex = intel ? 2 : 1;
    const char* modeArg = argc > modeIndex ? argv[modeIndex] : "";
    const bool fg = !std::strcmp(modeArg, "fg");
    const bool fgMissing = !std::strcmp(modeArg, "fg-missing");
    const bool warp = !std::strcmp(modeArg, "warp");
    const bool missing = !std::strcmp(modeArg, "missing");
    for (unsigned scale = Off; scale <= Xess; ++scale)
    {
        for (unsigned generate = Off; generate <= Xess; ++generate)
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
    for (int i = 0; i < 16; i += 5) camera.viewProjection[i] = camera.view[i] = camera.projection[i] = 1;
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
    if (warp || (missing && !intel)) DX(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    ComPtr<ID3D12Device> device;
    DX(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    ComPtr<IDXGIAdapter1> selected;
    DX(factory->EnumAdapterByLuid(device->GetAdapterLuid(), IID_PPV_ARGS(&selected)));
    DXGI_ADAPTER_DESC1 details{};
    DX(selected->GetDesc1(&details));
    REQUIRE(warp || missing || !(details.Flags & DXGI_ADAPTER_FLAG_SOFTWARE));
    std::printf("Adapter %ls (%04x:%04x)\n", details.Description, details.VendorId, details.DeviceId);
    D3D12_COMMAND_QUEUE_DESC desc{};
    ComPtr<ID3D12CommandQueue> queue;
    DX(device->CreateCommandQueue(&desc, IID_PPV_ARGS(&queue)));
    Recorder rec;
    DX(rec.Initialize(device.Get(), queue.Get()));
    Context context(rec);
    DX(context.Initialize());
    UpdateXeSSAvailability(device.Get());
    REQUIRE(!intel || xessAvailable == (!missing && !warp));
    auto* scene = &context;
    auto* ctx = &context;
    constexpr DXGI_FORMAT format = DXGI_FORMAT_R8G8B8A8_UNORM;
    constexpr unsigned w = 960, h = 540;
    HWND window{};
    ComPtr<IDXGISwapChain4> chain;
    if (fg || fgMissing)
    {
        framegen = intel ? Xess : Fsr;
        window = CreateWindowW(L"STATIC", L"RayLink frame generation test", WS_OVERLAPPEDWINDOW, 0, 0, w, h,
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
        if (intel) swap.Flags = DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;
        DXGI_SWAP_CHAIN_FULLSCREEN_DESC full{};
        full.Windowed = TRUE;
        if (intel)
        {
            const HRESULT result = CreateXeSSSwapChain(factory.Get(), window, swap, &full, queue.Get(), &chain);
            if (fgMissing)
            {
                REQUIRE(result == S_FALSE && !chain && !xessFgAvailable);
                // Incomplete generation support must not take down independent XeSS scaling.
                upscaler = Xess;
                quality = 1;
                const auto scaled = Initialize(scene, w, h, format, [](const char* text) { std::puts(text); });
                REQUIRE(scaled.color && scaled.depth && scaled.width && scaled.width < w);
                REQUIRE(scaled.height && scaled.height < h && upscaleActive == Xess);
                REQUIRE(generationActive == Off && !xessFgAvailable);
                DX(Shutdown());
                DestroyWindow(window);
                return 0;
            }
            REQUIRE(result == S_OK);
            DX(chain->SetMaximumFrameLatency(2));
            HANDLE first = chain->GetFrameLatencyWaitableObject();
            HANDLE second = chain->GetFrameLatencyWaitableObject();
            REQUIRE(first && second && first != second);
            CloseHandle(first);
            CloseHandle(second);
        }
        else REQUIRE(CreateSwapChain(factory.Get(), window, swap, &full, queue.Get(), &chain));
        REQUIRE(chain);
    }
    const auto startIntelFrame = [&]
    {
#ifdef RAYLINK_INTEL
        if (intel && fg)
        {
            RayLinkXe::Generation::SimulationStart();
            RayLinkXe::Generation::SimulationEnd();
            RayLinkXe::Generation::RenderStart();
        }
#endif
    };
    const auto presentFrame = [&]
    {
        const HRESULT begin = BeforeSwapPresent(0);
        if (FAILED(begin)) return begin;
        const HRESULT result = chain->Present(intel ? 1 : 0, 0);
        AfterSwapPresent(result, 0);
        return result;
    };
    D3D11_TEXTURE2D_DESC texture{};
    texture.Width = w;
    texture.Height = h;
    texture.MipLevels = texture.ArraySize = texture.SampleDesc.Count = 1;
    texture.Format = format;
    texture.BindFlags = D3D11_BIND_RENDER_TARGET;
    ComPtr<Image> display, readback;
    ComPtr<RenderTargetView> target;
    DX(scene->CreateTexture2D(&texture, nullptr, &display));
    DX(scene->CreateRenderTargetView(display.Get(), nullptr, &target));
    texture.Usage = D3D11_USAGE_STAGING;
    texture.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    texture.BindFlags = 0;
    DX(scene->CreateTexture2D(&texture, nullptr, &readback));
    ComPtr<Image> displayDepth;
    ComPtr<DepthStencilView> depthTarget;
    texture.Format = DXGI_FORMAT_D24_UNORM_S8_UINT;
    texture.BindFlags = D3D11_BIND_DEPTH_STENCIL;
    texture.Usage = D3D11_USAGE_DEFAULT;
    texture.CPUAccessFlags = 0;
    DX(scene->CreateTexture2D(&texture, nullptr, &displayDepth));
    DX(scene->CreateDepthStencilView(displayDepth.Get(), nullptr, &depthTarget));
    for (unsigned mode = 0; mode < (fg ? 2u : 5u); ++mode)
    {
        const auto initial = GeneratedFrameDispatches();
        quality = mode;
        upscaler = !fg || mode != 0 ? (intel ? Xess : Fsr) : Off;
        auto t = Initialize(scene, w, h, format,
            [](const char* message) { lastMessage = message; std::puts(message); });
        if (missing || warp)
        {
            REQUIRE(!t.color && !upscaleActive && lastMessage);
            REQUIRE(std::strstr(lastMessage, intel ? "XeSS runtime or device unavailable" :
                (missing ? "runtime unavailable" : "hardware adapter")));
            DX(Shutdown());
            return 0;
        }
        std::printf("mode %u, %ux%u\n", mode, t.width, t.height);
        REQUIRE(t.color && t.depth && upscaleActive == upscaler);
        REQUIRE(mode == 0 ? t.width == w : t.width < w);
        float previousX{}, previousY{};
        for (int i = 0; i < 5; ++i)
        {
            startIntelFrame();
            ++camera.frame;
            if (intel && fg && i == 2) camera.position[0] += 10;
            float x, y;
            DX(PrepareScene());
            Start(camera, x, y);
            if (intel && fg && i == 2) REQUIRE(HistoryReset());
            if (i && upscaler) REQUIRE(x != previousX || y != previousY);
            previousX = x;
            previousY = y;
            const float color[] = {0.8f, 0.2f, 0.05f, 1.f};
            ctx->ClearRenderTargetView(t.color, color);
            ctx->ClearDepthStencilView(t.depth, D3D11_CLEAR_DEPTH | D3D11_CLEAR_STENCIL, 0.8f, 7);
            ctx->ClearDepthStencilView(depthTarget.Get(), D3D11_CLEAR_DEPTH | D3D11_CLEAR_STENCIL, 0.f, 255);
            REQUIRE(Resolve(target.Get(), true));
            REQUIRE(ResolveDepth(depthTarget.Get(), true));
            // D24S8 has separate depth and stencil footprints on D3D12.
            ComPtr<ID3D12Resource> planes[2];
            DX(rec.Begin());
            for (UINT p = 0; p < 2; ++p)
                DX(displayDepth->Surface().Readback(rec.Frames(), p, &planes[p]));
            DX(rec.Submit(true));
            for (UINT p = 0; p < 2; ++p)
            {
                void* data{};
                const D3D12_RANGE read{0,4}, empty{};
                DX(planes[p]->Map(0, &read, &data));
                const UINT word = *static_cast<const UINT*>(data);
                planes[p]->Unmap(0, &empty);
                if (!p) REQUIRE((word & 0xffffff) > 0xcc0000 && (word & 0xffffff) < 0xcd0000);
                else REQUIRE((word >> 24) == (mode == 0 ? 7u : 0u));
            }
            REQUIRE(upscaleActive == upscaler);
            DX(BeforePresent());
            if (intel && !fg) REQUIRE(generationActive == Off);
            if (fg)
            {
                if (i && !intel) REQUIRE(generationActive);
                if (i > 1) REQUIRE(proxyWaitUs == 0);
                ComPtr<ID3D12Resource> buffer;
                DX(chain->GetBuffer(chain->GetCurrentBackBufferIndex(), IID_PPV_ARGS(&buffer)));
                ComPtr<Image> back;
                DX(scene->Attach(buffer.Get(), D3D12_RESOURCE_STATE_PRESENT, &back));
                DX(ctx->CopyResource(back.Get(), display.Get()));
                DX(back->Surface().Transition(rec.Frames(), D3D12_RESOURCE_STATE_PRESENT));
                DX(rec.Submit(false));
            }
            DX(ctx->CopyResource(readback.Get(), display.Get()));
            D3D11_MAPPED_SUBRESOURCE map{};
            DX(ctx->Map(readback.Get(), 0, D3D11_MAP_READ, 0, &map));
            auto* pixel = static_cast<unsigned char*>(map.pData) + h / 2 * map.RowPitch + w / 2 * 4;
            std::printf("frame %d rgb %u %u %u jitter %.3f %.3f\n", i, pixel[0], pixel[1], pixel[2], x, y);
            REQUIRE(pixel[0] > pixel[1] && pixel[1] > pixel[2]);
            ctx->Unmap(readback.Get(), 0);
            if (fg) DX(presentFrame());
        }
        if (fg)
        {
            // Keep several changing frames in flight. Read the real scene colors
            // only after all presents, without a per-frame CPU readback fence.
            ComPtr<ID3D12Resource> colors[8];
            for (unsigned i = 0; i < 8; ++i)
            {
                startIntelFrame();
                ++camera.frame;
                float x, y;
                DX(PrepareScene());
                Start(camera, x, y);
                const float color[]{i % 2 ? .05f : .95f, i % 2 ? .95f : .05f, .05f, 1.f};
                ctx->ClearRenderTargetView(t.color, color);
                ctx->ClearDepthStencilView(t.depth, D3D11_CLEAR_DEPTH | D3D11_CLEAR_STENCIL, .8f, 7);
                REQUIRE(Resolve(target.Get(), true));
                REQUIRE(ResolveDepth(depthTarget.Get(), true));
                DX(BeforePresent());
                if (!intel) REQUIRE(generationActive && proxyWaitUs == 0);
                ComPtr<ID3D12Resource> buffer;
                DX(chain->GetBuffer(chain->GetCurrentBackBufferIndex(), IID_PPV_ARGS(&buffer)));
                ComPtr<Image> back;
                DX(scene->Attach(buffer.Get(), D3D12_RESOURCE_STATE_PRESENT, &back));
                DX(ctx->CopyResource(back.Get(), display.Get()));
                DX(back->Surface().Readback(rec.Frames(), 0, &colors[i]));
                DX(back->Surface().Transition(rec.Frames(), D3D12_RESOURCE_STATE_PRESENT));
                DX(rec.Submit(false));
                DX(presentFrame());
            }
            DX(rec.Frames().WaitIdle());
            for (unsigned i = 0; i < 8; ++i)
            {
                void* data{};
                const D3D12_RANGE read{0,4}, empty{};
                DX(colors[i]->Map(0, &read, &data));
                const auto* pixel = static_cast<const unsigned char*>(data);
                const bool matches = pixel[i % 2] > pixel[1 - i % 2];
                colors[i]->Unmap(0, &empty);
                REQUIRE(matches);
            }
        }
        DX(PrepareScene());
        const float fallback[]{0,1,0,1};
        ctx->ClearRenderTargetView(t.color, fallback);
        const D3D11_VIEWPORT original{3,4,12,10,0,1};
        ctx->RSSetViewports(1, &original);
        REQUIRE(Resolve(target.Get(), false));
        D3D11_VIEWPORT restored{};
        UINT count = 1;
        ctx->RSGetViewports(&count, &restored);
        REQUIRE(count == 1 && !std::memcmp(&original, &restored, sizeof(original)));
        DX(ctx->CopyResource(readback.Get(), display.Get()));
        D3D11_MAPPED_SUBRESOURCE fallbackMap{};
        DX(ctx->Map(readback.Get(), 0, D3D11_MAP_READ, 0, &fallbackMap));
        REQUIRE(*static_cast<UINT*>(fallbackMap.pData) == 0xff00ff00u);
        DX(ctx->Unmap(readback.Get(), 0));
        DX(BeforePresent());
        REQUIRE(!generationActive);
        if (intel && fg)
        {
            const auto beforeMenu = GeneratedFrameDispatches();
            startIntelFrame();
            ComPtr<ID3D12Resource> buffer;
            DX(chain->GetBuffer(chain->GetCurrentBackBufferIndex(), IID_PPV_ARGS(&buffer)));
            ComPtr<Image> back;
            DX(scene->Attach(buffer.Get(), D3D12_RESOURCE_STATE_PRESENT, &back));
            DX(ctx->CopyResource(back.Get(), display.Get()));
            DX(back->Surface().Transition(rec.Frames(), D3D12_RESOURCE_STATE_PRESENT));
            DX(rec.Submit(false));
            DX(presentFrame());
            REQUIRE(GeneratedFrameDispatches() == beforeMenu && generationActive == Off);
        }
        // A second menu output can skip PrepareScene entirely.
        proxyWaitUs = 123;
        DX(BeforePresent());
        REQUIRE(proxyWaitUs == 0);
        DX(Suspend());
        if (fg)
        {
            std::printf("generated dispatches %llu\n", GeneratedFrameDispatches() - initial);
            REQUIRE(GeneratedFrameDispatches() > initial);
        }
        DX(ctx->Status());
        DX(rec.Submit(true));
        DX(BeforeResize());
        if (fg && mode == 0)
        {
            if (intel) DX(chain->ResizeBuffers(2, w + 32, h + 24, format, 0));
            DX(chain->ResizeBuffers(2, w, h, format, 0));
        }
    }
    chain.Reset();
    DX(Shutdown());
    if (window) DestroyWindow(window);
    std::puts("PASS");
}
