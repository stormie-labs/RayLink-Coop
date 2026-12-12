"""Only a valid far-depth hit may drain opaque queues or replace the light transform."""
import subprocess

import pytest

from native_slice import ROOT, build, definition, scratch

pytestmark = pytest.mark.native


def test_sun_depth_capture_and_restore_contract():
    source = ROOT / "engine/src/Layers/xrRenderDX12/SunShadowPass.h"
    stage = definition(source, "class ShadowPass")
    restore = definition(ROOT / "engine/src/Layers/xrRender/FarSun.h", "bool restore(Context&")
    with scratch("sun-pass") as work:
        unit = work / "pass.cpp"
        unit.write_text(STUB + restore + TARGET + stage + ";\n" + MAIN, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit], work / "pass.exe",
                    [ROOT / "engine/src/Layers/xrRender", ROOT / "engine/src/xrCoop"])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
#include <cassert>
#include <chrono>
#include <vector>
#include "coop_lens_rules.h"
using u32=unsigned;
namespace coop::lens_view {
bool on=false,asked=false,renderer=false;
bool drawing(){return on;}
bool frames_alternate(bool svp_active){return frames_alternate(svp_active,asked,renderer);}
}
namespace R_dsgraph { using RenderQueueArray=int; }
#include "QueueDraw.h"
constexpr bool FALSE=false;
constexpr int Fidentity=1, rsGrassShadow=1, ps_r_sun_quality=4;
namespace dx12::scene { struct Image { Image* Native(){return this;} }; }
using Image=dx12::scene::Image;
using Fmatrix=int;
bool validFarTransform(int v){return v!=0;}
bool FAILED(int v){return v<0;}
constexpr unsigned D3D11_ASYNC_GETDATA_DONOTFLUSH=1;
struct Context {
    bool refuse=false;
    int copies=0;
    int Status(){return 0;}
    int GetData(Image*,void*,int,unsigned){return 1;}
    int CopyResource(Image* dst,Image* src){
        assert(dst && src && dst!=src); ++copies; return refuse ? -1 : 0;
    }
};
namespace RayLinkFsr { int SceneWidth(){return 1919;} int SceneHeight(){return 1079;} }
struct { bool grass=false; bool test(int){return grass;} } psDeviceFlags2;
struct { float x=2; } ps_ssfx_grass_shadows;
struct {
    int dwFrame=123,vCameraPosition=1,vCameraDirection=2,vCameraTop=3,mProject=4,fFOV=5;
    struct { bool active=false,second=false;
        bool IsSVPActive(){return active;} bool IsSVPFrame(){return second;}
    } m_SecondViewport;
} Device;
struct { Context context,*pContext=&context; int m_pAdapter=0; } HW;
struct {
    struct { unsigned polys=1; } stat;
    int projection=0;
    void set_Stencil(bool v){assert(!v);}
    void set_xform_world(int v){assert(v==Fidentity);}
    void set_xform_view(int v){assert(v==Fidentity);}
    void set_xform_project(int v){projection=v;}
} RCache;
struct light { int direction=6; struct { struct { int combine=8; bool transluent=true; } D; } X; };
struct CDSGraphManager {
    struct Graph {
        int mapStaticPasses=1,mapDynamicPasses=2;
        template<bool Free> void clear_graph(int& queue,int priority){
            assert(!Free && !priority); queue=0;
        }
    } RGraph;
    std::vector<int> draws;
    void r_dsgraph_render_dynamic(int priority);
};
int* submitted=nullptr;
void R_dsgraph::DrawQueues(int& q,u32 priority,bool clear,bool stat,ShadowMode mode,dx12::QueueSort* pending){
    assert(!submitted && !priority && clear && stat && mode==ShadowMode::Sun && !pending);
    submitted=&q;
}
void CDSGraphManager::r_dsgraph_render_dynamic(int priority){
    assert(!priority && submitted==&RGraph.mapStaticPasses);
    submitted=nullptr;
    draws.push_back(RGraph.mapStaticPasses);
    draws.push_back(RGraph.mapDynamicPasses);
    RGraph.mapStaticPasses=RGraph.mapDynamicPasses=0;
}
struct cascade {
    int size=0,xform=8,cull_xform=8;
    bool reset_chain=true;
    std::vector<int> cull_planes{1};
    CDSGraphManager GMCascade;
};
struct FarSunView {
    bool enabled=false,shafts=false,minmax=false;
    int frame,position,direction,up,sun,projection,fov,width,height,nearSize,middleSize,farSize,resolution,quality;
    long long ms;
};
struct FarSun {
    struct Handle { Image* p=nullptr; Image* Get(){return p;} };
    Image cached;
    Handle source,depth{&cached},event{&cached};
    struct {
        FarSunView last{};
        bool observe(const FarSunView& v){last=v;return v.enabled;}
    } cadence;
    int frames=0,saves=0,failures=0,reused=0,lastUse=0,transform=0;
    bool ready=false,canSave=false;
"""

TARGET = r"""
    void save(Context&,Image* map,int,const FarSunView& v,int current){
        assert(map && v.enabled && canSave);
        source.p=map; transform=current; ready=true; ++saves;
    }
};
struct CRenderTarget {
    struct { FarSun farSun; } lighting;
    dx12::scene::Image image;
    struct Depth { dx12::scene::Image* pSurface; } depth{&image},*rt_smap_depth=&depth;
    bool use_minmax_sm_this_frame(){return true;}
};
struct CRender {
    CRenderTarget target,*Target=&target;
    std::vector<cascade> m_sun_cascades{3};
    bool pOutdoorSector=true;
    struct { bool HW_smap=true,Tshadows=false,sunfilter=false,noshadows=false; int smapsize=4096; } o;
};
"""
MAIN = r"""
int main() {
    CRender render;
    auto& cascades=render.m_sun_cascades;
    cascades[0].size=20; cascades[1].size=40; cascades[2].size=160;
    auto& far=cascades[2];
    auto& history=render.Target->lighting.farSun;
    light source;
    auto run=[&](unsigned i,bool opaque,bool forward,bool draws) {
        ShadowPass pass(*render.Target);
        if(pass.restore(render,i,source,opaque,forward)) return true;
        if(draws) ++RCache.stat.polys;
        pass.save(cascades[i]);
        return false;
    };
    assert(!run(0,true,false,true) && !run(1,true,false,true));
    assert(!history.frames && !history.saves);
    assert(!run(2,true,false,false) && !history.saves);
    assert(!run(2,true,false,true) && history.saves==1);
    const auto& v=history.cadence.last;
    assert(v.enabled && v.frame==123 && v.width==1919 && v.height==1079 && v.sun==6);
    assert(v.nearSize==20 && v.middleSize==40 && v.farSize==160 && v.shafts && v.minmax);
    assert(v.position==1 && v.direction==2 && v.up==3 && v.projection==4 && v.fov==5);
    assert(v.resolution==4096 && v.quality==4);

    assert(!run(2,false,false,true) && !run(2,true,true,true));
    Device.m_SecondViewport.active=true;
    assert(!run(2,true,false,true));
    Device.m_SecondViewport.active=false;
    Device.m_SecondViewport.second=true;
    assert(!run(2,true,false,true));
    Device.m_SecondViewport.second=false;
    psDeviceFlags2.grass=true;
    assert(!run(2,true,false,true));
    psDeviceFlags2.grass=false;
    far.cull_planes.clear();
    assert(!run(2,true,false,true));
    far.cull_planes.push_back(1);
    assert(history.frames==8 && history.saves==1);
    auto& graph=far.GMCascade;
    assert(graph.RGraph.mapStaticPasses==1 && graph.RGraph.mapDynamicPasses==2);
    ShadowPass::submit(graph);
    assert(graph.draws==std::vector<int>({1,2}) && far.xform==8 && source.X.D.transluent);
    far.xform=42;
    assert(!run(2,true,false,true));
    far.xform=far.cull_xform=9;
    graph.RGraph.mapStaticPasses=4;
    graph.RGraph.mapDynamicPasses=8;
    assert(run(2,true,false,false));
    assert(!graph.RGraph.mapStaticPasses && !graph.RGraph.mapDynamicPasses);
    assert(far.xform==42 && far.cull_xform==42 && source.X.D.combine==42);
    assert(!source.X.D.transluent && RCache.projection==42 && history.saves==2);
    assert(history.reused==1 && HW.context.copies==1);

    // Refit after the hit. The consumed snapshot cannot serve another frame.
    far.xform=far.cull_xform=17;
    assert(!run(2,true,false,true) && history.saves==3);
    far.xform=far.cull_xform=source.X.D.combine=RCache.projection=23;
    graph.RGraph.mapStaticPasses=16;
    graph.RGraph.mapDynamicPasses=32;
    HW.context.refuse=true;
    ShadowPass rejected(*render.Target);
    assert(!rejected.restore(render,2,source,true,false));
    assert(HW.context.copies==2 && history.failures==1 && history.reused==1);
    assert(far.xform==23 && far.cull_xform==23 && source.X.D.combine==23 && RCache.projection==23);
    assert(graph.RGraph.mapStaticPasses==16 && graph.RGraph.mapDynamicPasses==32);
    ShadowPass::submit(graph);
    assert(graph.draws==std::vector<int>({1,2,16,32}));
    assert(!history.ready && history.canSave);
    // Model a successful redraw and save in the rejected pass itself.
    ++RCache.stat.polys;
    HW.context.refuse=false;
    rejected.save(far);
    assert(history.ready && history.transform==23 && history.saves==4);
    far.xform=far.cull_xform=31;
    assert(run(2,true,false,false) && far.xform==23 && history.reused==2);

    // The lens pass leaves the main camera's far cascade alone: no restore, no cadence step, no save.
    const int frames=history.frames,saves=history.saves,copies=HW.context.copies;
    coop::lens_view::on=true;
    assert(!run(2,true,false,true));
    coop::lens_view::on=false;
    assert(history.frames==frames && history.saves==saves && HW.context.copies==copies);
    // A lens view drawn inside the frame keeps the frames continuous; the stock alternation still holds the cache.
    Device.m_SecondViewport.active=true;
    coop::lens_view::asked=coop::lens_view::renderer=true;
    { ShadowPass pass(*render.Target); pass.restore(render,2,source,true,false); }
    assert(history.frames==frames+1 && history.cadence.last.enabled);
    coop::lens_view::renderer=false;
    { ShadowPass pass(*render.Target); pass.restore(render,2,source,true,false); }
    assert(history.frames==frames+2 && !history.cadence.last.enabled);
}
"""


def test_shadow_map_submission_order_on_both_paths():
    source = ROOT / "engine/src/Layers/xrRender/SunShadowMap.h"
    functions = "\n".join(definition(source, "inline void " + name + "(")
                          for name in ("draw_translucent", "draw_shadow_map"))
    with scratch("sun-submit") as work:
        unit = work / "submit.cpp"
        unit.write_text(SUBMISSION + functions + SUBMISSION_CHECKS, encoding="utf-8")
        for native in (True, False):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
            if native:
                flags += " /DRAYLINK_DX12"
            exe = build(work, flags, [unit], work / ("native.exe" if native else "legacy.exe"),
                        [source.parents[1] / "xrRenderDX12"])
            subprocess.run([exe], cwd=work, check=True, timeout=15)


SUBMISSION = r"""
#include "SunWork.h"
#include <cassert>
#include <vector>
using u32=unsigned;
std::vector<int> events;
constexpr int SE_SUN_FAR=7, Fidentity=1, rsGrassShadow=2;
constexpr bool FALSE=false,TRUE=true;
struct { bool test(int){return true;} } psDeviceFlags2;
struct { float x=1,y=2; } ps_ssfx_grass_shadows;
constexpr float dm_fade=3;
struct light { struct { struct { int combine=0; bool transluent=true; } D; } X; };
struct CRenderTarget {
    void phase_smap_direct(light* l,int stage){assert(l->X.D.combine==11 && stage==7);events.push_back(1);}
    void phase_smap_direct_tsh(light* l,int stage){assert(l->X.D.transluent && stage==7);events.push_back(6);}
};
struct CDSGraphManager {
    struct {
        std::vector<int> mapStaticPasses[2][1],mapDynamicPasses[2][1];
        struct { std::vector<int> Sorted; } mapStaticSorted,mapDynamicSorted;
    } RGraph;
    void r_dsgraph_render_graph(unsigned priority){events.push_back(priority ? 7 : 4);}
    void r_dsgraph_render_sorted(){events.push_back(8);}
};
struct {
    void set_xform_world(int v){assert(v==1);events.push_back(2);}
    void set_xform_view(int v){assert(v==1);}
    void set_xform_project(int v){assert(v==11);events.push_back(3);}
} RCache;
struct cascade { int cull_xform=11; CDSGraphManager GMCascade; };
struct CRender {
    CRenderTarget target,*Target=&target;
    struct Grass { float fade_distance=0; void Render(){assert(fade_distance==18);events.push_back(5);} };
    Grass grass,*Details=&grass;
    cascade m_sun_cascades[3];
};
#ifdef RAYLINK_DX12
bool hit=false;
struct ShadowPass {
    explicit ShadowPass(CRenderTarget&) {}
    bool restore(CRender& r,unsigned i,light&,bool opaque,bool forward) {
        if(hit) r.m_sun_cascades[i].GMCascade.RGraph.mapStaticPasses[0][0].clear();
        events.push_back(10+int(opaque)+2*int(forward));return hit;
    }
    void save(const cascade&){events.push_back(9);}
    static void submit(CDSGraphManager&){events.push_back(4);}
};
#endif
"""
SUBMISSION_CHECKS = r"""
int main() {
#ifdef RAYLINK_DX12
    dx12::sun_work::Work trace;
    dx12::sun_work::Mark(&trace,true);
#endif
    CRender r;
    light source;
    auto& q=r.m_sun_cascades[1].GMCascade.RGraph;
    draw_shadow_map(r,1,source);
    assert(source.X.D.combine==11);
#ifdef RAYLINK_DX12
    assert(events==std::vector<int>({10}));
#else
    assert(events.empty());
#endif
    events.clear();
    q.mapDynamicPasses[0][0].push_back(1);
    draw_shadow_map(r,1,source);
    assert(!source.X.D.transluent);
#ifdef RAYLINK_DX12
    assert(events==std::vector<int>({11,1,2,3,4,5,9}));
    events.clear();
    hit=true;
    draw_shadow_map(r,1,source);
    assert(events==std::vector<int>({11}));
    hit=false;
#else
    assert(events==std::vector<int>({1,2,3,4,5}));
#endif
    events.clear();
    r.m_sun_cascades[2].GMCascade.RGraph.mapDynamicSorted.Sorted.push_back(1);
    draw_shadow_map(r,2,source);
    assert(source.X.D.transluent);
#ifdef RAYLINK_DX12
    assert(events==std::vector<int>({12,1,2,3,4,6,7,8,9}));
    assert(trace.cascades[2].map.calls==1 && trace.farRestores==0);
    assert(trace.cascades[1].dynamicPackets==2);
    auto& far=r.m_sun_cascades[2].GMCascade.RGraph;
    far.mapDynamicSorted.Sorted.clear();
    far.mapStaticPasses[0][0].resize(3);
    hit=true;
    draw_shadow_map(r,2,source);
    assert(trace.cascades[2].map.calls==2 && trace.farRestores==1);
    assert(trace.cascades[2].staticPackets==3 && trace.cascades[2].dynamicPackets==0);
    dx12::sun_work::Mark(&trace,false);
#else
    assert(events==std::vector<int>({1,2,3,4,6,7,8}));
#endif
}
"""


def test_caster_planes_follow_each_views_fitted_grid():
    layers = ROOT / "engine/src/Layers"
    fit = definition(layers / "xrRender/SunView.h", "template<bool Debug>")
    code = r"""
