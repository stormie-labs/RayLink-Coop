"""Pin the joined grass rules and reflect actual loose/archived shader pairs on request."""
import os
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, scratch

R4 = ROOT / "engine/src/Layers/xrRenderPC_R4"
RULES = ROOT / "gamedata_gamma/shaders/r3"
RULE = "deffer_base_aref_flat.ps.dx12.detail"


def probe(*roots: Path) -> None:
    with scratch("detail-motion") as work:
        unit = work / "detail.cpp"
        unit.write_text(PROBE, encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /DNOMINMAX", [unit], work / "detail.exe",
                    [R4], [Path("d3dcompiler.lib")])
        subprocess.run([exe, *roots], cwd=work, check=True, timeout=90,
                       creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)


def test_detail_motion():
    lines = (RULES / RULE).read_text(encoding="ascii").splitlines()
    assert lines[0] == "detail_motion" and len(lines) == 7
    assert all(len(bytes.fromhex(value)) == 32 for value in lines[1:])
    probe()


@pytest.mark.external_input
def test_detail_motion_installed():
    if "RAYLINK_TEST_WINTER_R3" not in os.environ:
        pytest.skip("Set RAYLINK_TEST_WINTER_R3 to the isolated seasonal r3 directory")
    if "RAYLINK_TEST_STOCK_R3" not in os.environ:
        pytest.skip("Set RAYLINK_TEST_STOCK_R3 to the extracted stock shader directory")
    stock = Path(os.environ["RAYLINK_TEST_STOCK_R3"])
    probe(Path(os.environ["RAYLINK_TEST_WINTER_R3"]).absolute(), stock.absolute(), RULES)


