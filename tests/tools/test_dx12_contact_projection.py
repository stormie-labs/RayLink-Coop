"""CPU projection, history ownership and optional in-memory contact shader compilation."""
import os
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, definition, scratch

LAYERS = ROOT / "engine/src/Layers"
R4 = LAYERS / "xrRenderPC_R4"
FSR = LAYERS / "RayLinkFsr"
FLAGS = "cl /nologo /EHsc /std:c++17 /DRAYLINK_DX12"


def test_current_ray_and_previous_raster():
    scene = FSR / "Scene.cpp"
    code = CAMERA + definition(scene, "bool Temporal()") + definition(scene, "bool JitterProjection(")
    code += "}\n" + definition(R4 / "r4.cpp", "static class cl_pos_decompress_params :")
    code += " binder;\n" + PROJECTION
    with scratch("contact-projection") as work:
        source = work / "projection.cpp"
        source.write_text(code, encoding="utf-8")
        exe = build(work, FLAGS, [source], work / "projection.exe", [R4])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


CAMERA = r"""
#include <windows.h>
#include <cassert>
#include <cmath>
#include <initializer_list>
#include <cstdio>
#include "../xrRenderDX12/ContactHistory.h"
struct Fmatrix { float _11,_22,_31,_32,_34,_44; };
struct { Fmatrix mProject; float fFOV,fASPECT; } Device;
float deg2rad(float v){return v*0.01745329252f;}
struct R_constant {};
struct R_constant_setup {virtual void setup(R_constant*)=0;};
struct {
    float x,y,dx,dy;
    void set_c(R_constant*,float a,float b,float c,float d){x=a;y=b;dx=c;dy=d;}
} RCache;
namespace RayLinkFsr {
struct {unsigned width,height;} targets{1279,719};
bool temporalScene=true,upscaleActive=true;
float jitterX,jitterY;
unsigned SceneWidth(){return targets.width;}
unsigned SceneHeight(){return targets.height;}
"""

PROJECTION = r"""
int main(){
    using namespace RayLinkFsr;
    const float w=float(targets.width),h=float(targets.height);
    Device.fFOV=67;
    Device.fASPECT=h/w;
    const float scale=1/tanf(deg2rad(Device.fFOV/2));
    Device.mProject={scale*h/w,scale,0,0,1,0};
    dx12::ContactHistory history;
    assert(!history.NeedsDepth(0));
    const auto first=history.Advance(0,0,true,true,.375f/w,-.4375f/h);
    assert(first.reset && history.NeedsDepth(0));
    jitterX=-.25f;jitterY=.125f;
    Fmatrix p=Device.mProject;
    assert(JitterProjection(p));
    static_cast<R_constant_setup&>(binder).setup(nullptr);
    const auto prev=history.Advance(0,1,true,false,jitterX/w,jitterY/h);
    assert(!prev.reset);
    float maxError=0;
    for(float x:{1.5f,401.5f,1277.5f}) for(float y:{1.5f,330.5f,717.5f})
    for(float z:{2.f,24.f,130.f}){
        float a=z*(x*RCache.dx-RCache.x),b=z*(y*RCache.dy-RCache.y);
        auto u=[&](float v,float depth){return (.5f+.5f*(v*p._11/depth+p._31))*w;};
        auto v=[&](float t,float depth){return (.5f-.5f*(t*p._22/depth+p._32))*h;};
        maxError=fmaxf(maxError,fmaxf(fabsf(u(a,z)-x),fabsf(v(b,z)-y)));
        // A projected segment interpolates reciprocal depth, including off-axis rays.
        for(float t:{.125f,.625f}){
            float end=z+1.25f, depth=1/((1-t)/z+t/end), fraction=t*depth/end;
            assert(fabsf(u(a+.7f*fraction,depth)-((1-t)*x+t*u(a+.7f,end)))<.001f);
            assert(fabsf(v(b-.4f*fraction,depth)-((1-t)*y+t*v(b-.4f,end)))<.001f);
        }
        for(float travel:{0.f,9.25f}){
            // Motion references unjittered previous clip coordinates. The history
            // textures were rasterized with the previous frame's own sample.
            float oldX=x-jitterX-travel,oldY=y-jitterY+travel;
            float mx=x-oldX,my=y-oldY;
            for(float noise:{-.24f,0.f,.31f}){
                assert(fabsf((x+noise-mx+prev.u*w)-(oldX+.375f+noise))<.001f);
                assert(fabsf((y+noise-my+prev.v*h)-(oldY-.4375f+noise))<.001f);
            }
        }
    }
    printf("max current reprojection error %.7f px, missing history offset (%g,%g) px\n",
           maxError,prev.u*w,prev.v*h);
    assert(maxError<.001f);
    // Both local histories advance independently in the same frame.
    for(unsigned lane:{1u,2u}){
        assert(history.Advance(lane,1,true,false,.1f,.2f).reset);
        auto next=history.Advance(lane,2,true,false,.3f,.4f);
        assert(!next.reset && next.u==.1f && next.v==.2f);
    }
    assert(history.Advance(0,3,true,false,0,0).reset); // gap
    assert(history.Advance(0,4,true,true,0,0).reset);  // camera cut
    auto off=history.Advance(0,5,false,false,.1f,.2f);
    assert(!off.reset && !off.u && !off.v && !history.NeedsDepth(5));
    assert(history.Advance(0,6,true,false,0,0).reset);
}
"""


