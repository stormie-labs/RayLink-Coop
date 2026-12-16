"""Check the real r3 passes without requiring the mod pack or a graphics device."""
import subprocess
from pathlib import Path

from native_slice import ROOT, build, scratch

R3 = ROOT / "engine/gamedata/shaders/r3"
COMMON = """
float4x4 m_WVP, m_P;
float3x4 m_WV, m_V;
float4 Ldynamic_pos, Ldynamic_dir, Ldynamic_color;
float4 screen_res;
Texture2D s_image;
SamplerState smp_nofilter;
struct p_screen { float4 hpos : SV_Position; float2 tc0 : TEXCOORD0; };
#ifdef USE_MSAA
Texture2DMS<float4,4> s_position;
#else
Texture2D s_position;
#endif
"""


def test_r3_effects():
    with scratch("r3_effects") as work:
        (work / "common.h").write_text(COMMON)
        (work / "deffer_tree_branch_aref_bump-hq.ps").write_text("""
#if !defined(USE_TDETAIL) || !defined(USE_PARALLAX) || defined(USE_TDETAIL_BUMP)
#error wrong branch variant
#endif
float4 main() : SV_Target { return 1; }
""")
        for name in ("heatvision.ps", "pfx_volumetric_light.vs", "pfx_volumetric_light.ps",
                     "deffer_tree_branch_aref_bump_d-hq.ps"):
            (work / name).write_bytes((R3 / name).read_bytes())
        unit = work / "passes.cpp"
        unit.write_text(PROBE)
        exe = build(work, "cl /nologo /std:c++17 /EHsc", [unit], work / "passes.exe", [],
                    [Path("d3dcompiler.lib")])
        subprocess.run([exe], cwd=work, check=True, timeout=30)


PROBE = r"""
#include <cassert>
#include <cstdio>
#include <initializer_list>
#include <d3d11shader.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
using Microsoft::WRL::ComPtr;

static void check(const wchar_t* name, const char* profile, bool msaa, const char* resource)
{
    D3D_SHADER_MACRO flags[] = {{"USE_MSAA", "1"}, {nullptr, nullptr}};
    ComPtr<ID3DBlob> code, errors;
    auto hr = D3DCompileFromFile(name, msaa ? flags : nullptr, D3D_COMPILE_STANDARD_FILE_INCLUDE,
        "main", profile, 0, 0, &code, &errors);
    if (errors) std::fprintf(stderr, "%s", static_cast<const char*>(errors->GetBufferPointer()));
    assert(SUCCEEDED(hr));
    if (!resource) return;
    ComPtr<ID3D11ShaderReflection> reflection;
    assert(SUCCEEDED(D3DReflect(code->GetBufferPointer(), code->GetBufferSize(), IID_PPV_ARGS(&reflection))));
    D3D11_SHADER_INPUT_BIND_DESC desc{};
    assert(SUCCEEDED(reflection->GetResourceBindingDescByName(resource, &desc)));
    assert(desc.Type == D3D_SIT_TEXTURE);
}
int main()
{
    check(L"deffer_tree_branch_aref_bump_d-hq.ps", "ps_5_0", false, nullptr);
    check(L"pfx_volumetric_light.vs", "vs_5_0", false, nullptr);
    for (bool msaa : {false, true}) {
        check(L"heatvision.ps", "ps_5_0", msaa, "s_heat");
        check(L"pfx_volumetric_light.ps", "ps_5_0", msaa, "s_smap");
    }
}
"""
