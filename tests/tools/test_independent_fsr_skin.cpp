// Independent hardware validation of the packed character motion pass.
// Link SkinMotion.cpp, d3d11.lib and d3dcompiler.lib in an x64 MSVC developer shell.
#include "../../engine/src/Layers/RayLinkFsr/SkinMotion.h"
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

int main()
{
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> ctx, deferred;
    DX(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0, nullptr, 0,
        D3D11_SDK_VERSION, &device, nullptr, &ctx));
    DX(device->CreateDeferredContext(0, &deferred));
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
    ComPtr<ID3D11Texture2D> z, readback;
    ComPtr<ID3D11ShaderResourceView> view;
    DX(device->CreateTexture2D(&d, &initial, &z));
    DX(device->CreateShaderResourceView(z.Get(), nullptr, &view));
    REQUIRE(SkinMotion::Create(device.Get(), size, size, [](const char* message) { std::puts(message); }));
    d.Format = DXGI_FORMAT_R16G16_FLOAT;
    d.BindFlags = 0;
    d.Usage = D3D11_USAGE_STAGING;
    d.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    DX(device->CreateTexture2D(&d, nullptr, &readback));
    const unsigned short indices[] = {0,1,2};
    D3D11_BUFFER_DESC bd{};
    bd.BindFlags = D3D11_BIND_INDEX_BUFFER;
    bd.ByteWidth = sizeof(indices);
    initial.pSysMem = indices;
    ComPtr<ID3D11Buffer> ib;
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
        initial.pSysMem = vertices.data();
        ComPtr<ID3D11Buffer> vb;
        DX(device->CreateBuffer(&bd, &initial, &vb));
        for (unsigned frame = 0; frame < 3; ++frame)
        {
            SkinMotion::Begin(deferred.Get(), view.Get(), frame != 1);
            SkinMotion::Draw(vb.Get(), vb.Get(), ib.Get(), stride, weights, 0, 3, 2,
                frame ? bone : stationary, identity, identity, viewport);
            auto* velocity = SkinMotion::Finish();
            REQUIRE(velocity);
            ComPtr<ID3D11Resource> result;
            velocity->GetResource(&result);
            ComPtr<ID3D11CommandList> list;
            DX(deferred->FinishCommandList(FALSE, &list));
            ctx->ExecuteCommandList(list.Get(), TRUE);
            ctx->CopyResource(readback.Get(), result.Get());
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
            D3D11_QUERY_DESC query{D3D11_QUERY_TIMESTAMP_DISJOINT, 0};
            ComPtr<ID3D11Query> disjoint, start, end;
            DX(device->CreateQuery(&query, &disjoint));
            query.Query = D3D11_QUERY_TIMESTAMP;
            DX(device->CreateQuery(&query, &start));
            DX(device->CreateQuery(&query, &end));
            const auto before = std::chrono::steady_clock::now();
            SkinMotion::Begin(deferred.Get(), view.Get(), false);
            for (unsigned draw = 0; draw < 100; ++draw)
                SkinMotion::Draw(vb.Get(), vb.Get(), ib.Get(), stride, weights, 0, 3, 64,
                    bone, identity, identity, viewport);
            SkinMotion::Finish();
            ComPtr<ID3D11CommandList> list;
            DX(deferred->FinishCommandList(FALSE, &list));
            const auto after = std::chrono::steady_clock::now();
            ctx->Begin(disjoint.Get());
            ctx->End(start.Get());
            ctx->ExecuteCommandList(list.Get(), TRUE);
            ctx->End(end.Get());
            ctx->End(disjoint.Get());
            ctx->Flush();
            D3D11_QUERY_DATA_TIMESTAMP_DISJOINT timing{};
            const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
            auto ready = [&](ID3D11Query* item, auto& value)
            {
                HRESULT hr;
                while ((hr = ctx->GetData(item, &value, sizeof(value), 0)) == S_FALSE)
                {
                    if (std::chrono::steady_clock::now() >= deadline) return false;
                    Sleep(1);
                }
                return hr == S_OK;
            };
            REQUIRE(ready(disjoint.Get(), timing));
            if (sample < 3 || timing.Disjoint || !timing.Frequency) continue;
            UINT64 a{}, b{};
            REQUIRE(ready(start.Get(), a));
            REQUIRE(ready(end.Get(), b));
            REQUIRE(b >= a);
            gpu.push_back(1000. * double(b - a) / double(timing.Frequency));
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