def test_contact_shader_gate():
    with scratch("contact-adapter") as work:
        source = work / "gate.cpp"
        source.write_text(PROBE, encoding="utf-8")
        exe = build(work, FLAGS, [source], work / "gate.exe", [R4], [Path("d3dcompiler.lib")])
        for setting in ("", "0", "11", "1"):
            env = dict(os.environ, RAYLINK_DX12_CONTACT_HISTORY=setting)
            subprocess.run([exe, setting or "off"], cwd=work, env=env, check=True, timeout=20)


PROBE = r"""
#include <windows.h>
#include <d3dcompiler.h>
#include <cassert>
#include <fstream>
#include <iterator>
#include "ShaderAdapter.h"
std::string read(const std::string& path){
    std::ifstream f(path,std::ios::binary);
    return {std::istreambuf_iterator<char>(f),{}};
}
int main(int argc,char** argv){
    const bool enabled=std::string(argv[1])=="1";
    assert(dx12::ContactEnabled()==enabled);
    auto empty=[](const std::string&){return std::string();};
    assert(dx12::AdaptContactShader("ssfx_sss.ps.dx12","unknown",empty).empty());
    if(argc==2)return 0;
    std::string root=argv[2];
    auto load=[&](const std::string& file){return read(root+"/"+file);};
    for(std::string file:{"ssfx_sss.ps","ssfx_sss_ext.ps"}){
        std::string source=load(file);
        assert(!source.empty());
        auto adapt=[&](const std::string& s){return dx12::AdaptContactShader(file+".dx12",s,load);};
        assert(dx12::AdaptContactShader(file+".dx12",source,empty).empty());
        auto changedTree=[&](const std::string& path){
            return load(path)+(path=="deffer_tree_branch_flat.vs" ? " " : "");
        };
        if(!dx12::AdaptContactShader(file+".dx12",source,changedTree).empty())return 17;
        assert(adapt(source+" ").empty());
        assert(dx12::AdaptContactShader("other.ps.dx12",source,load).empty());
        auto result=adapt(source);
        if(!enabled){assert(result.empty());continue;}
        assert(!result.empty());
        const auto correction=result.find("Motion_Vectors.xy -= rl_contact_history.xy");
        assert(correction!=std::string::npos && correction<result.find("float4 prev_P"));
        assert(result.find("float vel")<correction);
        // The base archive is unavailable. Substitute only input declarations,
        // keeping the actual pixel entry and injected history branch in memory.
        auto start=result.find("#include");
        assert(start!=std::string::npos);
        result.replace(start,result.find('\n',start)-start,R"(
struct p_screen {float4 hpos:SV_Position;float2 tc0:TEXCOORD0;};
Texture2D s_position,s_motion_vectors;
SamplerState smp_nofilter,smp_rtlinear,smp_linear;
float4 pos_decompression_params,timers,screen_res;
#define MAT_FLORA 0.3
float3 gbuf_unpack_normal(float2 p){return float3(p,1);}
float gbuf_unpack_mtl(float p){return p;}
float2 hash22(float2 p){return frac(p);}
float SSFX_ScreenSpaceShadows(float4 p,float3 n,float2 uv,float m,uint i){return p.z;}
float SSFX_ScreenSpaceShadows_Point(float4 p,float2 uv,float3 l,float m,uint i){return l.z;}
)");
        ID3DBlob *code=nullptr,*errors=nullptr;
        auto hr=D3DCompile(result.data(),result.size(),nullptr,nullptr,nullptr,"main","ps_5_0",0,0,&code,&errors);
        if(errors){fprintf(stderr,"%s",static_cast<char*>(errors->GetBufferPointer()));errors->Release();}
        assert(SUCCEEDED(hr));code->Release();
    }
}
"""


def contact_root() -> Path:
    override = os.getenv("RAYLINK_TEST_CONTACT_R3")
    if override:
        return Path(override).resolve(strict=True)
    assert os.getenv("GAMMA_SCRIPTS"), "set GAMMA_SCRIPTS or RAYLINK_TEST_CONTACT_R3"
    return (Path(os.environ["GAMMA_SCRIPTS"]).parent / "shaders/r3").resolve(strict=True)


@pytest.mark.external_input
def test_installed_contact_entries():
    root = contact_root()
    with scratch("contact-entries") as work:
        source = work / "entries.cpp"
        source.write_text(PROBE, encoding="utf-8")
        exe = build(work, FLAGS, [source], work / "entries.exe", [R4], [Path("d3dcompiler.lib")])
        for setting in ("0", "1"):
            env = dict(os.environ, RAYLINK_DX12_CONTACT_HISTORY=setting)
            subprocess.run([exe, setting, root], cwd=work, env=env, check=True, timeout=20)


