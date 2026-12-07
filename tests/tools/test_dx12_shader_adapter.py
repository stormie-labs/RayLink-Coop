"""Exercise a synthetic DX12 signature mismatch without distributing shader sources."""
import hashlib
import subprocess

from native_slice import ROOT, build, scratch

R4 = ROOT / "engine/src/Layers/xrRenderPC_R4"
RULE = ROOT / "gamedata_gamma/shaders/r3/ssfx_water.ps.dx12"
PS = "struct Input { float4 p:SV_Position;\nfloat4\tposition_w\t: TEXCOORD2;\nfloat2 uv:TEXCOORD3; };\n" \
     "float4 main(Input i):SV_Target {return float4(i.uv,0,1);}"


def test_linkage():
    source = PROBE.replace("@SOURCE@", PS).replace("@HASH@", hashlib.sha256(PS.encode()).hexdigest())
    source = source.replace("@USED@", hashlib.sha256(PS.replace("i.uv", "i.position_w.xy").encode()).hexdigest())
    source = source.replace("@DUP@", hashlib.sha256((PS + PS).encode()).hexdigest())
    with scratch("shader_adapter") as work:
        unit = work / "adapter.cpp"
        unit.write_text(source, encoding="utf-8", newline="\n")
        exe = build(work, "cl /nologo /std:c++17 /EHsc", [unit], work / "adapter.exe", [R4],
                    ["d3d12.lib", "dxgi.lib", "d3dcompiler.lib"])
        subprocess.run([exe], cwd=work, check=True, timeout=25)


def test_cache_and_rule():
    assert RULE.read_text().splitlines() == [
        "7229ecb588bec989acbb3dc741b46d7e2f7006cf9cd7a1a11c4c852f944021f6",
        "float4\tposition_w\t: TEXCOORD2;",
    ]
    code = (R4 / "r4.cpp").read_text(encoding="utf-8-sig").split("HRESULT CRender::shader_compile(", 1)[1]
    selection = code[code.index("string_path folder_name, folder;"):code.index("if (FS.exist(file_name))")]
    assert "pSrcData," in code.split("D3DCompile(", 1)[1].split(");", 1)[0]
    with scratch("shader_cache") as work:
        unit = work / "cache.cpp"
        unit.write_text(CACHE.replace("@SELECTION@", selection).replace("@SOURCE@", PS)
                        .replace("@HASH@", hashlib.sha256(PS.encode()).hexdigest()), encoding="utf-8", newline="\n")
        exe = build(work, "cl /nologo /std:c++17 /EHsc", [unit], work / "cache.exe", [R4])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


CACHE = r'''
#include <windows.h>
#include <cassert>
#include <cstring>
#include <string>
#include "ShaderAdapter.h"
using string_path = char[512];
using u32 = unsigned;
#define Msg(...) ((void)0)
#define xr_strcpy strcpy_s
#define xr_strcat strcat_s
constexpr int FS_ListFiles=1, FS_RootOnly=2, rsPrecompiledShaders=1, m_MSAASample=2;
const char* getShaderPath() { return "r3\\"; }
struct IReader {
    std::string text;
    void* pointer() { return text.data(); }
    int length() { return int(text.size()); }
} reader;
struct {
    int opens{}, lists{};
    IReader* r_open(const char*, const char* path) {
        assert(std::string(path) == "r3\\example.ps.dx12");
        ++opens;
        return reader.text.empty() ? nullptr : &reader;
    }
    void r_close(IReader*&) {}
    void update_path(string_path& out, const char*, const char* path) { strcpy_s(out, path); }
    void file_list(std::string&, const char*, int, const char*) { ++lists; }
} FS;
struct { bool generated{}; bool test(int) { return generated; } } psDeviceFlags2;
bool match_shader_id(const char*, const char*, std::string&, string_path& file) {
    strcpy_s(file, "package");
    return true;
}
struct Renderer { const char* getShaderPath() { return ""; } } renderer, *Render = &renderer;
std::string hashed;
u32 getShaderSourceCrc32(const void* text, u32 size, const char*) {
    hashed.assign(static_cast<const char*>(text), size);
    return 1;
}
const char *name = "example_2", *sh_name = "options", *pTarget = "ps_5_0";
std::string m_file_set;
#define RAYLINK_DX12
std::string native(const DWORD* pSrcData, UINT SrcDataLen) {
    @SELECTION@
    return file_name;
}
#undef RAYLINK_DX12
std::string legacy(const DWORD* pSrcData, UINT SrcDataLen) {
    @SELECTION@
    return file_name;
}
int main() {
    const std::string source = R"(@SOURCE@)";
    const auto* data = reinterpret_cast<const DWORD*>(source.data());
    const UINT size = UINT(source.size());
    const char* package = "r3\\objects\\r4\\example_2.ps\\package";
    assert(native(data, size) == package);
    reader.text = "@HASH@\nfloat4\tposition_w\t: TEXCOORD2;\n";
    assert(native(data, size-1) == package);
    assert(legacy(data, size) == package);
    assert(FS.opens == 2 && FS.lists == 3 && hashed.empty());
    assert(native(data, size) == "shaders_cache\\r4_dx12\\example_2.ps\\options");
    auto expected = source;
    expected[expected.find("float4\t")+5] = '3';
    assert(hashed == expected && FS.lists == 3);
    psDeviceFlags2.generated = true;
    assert(legacy(data, size) == "shaders_cache\\r4\\example_2.ps\\options" && hashed == source);
    assert(native(data, size) == "shaders_cache\\r4_dx12\\example_2.ps\\options" && hashed == expected);
    pTarget = "vs_5_0";
    assert(native(data, size) == "shaders_cache\\r4\\example_2.vs\\options" && hashed == source);
    assert(FS.opens == 4);
}
'''