PROBE = r'''
#include <windows.h>
#include <d3dcompiler.h>
#include <d3d11shader.h>
#include <wrl/client.h>
#include <filesystem>
#include <fstream>
#include <map>
#include <cstdio>
#include <cstdlib>
#include "ShaderAdapter.h"
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while (0)
constexpr auto still="deffer_detail_s_flat.vs", wind="deffer_detail_w_flat.vs";
constexpr auto pixel="deffer_base_aref_flat.ps", rule="deffer_base_aref_flat.ps.dx12.detail";
const char* pins[]={still,wind,pixel,"common_iostructs.h","screenspace_mvectors.h","gbuffer_stage.h"};

struct File {
    std::string text;
    size_t length() { return text.size(); }
    const char* pointer() { return text.data(); }
};

struct Files : ID3DInclude {
    std::map<std::string,File> data;
    std::filesystem::path loose,stock,rules;
    File* r_open(const char*,const char* name) {
        if(auto it=data.find(name);it!=data.end()) return &it->second;
        if(loose.empty()) return nullptr;
        const std::filesystem::path rel(name);
        CHECK(!rel.has_root_path() && !strstr(name,".."));
        const auto path=strstr(name,".dx12") ? rules/rel :
            std::filesystem::exists(loose/rel) ? loose/rel : stock/rel;
        std::ifstream in(path,std::ios::binary);
        if(!in) return nullptr;
        auto& f=data[name];
        f.text.assign(std::istreambuf_iterator<char>(in),{});
        return &f;
    }
    void r_close(File*&) {}
    const std::string& read(const char* name) {
        auto* p=r_open("",name);
        CHECK(p);
        return p->text;
    }
    HRESULT STDMETHODCALLTYPE Open(D3D_INCLUDE_TYPE,LPCSTR name,LPCVOID,LPCVOID* p,UINT* n) override {
        const auto& s=read(name);
        *p=s.data(); *n=UINT(s.size());
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE Close(LPCVOID) override { return S_OK; }
    dx12::ShaderReplacement select(const char* path,const std::string& source) {
        const bool ps=path==std::string_view(pixel);
        auto name=std::filesystem::path(path).stem().string();
        return dx12::SelectShader(*this,"",name+(ps?"_2":"(options)"),ps?"ps":"vs",ps?2:-1,source);
    }
    std::string fixed(const char* path) {
        auto result=select(path,read(path));
        if(!result.source.empty()) CHECK(result.rule==rule);
        return result.source;
    }
};

void synthetic() {
    Files fs;
    const std::string project="\tO.hpos \t\t= Pp;\n";
    const std::string jitter="O.hpos.xy = ssfx_taa_jitter(O.hpos);";
    fs.data[still].text="#include \"common.h\"\n#include \"screenspace_mvectors.h\"\n"+project+jitter;
    fs.data[wind].text="#include \"common.h\"\n\tpos\t\t= bent;\n"+project;
    auto& text=fs.data[rule].text;
    text="detail_motion\r\n";
    for(auto path:pins) {
        auto& source=fs.data[path].text;
        if(source.empty()) source=path;
        text+=dx12::ShaderDigest(source)+"\r\n";
    }
    CHECK(fs.fixed(pixel)==fs.read(pixel));
    for(auto path:{still,wind}) {
        auto code=fs.fixed(path);
        auto current=code.find("O.vel_curr = O.hpos;");
        auto previous=code.find("O.vel_prev = mul(m_vp_prev,");
        auto offset=code.find(jitter);
        CHECK(current!=code.npos && previous!=code.npos && offset!=code.npos);
        CHECK(current<offset && previous<offset && code.rfind(jitter)==offset);
        CHECK(fs.select(path,fs.read(path)+"!").source.empty());
        if(path==wind) {
            CHECK(code.find("dot(pos, wave_prev)")<code.find("pos\t\t= bent"));
            CHECK(code.find("dir2D_prev.xz")<code.find("pos\t\t= bent"));
            CHECK(code.find("mul(m_vp_prev, rl_previous)")!=code.npos);
        } else CHECK(code.find("mul(m_vp_prev, pos)")!=code.npos);
    }
    auto rejected=[&] { for(auto path:{still,wind,pixel}) CHECK(fs.fixed(path).empty()); };
    for(auto path:pins) {
        fs.data[path].text+="!";
        rejected();
        fs.data[path].text.pop_back();
    }
    for(auto path:{still,wind,pixel}) {
        const auto primary=std::string(path)+".dx12";
        fs.data[primary].text="";
        rejected();
        fs.data[primary].text="other";
        rejected();
        fs.data.erase(primary);
    }
    CHECK(fs.select(pixel,"other").source.empty());
    text+="extra";
    rejected();
    fs.data.erase(rule);
    rejected();
}

using Shader=ComPtr<ID3D11ShaderReflection>;
Shader compile(Files& fs,const std::string& source,bool vs,bool sun,bool msaa) {
    D3D_SHADER_MACRO flags[7]={{"SMAP_size","2048"},{"SM_5","1"}};
    unsigned n=2;
    if(sun) flags[n++]={"USE_R2_STATIC_SUN","1"};
    if(msaa) {
        flags[n++]={"USE_MSAA","1"};
        flags[n++]={"MSAA_SAMPLES","4"};
        flags[n++]={"ISAMPLE","0"};
    }
    ComPtr<ID3DBlob> code,errors;
    auto hr=D3DCompile(source.data(),source.size(),"detail",flags,&fs,"main",vs?"vs_5_0":"ps_5_0",
                       D3DCOMPILE_PACK_MATRIX_ROW_MAJOR,0,&code,&errors);
    if(FAILED(hr) && errors) fputs((const char*)errors->GetBufferPointer(),stderr);
    CHECK(SUCCEEDED(hr));
    Shader shader;
    CHECK(SUCCEEDED(D3DReflect(code->GetBufferPointer(),code->GetBufferSize(),IID_PPV_ARGS(&shader))));
    return shader;
}

unsigned written(const Shader& vs,const D3D11_SIGNATURE_PARAMETER_DESC& input) {
    D3D11_SHADER_DESC desc{};
    vs->GetDesc(&desc);
    for(unsigned i=0;i<desc.OutputParameters;++i) {
        D3D11_SIGNATURE_PARAMETER_DESC out{};
        vs->GetOutputParameterDesc(i,&out);
        if(!_stricmp(out.SemanticName,input.SemanticName) && out.SemanticIndex==input.SemanticIndex &&
           out.Register==input.Register && out.ComponentType==input.ComponentType)
            return out.Mask & ~out.ReadWriteMask;
    }
    return 0;
}

void bound(const Shader& vs,const char* name) {
    D3D11_SHADER_VARIABLE_DESC d{};
    CHECK(SUCCEEDED(vs->GetVariableByName(name)->GetDesc(&d)) && (d.uFlags&D3D_SVF_USED));
}

void real(Files& fs,bool sun,bool msaa) {
    CHECK(fs.fixed(pixel)==fs.read(pixel));
    auto ps=compile(fs,fs.fixed(pixel),false,sun,msaa);
    D3D11_SHADER_DESC desc{};
    ps->GetDesc(&desc);
    for(auto path:{still,wind}) {
        auto before=compile(fs,fs.read(path),true,sun,msaa);
        auto after=compile(fs,fs.fixed(path),true,sun,msaa);
        unsigned motion=0;
        for(unsigned i=0;i<desc.InputParameters;++i) {
            D3D11_SIGNATURE_PARAMETER_DESC in{};
            ps->GetInputParameterDesc(i,&in);
            const unsigned used=in.Mask & in.ReadWriteMask;
            CHECK((written(after,in)&used)==used);
            if(!_stricmp(in.SemanticName,"VEL_CURRENT") || !_stricmp(in.SemanticName,"VEL_PREVIOUS")) {
                CHECK(used && !written(before,in));
                ++motion;
            }
        }
        CHECK(motion==2);
        bound(after,"m_vp_prev");
        bound(after,"ssfx_jitter");
        if(path==wind) for(auto p:{"wave","dir2D","wave_prev","dir2D_prev"}) bound(after,p);
    }
}

int main(int argc,char** argv) {
    synthetic();
    if(argc==4) {
        Files fs;
        fs.loose=argv[1]; fs.stock=argv[2]; fs.rules=argv[3];
        for(bool sun:{false,true}) for(bool msaa:{false,true}) real(fs,sun,msaa);
    }
}
'''
