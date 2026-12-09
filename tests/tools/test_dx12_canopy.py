"""Compile and reflect an instanced tree variant without a game installation."""
import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, scratch


LAYERS = ROOT / "engine/src/Layers"
VS = """
struct v_tree { float4 P : POSITION; };
uniform float3x4 m_xform;
uniform float3x4 m_xform_v;
uniform float4 c_scale,c_bias;
uniform float2 c_sun;
float3 wind(float4 p) { return mul(m_xform,p); }
float4 main (v_tree I) : SV_Position
{
    return float4(wind(I.P)+mul(m_xform_v,I.P),c_sun.x)+c_scale+c_bias;
}
"""


@pytest.mark.external_input
def test_shipped_canopy_rules_match_gamma() -> None:
    """Use the same unpacked GAMMA tree as the external minimap comparison."""
    assert os.environ.get("GAMMA_SCRIPTS"), "set GAMMA_SCRIPTS to the unpacked GAMMA scripts directory"
    shaders = Path(os.environ["GAMMA_SCRIPTS"]).parent / "shaders/r3"
    rules = ROOT / "gamedata_gamma/shaders/r3"
    variants = {"branch_bump-hq", "branch_flat", "bump-hq", "bump", "flat", "s_bump", "s_flat"}
    expected = {f"deffer_tree_{variant}.vs.dx12" for variant in variants}
    assert {path.name for path in rules.glob("deffer_tree_*.vs.dx12")} == expected
    for name in sorted(expected):
        rule = rules / name
        source = (shaders / rule.stem).read_bytes().replace(b"\r\n", b"\n")
        assert rule.read_text(encoding="ascii").rstrip("\r\n") == "canopy1 " + hashlib.sha256(source).hexdigest(), name


def test_canopy():
    with scratch("canopy") as work:
        unit = work / "canopy.cpp"
        unit.write_text(PROBE.replace("@VS@", VS).replace("@DIGEST@", hashlib.sha256(VS.encode()).hexdigest()),
                        encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX /O2", [unit], work / "canopy.exe",
                    [LAYERS / "xrRenderPC_R4", LAYERS / "xrRenderDX12"], [Path("d3dcompiler.lib")])
        subprocess.run([exe], cwd=work, check=True, timeout=30)


PROBE = r"""
#include <windows.h>
#include <d3dcompiler.h>
#include <d3d11shader.h>
#include <wrl/client.h>
#include <cassert>
#include <cstdio>
#include "ShaderAdapter.h"
#include "CanopyBatch.h"
using Microsoft::WRL::ComPtr;
struct Packet {
    int pState=1, pVS=1, pGS=0, pHS=0, pDS=0, pPS=2, pCS=3, pTextures=4;
    int mesh=11;
    bool tree=true;
};
int main() {
    const std::string source=R"(@VS@)";
    auto read=[](std::string file) -> std::string {
        return file=="sample.vs.dx12" ? "canopy1 @DIGEST@\r\n" : "";
    };
    assert(dx12::AdaptVertexShader("sample.vs",source,read,false).empty());
    assert(dx12::AdaptVertexShader("sample.vs",source+" ",read,true).empty());
    const auto shader=dx12::AdaptVertexShader("sample.vs",source,read,true);
    assert(!shader.empty());
    ComPtr<ID3DBlob> code,errors;
    HRESULT hr=D3DCompile(shader.data(),shader.size(),nullptr,nullptr,nullptr,"main","vs_5_0",
        D3DCOMPILE_ENABLE_STRICTNESS,0,&code,&errors);
    if(errors) std::fputs(static_cast<const char*>(errors->GetBufferPointer()),stderr);
    assert(SUCCEEDED(hr));
    ComPtr<ID3D11ShaderReflection> reflection;
    assert(SUCCEEDED(D3DReflect(code->GetBufferPointer(),code->GetBufferSize(),IID_PPV_ARGS(&reflection))));
    D3D11_SHADER_VARIABLE_DESC rows{};
    assert(SUCCEEDED(reflection->GetVariableByName("rl_canopy_rows")->GetDesc(&rows)));
    assert(rows.Size==16*dx12::CanopyRows*(dx12::CanopyLimit-1));
    for(auto name:{"m_xform","m_xform_v","c_scale","c_bias","c_sun"}) {
        D3D11_SHADER_VARIABLE_DESC d{};
        assert(SUCCEEDED(reflection->GetVariableByName(name)->GetDesc(&d)) && (d.uFlags&D3D_SVF_USED));
    }
    D3D11_SHADER_TYPE_DESC sun{};
    assert(SUCCEEDED(reflection->GetVariableByName("c_sun")->GetType()->GetDesc(&sun)));
    assert(sun.Columns==2);
    for(auto field:{&Packet::pState,&Packet::pVS,&Packet::pGS,&Packet::pHS,&Packet::pDS,
                    &Packet::pPS,&Packet::pCS,&Packet::pTextures,&Packet::mesh}) {
        Packet q[21]{};
        auto count=[&](int size) { return dx12::CanopyRun(q,q+size,
            [](const Packet& p){return p.tree;},[](const Packet& p){assert(p.tree);return p.mesh;}); };
        assert(count(21)==dx12::CanopyLimit && count(1)==1);
        ++(q[3].*field);
        assert(count(21)==3 && count(2)==2);
        q[2].tree=false;
        assert(count(21)==2);
        q[0].tree=false;
        assert(count(21)==0);
    }
}
"""
