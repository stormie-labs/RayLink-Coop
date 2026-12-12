"""A pixel shader whose inputs D3D12 refuses to link to the vertex shader is created from a repaired copy.

G.A.M.M.A. on DX12: one graphics pipeline was refused (E_INVALIDARG) every run and its draws skipped. Its vertex shader
writes SV_Position to o6 after six other outputs; the pixel shader reads only SV_Position, from v0. D3D11 drew it, D3D12
refuses mismatched registers. Native/Linkage.h moves the pixel shader's inputs onto the producer's registers, removes
inputs it never declares, renames register-linked inputs as D3D11 linked them, and signs the container again.

The shaders here are compiled with D3DCompile in the same shapes; a WARP device proves the refusal before and the
pipeline after. Pipelines.cpp creates through the repair, keeps the original key and reports each pair once."""
import subprocess

from native_slice import ROOT, build

DX12 = ROOT / "engine/src/Layers/xrRenderDX12"
NATIVE = DX12 / "Native"
LIBS = ["d3d12.lib", "dxgi.lib", "d3dcompiler.lib"]


def run(work, name, unit, sources=(), flags=""):
    source = work / f"{name}.cpp"
    source.write_text(PRELUDE + unit, encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX " + flags, [source, *sources], work / f"{name}.exe",
                [NATIVE, DX12], libs=LIBS)
    done = subprocess.run([exe], cwd=work, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    return dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line), done.stdout


def test_the_checksum_matches_the_compiler_on_both_final_block_shapes(work):
    values, out = run(work, "checksum", CHECKSUM)
    assert values["compiled"] == "24" and values["mismatched"] == "0", out
    # both padding branches: the bytes after the checksum end with fewer and with at least 56 bytes in the last block
    assert int(values["short_tail"]) > 0 and int(values["long_tail"]) > 0, out
    assert values["tampered_signed"] == "0", out


def test_the_refused_pairs_are_repaired_and_created_on_warp(work):
    values, out = run(work, "relink", RELINK)
    # the exact mismatch of the refused G.A.M.M.A. pipeline
    assert values["a_vs_position"] == "6" and values["a_ps_position_before"] == "0", out
    assert values["a_result"] == "repaired", out
    assert values["a_report"] == "SV_Position0 v0 moved to v6", out
    assert values["a_ps_position_after"] == "6" and values["a_inputs_after"] == "1", out
    assert values["a_signed"] == "1" and values["a_disassembly_v6"] == "1" and values["a_disassembly_v0"] == "0", out
    assert values["a_pso_before"] == "0x80070057" and values["a_pso_after"] == "0x00000000", out
    assert values["a_pso_unsigned"] != "0x00000000", out
    # unused inputs the producer lacks are removed, position moves to the producer's register
    assert values["b_result"] == "repaired" and values["b_pso_before"] == "0x80070057", out
    assert values["b_pso_after"] == "0x00000000" and values["b_inputs_after"] == "2", out
    assert "removed unused TEXCOORD1 v1" in values["b_report"] and "SV_Position0 v6 moved to v2" in values["b_report"], out
    # inputs on the registers of other semantics take them, as D3D11 linked by register
    assert values["c_result"] == "repaired" and values["c_pso_before"] == "0x80070057", out
    assert values["c_pso_after"] == "0x00000000", out
    assert "TEXCOORD3 v0 renamed to the output on o0" in values["c_report"], out
    # a matching pair is left alone, a used input without any output is not invented
    assert values["linked_result"] == "linked" and values["linked_copy"] == "0" and values["linked_pso"] == "0x00000000"
    assert values["missing_result"] == "unrepairable" and values["missing_copy"] == "0", out
    assert values["missing_report"] == "no output for TEXCOORD5 v0", out


