// Exercise delayed character replay on WARP or the selected hardware adapter.
#include "../../engine/src/Layers/xrRenderDX12/Scene/Context.h"
#include <dxgi1_4.h>
#include "../../engine/src/Layers/RayLinkFsr/SkinMotion.h"
#include "../../engine/src/Layers/RayLinkFsr/GeometrySampler.h"
#include <array>
#include <wrl/client.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <vector>

using Microsoft::WRL::ComPtr;
using namespace RayLinkFsr;
#define REQUIRE(x) do { if (!(x)) { std::printf("FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define DX(x) REQUIRE(SUCCEEDED(x))

static void bone(void*, unsigned index, float* rows)
{
    const float pose[] = {1,0,0,index == 1 ? 0.25f : 0.f, 0,1,0,0, 0,0,1,0};
    memcpy(rows, pose, sizeof(pose));
}
static void stationary(void*, unsigned, float* rows) { bone(nullptr, 0, rows); }

using namespace dx12::scene;
float RayLinkFsr::GeometryMipBias() { return -1.5f; }
int main(int argc, char** argv)
{
    const bool hardware = argc > 1 && !std::strcmp(argv[1], "--hardware");
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    DX(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    if (!hardware) DX(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    ComPtr<ID3D12Device> native;
    DX(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&native)));
    D3D12_COMMAND_QUEUE_DESC q{};
    ComPtr<ID3D12CommandQueue> queue;
    DX(native->CreateCommandQueue(&q, IID_PPV_ARGS(&queue)));
    Recorder rec;
    DX(rec.Initialize(native.Get(), queue.Get()));
    Context scene(rec);
    DX(scene.Initialize());
    auto* device = &scene;
    auto* ctx = &scene;
    D3D11_SAMPLER_DESC sampler{};
    sampler.Filter = D3D11_FILTER_ANISOTROPIC;
    sampler.AddressU = sampler.AddressV = sampler.AddressW = D3D11_TEXTURE_ADDRESS_WRAP;
    sampler.MaxAnisotropy = 4;
    sampler.ComparisonFunc = D3D11_COMPARISON_NEVER;
    ComPtr<SamplerState> base;
    DX(scene.CreateSamplerState(&sampler, &base));
    struct Record { GeometrySampler geometry; };
    Record records[1]{};
    SamplerState* bound[]{base.Get()};
    ApplyGeometrySamplers(&scene, records, std::array<UINT,1>{0}, bound, 0.f,
        [](const char* message, long) { std::puts(message); });
    REQUIRE(bound[0] != base.Get());
    bound[0]->GetDesc(&sampler);
    REQUIRE(sampler.MipLODBias == -1.5f);
    records[0].geometry.Reset();
    constexpr UINT size = 256;
    D3D11_TEXTURE2D_DESC d{};
    d.Width = d.Height = size;
    d.MipLevels = d.ArraySize = d.SampleDesc.Count = 1;
    d.Format = DXGI_FORMAT_R32_FLOAT;
    d.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    std::vector<float> depth(size * size, 0.5f);
    for (UINT y = 0; y < size; ++y)
        for (UINT x = 0; x < size/2; ++x) depth[y * size + x] = 0.1f;
    D3D11_SUBRESOURCE_DATA initial{depth.data(), size * sizeof(float), 0};
    ComPtr<Image> z, readback;
    ComPtr<ShaderResourceView> view;
    DX(device->CreateTexture2D(&d, &initial, &z));
    DX(device->CreateShaderResourceView(z.Get(), nullptr, &view));
    d.Format = DXGI_FORMAT_R16G16_FLOAT;
    d.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    ComPtr<Image> velocityTarget;
    DX(device->CreateTexture2D(&d, nullptr, &velocityTarget));
    REQUIRE(SkinMotion::Create(device, velocityTarget.Get(), [](const char* message) { std::puts(message); }));
    d.BindFlags = 0;
    d.Usage = D3D11_USAGE_STAGING;
    d.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    DX(device->CreateTexture2D(&d, nullptr, &readback));
    const unsigned short indices[] = {0,1,2};
    D3D11_BUFFER_DESC bd{};
    bd.BindFlags = D3D11_BIND_INDEX_BUFFER;
    bd.ByteWidth = sizeof(indices);
    initial.pSysMem = indices;
    ComPtr<Buffer> ib;
    DX(device->CreateBuffer(&bd, &initial, &ib));
    const float identity[] = {1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1};
    const D3D11_VIEWPORT viewport{0,0,float(size),float(size),0,1};
    for (unsigned weights = 1; weights <= 4; ++weights)
    {
        const UINT stride = weights == 1 ? 36 : weights == 4 ? 40 : 44;
        std::vector<unsigned char> vertices(3 * stride);
        const float positions[3][4] = {{-1,-1,0.5f,1},{0,1,0.5f,1},{1,-1,0.5f,1}};
        for (unsigned i = 0; i < 3; ++i)
        {
            auto* v = vertices.data() + i * stride;
            memcpy(v, positions[i], 16);
            if (weights == 1) v[19] = 3;
            if (weights == 2 || weights == 3)
            {
                const float offsets[] = {3.f, 0.f};
                memcpy(v + 36, offsets, 8);
                if (weights == 3) v[19] = 255;
            }
            if (weights == 4) { v[19] = 255; v[38] = 3; }
        }
        bd.BindFlags = D3D11_BIND_VERTEX_BUFFER;
        bd.ByteWidth = UINT(vertices.size());
        bd.Usage = D3D11_USAGE_DYNAMIC;
        bd.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        initial.pSysMem = vertices.data();
        ComPtr<Buffer> vb;
        DX(device->CreateBuffer(&bd, &initial, &vb));
        for (unsigned frame = 0; frame < 3; ++frame)
        {
            if (frame == 1)
            {
                std::vector<float> occluded(size * size, 0.1f);
                DX(ctx->UpdateSubresource(z.Get(), 0, nullptr, occluded.data(), size * sizeof(float), 0));
            }
            SkinMotion::Begin(ctx, view.Get(), frame != 1);
            SkinMotion::Draw(vb.Get(), vb.Get(), ib.Get(), stride, weights, 0, 3, 2,
                frame ? bone : stationary, identity, identity, viewport);
            if (frame == 1)
            {
                // The captured geometry must survive a stream wrap. Occlusion
                // must use the final scene depth written after capture.
                D3D11_MAPPED_SUBRESOURCE renamed{};
                DX(ctx->Map(vb.Get(), 0, D3D11_MAP_WRITE_DISCARD, 0, &renamed));
                std::memset(renamed.pData, 0, vertices.size());
                DX(ctx->Unmap(vb.Get(), 0));
                DX(ctx->UpdateSubresource(z.Get(), 0, nullptr, depth.data(), size * sizeof(float), 0));
            }
            auto* velocity = SkinMotion::Finish();
            REQUIRE(velocity);
            DX(ctx->CopyResource(readback.Get(), velocity->Target()));
            if (frame == 1)
            {
                D3D11_MAPPED_SUBRESOURCE restored{};
                DX(ctx->Map(vb.Get(), 0, D3D11_MAP_WRITE_DISCARD, 0, &restored));
                std::memcpy(restored.pData, vertices.data(), vertices.size());
                DX(ctx->Unmap(vb.Get(), 0));
            }
            D3D11_MAPPED_SUBRESOURCE map{};
            DX(ctx->Map(readback.Get(), 0, D3D11_MAP_READ, 0, &map));
            const auto* row = reinterpret_cast<unsigned short*>(static_cast<unsigned char*>(map.pData) + size/2 * map.RowPitch);
            REQUIRE(row[(size/2 - 4)*2] == 0x4000); // occluded, sentinel 2.0
            REQUIRE(row[(size/2 + 4)*2] == (frame == 1 ? 0xb000 : 0x4000)); // -0.125 UV or reset
            ctx->Unmap(readback.Get(), 0);
        }
        std::printf("%u weights, translation, depth rejection and reset PASS\n", weights);
        if (weights != 4) continue;

        // A repeatable workload, independent of a game scene. Include the layer clear,
        // deferred recording, 100 indexed draws and depth checks. Use a warmed median.
        std::vector<double> gpu, cpu;
        for (int sample = 0; sample < 12; ++sample)
        {
            const auto before = std::chrono::steady_clock::now();
            SkinMotion::Begin(ctx, view.Get(), false);
            for (unsigned draw = 0; draw < 100; ++draw)
                SkinMotion::Draw(vb.Get(), vb.Get(), ib.Get(), stride, weights, 0, 3, 64,
                    bone, identity, identity, viewport);
            REQUIRE(SkinMotion::Finish());
            const auto after = std::chrono::steady_clock::now();
            DX(ctx->Status());
            DX(rec.Submit(true));
            if (sample < 3) continue;
            gpu.push_back(rec.Frames().LastGpuMs());
            cpu.push_back(std::chrono::duration<double, std::milli>(after - before).count());
        }
        REQUIRE(!gpu.empty());
        std::sort(gpu.begin(), gpu.end());
        std::sort(cpu.begin(), cpu.end());
        std::printf("256x256, 100 repeated 4-weight triangles, 64 bones, median GPU %.3f ms, CPU recording %.3f ms\n",
            gpu[gpu.size()/2], cpu[cpu.size()/2]);
    }
    SkinMotion::Destroy();
}
