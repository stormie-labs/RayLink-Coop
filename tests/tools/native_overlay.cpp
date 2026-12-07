#include "Overlay.h"
#include "Bindings.h"
#include "Frames.h"
#include "Texture.h"
#include <imgui.h>
#include <dxgi1_4.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

using Microsoft::WRL::ComPtr;
using namespace dx12::native;

#define CHECK(x) do { if (!(x)) { std::printf("Failed line %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define OK(x) do { const HRESULT result = (x); if (FAILED(result)) { std::printf("Failed line %d: %s (0x%08lX)\n", __LINE__, #x, static_cast<unsigned long>(result)); return 1; } } while (false)

namespace
{
constexpr auto format = DXGI_FORMAT_R8G8B8A8_UNORM;

struct Callback
{
    Frames& frames;
    int calls{};
};

void ChangeState(const ImDrawList*, const ImDrawCmd* cmd)
{
    auto& cb = *static_cast<Callback*>(cmd->UserCallbackData);
    ++cb.calls;
    cb.frames.List()->RSSetViewports(0, nullptr);
    cb.frames.List()->OMSetRenderTargets(0, nullptr, FALSE, nullptr);
}

int Render(ID3D12Device* device, Frames& frames, Bindings& bindings, Overlay& overlay, bool first)
{
    const UINT width = first ? 128u : 96u;
    const UINT height = first ? 80u : 48u;
    const UINT scale = first ? 2u : 1u;
    const auto targetFormat = first ? format : DXGI_FORMAT_B8G8R8A8_UNORM;
    Texture target;
    const D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_TEXTURE2D, 0, width, height, 1, 1,
        targetFormat, {1, 0}, D3D12_TEXTURE_LAYOUT_UNKNOWN, D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET};
    OK(target.Create(device, desc, D3D12_RESOURCE_STATE_RENDER_TARGET));
    const D3D12_DESCRIPTOR_HEAP_DESC heap{D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
    ComPtr<ID3D12DescriptorHeap> views;
    OK(device->CreateDescriptorHeap(&heap, IID_PPV_ARGS(&views)));
    const auto rtv = views->GetCPUDescriptorHandleForHeapStart();
    device->CreateRenderTargetView(target.Get(), nullptr, rtv);

    auto& io = ImGui::GetIO();
    io.DisplaySize = {float(width / scale), float(height / scale)};
    io.DisplayFramebufferScale = {float(scale), float(scale)};
    ImGui::NewFrame();
    const auto atlasId = io.Fonts->TexID;
    if (!first) OK(overlay.SetFormat(device, targetFormat));
    CHECK(FAILED(overlay.SetFormat(device, DXGI_FORMAT_UNKNOWN)));
    CHECK(io.Fonts->TexID == atlasId);
    auto* bg = ImGui::GetBackgroundDrawList();
    bg->PushClipRect({4, 4}, {12, 12});
    bg->AddRectFilled({0, 0}, {16, 16}, IM_COL32(255, 0, 0, 128));
    bg->PopClipRect();
    if (first)
        bg->AddImage(io.Fonts->TexID + 1, {16, 0}, {24, 16});
    auto* fg = ImGui::GetForegroundDrawList();
    Callback cb{frames};
    fg->AddCallback(ChangeState, &cb);
    fg->AddCallback(ImDrawCallback_ResetRenderState, nullptr);
    // Force a base vertex change on 16-bit indices before visible geometry.
    if (first)
        for (int i = 0; i < 16384; ++i)
            fg->AddRectFilled({-4, -4}, {-2, -2}, IM_COL32_WHITE);
    fg->AddText({2, 17}, IM_COL32_WHITE, "Ray");
    ImGui::Render();
    auto* data = ImGui::GetDrawData();
    CHECK(data && data->CmdListsCount >= 2);
    if (first && sizeof(ImDrawIdx) == 2) CHECK(fg->CmdBuffer.back().VtxOffset > 0);
    // Simulate a nonzero viewport origin without requiring platform windows.
    data->DisplayPos = {7, 9};
    for (auto* list : data->CmdLists)
    {
        for (auto& v : list->VtxBuffer) v.pos += data->DisplayPos;
        for (auto& cmd : list->CmdBuffer)
        {
            cmd.ClipRect.x += 7;
            cmd.ClipRect.y += 9;
            cmd.ClipRect.z += 7;
            cmd.ClipRect.w += 9;
        }
    }
    if (first)
    {
        OK(frames.Begin(0));
        CHECK(overlay.Record(frames, bindings, rtv, data) == S_FALSE);
        OK(frames.Discard());
        CHECK(cb.calls == 1);
    }
    OK(frames.Begin(0));
    bindings.Reset();
    const float clear[] = {0, 0, 1, 0.25f};
    frames.List()->ClearRenderTargetView(rtv, clear, 0, nullptr);
    CHECK(overlay.Record(frames, bindings, rtv, data) == (first ? S_FALSE : S_OK));
    CHECK(cb.calls == (first ? 2 : 1));
    ComPtr<ID3D12Resource> read;
    OK(target.Readback(frames, 0, &read));
    OK(frames.Submit());
    OK(frames.WaitIdle());
    OK(device->GetDeviceRemovedReason());

    std::vector<unsigned char> pixels(size_t(width) * height * 4);
    OK(Texture::ReadPixels(read.Get(), desc, 0, pixels.data(), pixels.size(), width * 4, 0));
    UINT ink = 0;
    for (UINT y = 0; y < height; ++y)
        for (UINT x = 0; x < width; ++x)
        {
            const auto* p = pixels.data() + (y * width + x) * 4;
            const int red = p[first ? 0 : 2], blue = p[first ? 2 : 0];
            if (y >= 17 * scale)
            {
                if (red > 32 && p[1] > 32 && blue == 255) ++ink;
            }
            else if (x >= 4 * scale && x < 12 * scale && y >= 4 * scale && y < 12 * scale)
            {
                CHECK(std::abs(red - 128) <= 1 && p[1] == 0 && std::abs(blue - 127) <= 1);
                CHECK(std::abs(int(p[3]) - 160) <= 1);
            }
            else CHECK(red == 0 && p[1] == 0 && blue == 255);
        }
    CHECK(ink > 12 * scale * scale && ink < 240 * scale * scale);
    return 0;
}
}

