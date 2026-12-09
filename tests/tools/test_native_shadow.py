"""Exercise the renderer's world-space shadow grid and camera reconstruction on the CPU."""
import subprocess
import unittest
from pathlib import Path

from native_slice import ROOT, build, declaration, definition, scratch


LAYERS = ROOT / "engine/src/Layers"


def run_slice(program):
    with scratch("sun") as work:
        cpp = work / "sun.cpp"
        cpp.write_text(program, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /O2 /DRAYLINK_DX12", [cpp], work / "sun.exe")
        subprocess.run([exe], check=True, timeout=30)


class SunShadows(unittest.TestCase):
    def test_cascade_rays_continue_inside_the_next_snapped_map(self):
        render = LAYERS / "xrRender"
        sun = render / "R_sun.cpp"
        support = render / "R_sun_support.h"
        plane = LAYERS.parent / "xrCore/_plane.h"
        methods = ("ICF SelfRef build(const _vector3<T>& v1", "ICF SelfRef build(const _vector3<T>& _p",
                   "ICF T classify(", "IC BOOL intersectRayDist(")
        model = "\n".join((
            "namespace sun {" + definition(render / "r_sun_cascades.h", "struct ray") + ";}",
            declaration(support, "const u32 LIGHT_CUBOIDSIDEPOLYS_COUNT"),
            declaration(support, "const u32 LIGHT_CUBOIDVERTICES_COUNT"),
            definition(support, "template <bool _debug>\nclass FixedConvexVolume") + ";",
            declaration(sun, "static Fvector3 corners"),
            declaration(sun, "static int facetable"),
            definition(LAYERS / "xrRenderDX12/SunGrid.h", "inline void snap_sun_cascade("),
        ))
        fixture = Path(__file__).with_name("test_native_shadow_chain.cpp").read_text(encoding="utf-8")
        run_slice(fixture.replace("// PLANE_METHODS", "\n".join(definition(plane, m) for m in methods))
                         .replace("// CASCADE_MODEL", model))

    def test_slow_pan_keeps_world_grid_and_caster_volume_together(self):
        snap = definition(LAYERS / "xrRenderDX12/SunGrid.h", "inline void snap_sun_cascade(")
        axis = definition(LAYERS / "xrRenderDX12/SunGrid.h", "struct CascadeAxisPhase")
        run_slice(r"""
#include <cmath>
struct Fvector {
    float x,y,z;
    void sub(const Fvector& v) { x-=v.x; y-=v.y; z-=v.z; }
};
struct Fmatrix {
    float xx,xy,yx,yy,_41,_42,_43;
    void transform_dir(Fvector& v) const {
        v = {xx*v.x + yx*v.y, xy*v.x + yy*v.y, v.z};
    }
};
""" + axis + ";\n" + snap + r"""
int main() {
    // At 500 m a tiny sun rotation moves the old world-origin grid by
    // fractions of a texel even when both camera and receiver are still.
    CascadeAxisPhase px{}, py{};
    const Fvector eye={500,-350,80};
    double firstX=0, firstY=0;
    for (int i=0; i<=400; ++i) {
        const float angle=0.3f+0.000003f*i;
        const float c=cosf(angle), s=sinf(angle);
        Fmatrix map={c/10,s/10,-s/10,c/10};
        const Fmatrix inverse={10*c,-10*s,10*s,10*c};
        const Fvector ax={map.xx,map.yx,0}, ay={map.xy,map.yy,0};
        const double x=px.update(ax,eye,4096), y=py.update(ay,eye,4096);
        Fvector shift={float(i%2 ? 3 : -3),1,0};
        map._41=-ax.x*(eye.x+shift.x)-ax.y*(eye.y+shift.y);
        map._42=-ay.x*(eye.x+shift.x)-ay.y*(eye.y+shift.y);
        snap_sun_cascade(map,inverse,shift,4096,x,y);
        const double u=(double(ax.x)*eye.x+double(ax.y)*eye.y+map._41)*2048;
        const double v=(double(ay.x)*eye.x+double(ay.y)*eye.y+map._42)*2048;
        if (!i) { firstX=u; firstY=v; }
        if (fabs(remainder(u-firstX,1.0))>.012 || fabs(remainder(v-firstY,1.0))>.012) return 5;
        // Moving the eye with unchanged axes must leave the world grid alone.
        if (px.update(ax,{501,-349,80},4096)!=x || py.update(ay,{501,-349,80},4096)!=y) return 6;
    }
    // Change only resolution or only orientation. Both invalidate the phase.
    auto reverse = px;
    const auto old = px.previous;
    if (px.phase == 0 || px.update(old,eye,2048)!=0) return 7;
    if (reverse.update({-old.x,-old.y,-old.z},eye,4096)!=0) return 8;
    // A rotated light, both pan directions, several resolutions and all cascade sizes.
    const float sizes[] = {20,40,160};
    const float dimensions[] = {1024,2048,4096};
    for (float size : sizes) for (float res : dimensions) for (int sign=-1; sign<=1; sign+=2) {
        const float s=2/size, half=res/2;
        const Fmatrix inverse={0.8f/s,-0.6f/s,0.6f/s,0.8f/s};
        float prevX=0, prevY=0;
        for (int i=-100; i<=100; ++i) {
            float x=sign*(4+i*0.0001f), y=-x;
            Fvector shift={sign*size*0.35f,sign*size*0.05f,0};
            Fmatrix map={0.8f*s,0.6f*s,-0.6f*s,0.8f*s};
            Fvector centre={x+shift.x,y+shift.y,0};
            map.transform_dir(centre);
            map._41=-centre.x; map._42=-centre.y; map._43=0.83f;
            snap_sun_cascade(map,inverse,shift,res);
            const float tx=map._41*half, ty=map._42*half;
            if (tx!=roundf(tx) || ty!=roundf(ty) || map._43!=0.83f) return 1;
            if (i>-100 && (fabsf(tx-prevX)>1 || fabsf(ty-prevY)>1)) return 2;
            prevX=tx; prevY=ty;
            // Keep the incoming edge covered. Both light-space shifts have the same sign.
            float dx=(map._41+centre.x)*half*sign, dy=(map._42+centre.y)*half*sign;
            if (dx<0 || dx>1 || dy<0 || dy>1) return 3;
            Fvector caster={x+shift.x,y+shift.y,shift.z};
            map.transform_dir(caster);
            if (fabsf(caster.x+map._41)>1e-6f || fabsf(caster.y+map._42)>1e-6f || caster.z) return 4;
        }
    }
}
""")

    def test_light_volumes_use_the_same_camera_projection_as_geometry(self):
        renderer = LAYERS / "xrRenderPC_R4"
        for name in ("accum_direct_cascade", "accum_direct_volumetric"):
            body = definition(renderer, "void CRenderTarget::" + name + "(")
            self.assertIn("RCache.set_xform_project(Device.mProject)", body)

    def test_stationary_receiver_survives_camera_jitter_and_scope_switch(self):
        scene = LAYERS / "RayLinkFsr/Scene.cpp"
        binder = definition(LAYERS / "xrRenderPC_R4", "static class cl_pos_decompress_params :")
        run_slice(r"""
#include <cmath>
#include <cstdio>
struct Fmatrix { float _11, _22, _31, _32, _34, _44; };
struct { Fmatrix mProject; float fFOV, fASPECT; } Device;
float deg2rad(float d) { return d * 0.01745329252f; }
struct R_constant {};
struct R_constant_setup { virtual void setup(R_constant*) = 0; };
struct {
    float x, y, dx, dy;
    void set_c(R_constant*, float a, float b, float c, float d) { x=a; y=b; dx=c; dy=d; }
} RCache;
namespace RayLinkFsr {
struct { unsigned width, height; } targets{1279, 719};
bool temporalScene, upscaleActive = true;
float jitterX, jitterY;
unsigned SceneWidth() { return targets.width; }
unsigned SceneHeight() { return targets.height; }
""" + definition(scene, "bool Temporal()") + definition(scene, "bool JitterProjection(") + """
}
""" + binder + r""" binder;
int main() {
    using namespace RayLinkFsr;
    Device.fFOV = 67.f;
    Device.fASPECT = float(targets.height) / targets.width;
    const float scale = 1.f / tanf(deg2rad(Device.fFOV / 2));
    Device.mProject = {scale * Device.fASPECT, scale, 0, 0, 1, 0};
    for (int frame=0; frame<32; ++frame) {
        temporalScene = frame % 3 != 0;
        jitterX = (frame % 7 - 3) / 7.f;
        jitterY = (frame % 5 - 2) / 5.f;
        Fmatrix camera = Device.mProject;
        if (JitterProjection(camera) != temporalScene) return 1;
        Fmatrix shadow = {0.1f, 0.1f, 0, 0, 0, 1};
        if (JitterProjection(shadow) || shadow._31 || shadow._32) return 2;
        static_cast<R_constant_setup&>(binder).setup(nullptr);
        constexpr float x=17, y=-9, depth=120;
        float px=(1 + x*camera._11/depth + camera._31)*targets.width/2;
        float py=(1 - y*camera._22/depth - camera._32)*targets.height/2;
        float dx=depth*(px*RCache.dx-RCache.x)-x;
        float dy=depth*(py*RCache.dy-RCache.y)-y;
        if (fabsf(dx)>0.00005f || fabsf(dy)>0.00005f) {
            printf("frame %d, receiver error in metres (%g, %g)\n", frame, dx, dy);
            return 3;
        }
    }
}
""")


if __name__ == "__main__":
    unittest.main()
