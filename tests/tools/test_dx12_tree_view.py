"""A depth-only tree still writes its world transform but needs no view product."""
import subprocess

from native_slice import ROOT, build, definition, scratch

RENDER = ROOT / "engine/src/Layers/xrRender"


def tree_transforms(source):
    draw = definition(source, "void FTreeVisual::Render(float LOD)")
    end = "RCache.tree.set_m_xform(xform);"
    return draw[draw.index("// setup constants"):draw.index(end) + len(end)]


def test_tree_view_follows_the_current_shader():
    backend = RENDER / "R_Backend_tree.cpp"
    unit = (PROBE.replace("// MUL", definition(ROOT / "engine/src/xrCore/_matrix.h", "ICF SelfRef mul_43("))
            .replace("// VIEW", definition(backend, "void R_tree::set_m_xform_v("))
            .replace("// WORLD", definition(backend, "void R_tree::set_m_xform("))
            .replace("// DRAW", tree_transforms(RENDER / "FTreeVisual.cpp")))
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
    void set_m_xform_v(Fmatrix&);
    void set_m_xform(Fmatrix&);
};
struct {
    R_tree tree;
    Fmatrix view{};
    unsigned reads{};
    const Fmatrix& get_xform_view(){++reads;return view;}
    void set_c(Slot* slot,const Fmatrix& matrix){slot->value=matrix;++slot->writes;}
} RCache;
// VIEW
// WORLD
float ps_r__Tree_SBC=1;
void draw(Fmatrix& xform) {
    // DRAW
    (void)s;
}
int main(){
    Slot world,view[2];
    RCache.tree.c_m_xform=&world;
    for(unsigned i=0;i<64;++i){
        Fmatrix xform;
        for(unsigned j=0;j<4;++j) for(unsigned k=0;k<4;++k){
            xform.m[j][k]=float(1+i+j*4+k)/7;
            RCache.view.m[j][k]=float(3*i+j+5*k)/11;
        }
        Slot& slot=view[(i/2)%2];
        RCache.tree.c_m_xform_v=i%2 ? &slot : nullptr;
        const unsigned before=view[0].writes+view[1].writes;
        RCache.reads=0;
        draw(xform);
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
