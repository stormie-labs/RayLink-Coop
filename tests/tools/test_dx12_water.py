"""Exercise water entering and leaving the view, including the previous reflection."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_water_history():
    source = ROOT / "engine/src/Layers/xrRenderPC_R4/CombineStages.h"
    phase = definition(source, "inline void water(")
    with scratch("water") as work:
        unit = work / "water.cpp"
        unit.write_text(STUB + phase + MAIN, encoding="utf-8")
        for native in (True, False):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
            if native:
                flags += " /DRAYLINK_DX12"
            exe = build(work, flags, [unit], work / ("native.exe" if native else "legacy.exe"))
            subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
#include <cstdlib>
#include <vector>
using FLOAT=float;
enum class Pass { Water };
struct Timing { explicit Timing(Pass) {} };
namespace RayLinkFsr { int SceneWidth(){return 1919;} int SceneHeight(){return 1079;} }
struct { struct { bool second; bool IsSVPFrame(){return second;} } m_SecondViewport; } Device;
struct Surface {
    Surface *pTexture=this, *pRT=this;
    int value=77;
    Surface* surface_borrow(){return this;}
} a,b,c;
Surface* boundTarget;
float viewportWidth,viewportHeight;
int copies,blur,waves;
struct Context {
    Context* pContext=this;
    void ClearRenderTargetView(Surface* s,const float* color){
        if(color[0] || color[1] || color[2] || color[3]!=1) std::abort();
        s->value=0;
    }
    void CopyResource(Surface* dst,Surface* src){++copies;dst->value=src->value;}
} HW;
struct {
    struct { bool ssfx_water=true,dx10_msaa=false; } o;
    struct {
        struct { std::vector<int> mapWater; } RGraph;
        void r_dsgraph_render_water_ssr(){
            if(boundTarget!=&a || viewportWidth!=959.5f || viewportHeight!=539.5f) std::abort();
            if(!RGraph.mapWater.empty()) boundTarget->value=c.value+1;
        }
    } GMBase;
} RImplementation;
int Fidentity;
struct { void set_xform_world(int){} } RCache;
struct { float x=2; } ps_ssfx_water;
struct CRenderTarget {
    Surface *rt_ssfx_temp=&a,*rt_ssfx_temp2=&b,*rt_ssfx_water=&c;
    void u_setrt(Surface* dst,int,int,int){boundTarget=dst;}
    void set_viewport_size(Context*,float w,float h){viewportWidth=w;viewportHeight=h;}
    void phase_ssfx_water_blur(){
        if(viewportWidth!=1919 || viewportHeight!=1079 || c.value!=a.value || b.value) std::abort();
        ++blur;
    }
    void phase_ssfx_water_waves(){++waves;}
} renderer;
"""

MAIN = r"""
void run(){water(renderer);}
int main(){
    auto& water=RImplementation.GMBase.RGraph.mapWater;
    water.push_back(1);
    run();
    if(c.value!=78 || copies!=1) return 1;
    water.clear();
    Device.m_SecondViewport.second=true;
    run();
    if(c.value!=78) return 2;
    Device.m_SecondViewport.second=false;
    run();
    if(c.value!=0) return 3;
    water.push_back(1);
    run();
    if(c.value!=1 || blur!=3 || waves!=3) return 4;
#ifdef RAYLINK_DX12
    if(copies!=2) return 5;
#else
    if(copies!=3) return 6;
#endif
}
"""
