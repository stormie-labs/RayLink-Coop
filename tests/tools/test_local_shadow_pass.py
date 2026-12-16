"""Exercise the opaque and volumetric parts of the real local shadow loop."""
import subprocess

from native_slice import ROOT, build, code, definition


def test_local_shadow_passes(work):
    render = ROOT / "engine/src/Layers/xrRender"
    shadows = render / "coop"
    loop = code(render, "void CRender::render_lights(")
    assert "coop_render::draw_local_shadow(L, ViewBase, Details, *Target, L_spot_s)" in loop
    draw = definition(shadows, "inline void draw_local_shadow(")
    prefix = ('#include "../RayLinkFsr/Scene.h"\nnamespace coop_render {\n'
              + definition(shadows, "inline void opaque_local_shadow(") + "\n"
              + definition(shadows, "inline void local_volume(") + "\n}\n"
              + "using coop_render::opaque_local_shadow;\n")
    projection = "RCache.set_xform_project(L->X.S.project);"
    begin = draw.index(projection) + len(projection)
    opaque = draw[begin:draw.index("L->X.S.transluent = FALSE;", begin)]
    volume = definition(loop, "if (L->flags.bVolumetric && RImplementation.o.advancedpp")
    unit = work / "shadow.cpp"
    unit.write_text(STUB + prefix + PROBE.replace("// OPAQUE", opaque).replace("// VOLUME", volume),
                    encoding="utf-8")
    for mode, flags in (("native", "/DUSE_DX11 /DRAYLINK_DX12"), ("dx11", "/DUSE_DX11"),
                        ("dx10", "/DUSE_DX10"), ("legacy", "")):
        exe = build(work, "cl /nologo /std:c++17 /EHsc /W4 /WX " + flags,
                    [unit], work / (mode + ".exe"), [render])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
#include <cassert>
#include <string>
using u32=unsigned;
struct Fmatrix {};
struct { unsigned dwWidth=1920, dwHeight=1080; } Device;
int dimensions=0, copies=0;
#ifdef RAYLINK_DX12
namespace RayLinkFsr {
unsigned SceneWidth(){++dimensions; return 1001;}
unsigned SceneHeight(){++dimensions; return 701;}
}
#endif
std::string calls;
struct Point { int x=9; void set(Point p){x=p.x;} };
struct CFrustum {
    CFrustum()=default;
    CFrustum(const CFrustum& other):visible(other.visible){++copies;}
    bool testSphere(Point& p,float r,u32& mask) const {
        assert(p.x==9 && r==6 && mask==255);
        mask=0; calls+='f'; return visible;
    }
    bool visible=true;
} ViewBase;
#ifdef RAYLINK_DX12
#define PROF_EVENT(name)
namespace R_dsgraph { using RenderQueueArray=int; }
#include "QueueDraw.h"
#endif
struct light {
    struct {
#ifdef RAYLINK_DX12
        struct { int mapStaticPasses=0; } RGraph;
#else
        void r_dsgraph_render_static(int i,bool clear){assert(!i && !clear);calls+='s';}
#endif
        void r_dsgraph_render_dynamic(int i,bool clear){assert(!i && clear);calls+='d';}
    } GMLight;
    Point position;
    float range=10;
    struct {float distance=20;} vis;
    struct {bool bShadow=true,bVolumetric=true;} flags;
} lamp;
#ifdef RAYLINK_DX12
void R_dsgraph::DrawQueues(int& q,u32 i,bool clear,bool stat,ShadowMode mode,dx12::QueueSort* pending){
    assert(&q==&lamp.GMLight.RGraph.mapStaticPasses && !i && !clear && stat && mode==ShadowMode::Local && !pending);
    calls+='s';
}
#endif
struct CDetailManager {
    bool dtFS=true;
    float fade_distance=0;
    Point light_position{0};
    void hw_Render(light* l){
        assert(l==&lamp && fade_distance==-1 && light_position.x==9); calls+='g';
    }
} grass;
CDetailManager* Details=&grass;
struct {float x=3,z=20;} ps_ssfx_grass_shadows;
enum {rsGrassShadow,R2FLAG_VOLUMETRIC_LIGHTS};
struct {
    bool enabled=true;
    bool test(int i){assert(i==rsGrassShadow);return enabled;}
    bool is(int i){assert(i==R2FLAG_VOLUMETRIC_LIGHTS);return enabled;}
} psDeviceFlags2,ps_r2_ls_flags;
struct {struct {bool advancedpp,ssfx_volumetric; u32 volsize:16;} o;} RImplementation{{true,false,2}};
int ps_pfx_volumetric_mode=1;
struct {int pContext=7;} HW;
struct CRenderTarget {
    void accum_volumetric_lv(light* l){assert(l==&lamp);calls+='l';}
    void accum_volumetric(light* l){assert(l==&lamp);calls+='v';}
#ifdef USE_DX11
    void set_viewport_size(int ctx,float w,float h){
#ifdef RAYLINK_DX12
        const float width=1001,height=701;
#else
        const float width=1920,height=1080;
#endif
        assert(ctx==7);
        if(calls.empty() || calls.back()==']'){assert(w==width/2 && h==height/2);calls+='[';}
        else {assert(w==width && h==height);calls+=']';}
    }
#endif
} output;
CRenderTarget* Target=&output;
"""

PROBE = r"""
void shadows(light* L,bool decorative_light){
    const CFrustum& view=ViewBase;
    CDetailManager* details=Details;
// OPAQUE
}
void volume(light* L){
// VOLUME
}
int main(){
    auto check=[](const char* expected,bool decorative=false){
        calls.clear(); shadows(&lamp,decorative); assert(calls==expected);
    };
    check("sdfg");
    check("sdf",true);
    lamp.flags.bShadow=false;check("sdf");lamp.flags.bShadow=true;
    ViewBase.visible=false;check("sdf");ViewBase.visible=true;
    lamp.vis.distance=21;check("sd");lamp.vis.distance=20;
    ps_ssfx_grass_shadows.x=2;check("sd");ps_ssfx_grass_shadows.x=3;
    psDeviceFlags2.enabled=false;check("sd");psDeviceFlags2.enabled=true;
    grass.dtFS=false;check("sd");Details=nullptr;check("sd");
    calls.clear();
    volume(&lamp);
    ps_pfx_volumetric_mode=0;volume(&lamp);
    assert(calls=="lv");
    const int unscaledReads=dimensions;
    calls.clear();RImplementation.o.ssfx_volumetric=true;
    volume(&lamp);ps_pfx_volumetric_mode=1;volume(&lamp);
#ifdef USE_DX11
    assert(calls=="[v][l]");
#else
    assert(calls=="vl");
#endif
    calls.clear();
    lamp.flags.bVolumetric=false;volume(&lamp);lamp.flags.bVolumetric=true;
    RImplementation.o.advancedpp=false;volume(&lamp);RImplementation.o.advancedpp=true;
    ps_r2_ls_flags.enabled=false;volume(&lamp);
    assert(calls.empty());
    assert(copies==0 && unscaledReads==0);
#ifdef RAYLINK_DX12
    assert(dimensions==4);
#endif
}
"""