def test_pipelines_create_through_the_repair_and_report_each_pair_once(work):
    sources = [NATIVE / "Pipelines.cpp"]
    values, out = run(work, "creation", PIPELINES, sources, "/DRAYLINK_DX12")
    assert values["first"] == "0x00000000" and values["again_same"] == "1", out
    assert values["other_targets"] == "0x00000000" and values["other_distinct"] == "1", out
    assert values["linked"] == "0x00000000", out
    reports = [line for line in out.splitlines() if "[DX12-link]" in line]
    assert len(reports) == 1, out
    assert reports[0].startswith("* [DX12-link] repaired producer=") and "SV_Position0 v0 moved to v6" in reports[0], out
    assert f"producer={values['vs_id']} ps={values['ps_id']}:" in reports[0], out


PRELUDE = r"""
#include <d3d12.h>
#include <dxgi1_4.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed line %d: %s\n", __LINE__, #x); std::exit(1); } } while (false)

static std::vector<BYTE> Compile(const char* source, const char* profile)
{
    ComPtr<ID3DBlob> code, errors;
    const HRESULT hr = D3DCompile(source, std::strlen(source), nullptr, nullptr, nullptr, "main", profile, 0, 0,
        &code, &errors);
    if (FAILED(hr)) std::printf("compile: %s\n", errors ? static_cast<const char*>(errors->GetBufferPointer()) : "");
    CHECK(SUCCEEDED(hr));
    const auto* bytes = static_cast<const BYTE*>(code->GetBufferPointer());
    return {bytes, bytes + code->GetBufferSize()};
}

static D3D12_SHADER_BYTECODE Code(const std::vector<BYTE>& bytes) { return {bytes.data(), bytes.size()}; }

static ComPtr<ID3D12Device> Warp()
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    CHECK(SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))));
    CHECK(SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))));
    CHECK(SUCCEEDED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device))));
    return device;
}

// Constant buffers and textures of any register, for every stage.
static ComPtr<ID3D12RootSignature> Root(ID3D12Device* device)
{
    D3D12_DESCRIPTOR_RANGE ranges[] = {{D3D12_DESCRIPTOR_RANGE_TYPE_CBV, 14, 0, 0, 0},
        {D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 16, 0, 0, 14}};
    D3D12_ROOT_PARAMETER parameter{};
    parameter.ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    parameter.DescriptorTable = {2, ranges};
    D3D12_ROOT_SIGNATURE_DESC desc{1, &parameter, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
    ComPtr<ID3DBlob> blob;
    CHECK(SUCCEEDED(D3D12SerializeRootSignature(&desc, D3D_ROOT_SIGNATURE_VERSION_1, &blob, nullptr)));
    ComPtr<ID3D12RootSignature> root;
    CHECK(SUCCEEDED(device->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(), IID_PPV_ARGS(&root))));
    return root;
}

static D3D12_INPUT_ELEMENT_DESC position[] = {
    {"POSITION", 0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 0, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0}};

static D3D12_GRAPHICS_PIPELINE_STATE_DESC Pipeline(ID3D12RootSignature* root, const std::vector<BYTE>& vs,
    const std::vector<BYTE>& ps)
{
    D3D12_GRAPHICS_PIPELINE_STATE_DESC d{};
    d.pRootSignature = root;
    d.VS = Code(vs);
    d.PS = Code(ps);
    d.InputLayout = {position, 1};
    d.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    d.NumRenderTargets = 4;
    for (UINT i = 0; i < 4; ++i) d.RTVFormats[i] = DXGI_FORMAT_R8G8B8A8_UNORM;
    d.DSVFormat = DXGI_FORMAT_D32_FLOAT;
    d.SampleDesc = {1, 0};
    d.SampleMask = ~0u;
    d.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    d.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    d.RasterizerState.DepthClipEnable = TRUE;
    for (auto& b : d.BlendState.RenderTarget)
    {
        b.SrcBlend = b.SrcBlendAlpha = D3D12_BLEND_ONE;
        b.DestBlend = b.DestBlendAlpha = D3D12_BLEND_ZERO;
        b.BlendOp = b.BlendOpAlpha = D3D12_BLEND_OP_ADD;
        b.LogicOp = D3D12_LOGIC_OP_NOOP;
        b.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    }
    d.DepthStencilState.DepthEnable = TRUE;
    d.DepthStencilState.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ALL;
    d.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_ALWAYS;
    return d;
}

// The refused G.A.M.M.A. pair: SV_Position on o6 after six outputs, read alone from v0 for a depth write.
static const char* vsDeferred = R"(
struct O { float2 t0:TEXCOORD0; float4 t1:TEXCOORD1; float3 t2:TEXCOORD2; float4 t7:TEXCOORD7;
    float4 now:VEL_CURRENT; float4 before:VEL_PREVIOUS; float4 pos:SV_Position; };
O main(float4 v:POSITION) { O o; o.t0 = v.xy; o.t1 = v; o.t2 = v.xyz; o.t7 = v.wzyx; o.now = v * 2; o.before = v * 3;
    o.pos = v; return o; })";
static const char* psDepth = R"(
Texture2D depth : register(t0);
void main(float4 p:SV_Position, out float4 mark:SV_Target3, out float z:SV_Depth)
{ mark = float4(1, 0, 0, 1); z = depth.Load(int3(p.xy, 0)).x; })";
// A small producer, and a pixel shader declaring inputs it never reads.
static const char* vsFlat = R"(
struct O { float2 t0:TEXCOORD0; float4 color:COLOR0; float4 pos:SV_Position; };
O main(float4 v:POSITION) { O o; o.t0 = v.xy; o.color = v.zwxy; o.pos = v; return o; })";
static const char* psScreen = R"(
float4 main(float2 t0:TEXCOORD0, float4 t1:TEXCOORD1, float3 t2:TEXCOORD2, float4 t7:TEXCOORD7,
    float4 now:VEL_CURRENT, float4 before:VEL_PREVIOUS, float4 p:SV_Position) : SV_Target0 { return p.xyzz; })";
// Register linkage: the producer writes TEXCOORD2 and 3 where the pixel shader reads TEXCOORD3 and 4.
static const char* vsShifted = R"(
struct O { float4 a:TEXCOORD2; float4 b:TEXCOORD3; float4 pos:SV_Position; };
O main(float4 v:POSITION) { O o; o.a = v; o.b = v * 2; o.pos = v; return o; })";
static const char* psShifted = R"(
float4 main(float4 a:TEXCOORD3, float4 b:TEXCOORD4, float4 p:SV_Position) : SV_Target0 { return a + b + p; })";
static const char* psLinked = R"(
float4 main(float2 t0:TEXCOORD0, float4 color:COLOR0) : SV_Target0 { return color * t0.x; })";
static const char* psMissing = R"(
float4 main(float4 t5:TEXCOORD5) : SV_Target0 { return t5; })";
"""

