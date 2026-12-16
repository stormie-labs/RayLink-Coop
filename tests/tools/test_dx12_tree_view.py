"""Tree constants follow the bound slots, including depth-only draws and shader switches."""
import subprocess

from native_slice import ROOT, build, definition, scratch

RENDER = ROOT / "engine/src/Layers/xrRender"


def tree_transforms(source):
    draw = definition(source, "void FTreeVisual::Render(float LOD)")
    end = "RCache.tree.set_m_xform(xform);"
    return draw[draw.index("// setup constants"):draw.index(end) + len(end)]


def tree_lighting(source):
    draw = definition(source, "void FTreeVisual::Render(float LOD)")
    start = draw.index("#if RENDER!=R_R1", draw.index("RCache.set_c(c_prev_wind"))
    return draw[start:draw.index(";", draw.index("RCache.tree.set_c_sun(", start)) + 1]


def test_tree_view_follows_the_current_shader():
    lens = ROOT / "engine/src/xrEngine/coop"
    bind = definition(lens, "template <class Cache, class Matrix>\nvoid bind_tree_view(")
    colors = "\n".join(definition(RENDER, "void R_tree::set_c_" + name + "(")
                       for name in ("scale", "bias", "sun"))
    unit = (PROBE.replace("// MUL", definition(ROOT / "engine/src/xrCore", "ICF SelfRef mul_43("))
            .replace("// VIEW", definition(RENDER, "void R_tree::set_m_xform_v("))
            .replace("// WORLD", definition(RENDER, "void R_tree::set_m_xform("))
            .replace("// COLORS", colors)
            .replace("// BIND", bind)
            .replace("// DRAW", tree_transforms(RENDER))
            .replace("// LIGHT", tree_lighting(RENDER)))
    with scratch("tree-view") as work:
        source = work / "tree.cpp"
        source.write_text(unit, encoding="utf-8")
        for mode, flags in (("native", "/DRENDER=4 /DRAYLINK_DX12"), ("r4", "/DRENDER=4"),
                            ("r3", "/DRENDER=3"), ("r2", "/DRENDER=2"), ("r1", "/DRENDER=1")):
            exe = build(work, "cl /nologo /std:c++17 /EHsc /O2 /W4 /WX " + flags,
                        [source], work / (mode + ".exe"))
            subprocess.run([exe], cwd=work, check=True, timeout=15)


PROBE = r"""
#include <cassert>
#include <cstring>
#include <type_traits>
#define R_R1 1
#define ICF inline
#define VERIFY assert
struct Fmatrix {
    using Self=Fmatrix;
    using SelfRef=Self&;
    float m[4][4];
    // MUL
};
struct Slot { Fmatrix value{}; unsigned writes{}; };
struct R_tree {
    Slot *c_m_xform_v{}, *c_m_xform{};
    Slot *c_c_scale{}, *c_c_bias{}, *c_c_sun{};
    void set_c_scale(float,float,float,float);
    void set_c_bias(float,float,float,float);
    void set_c_sun(float,float,float,float);
    void set_m_xform_v(Fmatrix&);
    void set_m_xform(Fmatrix&);
};
struct {
    R_tree tree;
    Fmatrix view{};
    unsigned reads{};
    const Fmatrix& get_xform_view(){++reads;return view;}
    void set_c(Slot* slot,const Fmatrix& matrix){slot->value=matrix;++slot->writes;}
    unsigned order{};
    void set_c(Slot* slot,float x,float y,float z,float w){
        const float rgba[]={x,y,z,w};
        std::memcpy(slot->value.m[0],rgba,sizeof(rgba));
        ++slot->writes;
        order=10*order+(slot==tree.c_c_scale ? 1u : slot==tree.c_c_bias ? 2u : 3u);
    }
} RCache;
// VIEW
// WORLD
// COLORS
namespace coop::lens_view {
// BIND
}
struct Color { struct { float x,y,z; } rgb; float hemi,sun; };
struct CEnvDescriptor { struct { float x,y,z; } ambient; } env{{.25f,-.5f,.75f}};
struct Game {
    CEnvDescriptor* CurrentEnv=&env;
    Game& Environment(){return *this;}
} game, *g_pGamePersistent=&game;
float ps_r__Tree_SBC=1;
void draw(Fmatrix& xform,const Color& c_scale,const Color& c_bias) {
    // DRAW
    // LIGHT
}
int main(){
    Slot world,view[2];
    RCache.tree.c_m_xform=&world;
    Slot colors[2][3]{};
    // Every ordered pair of view and lighting masks, rebinding even unchanged masks.
    for(unsigned i=0;i<512;++i){
        const unsigned mask=(i&1) ? (i/2)%16 : i/32;
        auto& slots=colors[i&1];
        RCache.tree.c_c_scale=mask&1 ? slots : nullptr;
        RCache.tree.c_c_bias=mask&2 ? slots+1 : nullptr;
        RCache.tree.c_c_sun=mask&4 ? slots+2 : nullptr;
        RCache.order=0;
        const float f=float(i+1)/13.f;
        const Color a{{f,-0.f,-f}, .37f, .29f};
        const Color b{{-f,f,.71f}, -0.f, -.81f};
        ps_r__Tree_SBC=(i%3 ? -.61f : .91f);
        const float factor=ps_r__Tree_SBC*(RENDER==R_R1 ? 1.f : 1.3333f);
        float expectedColors[][4]={{factor*f,factor*(-0.f),factor*(-f),factor*.37f},
                                   {factor*(-f),factor*f,factor*.71f,factor*(-0.f)},
                                   {factor*.29f,factor*(-.81f),0,0}};
#if RENDER==R_R1
        expectedColors[1][0]+=env.ambient.x;
        expectedColors[1][1]+=env.ambient.y;
        expectedColors[1][2]+=env.ambient.z;
#endif
        unsigned writes[]={slots[0].writes,slots[1].writes,slots[2].writes};
        Fmatrix xform;
        for(unsigned j=0;j<4;++j) for(unsigned k=0;k<4;++k){
            xform.m[j][k]=float(1+i+j*4+k)/7;
            RCache.view.m[j][k]=float(3*i+j+5*k)/11;
        }
        Slot& slot=view[i&1];
        RCache.tree.c_m_xform_v=mask&8 ? &slot : nullptr;
        const unsigned before=view[0].writes+view[1].writes;
        RCache.reads=0;
        draw(xform,a,b);
        unsigned order=0;
        for(unsigned j=0;j<3;++j){
            const bool active=(mask&(1u<<j))!=0;
            assert(slots[j].writes==writes[j]+unsigned(active));
            if(active){
                order=10*order+j+1;
                assert(!std::memcmp(slots[j].value.m[0],expectedColors[j],sizeof(expectedColors[j])));
            }
        }
        assert(RCache.order==order);
        assert(world.writes==i+1 && !std::memcmp(&world.value,&xform,sizeof(xform)));
        const bool needed=RENDER!=R_R1 && RCache.tree.c_m_xform_v;
        assert(RCache.reads==unsigned(needed));
        assert(view[0].writes+view[1].writes==before+unsigned(needed));
        if(needed){
            Fmatrix expected;
            expected.mul_43(RCache.view,xform);
            assert(!std::memcmp(&slot.value,&expected,sizeof(expected)));
        }
    }
}
"""
