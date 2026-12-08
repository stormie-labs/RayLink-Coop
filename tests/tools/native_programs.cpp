#include "Programs.h"
#include "Recorder.h"
#include "Layout.h"
#include <d3dcompiler.h>
#include <dxgi1_4.h>
#include <cstdio>
#include <cstring>

using namespace dx12::scene;
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define OK(x) do { const HRESULT hr = (x); if (FAILED(hr)) { std::printf("%d: %s (%08lx)\n", __LINE__, #x, hr); return 1; } } while (false)

static bool SameTables(const dx12::native::Layout& a, const dx12::native::Layout& b)
{
    if (a.IsCompute() != b.IsCompute() || a.Tables().size() != b.Tables().size()) return false;
    for (size_t i = 0; i < a.Tables().size(); ++i)
    {
        const auto& x = a.Tables()[i];
        const auto& y = b.Tables()[i];
        if (x.stage != y.stage || x.heap != y.heap || x.directBytes != y.directBytes ||
            x.slots.size() != y.slots.size()) return false;
        for (size_t j = 0; j < x.slots.size(); ++j)
        {
            const auto& u = x.slots[j];
            const auto& v = y.slots[j];
            if (u.type != v.type || u.index != v.index || u.space != v.space || u.dimension != v.dimension ||
                u.input != v.input || u.returnType != v.returnType || u.structureStride != v.structureStride)
                return false;
        }
    }
    return true;
}

int main()
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    Recorder recorder;
    Programs programs(recorder);
    dx12::native::Pipelines pipelines;
    OK(pipelines.Initialize(device.Get()));

    D3D11_BLEND_DESC b{};
    b.RenderTarget[0] = {TRUE, D3D11_BLEND_SRC_ALPHA, D3D11_BLEND_INV_SRC_ALPHA, D3D11_BLEND_OP_ADD,
        D3D11_BLEND_ONE, D3D11_BLEND_ZERO, D3D11_BLEND_OP_MAX, D3D11_COLOR_WRITE_ENABLE_ALL};
    ComPtr<BlendState> blend;
    OK(programs.CreateBlendState(&b, &blend));
    CHECK(blend->Native().RenderTarget[0].SrcBlend == D3D12_BLEND_SRC_ALPHA);
    CHECK(blend->Native().RenderTarget[0].BlendOpAlpha == D3D12_BLEND_OP_MAX);
    CHECK(!blend->Native().RenderTarget[0].LogicOpEnable);
    D3D11_RASTERIZER_DESC r{};
    r.FillMode = D3D11_FILL_SOLID;
    r.CullMode = D3D11_CULL_NONE;
    r.ScissorEnable = TRUE;
    r.DepthClipEnable = TRUE;
    r.DepthBias = -5;
    ComPtr<RasterizerState> raster;
    OK(programs.CreateRasterizerState(&r, &raster));
    r = {};
    raster->GetDesc(&r);
    CHECK(r.ScissorEnable && raster->Native().DepthClipEnable && raster->Native().DepthBias == -5);
    CHECK(raster->Native().CullMode == D3D12_CULL_MODE_NONE && !raster->Native().ForcedSampleCount);
    D3D11_DEPTH_STENCIL_DESC d{};
    d.DepthFunc = D3D11_COMPARISON_GREATER_EQUAL;
    d.StencilReadMask = 0x7f;
    d.FrontFace = {D3D11_STENCIL_OP_KEEP, D3D11_STENCIL_OP_REPLACE, D3D11_STENCIL_OP_INCR, D3D11_COMPARISON_EQUAL};
    d.BackFace = d.FrontFace;
    d.BackFace.StencilPassOp = D3D11_STENCIL_OP_DECR_SAT;
    ComPtr<DepthStencilState> depth;
    OK(programs.CreateDepthStencilState(&d, &depth));
    CHECK(depth->Native().DepthFunc == D3D12_COMPARISON_FUNC_GREATER_EQUAL);
    CHECK(depth->Native().FrontFace.StencilPassOp == D3D12_STENCIL_OP_INCR);
    CHECK(depth->Native().BackFace.StencilPassOp == D3D12_STENCIL_OP_DECR_SAT);
    CHECK(depth->Native().StencilReadMask == 0x7f && depth->Id() != raster->Id());
    b.IndependentBlendEnable = TRUE;
    b.RenderTarget[3] = b.RenderTarget[0];
    b.RenderTarget[3].SrcBlend = D3D11_BLEND_BLEND_FACTOR;
    ComPtr<BlendState> independent;
    OK(programs.CreateBlendState(&b, &independent));
    CHECK(independent->Native().RenderTarget[3].SrcBlend == D3D12_BLEND_BLEND_FACTOR);
    b.RenderTarget[3].SrcBlend = static_cast<D3D11_BLEND>(0);
    BlendState* badBlend = blend.Get();
    CHECK(FAILED(programs.CreateBlendState(&b, &badBlend)) && !badBlend);
    independent->GetDesc(&b);
    CHECK(b.RenderTarget[3].SrcBlend == D3D11_BLEND_BLEND_FACTOR);

    const char code[] = R"(
        cbuffer World : register(b3) { float4 offset; };
        float4 vs(float4 p : POSITION) : SV_Position { return p + offset; }
        float4 ps() : SV_Target { return 1; }
        [numthreads(1,1,1)] void cs() {}
    )";
    auto compile = [&](const char* entry, const char* target, ID3DBlob** out)
    {
        return D3DCompile(code, sizeof(code)-1, nullptr, nullptr, nullptr, entry, target, 0, 0, out, nullptr);
    };
    ComPtr<ID3DBlob> bytes;
    ComPtr<PixelShader> pixel;
    OK(compile("ps", "ps_5_0", &bytes));
    OK(programs.CreatePixelShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), nullptr, &pixel));
    VertexShader* wrong = nullptr;
    CHECK(FAILED(programs.CreateVertexShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), nullptr, &wrong)));
    CHECK(!wrong);
    CHECK(FAILED(programs.CreateVertexShader(nullptr, 0, nullptr, &wrong)));
    const char tessellation[] = R"(
        struct Point { float4 p : SV_Position; };
        struct Factors { float edge[3] : SV_TessFactor; float inside : SV_InsideTessFactor; };
        Factors factors(InputPatch<Point,3> patch) {
            Factors f;
            f.edge[0] = f.edge[1] = f.edge[2] = f.inside = 1;
            return f;
        }
        [domain("tri")][partitioning("integer")][outputtopology("triangle_cw")]
        [outputcontrolpoints(3)][patchconstantfunc("factors")]
        Point hs(InputPatch<Point,3> patch, uint i : SV_OutputControlPointID) { return patch[i]; }
        [domain("tri")]
        Point ds(Factors f, float3 uv : SV_DomainLocation, const OutputPatch<Point,3> patch) {
            Point p;
            p.p = patch[0].p * uv.x + patch[1].p * uv.y + patch[2].p * uv.z;
            return p;
        }
        [maxvertexcount(3)]
        void gs(triangle Point p[3], inout TriangleStream<Point> streamOut) {
            streamOut.Append(p[0]); streamOut.Append(p[1]); streamOut.Append(p[2]);
        }
    )";
    auto stage = [&](const char* entry, const char* target)
    {
        return D3DCompile(tessellation, sizeof(tessellation)-1, nullptr, nullptr, nullptr, entry, target,
            0, 0, &bytes, nullptr);
    };
    ComPtr<HullShader> hull;
    ComPtr<DomainShader> domain;
    ComPtr<GeometryShader> geometry;
    OK(stage("hs", "hs_5_0"));
    OK(programs.CreateHullShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), nullptr, &hull));
    OK(stage("ds", "ds_5_0"));
    OK(programs.CreateDomainShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), nullptr, &domain));
    OK(stage("gs", "gs_5_0"));
    OK(programs.CreateGeometryShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), nullptr, &geometry));
    UINT64 last = 0;
    for (const auto profile : {"vs_4_0", "vs_4_1", "vs_5_0"})
    {
        OK(compile("vs", profile, &bytes));
        ComPtr<ID3DBlob> stripped;
        OK(D3DStripShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), D3DCOMPILER_STRIP_REFLECTION_DATA, &stripped));
        CHECK(FAILED(programs.CreateVertexShader(stripped->GetBufferPointer(), stripped->GetBufferSize(), nullptr, &wrong)));
        CHECK(!wrong);
        ComPtr<VertexShader> vertex;
        OK(programs.CreateVertexShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), nullptr, &vertex));
        CHECK(vertex->Id() && vertex->Id() != last && vertex->Id() != pixel->Id());
        last = vertex->Id();
        ComPtr<ID3DBlob> signature;
        OK(D3DGetInputSignatureBlob(bytes->GetBufferPointer(), bytes->GetBufferSize(), &signature));
        char name[] = "POSITION";
        D3D11_INPUT_ELEMENT_DESC element{name, 0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 0,
            D3D11_INPUT_PER_VERTEX_DATA, 0};
        ComPtr<InputLayout> input;
        OK(programs.CreateInputLayout(&element, 1, signature->GetBufferPointer(), signature->GetBufferSize(), &input));
        InputLayout* badInput = input.Get();
        element.SemanticName = nullptr;
        CHECK(FAILED(programs.CreateInputLayout(&element, 1, signature->GetBufferPointer(),
            signature->GetBufferSize(), &badInput)) && !badInput);
        name[0] = 'X';
        signature.Reset();
        std::memset(bytes->GetBufferPointer(), 0, bytes->GetBufferSize());
        bytes.Reset();
        CHECK(!std::strcmp(input->Layout().pInputElementDescs[0].SemanticName, "POSITION"));
        const D3D12_SHADER_BYTECODE stages[] = {vertex->Bytes(), pixel->Bytes()};
        dx12::native::Layout layout;
        OK(layout.Create(device.Get(), stages, 2));
        CHECK(layout.Tables().size() == 1 && layout.Tables()[0].slots[0].index == 3);
        D3D12_GRAPHICS_PIPELINE_STATE_DESC desc{};
        desc.pRootSignature = layout.Root();
        desc.VS = stages[0];
        desc.PS = stages[1];
        desc.InputLayout = input->Layout();
        desc.BlendState = blend->Native();
        desc.RasterizerState = raster->Native();
        desc.DepthStencilState = depth->Native();
        desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        desc.NumRenderTargets = 1;
        desc.RTVFormats[0] = DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.SampleMask = UINT_MAX;
        desc.SampleDesc.Count = 1;
        ComPtr<ID3D12PipelineState> pso;
        OK(pipelines.Graphics(desc, &pso));
        desc.HS = hull->Bytes();
        desc.DS = domain->Bytes();
        desc.GS = geometry->Bytes();
        desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_PATCH;
        const D3D12_SHADER_BYTECODE patch[] = {desc.VS, desc.HS, desc.DS, desc.GS, desc.PS};
        using namespace dx12::native;
        const ShaderBindings* refs[] = {&vertex->Bindings(), &hull->Bindings(), &domain->Bindings(),
            &geometry->Bindings(), &pixel->Bindings()};
        Layout rawDirect, saved, savedDirect;
        OK(layout.Create(device.Get(), patch, 5, Layout::Packing::SeparateConstants, &rawDirect));
        OK(saved.CreateReflected(device.Get(), refs, 5, Layout::Packing::SeparateConstants, &savedDirect));
        CHECK(SameTables(layout, saved) && SameTables(rawDirect, savedDirect));
        CHECK(rawDirect.Root() && savedDirect.Root() && savedDirect.Tables().size() == 1);
        CHECK(savedDirect.Tables()[0].stage == D3D12_SHADER_VISIBILITY_VERTEX);
        CHECK(savedDirect.Tables()[0].directBytes == 16 && !saved.Tables()[0].directBytes);
        auto* root = saved.Root();
        const ShaderBindings invalid;
        const ShaderBindings* bad[] = {refs[0], &invalid};
        CHECK(FAILED(saved.CreateReflected(device.Get(), bad, 2, Layout::Packing::ByHeap)));
        bad[1] = nullptr;
        CHECK(FAILED(saved.CreateReflected(device.Get(), bad, 2, Layout::Packing::ByHeap)));
        bad[1] = refs[0];
        CHECK(FAILED(saved.CreateReflected(device.Get(), bad, 2, Layout::Packing::ByHeap)));
        CHECK(saved.Root() == root);
        desc.pRootSignature = saved.Root();
        OK(pipelines.Graphics(desc, &pso));
    }
    OK(compile("cs", "cs_5_0", &bytes));
    ComPtr<ComputeShader> compute;
    OK(programs.CreateComputeShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), nullptr, &compute));
    D3D12_COMPUTE_PIPELINE_STATE_DESC desc{};
    desc.CS = compute->Bytes();
    dx12::native::Layout layout;
    OK(layout.Create(device.Get(), &desc.CS, 1));
    bytes.Reset();
    const dx12::native::ShaderBindings* refs[] = {&compute->Bindings()};
    dx12::native::Layout saved;
    OK(saved.CreateReflected(device.Get(), refs, 1, dx12::native::Layout::Packing::ByHeap));
    CHECK(SameTables(layout, saved));
    desc.pRootSignature = saved.Root();
    ComPtr<ID3D12PipelineState> pso;
    OK(pipelines.Compute(desc, &pso));
    // The compact copy must keep reflection order, array indices and structured
    // element size even after the compiler blob and reflection object expire.
    const char buffers[] = R"(
        StructuredBuffer<float4> inputs[2] : register(t7);
        RWStructuredBuffer<float4> output : register(u2);
        [numthreads(1,1,1)] void main() { output[0] = inputs[0][0] + inputs[1][0]; }
    )";
    OK(D3DCompile(buffers, sizeof(buffers)-1, nullptr, nullptr, nullptr, "main", "cs_5_0", 0, 0, &bytes, nullptr));
    OK(programs.CreateComputeShader(bytes->GetBufferPointer(), bytes->GetBufferSize(), nullptr, &compute));
    bytes.Reset();
    desc.CS = compute->Bytes();
    refs[0] = &compute->Bindings();
    OK(layout.Create(device.Get(), &desc.CS, 1));
    OK(saved.CreateReflected(device.Get(), refs, 1, dx12::native::Layout::Packing::ByHeap));
    CHECK(SameTables(layout, saved) && saved.Tables().size() == 1 && saved.Tables()[0].slots.size() == 3);
    unsigned inputs = 0;
    for (const auto& slot : saved.Tables()[0].slots)
    {
        if (slot.type != D3D12_DESCRIPTOR_RANGE_TYPE_SRV) continue;
        CHECK(slot.structureStride == 16 && slot.index == 7 + inputs);
        ++inputs;
    }
    CHECK(inputs == 2);
    std::puts("WARP shader ownership, signatures, state translation and deferred pipelines passed");
}
