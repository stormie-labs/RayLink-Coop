"""Run the real batch emitter against reflected vector widths and recorded constants."""
import subprocess

from native_slice import ROOT, build, scratch


def test_draw():
    with scratch("canopy-draw") as work:
        unit = work / "draw.cpp"
        unit.write_text(PROBE, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /O2 /W4 /WX", [unit], work / "draw.exe",
                    [ROOT / "engine/src/Layers/xrRenderDX12"])
        subprocess.run([exe], cwd=work, check=True, timeout=30)


PROBE = r"""
#include <cassert>
#include <initializer_list>
#include <string>
#include "TreeShadowBatch.h"
enum { RC_float=1, RC_dest_vertex=2, RC_dest_vertex_cb_index_mask=0xf0, RC_3x4=34,
       RC_1x4=14, RC_1x2=12, D3DPT_TRIANGLELIST=3 };
struct R_constant { int type=RC_float, destination=RC_dest_vertex; struct { int cls=RC_1x4; } vs; };
R_constant world,viewSlot,scale,bias,sun,array;
struct Row { float x,y,z,w; void set(float a,float b,float c,float d){ *this={a,b,c,d}; } };
Row data[63]{};
unsigned capacity=63,draws=0,instances=0;
bool writable=true;
namespace dx12 {
struct GrassArray {
    explicit GrassArray(R_constant*) {}
    unsigned Count() const { return capacity; }
    Row* Map(unsigned n) const { assert(n<=capacity); return writable ? data : nullptr; }
};
void RecordCanopyDraw(unsigned n) { instances+=n; }
}
using shared_str=std::string;
struct Fmatrix {
    float _11{},_12{},_13{},_21{},_22{},_23{},_31{},_32{},_33{},_41{},_42{},_43{};
    void mul_43(int offset,const Fmatrix& m) { *this=m; _41+=float(offset); }
};
struct {
    struct { R_constant *c_m_xform=&world,*c_m_xform_v=&viewSlot,*c_c_scale=&scale,*c_c_bias=&bias,*c_c_sun=&sun; } tree;
    struct { bool c_LOD=false; } LOD;
    struct { struct { struct { void add(unsigned) {} } s_flora; } r; } stat;
    R_constant* get_c(const shared_str& name){ return name=="rl_canopy_rows" ? &array : nullptr; }
    int get_xform_view(){return 10;}
    void set_Geometry(int){}
    void Render(int,int,int,int,int,int,unsigned n){assert(n==2); ++draws;}
} RCache;
float ps_r__Tree_SBC=1.f;
struct FTreeVisual {
    struct Light { struct {float x=0,y=0,z=0;} rgb; float hemi=0,sun=0; } c_scale,c_bias;
    Fmatrix xform;
    void Render(float) {}
};
struct FTreeVisual_ST: FTreeVisual {
    int rm_geom=0,vBase=0,vCount=1,iBase=0,dwPrimitives=1;
    static bool RenderCanopy(FTreeVisual_ST* const*,unsigned);
};
#include "CanopyDraw.inl"
int main(){
    FTreeVisual_ST a,b;
    FTreeVisual_ST* trees[]={&a,&b};
    world.vs.cls=viewSlot.vs.cls=RC_3x4;
    sun.vs.cls=RC_1x2;
    b.xform._41=8;
    b.c_scale.hemi=1; b.c_bias.rgb.y=2; b.c_scale.sun=4; b.c_bias.sun=8;
    auto draw=[&]{return FTreeVisual_ST::RenderCanopy(trees,2);};
    if (!draw() || draws!=1 || instances!=2) return 11;
    assert(data[0].w==8 && data[3].w==18);
    assert(data[6].w==1.3333f && data[7].y==2*1.3333f);
    assert(data[8].x==4*1.3333f && data[8].y==8*1.3333f);
    sun.destination|=4;
    assert(!draw());
    sun.destination=RC_dest_vertex;
    RCache.LOD.c_LOD=true;
    assert(!draw());
    RCache.LOD.c_LOD=false;
    capacity=62;
    assert(!draw());
    capacity=63;
    writable=false;
    assert(!draw() && draws==1 && instances==2);
}
"""
