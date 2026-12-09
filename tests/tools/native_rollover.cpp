#include "Context.h"
#include "OverlayScene.h"
#include "../Device.h"
#include <imgui.h>
#include <d3dcompiler.h>
#include <dxgi1_4.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

using namespace dx12::scene;
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define OK(x) do { const HRESULT hr = (x); if (hr != S_OK) { std::printf("%d: %s (%08lx)\n", __LINE__, #x, hr); return 1; } } while (false)

// Exercise the real overlay entry point without a window or swap chain.
namespace dx12
{
scene::Context* testScene{};
scene::Image* testColor{};
scene::Context* SceneContext() { return testScene; }
scene::Image* SceneColor() { return testColor; }
ID3D12Device* Device() { return testScene->Recording().Device(); }
DXGI_FORMAT SceneFormat() { return testColor->Native()->GetDesc().Format; }
HRESULT WaitIdle() { return testScene->Recording().Submit(true); }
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
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(device->CreateCommandQueue(&q, IID_PPV_ARGS(&queue)));
    Recorder rec;
    OK(rec.Initialize(device.Get(), queue.Get(), 2));
    Context scene(rec);
    OK(scene.Initialize());

    const char code[] = R"(
        cbuffer Color : register(b1) { float4 tint; };
        Texture2D image : register(t2);
        SamplerState filterColor : register(s0);
        float4 vs(uint i : SV_VertexID) : SV_Position {
            return float4(i == 2 ? 3 : -1, i == 1 ? 3 : -1, 0, 1);
        }
        float4 ps() : SV_Target { return tint * image.Sample(filterColor, float2(0.5,0.5)); }
    )";
    ComPtr<ID3DBlob> bytes;
    ComPtr<VertexShader> vs;
    ComPtr<PixelShader> ps;
    OK(D3DCompile(code, sizeof(code)-1, nullptr, nullptr, nullptr, "vs", "vs_5_0", 0, 0, &bytes, nullptr));
    OK(scene.CreateVertexShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), nullptr, &vs));
    OK(D3DCompile(code, sizeof(code)-1, nullptr, nullptr, nullptr, "ps", "ps_5_0", 0, 0, &bytes, nullptr));
    OK(scene.CreatePixelShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), nullptr, &ps));
    scene.VSSetShader(vs.Get(), nullptr, 0);
    scene.PSSetShader(ps.Get(), nullptr, 0);
    scene.IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    D3D11_TEXTURE2D_DESC image{};
    image.Width = 6;
    image.Height = 2;
    image.MipLevels = image.ArraySize = image.SampleDesc.Count = 1;
    image.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    image.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    ComPtr<Image> source, target;
    ComPtr<RenderTargetView> white, output;
    ComPtr<ShaderResourceView> sampled;
    OK(scene.CreateTexture2D(&image, nullptr, &source));
    OK(scene.CreateTexture2D(&image, nullptr, &target));
    OK(scene.CreateRenderTargetView(source.Get(), nullptr, &white));
    OK(scene.CreateRenderTargetView(target.Get(), nullptr, &output));
    OK(scene.CreateShaderResourceView(source.Get(), nullptr, &sampled));
    const float ones[] = {1,1,1,1};
    scene.ClearRenderTargetView(white.Get(), ones);
    scene.PSSetShaderResources(2, 1, sampled.GetAddressOf());
    scene.OMSetRenderTargets(1, output.GetAddressOf(), nullptr);
    ComPtr<Buffer> color;
    OK(scene.CreateConstantShadow(16, &color));
    scene.PSSetConstantBuffers(1, 1, color.GetAddressOf());
    D3D11_SAMPLER_DESC sampler{};
    sampler.AddressU = sampler.AddressV = sampler.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
    sampler.ComparisonFunc = D3D11_COMPARISON_ALWAYS;
    sampler.MaxAnisotropy = 1;
    ComPtr<SamplerState> alternate;
    OK(scene.CreateSamplerState(&sampler, &alternate));

    // Fill both heaps using valid CPU descriptors, without manufacturing thousands of draws.
    constexpr auto resources = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
    constexpr auto samplers = D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER;
    D3D12_DESCRIPTOR_HEAP_DESC heap{resources, 1, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
    ComPtr<ID3D12DescriptorHeap> cpu;
    OK(device->CreateDescriptorHeap(&heap, IID_PPV_ARGS(&cpu)));
    const auto nullBuffer = cpu->GetCPUDescriptorHandleForHeapStart();
    device->CreateConstantBufferView(nullptr, nullBuffer);
    D3D12_CPU_DESCRIPTOR_HANDLE filter{};
    OK(alternate->Handle(rec, &filter));
    const std::vector<D3D12_CPU_DESCRIPTOR_HANDLE> fillResources(65536, nullBuffer), fillSamplers(2048, filter);
    const HRESULT full = HRESULT_FROM_WIN32(ERROR_INSUFFICIENT_BUFFER);
    ComPtr<ID3D12Resource> read[4];
    ComPtr<Query> visibility[4];
    dx12::native::Bindings* seen[2][3]{};
    char directFlag[2]{};
    const bool direct = GetEnvironmentVariableA("RAYLINK_DX12_DIRECT_CBV", directFlag, 2) == 1 && directFlag[0]=='1';
    const D3D11_QUERY_DESC query{D3D11_QUERY_OCCLUSION, 0};
    for (UINT frame = 0; frame < 4; ++frame)
    {
        OK(scene.CreateQuery(&query, &visibility[frame]));
        OK(scene.Begin(visibility[frame].Get()));
        const auto generation = rec.Generation();
        const auto submitted = rec.Frames().LastSubmission();
        for (UINT strip = 0; strip < 3; ++strip)
        {
            const D3D11_VIEWPORT viewport{float(strip*2),0,2,2,0,1};
            scene.RSSetViewports(1, &viewport);
            SamplerState* selected = strip == 2 ? alternate.Get() : nullptr;
            // Strip one keeps the same sampler across a forced heap rollover.
            if (strip != 1) scene.PSSetSamplers(0, 1, &selected);
            float tint[] = {0,0,0,1};
            tint[strip] = 1;
            std::memcpy(color->ConstantData(), tint, sizeof tint);
            color->ConstantChanged();
            scene.Draw(3, 0);
            OK(scene.Status());
            CHECK(rec.Generation() == generation && rec.Frames().LastSubmission() == submitted);
            auto*& previous = seen[frame%2][strip];
            if (frame >= 2) CHECK(previous == &rec.Bindings());
            previous = &rec.Bindings();
            D3D12_GPU_DESCRIPTOR_HANDLE unused{};
            if (strip == 0)
            {
                OK(rec.Bindings().Table(resources, fillResources.data(), direct ? 65535 : 65534, &unused));
                CHECK(rec.Bindings().Table(resources, &nullBuffer, 1, &unused) == full);
                // An unchanged draw still fits. A root CBV needs no heap
                // space even for a new tint, so change the image view too
                // in that variant to force rotation inside the query.
                scene.Draw(3, 0);
                OK(scene.Status());
                CHECK(previous == &rec.Bindings());
                if (direct)
                {
                    ComPtr<ShaderResourceView> fresh;
                    OK(scene.CreateShaderResourceView(source.Get(), nullptr, &fresh));
                    scene.PSSetShaderResources(2, 1, fresh.GetAddressOf());
                }
            }
            if (strip == 1)
            {
                // The cached sampler from strip zero must have been copied to the new heap.
                OK(rec.Bindings().Table(samplers, fillSamplers.data(), 2047, &unused));
                CHECK(rec.Bindings().Table(samplers, &filter, 1, &unused) == full);
            }
        }
        OK(scene.End(visibility[frame].Get()));
        OK(target->Surface().Readback(rec.Frames(), 0, &read[frame]));
        OK(rec.Submit(false));
    }
    OK(rec.Submit(true));
    const unsigned expected[] = {0xff0000ffu, 0xff00ff00u, 0xffff0000u};
    for (UINT i = 0; i < 4; ++i)
    {
        UINT64 samples{};
        OK(scene.GetData(visibility[i].Get(), &samples, sizeof samples, D3D11_ASYNC_GETDATA_DONOTFLUSH));
        CHECK(samples == 4 * 4); // Three 2x2 strips and the repeated first draw.
        unsigned pixels[12]{};
        OK(dx12::native::Texture::ReadPixels(read[i].Get(), target->Native()->GetDesc(), 0,
            pixels, sizeof pixels, 24, 0));
        for (UINT j = 0; j < 12; ++j) CHECK(pixels[j] == expected[(j%6)/2]);
    }
    dx12::testScene = &scene;
    dx12::testColor = target.Get();
    ImGui::SetAllocatorFunctions([](size_t n, void*) { return std::malloc(n); },
        [](void* p, void*) { std::free(p); });
    ImGui::CreateContext();
    auto& io = ImGui::GetIO();
    io.IniFilename = io.LogFilename = nullptr;
    char windows[MAX_PATH]{};
    const UINT length = GetWindowsDirectoryA(windows, MAX_PATH);
    CHECK(length && length < MAX_PATH);
    const auto font = std::string(windows) + "/Fonts/arial.ttf";
    CHECK(io.Fonts->AddFontFromFileTTF(font.c_str(), 16));
    OK(dx12::PrepareOverlay());
    io.DisplaySize = {6,2};
    ImGui::NewFrame();
    int callbacks = 0;
    auto* foreground = ImGui::GetForegroundDrawList();
    foreground->AddRectFilled({0,0}, {6,2}, IM_COL32_WHITE);
    foreground->AddCallback([](const ImDrawList*, const ImDrawCmd* cmd) {
        ++*static_cast<int*>(cmd->UserCallbackData);
    }, &callbacks);
    ImGui::Render();
    OK(scene.Begin(visibility[0].Get()));
    const auto original = rec.Generation();
    D3D12_GPU_DESCRIPTOR_HANDLE unused{};
    OK(rec.Bindings().Table(resources, fillResources.data(), 65536, &unused));
    OK(dx12::RenderOverlay(ImGui::GetDrawData()));
    CHECK(callbacks == 1 && rec.Generation() == original);
    OK(scene.End(visibility[0].Get()));
    OK(target->Surface().Readback(rec.Frames(), 0, &read[0]));
    OK(rec.Submit(true));
    unsigned overlay[12]{};
    OK(dx12::native::Texture::ReadPixels(read[0].Get(), target->Native()->GetDesc(), 0,
        overlay, sizeof overlay, 24, 0));
    for (unsigned pixel : overlay) CHECK(pixel == 0xffffffffu);
    OK(dx12::CloseOverlay());
    ImGui::DestroyContext();
    std::puts("WARP descriptor rollover preserved open queries, sampler tables, colors, slot reuse and overlay callbacks");
}