def test_contact_bind_uses_previous_scene_pixels_only_for_fsr():
    bind = definition(FSR / "Scene.cpp", "void BindContactHistory(")
    with scratch("contact-bind") as work:
        source = work / "bind.cpp"
        source.write_text(BIND + bind + CHECK_BIND, encoding="utf-8")
        exe = build(work, FLAGS, [source], work / "bind.exe", [R4])
        for setting in ("0", "1"):
            env = dict(os.environ, RAYLINK_DX12_CONTACT_HISTORY=setting)
            subprocess.run([exe, setting], cwd=work, env=env, check=True, timeout=15)


BIND = r"""
#include <windows.h>
#include <cassert>
#include <cstring>
#include "../xrRenderDX12/ContactHistory.h"
struct {unsigned dwFrame=1;} Device;
struct {
    int writes=0;
    bool matched=true;
    float x=0,y=0,z=0;
    int* get_c(const char* key){
        assert(!strcmp(key,"rl_contact_history"));
        return matched ? &writes : nullptr;
    }
    void set_c(int* c,float u,float v,float reset,float){
        assert(c==&writes);++writes;x=u;y=v;z=reset;
    }
} RCache;
bool temporal=true,cut=false;
bool Temporal(){return temporal;}
bool HistoryReset(){return cut;}
int Fsr=1,upscaleActive=1;
float jitterX=.25f,jitterY=-.375f;
unsigned SceneWidth(){return 1280;}
unsigned SceneHeight(){return 720;}
"""
CHECK_BIND = r"""
int main(int,char** argv){
    dx12::ContactHistory history;
    auto frame=[&](){BindContactHistory(history,0);return history.NeedsDepth(Device.dwFrame++);};
    RCache.matched=false;
    assert(!frame() && !RCache.writes);
    RCache.matched=true;
    if(argv[1][0]=='0'){assert(!frame() && !RCache.writes);return 0;}
    assert(frame() && RCache.z==1);
    jitterX=-.12f;jitterY=.21f;
    assert(frame() && RCache.x==.25f/1280 && RCache.y==-.375f/720 && RCache.z==0);
    cut=true;
    assert(frame() && RCache.z==1);
    cut=false;temporal=false;
    assert(!frame() && !RCache.x && !RCache.y && !RCache.z);
    temporal=true;upscaleActive=2;
    assert(!frame() && !RCache.x && !RCache.y && !RCache.z);
    upscaleActive=1;
    assert(frame() && RCache.z==1);
}
"""


@pytest.mark.external_input
def test_contact_cache_selection():
    root = contact_root()
    from test_dx12_shader_adapter import CACHE

    compiler = definition(R4 / "r4.cpp", "HRESULT CRender::shader_compile(")
    start = compiler.index("string_path folder_name, folder;")
    selection = compiler[start:compiler.index("if (FS.exist(file_name))", start)]
    # Reuse the renderer cache fixture, supplying only the real in-memory inputs.
    code = CACHE.split("int main()")[0].replace("@SELECTION@", selection)
    code = code.replace(definition(code, "IReader* r_open("), OPEN)
    with scratch("contact-cache") as work:
        source = work / "cache.cpp"
        source.write_text(CACHE_FILES + code + CHECK_CACHE, encoding="utf-8")
        exe = build(work, FLAGS, [source], work / "cache.exe", [R4])
        for setting in ("0", "1"):
            env = dict(os.environ, RAYLINK_DX12_CONTACT_HISTORY=setting)
            subprocess.run([exe, setting, root], cwd=work, env=env, check=True, timeout=20)


CACHE_FILES = r"""
#include <fstream>
#include <iterator>
#include <string>
std::string root;
bool mismatch=false;
std::string load(const std::string& path){
    std::ifstream f(root+"/"+path,std::ios::binary);
    return {std::istreambuf_iterator<char>(f),{}};
}
"""
OPEN = r"""
IReader* r_open(const char*,const char* path){
    std::string file=std::string(path).substr(3);
    if(file.find(".dx12")!=std::string::npos)return nullptr;
    reader.text=load(file);
    if(mismatch && file=="screenspace_mvectors.h")reader.text+=" ";
    return &reader;
}
"""
CHECK_CACHE = r"""
int main(int,char** argv){
    root=argv[2];
    const bool enabled=argv[1][0]=='1';
    for(auto entry:{"ssfx_sss","ssfx_sss_ext"}){
        name=entry;
        std::string file=std::string(entry)+".ps";
        std::string source=load(file);
        assert(!source.empty());
        auto* data=reinterpret_cast<const DWORD*>(source.data());
        psDeviceFlags2.generated=true;
        mismatch=false;
        auto path=native(data,UINT(source.size()));
        assert(path==(enabled ? "shaders_cache\\r4_dx12\\" : "shaders_cache\\r4\\")+file+"\\options");
        assert((hashed.find("rl_contact_history")!=std::string::npos)==enabled);
        mismatch=true;
        assert(native(data,UINT(source.size()))=="shaders_cache\\r4\\"+file+"\\options");
        assert(hashed==source);
        assert(legacy(data,UINT(source.size()))=="shaders_cache\\r4\\"+file+"\\options");
    }
}
"""
