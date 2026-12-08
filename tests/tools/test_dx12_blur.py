"""Exercise the actual six blur draws, including a discard between paired draws."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_blur_pairs():
    render = ROOT / "engine/src/Layers/xrRender"
    phase = definition(render / "rendertarget_phase_blur.cpp", "void CRenderTarget::phase_blur()")
    with scratch("blur") as work:
        unit = work / "blur.cpp"
        unit.write_text(STUB + phase + MAIN, encoding="utf-8")
        for mode, defines in (("native", "/DUSE_DX11 /DRAYLINK_DX12"),
                              ("standard", "/DUSE_DX11"), ("offset", "")):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX " + defines
            exe = build(work, flags, [unit], work / (mode + ".exe"), [render])
            subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
#include <cstdlib>
#include <cstring>
using u32 = unsigned;
constexpr int FALSE=0, CULL_NONE=1, D3DPT_TRIANGLELIST=2;
constexpr float EPS_S=0.001f;
u32 color_rgba(int r,int g,int b,int a){if(r||g||b||a!=255) std::exit(1);return 123;}
namespace RayLinkFsr { unsigned SceneWidth(){return 1919;} unsigned SceneHeight(){return 1079;} }
struct Fvector2 {float x,y; void set(float a,float b){x=a;y=b;}};
namespace FVF {struct TL {
    float x,y,u,v;
    void set(float a,float b,float z,float w,u32 c,float s,float t){
        if(z!=EPS_S||w!=1||c!=123) std::exit(2);
        x=a;y=b;u=s;v=t;
    }
};}
struct Shader {int E[6]={0,1,2,3,4,5};} test_shader;
struct Geometry {u32 vb_stride=sizeof(FVF::TL);} geom;
using ref_geom=Geometry*;
using ref_shader=Shader*;
using ref_rt=int;
int draws=0,stage=0;
bool discard=false;
void step(int expected){if(stage++!=expected) std::exit(3);}
struct CRenderTarget {
    ref_shader s_blur=&test_shader;
    ref_geom g_combine=&geom;
    int rt_blur_h_2=0,rt_blur_2=1,rt_blur_h_4=2,rt_blur_4=3,rt_blur_h_8=4,rt_blur_8=5;
    int z[3]{}, *rt_blur_2_zb=z,*rt_blur_4_zb=z+1,*rt_blur_8_zb=z+2;
    void u_setrt(int t,int a,int b,int* depth){
        step(0);
        if(t!=draws||a||b) std::exit(4);
#if defined(USE_DX10) || defined(USE_DX11)
        if(depth) std::exit(5);
#else
        if(depth!=z+draws/2) std::exit(6);
#endif
    }
    void phase_blur();
};
float size(float full){return full/float(2<<(draws/2));}
struct Backend {
    struct Stream {
        FVF::TL v[4]{};
        unsigned locks=0,generation=0,written=0;
        unsigned DiscardID() const{return generation;}
        void* Lock(unsigned n,unsigned stride,unsigned& base){
            if(n!=4||stride!=sizeof(FVF::TL)) std::exit(7);
            base=++locks;return v;
        }
        void Unlock(unsigned,unsigned){written=generation;}
    } Vertex;
    void set_CullMode(int c){step(1);if(c!=CULL_NONE) std::exit(8);}
    void set_Stencil(int s){step(2);if(s) std::exit(9);}
    void set_Element(int e){step(3);if(e!=draws) std::exit(10);}
    void set_c(const char* name,double x,double y,float w,float h){
        step(4);
        if(std::strcmp(name,"blur_params")||x!=1-draws%2||y!=draws%2||
           w!=size(1919)||h!=size(1079)) std::exit(11);
    }
    void set_Geometry(ref_geom g){step(5);if(g!=&geom) std::exit(12);}
    void Render(int type,unsigned base,int start,int n,int first,int count){
        step(6);
        if(type!=D3DPT_TRIANGLELIST||start||n!=4||first||count!=2||
           base!=Vertex.locks||Vertex.written!=Vertex.generation) std::exit(13);
        for(int i=0;i<4;++i){
            auto v=Vertex.v[i];
            if(v.x!=(i>=2?size(1919):0)||v.y!=(i%2?0:size(1079))) std::exit(14);
#if defined(USE_DX10) || defined(USE_DX11)
            if(v.u!=(i>=2?1.f:0.f)||v.v!=(i%2?0.f:1.f)) std::exit(15);
#else
            if(v.u!=(i>=2?1919.5f:0.5f)/1919.f||v.v!=(i%2?0.5f:1079.5f)/1079.f) std::exit(16);
#endif
        }
        if(discard && draws==2) ++Vertex.generation;
        ++draws;stage=0;
    }
} RCache;
#include "coop/blur.h"
"""
MAIN = r"""
int main(){
    CRenderTarget renderer;
    for(int pass=0;pass<2;++pass){
        discard=pass==1;
        draws=0;
        unsigned before=RCache.Vertex.locks;
        renderer.phase_blur();
        if(draws!=6||stage) return 17;
#ifdef RAYLINK_DX12
        if(RCache.Vertex.locks-before!=(discard?4u:3u)) return 18;
#else
        if(RCache.Vertex.locks-before!=6) return 19;
#endif
    }
}
"""
