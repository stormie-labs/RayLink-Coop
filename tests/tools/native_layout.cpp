#include "Layout.h"
#include <d3dcompiler.h>
#include <dxgi1_4.h>
#include <cstdio>
#include <cstring>
using namespace dx12::native;
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed %d: %s\n", __LINE__, #x); return 1; } } while (false)
int main()
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    CHECK(SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))));
    CHECK(SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))));
    CHECK(SUCCEEDED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device))));
    const char code[] = R"(
        cbuffer World : register(b3) { float4 offset; };
        Texture2D<float4> color[2] : register(t7);
        SamplerState linearFilter : register(s5);
        RWTexture2D<float4> output : register(u2);
        float4 vertex(float4 p : POSITION) : SV_Position { return p + offset; }
        float4 pixel(float4 p : SV_Position) : SV_Target {
            return color[0].Sample(linearFilter,p.xy) + color[1].Sample(linearFilter,p.xy) + offset;
        }
        [numthreads(1,1,1)] void compute(uint3 p : SV_DispatchThreadID) {
            output[p.xy] = color[0].Load(int3(p.xy,0)) + offset;
        }
    )";
    auto compile = [&](const char* entry, const char* profile, ID3DBlob** blob)
    {
        return D3DCompile(code, std::strlen(code), nullptr, nullptr, nullptr, entry, profile, 0, 0, blob, nullptr);
    };
    ComPtr<ID3DBlob> vs, ps, cs;
    CHECK(SUCCEEDED(compile("vertex", "vs_5_0", &vs)));
    CHECK(SUCCEEDED(compile("pixel", "ps_5_0", &ps)));
    CHECK(SUCCEEDED(compile("compute", "cs_5_0", &cs)));
    auto bytes = [](ID3DBlob* b) { return D3D12_SHADER_BYTECODE{b->GetBufferPointer(), b->GetBufferSize()}; };
    const D3D12_SHADER_BYTECODE graphics[] = {bytes(vs.Get()), bytes(ps.Get())};
    Layout layout;
    CHECK(SUCCEEDED(layout.Create(device.Get(), graphics, 2)));
    CHECK(layout.Root() && !layout.IsCompute() && layout.Tables().size() == 3);
    unsigned cb = 0, textures = 0, samplers = 0;
    for (const auto& table : layout.Tables())
        for (const auto& slot : table.slots)
        {
            CHECK(slot.space == 0);
            if (slot.type == D3D12_DESCRIPTOR_RANGE_TYPE_CBV && slot.index == 3) ++cb;
            if (slot.type == D3D12_DESCRIPTOR_RANGE_TYPE_SRV && (slot.index == 7 || slot.index == 8)) ++textures;
            if (slot.type == D3D12_DESCRIPTOR_RANGE_TYPE_SAMPLER && slot.index == 5) ++samplers;
        }
    CHECK(cb == 2 && textures == 2 && samplers == 1);
    auto* original = layout.Root();
    const D3D12_SHADER_BYTECODE mixed[] = {bytes(cs.Get()), bytes(ps.Get())};
    CHECK(FAILED(layout.Create(device.Get(), mixed, 2)) && layout.Root() == original);
    CHECK(SUCCEEDED(layout.Create(device.Get(), mixed, 1)));
    CHECK(layout.IsCompute() && layout.Tables().size() == 1);
    bool output = false;
    for (const auto& slot : layout.Tables()[0].slots)
        if (slot.type == D3D12_DESCRIPTOR_RANGE_TYPE_UAV && slot.index == 2) output = true;
    CHECK(output);
    // Scene opts into a separate bounded CBV table. The default layout above
    // retains its original root parameter numbering for other callers.
    CHECK(SUCCEEDED(layout.Create(device.Get(), graphics, 2, Layout::Packing::SeparateConstants)));
    CHECK(layout.Tables().size() == 4);
    for (const auto& table : layout.Tables())
    {
        CHECK(!table.slots.empty());
        for (const auto& slot : table.slots)
            CHECK(slot.type == table.slots.front().type);
    }
    CHECK(SUCCEEDED(layout.Create(device.Get(), mixed, 1, Layout::Packing::SeparateConstants)));
    CHECK(layout.IsCompute() && layout.Tables().size() == 2);
    CHECK(layout.Tables()[0].slots.size() == 1);
    CHECK(layout.Tables()[0].slots.front().type == D3D12_DESCRIPTOR_RANGE_TYPE_CBV);
    CHECK(layout.Tables()[1].slots.size() == 2);
    Layout direct;
    CHECK(SUCCEEDED(layout.Create(device.Get(), graphics, 2, Layout::Packing::SeparateConstants, &direct)));
    CHECK(direct.Root() && direct.Root() != layout.Root() && direct.Tables().size()==layout.Tables().size());
    unsigned roots = 0;
    for (unsigned i=0; i<direct.Tables().size(); ++i)
    {
        const auto& t=direct.Tables()[i];
        CHECK(!layout.Tables()[i].directBytes);
        if (!t.directBytes) continue;
        CHECK(t.directBytes==16 && t.slots.size()==1 && t.slots[0].index==3);
        ++roots;
    }
    CHECK(roots==2);
    CHECK(SUCCEEDED(layout.Create(device.Get(), mixed, 1, Layout::Packing::SeparateConstants, &direct)));
    CHECK(!direct.Root() && direct.Tables().empty());
    std::puts("Native reflected stage bindings, arrays and compute passed");
}