CHECKSUM = r"""
#include "Linkage.h"

int main()
{
    using namespace dx12::native;
    int compiled = 0, mismatched = 0, shortTail = 0, longTail = 0;
    // Constant tables of growing size move the final block through both padding shapes.
    for (int count = 1; count <= 24; ++count)
    {
        std::string source = "static const float k[" + std::to_string(count) + "] = {";
        for (int i = 0; i < count; ++i) source += std::to_string(i * 3 + 1) + ".5,";
        source += "}; float4 main(uint i:INDEX, float4 v:POSITION) : SV_Position { return v * k[i % "
            + std::to_string(count) + "]; }";
        const auto code = Compile(source.c_str(), "vs_5_0");
        ++compiled;
        UINT sum[4];
        linkage::Checksum(code.data() + 20, code.size() - 20, sum);
        mismatched += std::memcmp(sum, code.data() + 4, 16) != 0;
        CHECK(linkage::Signed(Code(code)));
        ((code.size() - 20) % 64 >= 56 ? longTail : shortTail) += 1;
    }
    auto tampered = Compile(psDepth, "ps_5_0");
    tampered.back() ^= 1;
    std::printf("compiled=%d\nmismatched=%d\nshort_tail=%d\nlong_tail=%d\ntampered_signed=%d\n", compiled, mismatched,
        shortTail, longTail, int(linkage::Signed(Code(tampered))));
}
"""