int main(int argc, char** argv)
{
    const bool hardware = argc == 2 && std::strcmp(argv[1], "--hardware") == 0;
    CHECK(argc == 1 || hardware);
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter1> adapter;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    if (!hardware) { OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))); }
    else
    {
        for (UINT i = 0; ; ++i)
        {
            OK(factory->EnumAdapters1(i, adapter.ReleaseAndGetAddressOf()));
            DXGI_ADAPTER_DESC1 info{};
            OK(adapter->GetDesc1(&info));
            if (!(info.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) &&
                SUCCEEDED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, __uuidof(ID3D12Device), nullptr))) break;
        }
    }
    DXGI_ADAPTER_DESC1 selected{};
    OK(adapter->GetDesc1(&selected));
    std::printf("Adapter: %ls\n", selected.Description);
    ComPtr<ID3D12Device> device;
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    ComPtr<ID3D12CommandQueue> queue;
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(device->CreateCommandQueue(&q, IID_PPV_ARGS(&queue)));
    Bindings bindings;
    Frames frames;
    OK(bindings.Initialize(device.Get()));
    OK(frames.Initialize(device.Get(), queue.Get(), 1));

    ImGui::SetAllocatorFunctions([](size_t n, void*) { return std::malloc(n); },
        [](void* p, void*) { std::free(p); });
    ImGui::CreateContext();
    auto& io = ImGui::GetIO();
    io.IniFilename = nullptr;
    io.LogFilename = nullptr;
    char windows[MAX_PATH]{};
    const UINT length = GetWindowsDirectoryA(windows, MAX_PATH);
    CHECK(length && length < MAX_PATH);
    const auto font = std::string(windows) + "/Fonts/arial.ttf";
    CHECK(io.Fonts->AddFontFromFileTTF(font.c_str(), 16));
    {
        Overlay overlay;
        OK(overlay.Initialize(device.Get(), format));
        CHECK(io.Fonts->TexID && (io.BackendFlags & ImGuiBackendFlags_RendererHasVtxOffset));
        CHECK(Render(device.Get(), frames, bindings, overlay, true) == 0);
        CHECK(Render(device.Get(), frames, bindings, overlay, false) == 0);
    }
    CHECK(!io.Fonts->TexID && !(io.BackendFlags & ImGuiBackendFlags_RendererHasVtxOffset));
    CHECK(!io.BackendRendererUserData && !io.BackendRendererName);
    ImGui::DestroyContext();
    std::puts("Native ImGui atlas, discard, offsets, callbacks, clipping, blend, format and resize passed");
}
