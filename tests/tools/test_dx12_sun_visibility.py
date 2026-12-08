"""Sun workers may classify bounds only. Owner visits must match the serial graph."""
import os
import subprocess

from native_slice import ROOT, build, declaration, definition, scratch
from visibility_probe import compile_probe


def test_sun_capture_preserves_order_and_flags():
    with scratch("sun-visibility") as work:
        exe = compile_probe(work)
        for workers, verify in [("", ""), ("4", ""), ("1", ""), ("2", ""), ("3", ""), ("2", "1")]:
            env = dict(os.environ, RAYLINK_DX12_STATIC_WORKERS="3",
                       RAYLINK_DX12_SUN_WORKERS=workers, RAYLINK_DX12_STATIC_VERIFY=verify)
            mode = "verify" if verify else "apply" if workers in ("1", "2", "3") else "off"
            subprocess.run([exe, "sun-" + mode], check=True, cwd=work, env=env, timeout=30)


def test_camera_rays_are_rebuilt_once_per_view_before_serial_cascades():
    render = ROOT / "engine/src/Layers/xrRender"
    source = render / "R_sun.cpp"
    code = r"""
#include "SunWork.h"
#include <cassert>
#include <cmath>
#include <vector>
using u32 = unsigned;
template<class T> using xr_vector = std::vector<T>;
struct Fvector3 {
    float x,y,z;
    void sub(Fvector3 b) { x-=b.x; y-=b.y; z-=b.z; }
    void normalize() { float n=std::sqrt(x*x+y*y+z*z); x/=n; y/=n; z/=n; }
};
struct Fvector4 { float x,y,z,w; };
struct Fmatrix {
    float _11=1,_12=0,_13=0,_14=0,_21=0,_22=1,_23=0,_24=0;
    float _31=0,_32=0,_33=1,_34=0,_41=0,_42=0,_43=0,_44=1;
    void mul(const Fmatrix& projection, const Fmatrix& view) {
        _11=projection._11*view._11;
        _41=projection._11*view._41+projection._41;
    }
};
using D3DXMATRIX = Fmatrix;
int inverses=0;
void D3DXMatrixInverse(Fmatrix* out, void*, Fmatrix* in) {
    ++inverses; out->_11=1/in->_11; out->_41=-in->_41/in->_11;
}
namespace FPU { void m64r() {} void m24r() {} }
struct { Fmatrix mProject,mView; } Device;
#define PROF_EVENT(name)
namespace sun {
""" + definition(render / "r_sun_cascades.h", "struct ray") + r""";
struct cascade { bool reset_chain=false; xr_vector<ray> rays; };
}
struct Targets { bool shafts=false; bool need_to_render_sunshafts() { return shafts; } };
struct CRender {
    Targets targets;
    Targets* Target=&targets;
    xr_vector<sun::cascade> m_sun_cascades{3};
    unsigned submitted=0;
    void render_sun_cascades();
    void render_sun_cascade(unsigned i) { assert(i==submitted); ++submitted; }
};
static void prepare_sun_cascade(CRender& render, unsigned i) {
    assert(i==render.submitted);
    assert(render.m_sun_cascades.back().reset_chain==render.Target->shafts);
    const auto& rays=render.m_sun_cascades.front().rays;
    assert(rays.size()==4);
    // Scale after translation. Reversing the matrix product changes every origin.
    const Fvector3 nearFace[]={{-1,-1,0},{-1,1,0},{1,1,0},{1,-1,0}};
    const float k=1/std::sqrt(6.f);
    const Fvector3 expected[]={{0,0,1},{k,-2*k,k},{0,0,1},{-k,2*k,k}};
    for(unsigned j=0;j<4;++j) {
        const auto p=rays[j].P;
        assert(p.x==(nearFace[j].x-Device.mProject._41)/2-Device.mView._41);
        assert(p.y==nearFace[j].y && p.z==nearFace[j].z);
        const auto d=rays[j].D;
        assert(d.x==expected[j].x && d.y==expected[j].y && d.z==expected[j].z);
    }
}
""" + "\n".join((
        declaration(source, "static Fvector3 corners"),
        declaration(source, "static int facetable"),
        definition(source, "Fvector3 wform("),
        "namespace sun {" + definition(render / "SunView.h", "inline void prepare_sun_rays(") + "}",
        definition(source, "void CRender::render_sun_cascades()"),
    )) + r"""
int main() {
    CRender render;
    render.m_sun_cascades.front().reset_chain=true;
    for(int view=0;view<4;++view) {
        Device.mView._41=float(view*2+1);
        Device.mProject._11=2;
        Device.mProject._41=float(view%2);
        render.Target->shafts=view%2!=0;
        render.submitted=0;
        render.render_sun_cascades();
        assert(render.submitted==3 && inverses==view+1);
        assert(!render.m_sun_cascades.back().reset_chain);
    }
}
"""
    with scratch("sun-view") as work:
        unit = work / "rays.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /O2 /W4 /WX", [unit], work / "rays.exe",
                    [render.parent / "xrRenderDX12"])
        subprocess.run([exe], cwd=work, check=True, timeout=15)
