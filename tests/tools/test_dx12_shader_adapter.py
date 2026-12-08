"""Compile synthetic DX12 shader variants without distributing shader sources."""
import hashlib
import subprocess
from pathlib import Path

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
                    [Path("d3d12.lib"), Path("dxgi.lib"), Path("d3dcompiler.lib")])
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
                        .replace("@TREE@", TREE).replace("@TREE_HASH@", hashlib.sha256(TREE.encode()).hexdigest())
                        .replace("@HASH@", hashlib.sha256(PS.encode()).hexdigest()), encoding="utf-8", newline="\n")
        exe = build(work, "cl /nologo /std:c++17 /EHsc", [unit], work / "cache.exe", [R4])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


CACHE = r'''
#include <windows.h>
#ifdef NDEBUG
#undef NDEBUG
#endif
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
        const std::string expected = opens < 4 ? "r3\\example.ps.dx12" :
            opens == 4 ? "r3\\example_2.vs.dx12" : "r3\\shadow_direct_tree.vs.dx12";
        assert(std::string(path) == expected);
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
    assert(FS.opens == 5 && FS.lists == 3); // Generated variants never consult package lists.
    name = "shadow_direct_tree";
    const std::string tree = R"(@TREE@)";
    const auto* vs = reinterpret_cast<const DWORD*>(tree.data());
    const UINT length = UINT(tree.size());
    reader.text = "@TREE_HASH@\n";
    psDeviceFlags2.generated = false;
    const auto original = "r3\\objects\\r4\\shadow_direct_tree.vs\\package";
    assert(legacy(vs, length) == original);
    assert(native(vs, length-1) == original);
    assert(native(vs, length) == "shaders_cache\\r4_dx12\\shadow_direct_tree.vs\\options");
    assert(hashed == dx12::AdaptTreeShader(tree, reader.text) && !hashed.empty());
    reader.text.clear();
    assert(native(vs, length) == original);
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


TREE = """uniform float3x4 m_xform;
float windOrigin() { return m_xform[1][3]; }
struct v_shadow_direct { float4 P:POSITION; };
struct v_shadow_direct_aref { float4 P:POSITION; float2 uv:TEXCOORD; };
#ifdef USE_AREF
float4 main ( v_shadow_direct_aref I ) : SV_Position
#else
float4 main ( v_shadow_direct I ) : SV_Position
#endif
{
    float3 pos = mul(m_xform , I.P);
    float h = pos.y - m_xform._24;
#ifdef USE_AREF
    pos.xy += I.uv;
#endif
    pos.x += windOrigin();
    return float4(pos,h);
}
"""


def test_tree_shader():
    with scratch("tree-shader") as work:
        unit = work / "tree.cpp"
        unit.write_text(TREE_PROBE.replace("@TREE@", TREE).replace(
            "@DIGEST@", hashlib.sha256(TREE.encode()).hexdigest()), encoding="utf-8", newline="\n")
        exe = build(work, "cl /nologo /std:c++17 /EHsc", [unit], work / "tree.exe", [R4],
                    [Path("d3dcompiler.lib"), Path("d3d12.lib"), Path("dxgi.lib")])
        subprocess.run([exe], cwd=work, check=True, timeout=15)
    assert (RULE.parent / "shadow_direct_tree.vs.dx12").read_text().splitlines() == [
        "5dd214abc91a38b0ca59c2b8c7f9069bf1ff2803365ce422596bbbb1d0c04827"
    ]


TREE_PROBE = r'''
#include <windows.h>
#include <d3dcompiler.h>
#include <d3d12.h>
#include <d3d12shader.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include "ShaderAdapter.h"
#include <cstdlib>
using Microsoft::WRL::ComPtr;
// Invoke the entire adapted entry point, including its position and height
// expressions. Distinct rows and translations expose indexing and layout bugs.
void checkTransforms(const std::string& shader) {
    auto cs = shader + R"(
        RWStructuredBuffer<float4> outputData : register(u0);
        [numthreads(16,1,1)] void probe(uint id : SV_GroupIndex) {
#ifdef USE_AREF
            v_shadow_direct_aref vertex;
            vertex.uv = float2(0,0);
#else
            v_shadow_direct vertex;
#endif
            vertex.P = float4(1,2,3,1);
            outputData[id] = main(vertex,id);
        }
    )";
    ComPtr<ID3DBlob> code;
    assert(SUCCEEDED(D3DCompile(cs.data(),cs.size(),nullptr,nullptr,nullptr,"probe","cs_5_0",
        D3DCOMPILE_PACK_MATRIX_ROW_MAJOR,0,&code,nullptr)));
    ComPtr<ID3D12ShaderReflection> reflection;
    assert(SUCCEEDED(D3DReflect(code->GetBufferPointer(),code->GetBufferSize(),IID_PPV_ARGS(&reflection))));
    D3D12_SHADER_VARIABLE_DESC rows{}, base{};
    assert(SUCCEEDED(reflection->GetVariableByName("rl_tree_rows")->GetDesc(&rows)));
    assert(SUCCEEDED(reflection->GetVariableByName("m_xform")->GetDesc(&base)));
    constexpr UINT bytes = 16*12*sizeof(float);
    assert(base.Size == 48 && rows.Size == bytes-48);
    assert(base.StartOffset <= bytes-base.Size && rows.StartOffset <= bytes-rows.Size);

    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> warp;
    ComPtr<ID3D12Device> device;
    assert(SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))));
    assert(SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&warp))));
    assert(SUCCEEDED(D3D12CreateDevice(warp.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&device))));
    D3D12_ROOT_PARAMETER params[2]{};
    params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_CBV;
    params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    D3D12_ROOT_SIGNATURE_DESC signature{2,params};
    ComPtr<ID3DBlob> blob;
    assert(SUCCEEDED(D3D12SerializeRootSignature(&signature,D3D_ROOT_SIGNATURE_VERSION_1,&blob,nullptr)));
    ComPtr<ID3D12RootSignature> root;
    assert(SUCCEEDED(device->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&root))));
    D3D12_COMPUTE_PIPELINE_STATE_DESC pipeline{};
    pipeline.pRootSignature = root.Get();
    pipeline.CS = {code->GetBufferPointer(),code->GetBufferSize()};
    ComPtr<ID3D12PipelineState> state;
    assert(SUCCEEDED(device->CreateComputePipelineState(&pipeline,IID_PPV_ARGS(&state))));

    auto buffer = [&](UINT size, D3D12_HEAP_TYPE type, D3D12_RESOURCE_STATES initial) {
        D3D12_HEAP_PROPERTIES heap{type};
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        desc.Width = size;
        desc.Height = desc.DepthOrArraySize = desc.MipLevels = desc.SampleDesc.Count = 1;
        desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if (type == D3D12_HEAP_TYPE_DEFAULT) desc.Flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        ComPtr<ID3D12Resource> resource;
        assert(SUCCEEDED(device->CreateCommittedResource(&heap,D3D12_HEAP_FLAG_NONE,&desc,initial,
            nullptr,IID_PPV_ARGS(&resource))));
        return resource;
    };
    auto input = buffer(bytes,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
    auto output = buffer(256,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    auto readback = buffer(256,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
    float values[16*12];
    for (int i=0;i<16*12;++i) values[i]=float(i+1);
    void* mapped = nullptr;
    assert(SUCCEEDED(input->Map(0,nullptr,&mapped)));
    memcpy(static_cast<char*>(mapped)+base.StartOffset,values,base.Size);
    memcpy(static_cast<char*>(mapped)+rows.StartOffset,values+12,rows.Size);
    input->Unmap(0,nullptr);

    ComPtr<ID3D12CommandQueue> queue;
    D3D12_COMMAND_QUEUE_DESC queueDesc{};
    assert(SUCCEEDED(device->CreateCommandQueue(&queueDesc,IID_PPV_ARGS(&queue))));
    ComPtr<ID3D12CommandAllocator> allocator;
    assert(SUCCEEDED(device->CreateCommandAllocator(queueDesc.Type,IID_PPV_ARGS(&allocator))));
    ComPtr<ID3D12GraphicsCommandList> list;
    assert(SUCCEEDED(device->CreateCommandList(0,queueDesc.Type,allocator.Get(),state.Get(),IID_PPV_ARGS(&list))));
    list->SetComputeRootSignature(root.Get());
    list->SetComputeRootConstantBufferView(0,input->GetGPUVirtualAddress());
    list->SetComputeRootUnorderedAccessView(1,output->GetGPUVirtualAddress());
    list->Dispatch(1,1,1);
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Transition = {output.Get(),0,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE};
    list->ResourceBarrier(1,&barrier);
    list->CopyResource(readback.Get(),output.Get());
    assert(SUCCEEDED(list->Close()));
    ID3D12CommandList* lists[] = {list.Get()};
    queue->ExecuteCommandLists(1,lists);
    ComPtr<ID3D12Fence> fence;
    assert(SUCCEEDED(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence))));
    assert(SUCCEEDED(queue->Signal(fence.Get(),1)));
    assert(SUCCEEDED(fence->SetEventOnCompletion(1,nullptr)));
    assert(fence->GetCompletedValue() == 1);
    assert(SUCCEEDED(readback->Map(0,nullptr,&mapped)));
    auto data=static_cast<const float*>(mapped);
    for (int i=0;i<16;++i) {
        for (int j=0;j<3;++j) {
            auto row=values+i*12+j*4;
            const float wind = j == 0 ? values[i*12+7] : 0.f;
            if (data[i*4+j] != row[0]+2*row[1]+3*row[2]+row[3]+wind) std::exit(31);
        }
        assert(data[i*4+3]==data[i*4+1]-values[i*12+7]);
    }
    readback->Unmap(0,nullptr);
}
int main() {
    const std::string source = R"(@TREE@)";
    const std::string rule = "@DIGEST@\r\n";
    auto shader = dx12::AdaptTreeShader(source, rule);
    assert(!shader.empty());
    checkTransforms(shader);
    checkTransforms("#define USE_AREF 1\n" + shader);
    assert(dx12::AdaptTreeShader(source + " ", rule).empty());
    assert(dx12::AdaptTreeShader(source, rule + "extra").empty());
    auto crlf = source;
    for (size_t i=0; i<crlf.size(); ++i) if (crlf[i]=='\n') crlf.insert(i++,1,'\r');
    assert(!dx12::AdaptTreeShader(crlf, rule).empty());
    for (bool alpha : {false,true}) {
        D3D_SHADER_MACRO defs[] = {{"USE_AREF","1"},{}};
        ComPtr<ID3DBlob> code;
        assert(SUCCEEDED(D3DCompile(shader.data(), shader.size(), nullptr, alpha ? defs : nullptr,
            nullptr, "main", "vs_5_0", D3DCOMPILE_PACK_MATRIX_ROW_MAJOR, 0, &code, nullptr)));
        ComPtr<ID3D12ShaderReflection> reflection;
        assert(SUCCEEDED(D3DReflect(code->GetBufferPointer(),code->GetBufferSize(),IID_PPV_ARGS(&reflection))));
        D3D12_SHADER_DESC desc{};
        assert(SUCCEEDED(reflection->GetDesc(&desc)));
        bool instance = false;
        for (UINT i=0; i<desc.InputParameters; ++i) {
            D3D12_SIGNATURE_PARAMETER_DESC input{};
            assert(SUCCEEDED(reflection->GetInputParameterDesc(i,&input)));
            if (input.SystemValueType == D3D_NAME_INSTANCE_ID)
                instance = input.ComponentType == D3D_REGISTER_COMPONENT_UINT32;
        }
        assert(instance);
        D3D12_SHADER_VARIABLE_DESC rows{}, base{};
        assert(SUCCEEDED(reflection->GetVariableByName("rl_tree_rows")->GetDesc(&rows)));
        assert(SUCCEEDED(reflection->GetVariableByName("m_xform")->GetDesc(&base)));
        assert(rows.Size == 45*16 && base.Size == 3*16);
        assert((rows.uFlags & D3D_SVF_USED) && (base.uFlags & D3D_SVF_USED));
    }
}
'''


def test_vertex_wrappers():
    outer = '#define LEAVES\n#include "inner.vs"'
    inner = '#define STILL\n#include "base.vs"'
    code = WRAPPERS.replace("@TREE@", TREE)
    for name, value in (("OUTER", outer), ("INNER", inner), ("TREE", TREE)):
        code = code.replace("@" + name + "_HASH@", hashlib.sha256(value.encode()).hexdigest())
    with scratch("tree-wrappers") as work:
        unit = work / "wrappers.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc", [unit], work / "wrappers.exe", [R4])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


WRAPPERS = r'''
#include <windows.h>
#include "ShaderAdapter.h"
#include <map>
#include <cassert>
#ifdef NDEBUG
#error Assertions required
#endif
int main() {
    std::map<std::string,std::string> files{
        {"outer.vs.dx12","@OUTER_HASH@\r\ninner.vs\r\n"},
        {"inner.vs","#define STILL\r\n#include \"base.vs\""},
        {"inner.vs.dx12","@INNER_HASH@\nbase.vs\n"},
        {"base.vs",R"(@TREE@)"}, {"base.vs.dx12","@TREE_HASH@\n"}
    };
    auto read = [&](const std::string& path) {
        assert(path.find('/') == std::string::npos);
        return files[path];
    };
    const std::string outer = "#define LEAVES\n#include \"inner.vs\"";
    auto adapt = [&] { return dx12::AdaptVertexShader("outer.vs", outer, read); };
    const auto expected = dx12::AdaptTreeShader(files["base.vs"],files["base.vs.dx12"]);
    assert(!expected.empty() && adapt() == "#define LEAVES\n#define STILL\r\n" + expected);
    assert(dx12::AdaptVertexShader("outer.vs", outer + " ", read).empty());
    files["base.vs"] += " ";
    assert(adapt().empty());
    files["base.vs"].pop_back();
    files["inner.vs"] += " ";
    assert(adapt().empty());
    files["inner.vs"].pop_back();
    files["inner.vs.dx12"] = "@INNER_HASH@\n../base.vs";
    assert(adapt().empty());
    files.erase("inner.vs.dx12");
    assert(adapt().empty());
}
'''