RELINK = r"""
#include "Linkage.h"

static const char* Name(dx12::native::linkage::Result r)
{
    using dx12::native::linkage::Result;
    return r == Result::Linked ? "linked" : r == Result::Repaired ? "repaired" : r == Result::Unrepairable ? "unrepairable" : "unknown";
}

static ComPtr<ID3D12ShaderReflection> Reflect(const std::vector<BYTE>& code)
{
    ComPtr<ID3D12ShaderReflection> reflection;
    CHECK(SUCCEEDED(D3DReflect(code.data(), code.size(), IID_PPV_ARGS(&reflection))));
    return reflection;
}

static UINT PositionRegister(const std::vector<BYTE>& code, bool output)
{
    auto reflection = Reflect(code);
    D3D12_SHADER_DESC desc{};
    CHECK(SUCCEEDED(reflection->GetDesc(&desc)));
    const UINT count = output ? desc.OutputParameters : desc.InputParameters;
    for (UINT i = 0; i < count; ++i)
    {
        D3D12_SIGNATURE_PARAMETER_DESC p{};
        CHECK(SUCCEEDED(output ? reflection->GetOutputParameterDesc(i, &p) : reflection->GetInputParameterDesc(i, &p)));
        if (p.SystemValueType == D3D_NAME_POSITION) return p.Register;
    }
    return ~0u;
}

static UINT Inputs(const std::vector<BYTE>& code)
{
    D3D12_SHADER_DESC desc{};
    CHECK(SUCCEEDED(Reflect(code)->GetDesc(&desc)));
    return desc.InputParameters;
}

static bool Disassembly(const std::vector<BYTE>& code, const char* text)
{
    ComPtr<ID3DBlob> listing;
    CHECK(SUCCEEDED(D3DDisassemble(code.data(), code.size(), 0, nullptr, &listing)));
    const std::string all(static_cast<const char*>(listing->GetBufferPointer()), listing->GetBufferSize());
    return all.find(text, all.find("ps_5_0")) != std::string::npos;
}

static const char* Hr(HRESULT hr)
{
    static char text[4][16];
    static int next;
    char* out = text[next++ % 4];
    std::snprintf(out, 16, "0x%08x", unsigned(hr));
    return out;
}

int main()
{
    using namespace dx12::native;
    auto device = Warp();
    auto root = Root(device.Get());
    auto create = [&](const std::vector<BYTE>& vs, const std::vector<BYTE>& ps)
    {
        auto d = Pipeline(root.Get(), vs, ps);
        ComPtr<ID3D12PipelineState> pso;
        return device->CreateGraphicsPipelineState(&d, IID_PPV_ARGS(&pso));
    };
    struct Case { const char* name; const char* vs; const char* ps; };
    const Case cases[] = {{"a", vsDeferred, psDepth}, {"b", vsFlat, psScreen}, {"c", vsShifted, psShifted},
        {"linked", vsFlat, psLinked}, {"missing", vsFlat, psMissing}};
    for (const auto& c : cases)
    {
        const auto vs = Compile(c.vs, "vs_5_0");
        const auto ps = Compile(c.ps, "ps_5_0");
        std::vector<BYTE> fixed;
        std::string report;
        const auto result = linkage::Relink(Code(vs), Code(ps), fixed, report);
        std::printf("%s_result=%s\n%s_report=%s\n%s_copy=%d\n", c.name, Name(result), c.name, report.c_str(), c.name,
            int(!fixed.empty()));
        if (result == linkage::Result::Linked)
        {
            std::printf("%s_pso=%s\n", c.name, Hr(create(vs, ps)));
            continue;
        }
        if (result != linkage::Result::Repaired) continue;
        std::printf("%s_pso_before=%s\n%s_pso_after=%s\n%s_signed=%d\n%s_inputs_after=%u\n", c.name, Hr(create(vs, ps)),
            c.name, Hr(create(vs, fixed)), c.name, int(linkage::Signed(Code(fixed))), c.name, Inputs(fixed));
        if (c.name[0] != 'a') continue;
        std::printf("a_vs_position=%u\na_ps_position_before=%u\na_ps_position_after=%u\n", PositionRegister(vs, true),
            PositionRegister(ps, false), PositionRegister(fixed, false));
        std::printf("a_disassembly_v6=%d\na_disassembly_v0=%d\n", int(Disassembly(fixed, "v6.xy")),
            int(Disassembly(fixed, "v0")));
        // The runtime checks the container checksum: the repaired bytes without a new one are refused.
        auto unsigned_ = fixed;
        std::memcpy(unsigned_.data() + 4, ps.data() + 4, 16);
        std::printf("a_pso_unsigned=%s\n", Hr(create(vs, unsigned_)));
    }
}
"""

