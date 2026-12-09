"""Link the distant foliage stages and keep the original shading contribution."""
import hashlib
import os
import pytest
import subprocess
from pathlib import Path

from native_slice import ROOT, build, scratch

R4 = ROOT / "engine/src/Layers/xrRenderPC_R4"
RULE = ROOT / "gamedata_gamma/shaders/r3/lod.ps.dx12"
PIXEL = """struct Input {
 float2 uv : TEXCOORD0;
 float4 hpos : SV_Position;
};
struct Output { float4 color : SV_Target0; float4 velocity : SV_Target3; };
float4 ssfx_mv_calc(float4 a, float4 b, float c, float d) { return a-b; }
Output main(Input I) {
 Output O = (Output)0;
 O.color = float4(I.uv,0.5,1);
 return O;
}
"""


def test_lod_motion():
    pins = RULE.read_text().splitlines()
    assert pins[0] == "lod_motion" and len(pins) == 5
    assert all(len(bytes.fromhex(value)) == 32 for value in pins[1:])
    inputs = (PIXEL, "vertex", "motion", "buffer")
    rule = "\\r\\n".join(["lod_motion", *(hashlib.sha256(v.encode()).hexdigest() for v in inputs)])
    with scratch("lod_motion") as work:
        unit = work / "lod.cpp"
        unit.write_text(PROBE.replace("@RULE@", rule).replace("@PS@", PIXEL), encoding="utf-8", newline="\n")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /DNOMINMAX", [unit], work / "lod.exe", [R4],
                    [Path(lib + ".lib") for lib in ("d3d12", "dxgi", "d3dcompiler")])
        subprocess.run([exe], cwd=work, check=True, timeout=30)


@pytest.mark.external_input
def test_installed_seasonal_lod():
    root = Path(os.environ["GAMMA_SCRIPTS"]).parent / "shaders/r3"
    files = ("lod.ps", "lod.vs", "screenspace_mvectors.h", "gbuffer_stage.h")
    pixel = root / files[0]
    if not pixel.is_file() or b"inverno_snow_core.h" not in pixel.read_bytes():
        pytest.skip("Seasonal distant foliage is absent")
    data = [(root / name).read_bytes().replace(b"\r\n", b"\n") for name in files]
    assert RULE.read_text().splitlines() == ["lod_motion", *(hashlib.sha256(v).hexdigest() for v in data)]


PROBE = r"""
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_4.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cassert>
#include <map>
#include "ShaderAdapter.h"
using Microsoft::WRL::ComPtr;
struct Reader {
    std::string text;
    size_t length() { return text.size(); }
    const char* pointer() { return text.data(); }
};
struct Files {
    std::map<std::string,Reader> values;
    Reader* r_open(const char*,const char* path) {
        auto it=values.find(path);
        return it==values.end()?nullptr:&it->second;
    }
    void r_close(Reader*&) {}
};
int main() {
    Files fs;
    fs.values["lod.ps.dx12"].text="@RULE@\r\n";
    fs.values["lod.vs"].text="vertex";
    fs.values["screenspace_mvectors.h"].text="motion";
    fs.values["gbuffer_stage.h"].text="buffer";
    const std::string original=R"(@PS@)";
    auto select=[&](const std::string& source) {
        return dx12::SelectShader(fs,"","lod","ps",-1,source).source;
    };
    const auto fixed=select(original);
    assert(fixed.find("O.color = float4(I.uv,0.5,1);")!=std::string::npos);
    assert(fixed.find("O.velocity = ssfx_mv_calc(I.rl_current, I.rl_previous, 0, 0);")!=std::string::npos);
    fs.values["lod.ps"].text=original;
    auto vertex=[&](const std::string& src) {
        return dx12::SelectShader(fs,"","lod","vs",-1,src);
    };
    assert(vertex("vertex").source=="vertex");
    assert(vertex("vertex").rule=="lod.ps.dx12");
    assert(vertex("different").source.empty());
    fs.values["lod.ps"].text+=" ";
    assert(vertex("vertex").source.empty());
    fs.values.erase("lod.ps");
    fs.values["lod.vs.dx12"].text="";
    assert(select(original).empty());
    fs.values.erase("lod.vs.dx12");
    assert(select(original+" ").empty());
    assert(select(fixed).empty());
    for(auto& entry:fs.values){
        entry.second.text.push_back('x');
        assert(select(original).empty());
        entry.second.text.pop_back();
    }
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> warp;
    ComPtr<ID3D12Device> device;
    assert(SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))));
    assert(SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&warp))));
    assert(SUCCEEDED(D3D12CreateDevice(warp.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&device))));
    D3D12_ROOT_SIGNATURE_DESC signature{};
    ComPtr<ID3DBlob> bytes;
    ComPtr<ID3D12RootSignature> root;
    assert(SUCCEEDED(D3D12SerializeRootSignature(&signature,D3D_ROOT_SIGNATURE_VERSION_1,&bytes,nullptr)));
    assert(SUCCEEDED(device->CreateRootSignature(0,bytes->GetBufferPointer(),bytes->GetBufferSize(),IID_PPV_ARGS(&root))));
    auto compile=[](const std::string& src,const char* profile){
        ComPtr<ID3DBlob> blob;
        assert(SUCCEEDED(D3DCompile(src.data(),src.size(),nullptr,nullptr,nullptr,"main",profile,0,0,&blob,nullptr)));
        return blob;
    };
    auto vs=compile("void main(uint i:SV_VertexID,out float2 uv:TEXCOORD0,out float4 a:VEL_CURRENT,"
        "out float4 b:VEL_PREVIOUS,out float4 p:SV_Position){uv=i;a=i;b=i+1;p=float4(i,0,0,1);}","vs_5_0");
    auto link=[&](const std::string& src){
        auto ps=compile(src,"ps_5_0");
        D3D12_GRAPHICS_PIPELINE_STATE_DESC d{};
        d.pRootSignature=root.Get();
        d.VS={vs->GetBufferPointer(),vs->GetBufferSize()};
        d.PS={ps->GetBufferPointer(),ps->GetBufferSize()};
        d.NumRenderTargets=4;
        for(unsigned i=0;i<4;i++)d.RTVFormats[i]=DXGI_FORMAT_R16G16B16A16_FLOAT;
        d.BlendState.RenderTarget[0].RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;
        d.SampleMask=UINT_MAX;
        d.SampleDesc.Count=1;
        d.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;
        d.RasterizerState.CullMode=D3D12_CULL_MODE_NONE;
        d.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        ComPtr<ID3D12PipelineState> state;
        return device->CreateGraphicsPipelineState(&d,IID_PPV_ARGS(&state));
    };
    assert(link(original)==E_INVALIDARG);
    assert(SUCCEEDED(link(fixed)));
}
"""
