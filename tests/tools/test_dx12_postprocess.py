"""Run the bloom chain with and without lens blur and a mid-chain discard."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_bloom_uploads():
    layers = ROOT / "engine/src/Layers"
    phase = definition(layers / "xrRenderPC_R4/r4_rendertarget_phase_bloom.cpp",
                       "void CRenderTarget::phase_ssfx_bloom()")
    with scratch("bloom") as work:
        unit = work / "bloom.cpp"
        unit.write_text(STUB + phase + MAIN, encoding="utf-8")
        for native in (False, True):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
            if native:
                flags += " /DRAYLINK_DX12"
            exe = build(work, flags, [unit], work / ("native.exe" if native else "legacy.exe"), [layers / "xrRender"])
            subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
#include <cstdlib>
#include <initializer_list>
#define PIX_EVENT_C(...)
using u32 = unsigned;
constexpr int FALSE=0, CULL_NONE=0, D3DPT_TRIANGLELIST=0;
constexpr float EPS_S=0.001f;
u32 color_rgba(int,int,int,int a){return a;}
namespace RayLinkFsr { int SceneWidth(){return 1919;} int SceneHeight(){return 1079;} }
struct { float x,y,z,w; } ps_r2_mask_control, ps_ssfx_bloom_2;
struct { int pContext; } HW;
using ref_rt=int;
ref_rt rt_ssfx_bloom1=1,rt_ssfx_bloom_lens=2,rt_ssfx_bloom_tmp2=3,rt_ssfx_bloom_tmp4=4,
    rt_ssfx_bloom_tmp8=5,rt_ssfx_bloom_tmp16=6,rt_ssfx_bloom_tmp32=7,rt_ssfx_bloom_tmp64=8,
    rt_ssfx_bloom_tmp4_2=9,rt_ssfx_bloom_tmp8_2=10,rt_ssfx_bloom_tmp16_2=11,rt_ssfx_bloom_tmp32_2=12;
float viewportWidth,viewportHeight;
ref_rt target;
template<class T> void set_viewport_size(int,T width,T height){
    viewportWidth=float(width);
    viewportHeight=float(height);
}
void u_setrt(ref_rt rt,int,int,int){target=rt;}
namespace FVF { struct TL {
    float x,y,u,v;
    u32 color;
    void set(float a,float b,float,float,u32 c,float s,float t){x=a;y=b;color=c;u=s;v=t;}
}; }
struct Shader { int E[6]; u32 vb_stride=sizeof(FVF::TL); } geometry{}, bloom{{10,11}}, lensShader{{20,21,22}},
    down{{30,31,32,33,34,35}}, up{{40,41,42,43,44}};
Shader *g_combine=&geometry,*s_ssfx_bloom=&bloom,*s_ssfx_bloom_lens=&lensShader,
    *s_ssfx_bloom_downsample=&down,*s_ssfx_bloom_upsample=&up;
struct Draw { ref_rt target; int element; float width,height; };
bool discard;
struct Cache {
    struct Stream {
        FVF::TL vertices[72];
        u32 locks,generation,first;
        u32 DiscardID(){return generation;}
        void* Lock(int,u32,u32& offset){offset=4*++locks;return vertices+offset;}
        void Unlock(int,u32){}
    } Vertex;
    int draws,element;
    Draw sequence[16];
    void set_CullMode(int){}
    void set_Stencil(int){}
    void set_Element(int e){element=e;}
    template<class... T> void set_c(T...){}
    void set_Geometry(Shader*){}
    void Render(int,u32 offset,int,int,int,int){
        const auto& v=Vertex.vertices[offset+2];
        if(offset<Vertex.first || v.u!=1 || v.v!=1 || v.color!=0 || v.x!=1919 || v.y!=1079)
            std::abort();
        if(draws>=16) std::abort();
        sequence[draws]={target,element,viewportWidth,viewportHeight};
        if(++draws==5 && discard){++Vertex.generation;Vertex.first=4*(Vertex.locks+1);}
    }
} RCache;
#include "ScreenQuad.h"
struct CRenderTarget { void phase_ssfx_bloom(); };
"""

MAIN = r"""
int main(){
    struct Pass { ref_rt target; int element; float scale; };
    const Pass build{rt_ssfx_bloom1,10,2};
    const Pass lensPasses[]={{rt_ssfx_bloom_tmp4,20,4},{rt_ssfx_bloom_tmp4_2,21,4},{rt_ssfx_bloom_lens,22,4}};
    const Pass bloomPasses[]={
        {rt_ssfx_bloom_tmp2,30,2},{rt_ssfx_bloom_tmp4,31,4},{rt_ssfx_bloom_tmp8,32,8},
        {rt_ssfx_bloom_tmp16,33,16},{rt_ssfx_bloom_tmp32,34,32},{rt_ssfx_bloom_tmp64,35,64},
        {rt_ssfx_bloom_tmp32_2,40,32},{rt_ssfx_bloom_tmp16_2,41,16},{rt_ssfx_bloom_tmp8_2,42,8},
        {rt_ssfx_bloom_tmp4_2,43,4},{rt_ssfx_bloom_tmp2,44,2},{rt_ssfx_bloom1,11,2}
    };
    for(bool lens : {false,true}) for(bool reset : {false,true}){
        discard=reset;
        ps_r2_mask_control.x=lens ? 1.f : 0.f;
        RCache={};
        viewportWidth=viewportHeight=0;
        target=0;
        CRenderTarget{}.phase_ssfx_bloom();
        if(RCache.draws!=(lens ? 16 : 13)) return 1;
        int index=0;
        const auto check=[&](const Pass& pass){
            const auto& draw=RCache.sequence[index++];
            return draw.target==pass.target && draw.element==pass.element &&
                draw.width==1919.f/pass.scale && draw.height==1079.f/pass.scale;
        };
        if(!check(build)) return 4;
        if(lens) for(const auto& pass : lensPasses) if(!check(pass)) return 5;
        for(const auto& pass : bloomPasses) if(!check(pass)) return 6;
        if(viewportWidth!=1919 || viewportHeight!=1079) return 7;
#ifdef RAYLINK_DX12
        if(RCache.Vertex.locks!=1u+unsigned(reset)) return 2;
#else
        if(RCache.Vertex.locks!=unsigned(RCache.draws)) return 3;
#endif
    }
}
"""
