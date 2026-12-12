// Standalone Windows SDK test. No engine or AMD runtime is needed.
#include "Device.h"
#include "Native/Frames.h"
#include "Scene/Context.h"
#include <d3d12.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstring>
#include <chrono>
#include <memory>
#include "Capture.h"
#include "FrameLatency.h"
using Microsoft::WRL::ComPtr;

#define CHECK(call) do { const HRESULT result = (call); if (FAILED(result)) { \
    std::fprintf(stderr, "%d: %s failed (0x%08lx)\n", __LINE__, #call, result); return 1; } } while (0)

// Read the submitted DX12 swap image itself. Reading the wrapped input would miss
// wrong swap indices, missing transitions and a stale or missing queue submission.
static HRESULT CheckPixel(ID3D12Resource* image, unsigned expected)
{
    const auto desc = image->GetDesc();
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprint{};
    UINT64 bytes = 0;
    dx12::Device()->GetCopyableFootprints(&desc, 0, 1, 0, &footprint, nullptr, nullptr, &bytes);
    D3D12_RESOURCE_DESC buffer{};
    buffer.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    buffer.Width = bytes;
    buffer.Height = buffer.SampleDesc.Count = 1;
    buffer.DepthOrArraySize = buffer.MipLevels = 1;
    buffer.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_READBACK;
    ComPtr<ID3D12Resource> staging;
    HRESULT hr = dx12::Device()->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &buffer,
        D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&staging));
    if (FAILED(hr)) return hr;
    ComPtr<ID3D12CommandAllocator> allocator;
    hr = dx12::Device()->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocator));
    if (FAILED(hr)) return hr;
    ComPtr<ID3D12GraphicsCommandList> list;
    hr = dx12::Device()->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr, IID_PPV_ARGS(&list));
    if (FAILED(hr)) return hr;
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Transition = { image, 0, D3D12_RESOURCE_STATE_PRESENT, D3D12_RESOURCE_STATE_COPY_SOURCE };
    list->ResourceBarrier(1, &barrier);
    D3D12_TEXTURE_COPY_LOCATION source{ image, D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX };
    D3D12_TEXTURE_COPY_LOCATION dest{ staging.Get(), D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT };
    dest.PlacedFootprint = footprint;
    list->CopyTextureRegion(&dest, 0, 0, 0, &source, nullptr);
    barrier.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_SOURCE;
    barrier.Transition.StateAfter = D3D12_RESOURCE_STATE_PRESENT;
    list->ResourceBarrier(1, &barrier);
    hr = list->Close();
    if (FAILED(hr)) return hr;
    ID3D12CommandList* work[] = { list.Get() };
    dx12::Queue()->ExecuteCommandLists(1, work);
    hr = dx12::WaitIdle();
    if (FAILED(hr)) return hr;
    void* data = nullptr;
    const D3D12_RANGE read{0, sizeof(unsigned)};
    hr = staging->Map(0, &read, &data);
    if (FAILED(hr)) return hr;
    const unsigned pixel = *static_cast<const unsigned*>(data);
    const D3D12_RANGE written{};
    staging->Unmap(0, &written);
    if (pixel != expected) std::fprintf(stderr, "pixel %08x, expected %08x\n", pixel, expected);
    return pixel == expected ? S_OK : E_FAIL;
}