#include <cassert>
#include <vector>
struct Fvector {
    float x=0,y=0,z=0;
    void add(Fvector v){x+=v.x;y+=v.y;z+=v.z;}
    void sub(Fvector v){x-=v.x;y-=v.y;z-=v.z;}
};
struct Fmatrix {
    float _11=1,_21=0,_31=0,_12=0,_22=1,_32=0,_41=0,_42=0;
    void transform_dir(Fvector& v) const {v.x*=_11;v.y*=_22;}
    void build_camera_dir(Fvector p,Fvector,Fvector){_41=-p.x;_42=-p.y;}
    void mul(const Fmatrix& projection,const Fmatrix& view){
        *this=projection; _41=view._41*_11; _42=view._42*_22;
    }
};
#ifdef RAYLINK_DX12
#include "SunGrid.h"
struct {
    Fvector vCameraPosition;
    struct { bool second=false; bool IsSVPFrame() const {return second;} } m_SecondViewport;
} Device;
#endif
template<bool> struct FixedConvexVolume {
    struct { Fvector P,D; } light_ray;
    bool aligned=true;
    bool align_caster_model(Fvector& shift){shift={.21f,-.12f,0};return aligned;}
    void compute_caster_model_fixed(std::vector<Fvector>& planes,Fvector shift,float size,bool reset){
        assert(size==20 && reset); planes.push_back(shift);
    }
};
namespace sun {
struct cascade {
    Fmatrix cull_xform;
    std::vector<Fvector> cull_planes;
    float size=20;
    bool reset_chain=true;
#ifdef RAYLINK_DX12
    CascadeGrid grid;
#endif
};
""" + fit + r"""
}
static Fvector run(sun::cascade& c,float scale,bool aligned=true) {
    FixedConvexVolume<false> volume;
    volume.aligned=aligned;
    Fmatrix projection,inverse;
    projection._11=projection._22=scale;
    inverse._11=inverse._22=1/scale;
    auto shift=sun::fit_caster(c,volume,projection,Fvector{},inverse,1024);
    assert(c.cull_planes.size()==unsigned(aligned));
    if(aligned) {
        assert(c.cull_planes[0].x==shift.x && c.cull_planes[0].y==shift.y);
        assert(std::abs(c.cull_xform._41+shift.x*scale)<1e-6f);
        assert(std::abs(c.cull_xform._42+shift.y*scale)<1e-6f);
    }
    return shift;
}
int main() {
    sun::cascade c;
#ifdef RAYLINK_DX12
    sun::cascade isolated;
    Device.vCameraPosition={4.25f,3.75f,0};
    run(c,1); run(isolated,1);
    Device.m_SecondViewport.second=true;
    auto firstScope=run(c,.9f);
    sun::cascade fresh;
    auto expectedScope=run(fresh,.9f);
    assert(firstScope.x==expectedScope.x && firstScope.y==expectedScope.y);
    run(c,.95f);
    Device.m_SecondViewport.second=false;
    auto actual=run(c,.7f), expected=run(isolated,.7f);
    assert(actual.x==expected.x && actual.y==expected.y);
    c.grid={};
    auto reset=run(c,.7f);
    assert(reset.x!=actual.x || reset.y!=actual.y);
#else
    auto shift=run(c,1);
    assert(shift.x==.21f && shift.y==-.12f);
#endif
    run(c,1,false);
}
"""
    with scratch("sun-grid") as work:
        unit = work / "grid.cpp"
        unit.write_text("#include <cmath>\n" + code, encoding="utf-8")
        for native in (True, False):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
            if native:
                flags += " /DRAYLINK_DX12"
            exe = build(work, flags, [unit], work / ("native.exe" if native else "legacy.exe"),
                        [layers / "xrRenderDX12"])
            subprocess.run([exe], cwd=work, check=True, timeout=15)
