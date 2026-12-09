"""Run the contact shadow chain with a recording backend at an odd scene size."""
import re
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_local_contact_history_transfers():
    source = ROOT / "engine/src/Layers/xrRender/rendertarget_phase_blur.cpp"
    phase = definition(source, "void CRenderTarget::phase_ssfx_sss_ext(light_Package& LP)")
    phase = re.sub(r"//[^\n]*|/\*.*?\*/", "", phase, flags=re.DOTALL)
    # Check the render/copy sequence in the full function without mocking light selection.
    statements = re.findall(r"(?:u_setrt|RCache\.(?:set_Element|Render)|HW\.pContext->CopyResource)\([^;]+;", phase)
    bind = "u_setrt(rt_ssfx_sss_tmp, nullptr, nullptr, nullptr);"
    draw = "RCache.Render(D3DPT_TRIANGLELIST, quad.Upload(), 0, 4, 0, 2);"
    expected = [
        bind,
        "RCache.set_Element(s_ssfx_sss_ext->E[0]);",
        draw,
        "HW.pContext->CopyResource(rt_ssfx_sss_ext->pTexture->surface_borrow(), "
        "rt_ssfx_sss_tmp->pTexture->surface_borrow());",
        bind,
        "RCache.set_Element(s_ssfx_sss_ext->E[1]);",
        draw,
        "HW.pContext->CopyResource(rt_ssfx_sss_ext2->pTexture->surface_borrow(), "
        "rt_ssfx_sss_tmp->pTexture->surface_borrow());",
        bind,
        "RCache.set_Element(s_ssfx_sss_ext->E[2]);",
        draw,
    ]
    assert [re.sub(r"\s+", "", statement) for statement in statements] == [
        re.sub(r"\s+", "", statement) for statement in expected
    ]


def test_contact_history():
    render = ROOT / "engine/src/Layers/xrRender"
    phase = definition(render / "rendertarget_phase_blur.cpp", "void CRenderTarget::phase_ssfx_sss()")
    with scratch("contact") as work:
        unit = work / "contact.cpp"
        unit.write_text(STUB + phase + MAIN, encoding="utf-8")
        for native in (True, False):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
            if native:
                flags += " /DRAYLINK_DX12"
            exe = build(work, flags, [unit], work / ("native.exe" if native else "legacy.exe"), [render])
            subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
#include <cstdlib>
#include <cstring>
using u32 = unsigned;
constexpr int FALSE=0, CULL_NONE=0, D3DPT_TRIANGLELIST=0;
constexpr int ps_ssfx_sss=0;
constexpr float EPS_S=0.001f;
u32 color_rgba(int,int,int,int){return 0xffffffffu;}
namespace RayLinkFsr { int SceneWidth(){return 1919;} int SceneHeight(){return 1079;} }
struct Fvector2 { float x,y; void set(float a,float b){x=a;y=b;} };
namespace FVF { struct TL {
    float x,y,u,v;
    void set(float a,float b,float,float,u32 color,float c,float d){
        if(color!=0xffffffffu) std::exit(10);
        x=a;y=b;u=c;v=d;
    }
}; }
struct Resource {
    Resource* pTexture=this;
    Resource* surface_borrow(){return this;}
    int value=0;
    u32 vb_stride=sizeof(FVF::TL);
    int E[3]={0,1,2};
} data[6], *rt_ssfx=data,*rt_ssfx_temp=data+1,*rt_ssfx_temp2=data+2,*rt_ssfx_sss=data+3,
  *g_combine=data+4,*s_ssfx_sss=data+5,*bound_target;
int draws,copies,element;
void u_setrt(Resource* t,void*,void*,void*){bound_target=t;}
struct Context {
    Context* pContext=this;
    void CopyResource(Resource* dst,Resource* src){++copies;dst->value=src->value;}
} HW;
struct Backend {
    struct Stream {
        FVF::TL v[4]{};
        unsigned locks=0;
        unsigned DiscardID() const{return 0;}
        void* Lock(unsigned n,unsigned stride,unsigned& base){
            if(n!=4 || stride!=sizeof(FVF::TL)) std::exit(11);
            base=++locks;return v;
        }
        void Unlock(unsigned,unsigned){}
    } Vertex;
    void set_CullMode(int){}
    void set_Stencil(int){}
    void set_Element(int e){element=e;}
    unsigned constants=0;
    void set_c(const char* name,int value){
        const char* names[]={"m_current","m_previous","ssfx_sss"};
        const int values[]={41,42,ps_ssfx_sss};
        if(element || constants>=3 || std::strcmp(name,names[constants]) ||
           value!=values[constants]) std::exit(16);
        ++constants;
    }
    void set_c(const char* name,int x,int y,int z,int w){
        if(!element || constants || std::strcmp(name,"blur_setup") ||
           x!=(element==2) || y!=(element==1) || z!=(element==2?2:0) || w) std::exit(17);
        ++constants;
    }
    void set_Geometry(Resource*){}
    void Render(int,unsigned base,int,int,int,int){
        if(constants!=(element?1u:3u)) std::exit(18);
        constants=0;
        if(base!=Vertex.locks || element!=draws%3) std::exit(12);
        if(Vertex.v[2].x!=1919 || Vertex.v[2].y!=1079 || Vertex.v[2].u!=1 || Vertex.v[2].v!=1) std::exit(13);
        Resource* src=element==0 ? rt_ssfx_sss : element==1 ? rt_ssfx : rt_ssfx_temp;
        if(src==bound_target || src->value!=draws) std::exit(14);
        bound_target->value=++draws;
    }
} RCache;
#include "ScreenQuad.h"
namespace RayLinkFsr {
    int bound=0;
    void BindContactHistory(int&,unsigned group){if(group || element) std::exit(15); ++bound;}
}
using ref_rt=Resource*;
using ref_geom=Resource*;
using ref_shader=Resource*;
struct CRenderTarget {
    struct { int contactHistory=0; } lighting;
    int Matrix_current=41,Matrix_previous=42;
    ref_rt rt_ssfx=::rt_ssfx,rt_ssfx_temp=::rt_ssfx_temp,rt_ssfx_temp2=::rt_ssfx_temp2,rt_ssfx_sss=::rt_ssfx_sss;
    void u_setrt(Resource* t,void* a,void* b,void* c){::u_setrt(t,a,b,c);}
    void phase_ssfx_sss();
};
#include "coop/contact_blur.h"
"""
MAIN = r"""
int main(){
    CRenderTarget renderer;
    renderer.phase_ssfx_sss();
    renderer.phase_ssfx_sss();
    if(draws!=6 || rt_ssfx_sss->value!=6) return 1;
#ifdef RAYLINK_DX12
    if(RayLinkFsr::bound!=2 || copies!=0 || RCache.Vertex.locks!=2 || rt_ssfx_temp2->value!=0) return 2;
#else
    if(RayLinkFsr::bound!=0 || copies!=2 || RCache.Vertex.locks!=6) return 3;
#endif
}
"""
