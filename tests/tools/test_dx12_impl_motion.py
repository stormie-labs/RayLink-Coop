"""Check the legacy terrain pairs without redistributing seasonal shaders."""
import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, scratch

R4 = ROOT / "engine/src/Layers/xrRenderPC_R4"
RULES = ROOT / "gamedata_gamma/shaders/r3"
COMMON = ("common.h", "common_iostructs.h", "gbuffer_stage.h", "screenspace_mvectors.h")
FLAT = ("deffer_impl_flat.ps", "deffer_impl_flat.vs", "deffer_base_flat.vs", *COMMON)
DETAIL = ("deffer_impl_flat_d.ps", "deffer_impl_flat.ps", "deffer_impl_flat_d.vs", "deffer_base_bump.vs", *COMMON)


def run_probe(*roots: Path) -> None:
    with scratch("impl-motion") as work:
        unit = work / "motion.cpp"
        unit.write_text(PROBE, encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /DNOMINMAX", [unit], work / "motion.exe",
                    [R4], [Path("d3dcompiler.lib")])
        subprocess.run([exe, *roots], cwd=work, check=True, timeout=60,
                       creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)


def test_impl_rules() -> None:
    for names in (FLAT, DETAIL):
        lines = (RULES / (names[0] + ".dx12")).read_text().splitlines()
        assert lines[0] == "impl_motion" and len(lines) == len(names) + 1
        assert all(len(bytes.fromhex(value)) == 32 for value in lines[1:])
    run_probe()


@pytest.mark.external_input
def test_winter_impl_motion() -> None:
    if "RAYLINK_TEST_WINTER_R3" in os.environ:
        winter = Path(os.environ["RAYLINK_TEST_WINTER_R3"])
    elif "GAMMA_SCRIPTS" in os.environ:
        winter = Path(os.environ["GAMMA_SCRIPTS"]).parent / "shaders/r3"
    else:
        pytest.skip("Set RAYLINK_TEST_WINTER_R3 or GAMMA_SCRIPTS for the seasonal compiler check")
    if "RAYLINK_TEST_STOCK_R3" not in os.environ:
        pytest.skip("Set RAYLINK_TEST_STOCK_R3 to the extracted stock shader directory")
    stock = Path(os.environ["RAYLINK_TEST_STOCK_R3"])
    if not (winter / "inverno_snow_core.h").is_file() or not stock.is_dir():
        pytest.skip("Seasonal shaders and an extracted stock shader tree are required")
    for names in (FLAT, DETAIL):
        pins = []
        for name in names:
            path = winter / name if (winter / name).is_file() else stock / name
            pins.append(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest())
        assert (RULES / (names[0] + ".dx12")).read_text().splitlines() == ["impl_motion", *pins]
    run_probe(winter.resolve(), stock.resolve(), RULES)


