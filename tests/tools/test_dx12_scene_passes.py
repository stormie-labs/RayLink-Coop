"""Scene spans enclose the original draws and capture stages in order."""
import os
import subprocess

from native_slice import ROOT, build, definition, scratch

LAYERS = ROOT / "engine/src/Layers"
PASSES = LAYERS / "xrRenderDX12/ScenePasses.h"


def test_scene_pass_boundaries():
    render = definition(LAYERS / "xrRenderPC_R4/r4_R_render.cpp", "void CRender::Render()")
    previous = 0
    for name, operation in (("Opaque", "dx12::QueueSort::Render(GMBase)"),
                            ("Details", "GMBase.r_dsgraph_capture_hud()"),
                            ("Contact", "Target->phase_ssfx_sss()"),
                            ("LocalContact", "Target->phase_ssfx_sss_ext("),
                            ("Sun", "render_sun_cascades()")):
        start = render.index(f"RL_SCENE_PASS({name})", previous)
        previous = render.index(operation, start)
    lights = render.index("RL_SCENE_MARK(Lights, true)", previous)
    assert lights < render.index("render_lights(LP_pending)", lights) < render.index("RL_SCENE_MARK(Lights, false)")
    combine = render.index("RL_SCENE_MARK(Combine, true)")
    end = render.index("RL_SCENE_MARK(Combine, false)")
    assert combine < render.index("Target->phase_combine()") < end < render.index("RayLinkFsr::EndScene(true)")


def test_lights_scopes_follow_draws_in_both_bloom_and_blur_modes():
    render = definition(LAYERS / "xrRenderPC_R4/r4_R_render.cpp", "void CRender::Render()")
    start = render.rindex("{", 0, render.index("PIX_EVENT_C(DEFER_SELF_ILLUM"))
    end = render.index("phase = PHASE_NORMAL;", render.index("RL_SCENE_MARK(Lights, false)", start))
    unit = LIGHTS.replace("// SCOPE", definition(PASSES, "class ScopedPass") + ";")
    with scratch("lights") as work:
        source = work / "lights.cpp"
        source.write_text(unit.replace("// DRAWS", render[start:end]), encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [source], work / "lights.exe",
                    [PASSES.parent])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


LIGHTS = r"""
#include "Native/Frames.h"
#include <cassert>
#include <string>
std::string events;
namespace dx12 {
void MarkPass(native::Pass p, bool begin) {
    events += begin ? "+" : "-";
    events += native::pass_names[unsigned(p)];
}
}
namespace scene_pass {
// SCOPE
}
#define RL_SCENE_PASS(name) scene_pass::ScopedPass scope(dx12::native::Pass::name)
#define RL_SCENE_MARK(name, begin) dx12::MarkPass(dx12::native::Pass::name, begin)
#define PIX_EVENT_C(...) ((void)0)
#define set_Stencil(...) stencil()
#define set_CullMode(...) cull()
struct { struct { bool ssfx_bloom, ssfx_volumetric, dx10_msaa; } o; } RImplementation;
struct { int mProject, mView; } Device;
struct {
    void set_xform_project(int) {}
    void set_xform_view(int) {}
    void stencil() {}
    void cull() {}
    void set_ColorWriteEnable() {}
} RCache;
struct {
    void r_dsgraph_render_emissive(bool draw, bool hud = true) {
        events += hud ? (draw ? "full" : "base") : "bloom";
    }
} GMBase;
struct Surface { int pRT, pZRT; } rt;
struct {
    Surface *rt_ssfx_bloom_emissive = &rt, *rt_MSAADepth = &rt;
    void phase_accumulator() { events += "acc"; }
    void u_setrt(Surface*, int, int, int) { events += "bind"; }
    void phase_ssfx_volumetric_blur() { events += "blur"; }
} target, *Target = &target;
struct Context { void ClearRenderTargetView(int, FLOAT*) { events += "clear"; } } context;
struct { Context* pContext = &context; int pBaseZB; } HW;
enum { LP_normal, LP_pending };
void render_lights(int pass) { events += pass == LP_normal ? "normal" : "pending"; }
int main() {
    for (bool bloom : {false, true}) for (bool volume : {false, true}) {
        events.clear();
        RImplementation.o = {bloom, volume, false};
        // DRAWS
        std::string expected = "+lights+lights_emissiveacc";
        expected += bloom ? "baseclearbindbloom" : "full";
        expected += "-lights_emissive+lights_normalaccnormal-lights_normal+lights_pendingpending-lights_pending";
        if (volume) expected += "+lights_volumetric_blurblur-lights_volumetric_blur";
        assert(events == expected + "-lights");
    }
}
"""


def test_lens_has_its_own_gpu_pass_and_no_second_eviction():
    draw = definition(LAYERS / "xrRenderPC_R4/r4_R_render.cpp", "void CRender::Render()")
    start = draw.index("RL_SCENE_MARK(Lens, true)")
    end = draw.index("RL_SCENE_MARK(Lens, false)")
    assert draw.index("RayLinkFsr::BeginScene(true)") < start < draw.index("RL_SCENE_PASS(Opaque)")
    assert draw.index("RL_SCENE_MARK(Combine, false)") < end < draw.index("RayLinkFsr::EndScene(true)")
    mark = definition(LAYERS / "xrRenderDX12/Device.cpp", "void MarkPass(")
    assert mark.index("pass == native::Pass::Lens") < mark.index("else if (gpu->inLens)") < mark.index("trace::capture.Current()")
    render = definition(LAYERS / "xrRenderPC_R4/r4_R_render.cpp", "void CRender::Render()")
    assert render.index("!coop::lens_view::drawing() && ps_r__tex_evict_interval > 0") < render.index("EvictStalledTextures()")