PIPELINES = r"""
#include "Pipelines.h"
#include "PipelineTimings.h"

namespace dx12::pipeline_time
{
void ReportFailure(bool, const char*, HRESULT) {}
void ReportGraphicsFailure(HRESULT, const D3D12_GRAPHICS_PIPELINE_STATE_DESC&, unsigned) noexcept {}
void ReportLink(bool repaired, const D3D12_SHADER_BYTECODE& producer, const D3D12_SHADER_BYTECODE& pixel,
    const char* detail) noexcept
{
    auto id = [](const D3D12_SHADER_BYTECODE& code)
    {
        std::string out;
        char pair[3];
        for (int i = 4; i < 20; ++i)
        {
            std::snprintf(pair, sizeof(pair), "%02x", static_cast<const BYTE*>(code.pShaderBytecode)[i]);
            out += pair;
        }
        return out;
    };
    std::printf("%s [DX12-link] %s producer=%s ps=%s: %s\n", repaired ? "*" : "!", repaired ? "repaired" : "unrepairable",
        id(producer).c_str(), id(pixel).c_str(), detail);
}
}

static void Id(const char* name, const std::vector<BYTE>& code)
{
    std::printf("%s=", name);
    for (int i = 4; i < 20; ++i) std::printf("%02x", code[i]);
    std::printf("\n");
}

int main()
{
    auto device = Warp();
    auto root = Root(device.Get());
    const auto vs = Compile(vsDeferred, "vs_5_0");
    const auto ps = Compile(psDepth, "ps_5_0");
    Id("vs_id", vs);
    Id("ps_id", ps);
    dx12::native::Pipelines cache;
    CHECK(SUCCEEDED(cache.Initialize(device.Get())));
    auto d = Pipeline(root.Get(), vs, ps);
    ComPtr<ID3D12PipelineState> first, again, other, linked;
    std::printf("first=0x%08x\n", unsigned(cache.Graphics(d, &first)));
    CHECK(SUCCEEDED(cache.Graphics(d, &again)));
    std::printf("again_same=%d\n", int(first.Get() == again.Get()));
    d.RTVFormats[3] = DXGI_FORMAT_R16G16B16A16_FLOAT;
    std::printf("other_targets=0x%08x\n", unsigned(cache.Graphics(d, &other)));
    std::printf("other_distinct=%d\n", int(other.Get() != first.Get()));
    const auto flat = Compile(vsFlat, "vs_5_0");
    const auto plain = Compile(psLinked, "ps_5_0");
    auto l = Pipeline(root.Get(), flat, plain);
    std::printf("linked=0x%08x\n", unsigned(cache.Graphics(l, &linked)));
}
"""
