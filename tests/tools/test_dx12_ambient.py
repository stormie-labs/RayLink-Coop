"""Exercise both ambient passes against a recording vertex stream."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_ambient_quad_uploads():
    source = ROOT / "engine/src/Layers/xrRenderPC_R4/r4_rendertarget_phase_ssao.cpp"
    phases = "\n".join(definition(source, f"void CRenderTarget::phase_ssfx_{name}()")
                       for name in ("ao", "il"))
    with scratch("ambient") as work:
        unit = work / "ambient.cpp"
        unit.write_text(STUB + '#include "ScreenQuad.h"\n' + phases + MAIN, encoding="utf-8")
        for native in (False, True):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
            if native:
                flags += " /DRAYLINK_DX12"
            exe = build(work, flags, [unit], work / ("native.exe" if native else "legacy.exe"), [ROOT / "engine/src/Layers/xrRender"])
            subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
#include <algorithm>
#include <cstdlib>
#define PIX_EVENT(...)
constexpr bool FALSE=false;
using u32 = unsigned;
constexpr int CULL_NONE=0, D3DPT_TRIANGLELIST=0, Matrix_current=0, Matrix_previous=0;
constexpr float EPS_S=0.001f;
u32 color_rgba(int,int,int,int){return 0;}
namespace RayLinkFsr { int SceneWidth(){return 1919;} int SceneHeight(){return 1079;} }
struct Fvector2 { float x,y; void set(float a,float b){x=a;y=b;} } ps_ssfx_ao,ps_ssfx_il;
namespace FVF { struct TL {
    float x,y,u,v;
    void set(float a,float b,float,float,u32,float c,float d){x=a;y=b;u=c;v=d;}
}; }
struct Resource {
    Resource* pTexture=this;
    Resource* surface_borrow(){return this;}
    u32 vb_stride=sizeof(FVF::TL);
    int E[6]={0,1,2,3,4,5};
} resources[7], *rt_ssfx_temp=resources,*rt_ssfx_temp2=resources+1,*rt_ssfx_temp3=resources+2,
  *rt_ssfx_ao=resources+3,*rt_ssfx_il=resources+4,*g_combine=resources+5,*s_ssfx_ao=resources+6;
int draws,copies,element;
bool ao,discard;
Resource* target;
void u_setrt(Resource* t,int,int,int){target=t;}
struct Context {
    Context* pContext=this;
    void CopyResource(Resource* dst,Resource* src){
        if(draws!=1 || dst!=(ao?rt_ssfx_ao:rt_ssfx_il) || src!=target) std::abort();
        ++copies;
    }
} HW;
void set_viewport_size(Context*,float,float){}
struct Cache {
    struct Stream {
        FVF::TL vertices[32];
        u32 locks,generation,first;
        u32 DiscardID(){return generation;}
        void* Lock(int,u32,u32& offset){offset=4*++locks;return vertices+offset;}
        void Unlock(int,u32){}
    } Vertex;
    void set_CullMode(int){}
    void set_Stencil(bool){}
    void set_Element(int e){element=e;}
    template<class... T> void set_c(T...){}
    void set_Geometry(Resource*){}
    void Render(int,u32 offset,int,int,int,int){
        const auto* v=Vertex.vertices+offset;
        const float uv=ao && draws ? 1.f : 1.f/ps_ssfx_ao.x;
        if(offset<Vertex.first || v[2].u!=uv || v[2].v!=uv || v[2].x!=1919 || v[2].y!=1079 ||
           element!=(ao?0:3)+(draws?1+(draws-1)%2:0) ||
           target!=(draws%2?rt_ssfx_temp3:(ao?rt_ssfx_temp:rt_ssfx_temp2))) std::abort();
        if(++draws==3 && discard){++Vertex.generation;Vertex.first=4*(Vertex.locks+1);}
    }
} RCache;
struct CRenderTarget { void phase_ssfx_ao(); void phase_ssfx_il(); };
"""

MAIN = r"""
int main(){
    CRenderTarget renderer;
    for(float scale : {1.f,2.5f,8.f}) for(bool a : {false,true}) for(bool reset : {false,true}){
        ao=a; discard=reset; draws=copies=0; RCache={};
        ps_ssfx_ao.x=ps_ssfx_il.x=scale;
        if(ao) renderer.phase_ssfx_ao(); else renderer.phase_ssfx_il();
        if(draws!=5 || copies!=1) return 1;
#ifdef RAYLINK_DX12
        if(RCache.Vertex.locks!=1u+unsigned(ao && scale!=1.f)+unsigned(reset)) return 2;
#else
        if(RCache.Vertex.locks!=5) return 3;
#endif
    }
}
"""