int main(int argc, char** argv)
{
    const unsigned padded[] = {0x99112233, 0x99445566, 0xdeadbeef, 0x99778899, 0x99aabbcc, 0xdeadbeef};
    unsigned packed[4]{};
    dx12::PackCapture(padded, 12, 2, 2, false, 400.f, false, packed);
    if (packed[0] != 0xff332211 || packed[2] != 0xff998877 || packed[3] != 0xffccbbaa) return 1;
    const unsigned hdr[] = {0, 0xffffffff, 1023};
    dx12::PackCapture(hdr, 12, 3, 1, true, 400.f, false, packed);
    if (packed[0] != 0xff000000 || packed[1] != 0xffffffff || packed[2] != 0xffff0000) return 1;
    const bool hardware = argc > 1 && std::strcmp(argv[1], "--hardware") == 0;
    if (hardware && !dx12::Probe()) return 2;
    ComPtr<IDXGIFactory4> factory;
    CHECK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    ComPtr<IDXGIAdapter1> warp;
    if (hardware)
    {
        if (dx12::Device() || dx12::Queue()) return 2;
        ComPtr<IDXGIOutput> output;
        if (dx12::SelectOutput(factory.Get(), nullptr, &warp, &output) != DXGI_ERROR_NOT_FOUND) return 2;
        const HMONITOR monitor = MonitorFromPoint(POINT{}, MONITOR_DEFAULTTOPRIMARY);
        CHECK(dx12::SelectOutput(factory.Get(), monitor, &warp, &output));
        DXGI_OUTPUT_DESC screen{};
        CHECK(output->GetDesc(&screen));
        if (screen.Monitor != monitor || !screen.AttachedToDesktop) return 2;
    }
    else { CHECK(factory->EnumWarpAdapter(IID_PPV_ARGS(&warp))); }
    DXGI_ADAPTER_DESC1 adapterDesc{};
    CHECK(warp->GetDesc1(&adapterDesc));
    std::printf("Adapter %04x:%04x\n", adapterDesc.VendorId, adapterDesc.DeviceId);
    HWND window = CreateWindowW(L"STATIC", L"RayLink DX12 test", WS_OVERLAPPEDWINDOW,
        0, 0, 160, 120, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    if (!window) return 1;
    for (int cycle = 0; cycle < 2; ++cycle)
    {
        ComPtr<dx12::scene::Context> device;
        ComPtr<dx12::scene::Context> context;
        D3D_FEATURE_LEVEL level{};
        CHECK(dx12::Create(warp.Get(), D3D11_CREATE_DEVICE_BGRA_SUPPORT, &device, &context, &level));
        if (level < D3D_FEATURE_LEVEL_11_0 || !dx12::Device() || !dx12::Queue()) return 1;
        D3D11_QUERY_DESC queryDesc{D3D11_QUERY_OCCLUSION, 0};
        ComPtr<dx12::scene::Query> query;
        CHECK(device->CreateQuery(&queryDesc, &query));
        DXGI_SWAP_CHAIN_DESC1 desc{};
        desc.Width = hardware ? 1920 : 96;
        desc.Height = hardware ? 1080 : 64;
        desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.SampleDesc.Count = 1;
        desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        desc.BufferCount = 2;
        desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
        DXGI_SWAP_CHAIN_FULLSCREEN_DESC fullscreen{};
        fullscreen.Windowed = TRUE;
        ComPtr<IDXGISwapChain1> chain;
        // The second lifetime turns the frame latency object off: the chain keeps DXGI's limit in Present.
        dx12::latency::frames = cycle ? 0 : 2;
        CHECK(dx12::CreateSwapChain(factory.Get(), window, desc, fullscreen, &chain));
        const bool waitable = (desc.Flags & DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT) != 0;
        if (waitable != !cycle || dx12::latency::counters.attached != waitable) return 1;
        if (waitable && dx12::latency::counters.limit != 2) return 1;
        ComPtr<IDXGISwapChain3> images;
        CHECK(chain.As(&images));
        for (int size = 0; size < 2; ++size)
        {
            CHECK(dx12::BeforeResize());
            CHECK(chain->ResizeBuffers(2, desc.Width + size * 17, desc.Height + size * 9, desc.Format, desc.Flags));
            ComPtr<dx12::scene::Image> color;
            CHECK(dx12::CreateColor(chain.Get(), &color));
            ComPtr<dx12::scene::RenderTargetView> view;
            CHECK(device->CreateRenderTargetView(color.Get(), nullptr, &view));
            context->OMSetRenderTargets(1, view.GetAddressOf(), nullptr);
            CHECK(context->Begin(query.Get()));
            CHECK(context->End(query.Get()));
            if (hardware && !cycle && !size)
            {
                const float rgb[] = {0, 1, 0, 1};
                CHECK(dx12::WaitIdle());
                const auto start = std::chrono::steady_clock::now();
                for (int n = 0; n < 120; ++n)
                {
                    context->ClearRenderTargetView(view.Get(), rgb);
                    CHECK(dx12::Present(chain.Get(), 0, 0));
                }
                CHECK(dx12::WaitIdle());
                const auto elapsed = std::chrono::steady_clock::now() - start;
                std::printf("Hidden 1080p clear + submit + present, 120 frames, %.3f ms/frame wall time\n",
                    std::chrono::duration<double, std::milli>(elapsed).count() / 120.);
            }
            unsigned visited = 0;
            for (unsigned frame = 0; frame < 10; ++frame)
            {
                if (frame == 4)
                {
                    CHECK(dx12::BeforeResize(true));
                    CHECK(chain->ResizeBuffers(2, desc.Width + size * 17, desc.Height + size * 9, desc.Format, desc.Flags));
                }
                if (dx12::SceneColor() != color.Get() || dx12::SceneFormat() != desc.Format) return 1;
                const float rgba[] = {float(frame & 1), float((frame >> 1) & 1), 0, 1};
                context->ClearRenderTargetView(view.Get(), rgba);
                const UINT index = images->GetCurrentBackBufferIndex();
                visited |= 1u << index;
                CHECK(dx12::Submit(chain.Get()));
                if (frame >= 6)
                {
                    ComPtr<ID3D12Resource> image;
                    CHECK(chain->GetBuffer(index, IID_PPV_ARGS(&image)));
                    CHECK(CheckPixel(image.Get(), 0xff000000u | ((frame & 1) ? 255 : 0) | ((frame & 2) ? 65280 : 0)));
                }
                CHECK(chain->Present(0, 0));
            }
            // Frames through the renderer's Present, each started by the latency wait, also right after a resize.
            const unsigned waitsBefore = dx12::latency::counters.waits;
            for (unsigned frame = 0; frame < 6; ++frame)
            {
                const auto outcome = dx12::latency::Wait();
                if (outcome == dx12::latency::Outcome::Failed || outcome == dx12::latency::Outcome::Paused) return 1;
                if (!waitable && outcome != dx12::latency::Outcome::None) return 1;
                const float rgba[] = {0, 0, float(frame & 1), 1};
                context->ClearRenderTargetView(view.Get(), rgba);
                CHECK(dx12::Present(chain.Get(), 0, 0));
            }
            if (waitable && dx12::latency::counters.waits != waitsBefore + 6) return 1;
            if (dx12::latency::counters.timeouts) return 1;
            const auto timings = dx12::GetOutputTimings();
            if (timings.waitUs < 0 || timings.submitUs < 0 || timings.presentUs < 0 || timings.gpuBatchUs <= 0)
                return 1;
            if (visited != 3) return 1;
            CHECK(dx12::WaitIdle());
            // Exercise the screenshot path using the mapped row pitch.
            D3D11_TEXTURE2D_DESC readDesc{};
            color->GetDesc(&readDesc);
            readDesc.Usage = D3D11_USAGE_STAGING;
            readDesc.BindFlags = readDesc.MiscFlags = 0;
            readDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
            ComPtr<dx12::scene::Image> readback;
            CHECK(device->CreateTexture2D(&readDesc, nullptr, &readback));
            const float red[] = {1, 0, 0, 1};
            context->ClearRenderTargetView(view.Get(), red);
            context->CopyResource(readback.Get(), color.Get());
            D3D11_MAPPED_SUBRESOURCE map{};
            CHECK(context->Map(readback.Get(), 0, D3D11_MAP_READ, 0, &map));
            auto pixels = std::make_unique<unsigned[]>(size_t(readDesc.Width) * readDesc.Height);
            dx12::PackCapture(map.pData, map.RowPitch, readDesc.Width, readDesc.Height, false, 400.f, false, pixels.get());
            context->Unmap(readback.Get(), 0);
            for (size_t i = 0; i < size_t(readDesc.Width) * readDesc.Height; ++i)
                if (pixels[i] != 0xffff0000u) return 1;
            UINT64 samples = 1;
            if (context->GetData(query.Get(), &samples, sizeof(samples), 0) != S_OK || samples != 0) return 1;
        }
        query.Reset();
        context.Reset();
        device.Reset();
        CHECK(dx12::Shutdown());
        if (dx12::Device() || dx12::Queue() || dx12::latency::counters.attached) return 1;
    }
    DestroyWindow(window);
    ComPtr<dx12::scene::Context> device, context;
    D3D_FEATURE_LEVEL level{};
    CHECK(dx12::CreateHeadless(&device, &context, &level));
    if (!context || device.Get() != context.Get()) return 1;
    context.Reset();
    device.Reset();
    CHECK(dx12::Shutdown());
    if (GetModuleHandleW(L"d3d11.dll") || GetModuleHandleW(L"d3d11on12.dll")) return 1;
    std::puts("Passed: rotating DX12 pixels, screenshot rows, native query, resize and recreation");
}