PROBE = r"""
#include <windows.h>
#include <d3dcompiler.h>
#include <d3d11shader.h>
#include <wrl/client.h>
#include <filesystem>
#include <fstream>
#include <map>
#include <string>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "ShaderAdapter.h"
using Microsoft::WRL::ComPtr;
namespace fs = std::filesystem;
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr,"line %d: %s\n",__LINE__,#x); std::exit(1); } } while (0)

struct Reader {
    std::string text;
    size_t length() { return text.size(); }
    const char* pointer() { return text.data(); }
};

struct Files : ID3DInclude {
    fs::path winter, stock, rules;
    bool msaa=false;
    std::map<std::string,Reader> files;
    Reader* r_open(const char*, const char* name) {
        if (auto it=files.find(name); it!=files.end()) return &it->second;
        if (winter.empty()) return nullptr;
        CHECK(!fs::path(name).has_root_path() && !std::strstr(name,".."));
        // Model the legacy terrain fallback without modifying the installed pack.
        if (std::string_view(name)=="deffer_terrain_high_flat_d.ps") return nullptr;
        const auto path = fs::path(name).extension()==".dx12" ? rules/name :
            fs::exists(winter/name) ? winter/name : stock/name;
        std::ifstream input(path, std::ios::binary);
        if (!input) return nullptr;
        auto& item=files[name];
        item.text.assign(std::istreambuf_iterator<char>(input), {});
        return &item;
    }
    void r_close(Reader*&) {}
    const std::string& read(const std::string& name) {
        auto* item=r_open("",name.c_str());
        if (!item) { std::fprintf(stderr,"missing %s\n",name.c_str()); std::exit(2); }
        return item->text;
    }
    HRESULT STDMETHODCALLTYPE Open(D3D_INCLUDE_TYPE, LPCSTR name, LPCVOID, LPCVOID* data, UINT* size) override {
        const auto& text=read(name);
        *data=text.data();
        *size=UINT(text.size());
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE Close(LPCVOID) override { return S_OK; }
};

using Shader = ComPtr<ID3D11ShaderReflection>;
Shader compile(Files& files, const std::string& source, const char* profile, bool sun) {
    D3D_SHADER_MACRO flags[6]={{"SMAP_size","2048"}};
    unsigned n=1;
    if (sun) flags[n++]={"USE_R2_STATIC_SUN","1"};
    if (files.msaa) {
        flags[n++]={"USE_MSAA","1"};
        flags[n++]={"MSAA_SAMPLES","4"};
        flags[n++]={"ISAMPLE","0"};
    }
    ComPtr<ID3DBlob> code, errors;
    auto hr=D3DCompile(source.data(),source.size(),"terrain",flags,&files,"main",profile,
        D3DCOMPILE_PACK_MATRIX_ROW_MAJOR,0,&code,&errors);
    if (FAILED(hr) && errors) std::fputs(static_cast<const char*>(errors->GetBufferPointer()),stderr);
    CHECK(SUCCEEDED(hr));
    Shader shader;
    CHECK(SUCCEEDED(D3DReflect(code->GetBufferPointer(),code->GetBufferSize(),IID_PPV_ARGS(&shader))));
    return shader;
}

using Param = D3D11_SIGNATURE_PARAMETER_DESC;
using Signature = std::map<std::pair<std::string,UINT>,Param>;
Signature signature(const Shader& shader, bool output) {
    D3D11_SHADER_DESC desc{};
    CHECK(SUCCEEDED(shader->GetDesc(&desc)));
    Signature result;
    for (UINT i=0;i<(output?desc.OutputParameters:desc.InputParameters);++i) {
        Param p{};
        CHECK(SUCCEEDED(output?shader->GetOutputParameterDesc(i,&p):shader->GetInputParameterDesc(i,&p)));
        result[{p.SemanticName,p.SemanticIndex}]=p;
    }
    return result;
}

bool linked(const Shader& vertex, const Shader& pixel) {
    auto outputs=signature(vertex,true);
    for (auto& [key,p]:signature(pixel,false)) {
        const auto it=outputs.find(key);
        if (it==outputs.end()) return false;
        const auto& v=it->second;
        if (v.Register!=p.Register || v.ComponentType!=p.ComponentType || (v.Mask & p.Mask)!=p.Mask ||
            (v.Mask & ~v.ReadWriteMask & p.ReadWriteMask)!=p.ReadWriteMask) return false;
    }
    return true;
}

void motion(const Shader& shader, bool expected) {
    auto inputs=signature(shader,false);
    for (auto name:{"VEL_CURRENT","VEL_PREVIOUS"})
        CHECK(inputs.at({name,0}).ReadWriteMask==(expected?11:0));
    auto target=signature(shader,true).at({"SV_Target",3});
    CHECK((target.Mask & ~target.ReadWriteMask)==(expected?15:0));
}

void real(Files& files, bool detail, bool sun) {
    const std::string name=detail?"deffer_impl_flat_d":"deffer_impl_flat";
    const auto& ps=files.read(name+".ps");
    const auto& vs=files.read(name+".vs");
    // The full seasonal pack selects SSFX terrain. Only the fallback below
    // should opt in, even with matching legacy sources still on disk.
    const std::string terrain="deffer_terrain_high_flat_d.ps";
    files.files[terrain].text="present";
    CHECK(dx12::SelectShader(files,"",name,"ps",-1,ps).source.empty());
    const auto ordinary=dx12::SelectShader(files,"",name,"vs",-1,vs);
    CHECK(ordinary.rule!=name+".ps.dx12");
    files.files.erase(terrain);
    motion(compile(files,ps,"ps_5_0",sun),false);
    auto fixed=dx12::SelectShader(files,"",name,"ps",-1,ps);
    CHECK(fixed.rule==name+".ps.dx12" && fixed.source=="#define HAS_SSFX_MVECTORS\n"+ps);
    auto pixel=compile(files,fixed.source,"ps_5_0",sun);
    motion(pixel,true);
    auto vertex=dx12::SelectShader(files,"",name,"vs",-1,vs);
    CHECK(!vertex.source.empty());
    if (detail && !ordinary.source.empty()) CHECK(vertex.source==ordinary.source);
    CHECK(linked(compile(files,vertex.source,"vs_5_0",sun),pixel));
    if (!detail) {
        CHECK(!linked(compile(files,vs,"vs_5_0",sun),pixel));
        auto low=dx12::SelectShader(files,"","deffer_base_flat","vs",-1,files.read("deffer_base_flat.vs"));
        CHECK(low.source==files.read("deffer_base_flat.vs"));
        CHECK(linked(compile(files,low.source,"vs_5_0",sun),pixel));
    }
}

void synthetic(bool detail) {
    Files fs;
    const std::string name=detail?"deffer_impl_flat_d":"deffer_impl_flat";
    const auto rule=name+".ps.dx12";
    auto& text=fs.files[rule].text;
    text="impl_motion\r\n";
    auto add=[&](std::string file) {
        fs.files[file].text=file+"\r\n";
        text+=dx12::ShaderDigest(file+"\n")+"\r\n";
    };
    add(name+".ps");
    if (detail) add("deffer_impl_flat.ps");
    add(name+".vs");
    add(detail?"deffer_base_bump.vs":"deffer_base_flat.vs");
    for (auto file:{"common.h","common_iostructs.h","gbuffer_stage.h","screenspace_mvectors.h"}) add(file);
    const auto ps=fs.read(name+".ps"), vs=fs.read(name+".vs");
    auto pixel=[&](const std::string& src) {
        return dx12::SelectShader(fs,"",name+"_2","ps",2,src).source;
    };
    auto vertex=[&](const std::string& src) {
        return dx12::SelectShader(fs,"",name,"vs",-1,src);
    };
    CHECK(pixel(ps)=="#define HAS_SSFX_MVECTORS\n"+ps);
    CHECK(pixel(ps+" ").empty());
    CHECK(vertex(vs).rule==rule && vertex(vs+" ").source.empty());
    auto low=[&] {
        return dx12::SelectShader(fs,"","deffer_base_flat","vs",-1,"deffer_base_flat.vs\r\n").source;
    };
    if (!detail) {
        CHECK(vertex(vs).source=="#include \"deffer_base_flat.vs\"\n");
        CHECK(low()==fs.read("deffer_base_flat.vs"));
    } else CHECK(vertex(vs).source==vs);
    auto rejected=[&] {
        CHECK(pixel(ps).empty());
        CHECK(vertex(vs).source.empty());
        if (!detail) CHECK(low().empty());
    };
    const auto primary=name+".vs.dx12";
    for (const char* conflict:{"", "\r\n", "other", "surface1 invalid deffer_base_bump.vs"}) {
        fs.files[primary].text=conflict;
        rejected();
    }
    // Both shipped wrappers also carry this compatible static-surface declaration.
    fs.files[primary].text="surface1 "+dx12::ShaderDigest(vs)+" deffer_base_bump.vs\r\n";
    CHECK(!pixel(ps).empty() && !vertex(vs).source.empty());
    if (!detail) {
        fs.files["deffer_base_flat.vs.dx12"].text="";
        rejected();
        fs.files.erase("deffer_base_flat.vs.dx12");
    }
    fs.files.erase(primary);
    fs.files["deffer_terrain_high_flat_d.ps"].text="present";
    rejected();
    fs.files["deffer_terrain_high_flat_d.ps"].text.clear();
    rejected();
    fs.files.erase("deffer_terrain_high_flat_d.ps");
    for (auto& [file,item]:fs.files) {
        auto original=item.text;
        item.text+="extra";
        rejected();
        item.text.clear();
        rejected();
        item.text=original;
    }
    fs.files["unrelated.ps.dx12"].text=text;
    CHECK(dx12::SelectShader(fs,"","unrelated","ps",-1,ps).source.empty());
    fs.files.erase(rule);
    rejected();
}

int wmain(int argc,wchar_t** argv) {
    Files files;
    if (argc==1) {
        synthetic(false);
        synthetic(true);
        return 0;
    }
    files.winter=argv[1]; files.stock=argv[2]; files.rules=argv[3];
    for (bool msaa:{false,true}) {
        files.msaa=msaa;
        for (bool sun:{false,true})
            for (bool detail:{false,true}) real(files,detail,sun);
    }
    return 0;
}
"""