PROBE = r'''
#include <windows.h>
#include <d3d12.h>
#include <d3dcompiler.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#include <string>
#include <cstdio>
#include "ShaderAdapter.h"
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed line %u: %s\n", __LINE__, #x); return 1; } } while (0)
int main() {
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> warp;
    ComPtr<ID3D12Device> device;
    CHECK(SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))));
    CHECK(SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&warp))));
    CHECK(SUCCEEDED(D3D12CreateDevice(warp.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device))));
    D3D12_ROOT_SIGNATURE_DESC signature{};
    ComPtr<ID3DBlob> bytes, vs;
    ComPtr<ID3D12RootSignature> root;
    CHECK(SUCCEEDED(D3D12SerializeRootSignature(&signature, D3D_ROOT_SIGNATURE_VERSION_1, &bytes, nullptr)));
    CHECK(SUCCEEDED(device->CreateRootSignature(0, bytes->GetBufferPointer(), bytes->GetBufferSize(), IID_PPV_ARGS(&root))));
    const char vertex[] = "void main(uint i:SV_VertexID,out float4 p:SV_Position,out float3 w:TEXCOORD2,"
        "out float2 uv:TEXCOORD3){p=float4(i,0,0,1);w=i;uv=i;}";
    CHECK(SUCCEEDED(D3DCompile(vertex, sizeof(vertex)-1, nullptr, nullptr, nullptr, "main", "vs_5_0", 0, 0, &vs, nullptr)));
    auto link = [&](const std::string& source) -> HRESULT {
        ComPtr<ID3DBlob> ps;
        if (FAILED(D3DCompile(source.data(), source.size(), nullptr, nullptr, nullptr, "main", "ps_5_0",
                              0, 0, &ps, nullptr))) return E_FAIL;
        D3D12_GRAPHICS_PIPELINE_STATE_DESC draw{};
        draw.pRootSignature = root.Get();
        draw.VS = {vs->GetBufferPointer(), vs->GetBufferSize()};
        draw.PS = {ps->GetBufferPointer(), ps->GetBufferSize()};
        draw.NumRenderTargets = 1;
        draw.RTVFormats[0] = DXGI_FORMAT_R8G8B8A8_UNORM;
        draw.BlendState.RenderTarget[0].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
        draw.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
        draw.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
        draw.SampleMask = UINT_MAX;
        draw.SampleDesc.Count = 1;
        draw.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        ComPtr<ID3D12PipelineState> pso;
        return device->CreateGraphicsPipelineState(&draw, IID_PPV_ARGS(&pso));
    };
    const std::string source = R"(@SOURCE@)";
    const std::string rule = "@HASH@\nfloat4\tposition_w\t: TEXCOORD2;\n";
    CHECK(link(source) == E_INVALIDARG);
    auto fixed = dx12::AdaptPixelShader(source, rule);
    CHECK(SUCCEEDED(link(fixed.empty() ? source : fixed)));
    auto expected = source;
    expected[expected.find("float4\t")+5] = '3';
    CHECK(fixed == expected);
    auto crlf = [](std::string s) {
        for (size_t i = 0; i < s.size(); ++i) if (s[i] == '\n') s.insert(i++, 1, '\r');
        return s;
    };
    CHECK(dx12::AdaptPixelShader(crlf(source), crlf(rule)) == crlf(expected));
    CHECK(dx12::AdaptPixelShader(source + " ", rule).empty());
    CHECK(dx12::AdaptPixelShader(fixed, rule).empty());
    auto used = source;
    used.replace(used.find("i.uv"), 4, "i.position_w.xy");
    CHECK(dx12::AdaptPixelShader(used, "@USED@" + rule.substr(64)).empty());
    CHECK(dx12::AdaptPixelShader(source + source, "@DUP@" + rule.substr(64)).empty());
    CHECK(dx12::AdaptPixelShader(source, rule.substr(0, 65) + "float4\tposition_w\t: TEXCOORD1;").empty());
    CHECK(dx12::AdaptPixelShader(source, rule + "junk").empty());
    CHECK(dx12::AdaptPixelShader(source, "").empty());
    CHECK(dx12::PixelRuleName("example_2", 2) == "example.ps.dx12");
    CHECK(dx12::PixelRuleName("example_2", -1) == "example_2.ps.dx12");
    CHECK(dx12::PixelRuleName("example(option)_3", 3) == "example.ps.dx12");
}
'''