def test_scope_and_capture_order():
    unit = PROBE.replace("// SCOPE", definition(PASSES, "class ScopedPass") + ";")
    unit = unit.replace("// CAPTURE", definition(PASSES, "inline void Capture("))
    with scratch("scene-pass") as work:
        source = work / "passes.cpp"
        source.write_text(unit, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [source], work / "pass.exe")
        subprocess.run([exe], cwd=work, check=True, timeout=15)


PROBE = r"""
#include <vector>
std::vector<int> trace;
namespace dx12 {
    namespace native { enum class Pass { Opaque = 1 }; }
    void MarkPass(native::Pass pass, bool begin) { trace.push_back(begin ? int(pass) : -int(pass)); }
}
enum { Portal=2, StaticView=3, DynamicView=4 };
struct Span {
    int id;
    explicit Span(int n) : id(n) { trace.push_back(n); }
    ~Span() { trace.push_back(-id); }
};
#define RL_FRAME_SPAN(name) Span span(name)
struct CSector {};
struct CFrustum {};
namespace coop::lens_view { inline void lens_dsgraph_built() {} }
struct { int vCameraPosition, mFullTransform; } Device;
struct CDSGraphManager {
    void traverse(CSector*, CFrustum&, int, int) { trace.push_back(20); }
    void r_dsgraph_capture_static() { trace.push_back(30); }
    void r_dsgraph_capture_dynamic() { trace.push_back(40); }
};
namespace scene_pass {
// SCOPE
// CAPTURE
}
int main() {
    CDSGraphManager graph;
    CFrustum view;
    try {
        scene_pass::ScopedPass span(dx12::native::Pass::Opaque);
        scene_pass::Capture(graph, nullptr, view);
        throw 1;
    } catch (int) {}
    return trace != std::vector<int>{1,2,20,-2,3,30,-3,4,40,-4,-1};
}
"""


def test_tree_pass_consumes_only_successful_batches():
    # test_dx12_packet exercises binding order and cursor advancement around this dispatch.
    with scratch("tree-pass") as work:
        unit = work / "trees.cpp"
        unit.write_text(TREES, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit], work / "trees.exe",
                    [LAYERS / "xrRenderDX12"])
        subprocess.run([exe], cwd=work, check=True, timeout=15, env=dict(os.environ, RAYLINK_DX12_CANOPY="1"))


TREES = r"""
#define NOMINMAX
#include <windows.h>
#include <cstdlib>
enum { MT_TREE_ST = 1 };
struct CRender { enum { PHASE_NORMAL, PHASE_SMAP }; int phase = PHASE_NORMAL; } RImplementation;
struct State { bool depth = true; bool WritesOnlyDepth() const { return depth; } };
struct Visual { int Type = MT_TREE_ST; };
bool acceptBatch = true;
#include "../xrRender/ShadowMode.h"
unsigned color, shadow, batches, singles;
namespace dx12 { void RecordTreeShadowDraw(unsigned n) { shadow += n; } }
struct R_constant {};
struct FTreeVisual_ST : Visual {
    struct { void* _get() const { return nullptr; } } rm_geom;
    int vBase{}, vCount{}, iBase{}, dwPrimitives{};
    static R_constant* ShadowRows() { static R_constant rows; return &rows; }
    static bool RenderCanopy(FTreeVisual_ST**, unsigned n) { if (acceptBatch) color += n; return acceptBatch; }
    void Render(float lod) { if (lod != 0.f) std::abort(); ++singles; }
    static bool RenderShadowBatch(FTreeVisual_ST**, unsigned n, R_constant*) {
        if (n != 3) std::abort();
        ++batches;
        return true;
    }
};
namespace R_dsgraph {
    struct RenderPacket {
        struct { Visual* pVisual; } item;
        State* pState;
        int pVS{}, pGS{}, pHS{}, pDS{}, pPS{}, pCS{}, pTextures{};
    };
}
#include "CanopyPackets.inl"
int main() {
    FTreeVisual_ST tree;
    State state;
    R_dsgraph::RenderPacket packets[4]{};
    for (auto& packet : packets) { packet.item.pVisual = &tree; packet.pState = &state; }
    packets[3].pTextures = 1;
    auto run = [&](bool disposable, bool sun, int consumed) {
        auto* cursor = packets;
        dx12::TreePass pass(true, disposable, sun ? R_dsgraph::ShadowMode::Sun : R_dsgraph::ShadowMode::None);
        const bool drawn = pass.Draw(cursor, packets + 4);
        return drawn == (consumed != 0) && cursor == packets + (consumed ? consumed - 1 : 0);
    };
    if (!run(false,false,0) || !run(false,true,0)) return 1;
    dx12::compare::disabled = dx12::compare::Canopy;
    if (!run(true,false,0)) return 2;
    dx12::compare::disabled = 0;
    acceptBatch = false;
    if (!run(true,false,0)) return 3;
    acceptBatch = true;
    if (!run(true,false,3) || color != 3 || shadow) return 4;
    RImplementation.phase = CRender::PHASE_SMAP;
    if (!run(true,false,0)) return 5;
    state.depth = false;
    if (!run(true,true,0)) return 6;
    state.depth = true;
    if (!run(true,true,3) || color != 3 || shadow != 3) return 7;
    // A one-tree run must draw normally, still count as one sun draw and
    // leave the next packet untouched. It has no instance rows to upload.
    packets[0].pTextures = 2;
    if (!run(true,true,1) || shadow != 4 || singles != 1 || batches != 1) return 8;
}
"""
