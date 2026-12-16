"""The lens view's production chain, built from the engine's own code and run frame by frame.

pip_lens chooses the lens pass (1, the default) or the whole stock path (0). These tests build the files that carry that choice
as they are (xrGame/coop/coop_pip.cpp, xrEngine/coop/coop_lens_view.cpp and the pure rules) and paste in the engine's code that
acts on it (CRenderDevice::Begin and IsSVPFrame, CCameraManager::ApplyDevice, the lens pass's entry lens_pass.h draw,
dxRenderDeviceRender::End with its DX12 and DX11 branches, the start of a server's process). The driver
(fixtures/pip_lens_chain.cpp) sets the console variable as the console does, hands the actor a weapon and checks every frame:
what the game asks for, whether the lens view is drawn and at which angle, which frames the stock second view takes and which
are shown. Each process kind of tests/support/fake_mode.h MODE_CASES runs as its own process with its own answers as the mode
(fixtures/pip_lens_modes.cpp) and its own command line: the default, 0 and back to 1, the stock second view and a 3D scope; a
process whose actor is a player draws as a player's, a server's process (its actor a ghost) draws nothing.

The renderer's side runs what the lens pass shares with the main view of the same frame. A body
(fixtures/pip_lens_wallmarks.cpp), run through the dsgraph's own add_Dynamic, add_leafs_Dynamic and r_dsgraph_insert_dynamic
(each view chooses the body or its LOD by its own angle and culls its parts by its own smallest size) and drawn through the
skin's own Render: the main view registers the marks it sees (CKinematics::CalculateWallmarks), draws the wallmarks engine's
list (CWallmarksEngine::Render) and steps the body's motion history (CSkeletonX::_Render) as stock, byte for byte; the lens
view draws the listed marks of the bodies whose parts its culling let through and gives the motion history back, frame after
frame, with the lens view's state built as it is; without the lens view the code runs as its stock form. The frame's texture
upkeep (the start of CRender::Render, with lens_pass.h Held alive) and Held itself (fixtures/pip_lens_pass.cpp).
The engine's code is found by its signature anywhere under its folder (native_slice.definition)."""
import re
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, code, declaration, definition, file_code

SRC = ROOT / "engine/src"
FIXTURES = Path(__file__).parent / "fixtures"
CL = "cl /nologo /EHsc /std:c++17 /W3 /Od /utf-8 /DNOMINMAX"

# The files built as they are: the console variable, the game's request and the state the renderer and the device read.
CHAIN_FILES = (
    "xrGame/coop/coop_pip.cpp",
    "xrGame/coop/coop_pip.h",
    "xrEngine/coop/coop_lens_view.cpp",
    "xrEngine/coop/coop_lens_view.h",
    "xrCoop/coop_lens_rules.h",
    "xrCoop/coop_pip_rules.h",
    "xrCoop/coop_ids.h",
)
BUILT = ("xrGame/coop/coop_pip.cpp", "xrEngine/coop/coop_lens_view.cpp")

# The command line each process kind of MODE_CASES starts with: a server's own keys, none for a player's process.
COMMAND_LINES = {
    "coop_host": "",
    "coop_client": "",
    "world_server": "-coop_dedicated 5555",
    "map_server": "-coop_mapserver l01_escape 1 5556 token",
    "server_client": "",
    "none": "",
}


def mode_cases():
    text = (ROOT / "tests/support/fake_mode.h").read_text(encoding="utf-8")
    line = re.search(r"#define MODE_CASES\(X\)(.*)", text).group(1)
    return re.findall(r"X\((\w+)\)", line)


def includes(text):
    return re.findall(r'^\s*#\s*include\s*"([^"]+)"', text, re.M)


def mirror(work: Path, files=CHAIN_FILES, built=BUILT, engine="pip_lens_chain.h") -> Path:
    """work/src: the files as the engine has them (comments cut out); every other file the built ones include is an empty stub
    beside them, and their stdafx.h is the fixture's engine (`engine`)."""
    src = work / "src"
    for name in files:
        target = src / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(file_code(SRC / name), encoding="utf-8")
    for name in built:
        here = (src / name).parent
        for include in includes((src / name).read_text(encoding="utf-8")):
            if (src / include).exists() or (here / include).resolve().exists():
                continue
            stub = here / include
            stub.parent.mkdir(parents=True, exist_ok=True)
            stub.write_text(f'#include "{engine}"\n' if include == "stdafx.h" else "#pragma once\n", encoding="utf-8")
    return src


def begin_gate():
    """The statement of CRenderDevice::Begin that stops a server's frame before it begins."""
    begin = code(SRC / "xrEngine", "BOOL CRenderDevice::Begin()")
    gates = re.findall(r"if\s*\(\s*g_dedicated_server\s*\)\s*return\s+FALSE\s*;", begin)
    assert len(gates) == 1, "a server's process must not begin a frame"
    return gates[0]


def second_view_camera():
    """The statement of CCameraManager::ApplyDevice that gives the second view's frame its angle: the if and its else."""
    apply = code(SRC / "xrEngine", "void CCameraManager::ApplyDevice(float _viewport_near)")
    taken = definition(apply, "if (Device.m_SecondViewport.IsSVPFrame())")
    rest = re.match(r"\s*else\s[^;]*;", apply[apply.index(taken) + len(taken):])
    assert rest, "the second view's angle has its else"
    return taken + rest.group()


def present_branch():
    """The DX10/DX11 arm of End's show: from its #if to its #else, the arms inside it kept."""
    end = code(SRC / "Layers/xrRender", "void dxRenderDeviceRender::End()")
    lines = end.splitlines()
    first = next(i for i, line in enumerate(lines) if line.strip() == "#if defined(USE_DX10) || defined(USE_DX11)")
    depth = 0
    for i in range(first + 1, len(lines)):
        word = lines[i].strip().lstrip("#").strip().split(" ")[0] if lines[i].strip().startswith("#") else ""
        if word in ("if", "ifdef", "ifndef"):
            depth += 1
        elif word == "endif":
            depth -= 1
        elif word == "else" and depth == 0:
            branch = "\n".join(lines[first + 1:i])
            assert branch.count("Present(") == 2, "the DX12 and the DX11 show"
            return branch
    raise AssertionError("End's DX11 arm has no #else")


def lens_draw():
    return "template <class Renderer>\n" + code(SRC / "Layers/xrRender/coop", "void draw(Renderer& r)")


@pytest.fixture(scope="module")
def chain(module_work):
    src = mirror(module_work)
    driver = (FIXTURES / "pip_lens_chain.cpp").read_text(encoding="utf-8")
    pasted = {
        "// ACTUAL_IS_SVP_FRAME": code(SRC / "xrEngine", "bool CRenderDevice::CSecondVPParams::IsSVPFrame()"),
        "ACTUAL_BEGIN_GATE": begin_gate(),
        "ACTUAL_APPLY_SVP": second_view_camera(),
        "ACTUAL_END_PRESENT": present_branch(),
        "// ACTUAL_LENS_DRAW": lens_draw(),
    }
    for marker, text in pasted.items():
        assert marker in driver, marker
        driver = driver.replace(marker, text)
    (module_work / "pip_lens_chain.cpp").write_text(driver, encoding="utf-8")
    (module_work / "pip_lens_chain.h").write_text((FIXTURES / "pip_lens_chain.h").read_text(encoding="utf-8"),
                                                  encoding="utf-8")
    key = (FIXTURES / "pip_lens_server_key.cpp").read_text(encoding="utf-8").replace(
        "// ACTUAL_HEADLESS_KEY", definition(SRC / "xrEngine/srv", "void coop_headless_read_key(LPCSTR command_line)"))
    (module_work / "pip_lens_server_key.cpp").write_text(key, encoding="utf-8")
    sources = [module_work / "pip_lens_chain.cpp", module_work / "pip_lens_server_key.cpp", FIXTURES / "pip_lens_modes.cpp",
               *(src / name for name in BUILT)]
    return build(module_work, CL, sources, module_work / "pip_lens_chain.exe",
                 includes=[module_work, src, SRC, ROOT / "tests", SRC / "xrCoop"])


def skeleton_case():
    """The body's case of the dsgraph's add_Dynamic: its LOD or itself by the view's threshold, then its wallmarks and its
    parts. Both overloads carry the same case. The slice alternates them for the body across frames."""
    holder = SRC / "Layers/xrRender"
    cases = [definition(code(holder, f"void CDSGraphManager::add_Dynamic({visual}, Fmatrix* xform)"), "case MT_SKELETON_ANIM:")
             for visual in ("dxRender_Visual* pVisual", "IRenderVisual* piVisual")]
    assert cases[0] == cases[1], cases
    return cases[0]


def thresholds(*names):
    """The statements of CRender::Calculate that set the view's thresholds from its angle: its LOD's and the smallest size it
    draws."""
    calc = code(SRC / "Layers/xrRender", "void CRender::Calculate()")
    lines = [line.strip() for line in calc.splitlines()
             if re.match(r"\s*(?:float\s+)?(?:" + "|".join(names) + r")\s*=", line)]
    assert len(lines) == len(names), lines
    return "\n".join(lines)


def texture_upkeep():
    """The start of CRender::Render that runs the frame's texture upkeep, after the lens pass's entry."""
    render = code(SRC / "Layers/xrRenderPC_R4", "void CRender::Render()")
    upkeep = re.findall(r"if\s*\([^\n]*ps_r__tex_evict_interval[^\n]*\)\s*\n\s*"
                        r"dxRenderDeviceRender::Instance\(\)\.Resources->EvictStalledTextures\(\);", render)
    assert len(upkeep) == 1, upkeep
    assert render.index("coop_render::lens_pass::draw(*this);") < render.index(upkeep[0])
    return upkeep[0]


def light_once():
    """The start of CLight_DB::add_light: a light the frame collected already is not collected again, else it takes the frame."""
    add = code(SRC / "Layers/xrRender", "void CLight_DB::add_light(light* L)")
    once = re.search(r"if\s*\(\s*Device\.dwFrame\s*==\s*L->frame_render\s*\)\s*return\s*;"
                     r"\s*L->frame_render\s*=\s*Device\.dwFrame\s*;", add)
    assert once, "add_light collects a light once a frame"
    return once.group().replace("return;", "return false;")


def accumulator_marked():
    """The test of CRenderTarget::phase_accumulator for the accumulator already cleared in this frame."""
    phase = code(SRC / "Layers/xrRenderPC_R4", "void CRenderTarget::phase_accumulator()")
    marked = re.findall(r"if\s*\((dwAccumulatorClearMark\s*==\s*Device\.dwFrame)\)", phase)
    assert len(marked) == 1, marked
    return marked[0]


# The lens view's state as the engine has it, for the wallmarks of both views.
WALLMARK_FILES = ("xrEngine/coop/coop_lens_view.cpp", "xrEngine/coop/coop_lens_view.h", "xrCoop/coop_lens_rules.h",
                  "xrCoop/coop_pip_rules.h")


def wallmark_code():
    """The engine's code the body slice runs, as the engine has it."""
    render = SRC / "Layers/xrRender"
    skeleton_case()
    capture = code(render, "void CDSGraphManager::r_dsgraph_capture_dynamic(")
    submission, = [line.strip() for line in capture.splitlines() if "dcast_IPortalTraverser()" in line and "renderable" in line]
    tree = code(render, "void FTreeVisual::Render(float LOD)")
    tree = tree[tree.index(";", tree.index("PROF_EVENT")) + 1:tree.index("#if RENDER")]
    camera = "\n".join([code(render / "coop", "struct Camera") + ";", code(render / "coop", "inline Camera main_camera()"),
                        code(render / "coop", "inline void use_camera(")])
    graph = "void CDSGraphManager::"
    return {
        "// ACTUAL_CAMERA": camera,
        "// ACTUAL_SUBMISSION": submission,
        "// ACTUAL_TREE": tree,
        "// ACTUAL_WALLMARK_CLASS": code(render, "class CSkeletonWallmark : public intrusive_base") + ";",
        "// ACTUAL_WALLMARK_GONE": code(render, "CSkeletonWallmark::~CSkeletonWallmark()"),
        "// ACTUAL_ADD_WALLMARK": code(render, "void CKinematics::AddWallmark(const Fmatrix* parent_xform,"),
        "// ACTUAL_RENDER_WALLMARK": code(render, "void CKinematics::RenderWallmark(intrusive_ptr<CSkeletonWallmark> wm,"),
        "// ACTUAL_ADD_SKELETON_WALLMARK": code(render,
                                                "void CWallmarksEngine::AddSkeletonWallmark(intrusive_ptr<CSkeletonWallmark>"),
        "// ACTUAL_WALLMARKS_SSA_K": declaration(render, "float r_wallmarks_ssa_k ="),
        "// ACTUAL_WALLMARKS_RENDER": code(render, "void CWallmarksEngine::Render()"),
        "// ACTUAL_CALCULATE_WALLMARKS": code(render, "void CKinematics::CalculateWallmarks()"),
        "// ACTUAL_CONSOLE": "\n".join(declaration(render, f"float {name} =")
                                     for name in ("ps_r__LOD", "ps_r2_ssaLOD_A", "ps_r__ssaDISCARD", "ps_r__GLOD_ssa_start",
                                                  "ps_r__GLOD_ssa_end")),
        "ACTUAL_THRESHOLDS": thresholds("fov_factor", "g_fSCREEN", "r_ssaDISCARD", "r_ssaLOD_A", "r_ssaGLOD_start",
                                        "r_ssaGLOD_end"),
        "// ACTUAL_CALC_SSA": "\n".join(code(render, f"ICF float CalcSSA(float& distSQ, Fvector& C, {last})")
                                       for last in ("float R", "dxRender_Visual* V")),
        "// ACTUAL_CALC_LOD": code(render, "ICF float calcLOD(float ssa/*fDistSq*/, float R)"),
        "// ACTUAL_SELECT_SH_DYNAMIC": code(SRC / "Layers/xrRenderPC_R4",
                                            "ShaderElement* CRender::rimp_select_sh_dynamic(dxRender_Visual* pVisual,"),
        "// ACTUAL_INSERT_DYNAMIC": code(render, graph + "r_dsgraph_insert_dynamic(dxRender_Visual *pVisual, Fmatrix* xform)"),
        "// ACTUAL_ADD_DYNAMIC": "\n".join(code(render, f"{graph}add_Dynamic({visual}, Fmatrix* xform)")
                                          for visual in ("IRenderVisual* piVisual", "dxRender_Visual* pVisual")),
        "// ACTUAL_ADD_LEAFS_DYNAMIC": "\n".join(code(render, f"{graph}add_leafs_Dynamic(xr_vector<{visual}*>& children,")
                                                for visual in ("dxRender_Visual", "IRenderVisual")),
        "// ACTUAL_SKIN_RENDER": code(render, "void CSkeletonX::_Render(ref_geom& hGeom, u32 vCount, u32 iOffset, u32 pCount)"),
        "// ACTUAL_SKIN_PARTS": "\n".join(code(render, f"void CSkeletonX_{kind}::Render(float LOD)") for kind in ("PM", "ST")),
    }


# The stock form of each coop hook of the body's code: the main view's path without the hook.
STOCK_FORMS = (
    # the dsgraph's body case: its wallmarks in the view's own phase, then its parts
    (r"coop::lens_view::add_body\(\*this, \*pV, xform, (i_mask\[CDSGraphManager::fl_normal\]), RImplementation, scope_3D_fake_enabled\);[^\n]*",
     r"if (\1) pV->CalculateWallmarks(); add_leafs_Dynamic(pV->children, xform);"),
    (r"[^\n]*coop::lens_view::keep_motion[^\n]*\n", "\n"),
    (r"for \(auto slot : coop::lens_view::LensWallmarks[^\n]*", "for (auto* slot : marks)"),
)


def stock(pasted):
    """The wallmark code with every coop hook in its stock form: the hooks stand on lines of their own or in a test of their
    own, so nothing else changes."""
    out = {}
    for marker, text in pasted.items():
        for pattern, form in STOCK_FORMS:
            text = re.sub(pattern, form, text)
        if marker not in ("// ACTUAL_TREE", "// ACTUAL_SUBMISSION"):
            assert "coop::" not in text, (marker, text)
        out[marker] = text
    assert out != pasted, "the wallmark code has no coop hook: drop the stock run"
    return out


def build_wallmarks(work, pasted, *, debug=True):
    src = mirror(work, WALLMARK_FILES, WALLMARK_FILES[:1], "pip_lens_wallmarks.h")
    state = src / WALLMARK_FILES[0]
    lookup = "bool lens_drew_body(const void* body)\n{"
    body = state.read_text(encoding="utf-8")
    assert body.count(lookup) == 1
    state.write_text(body.replace(lookup, lookup + "\n\textern void check_lookup();\n\tcheck_lookup();"), encoding="utf-8")
    fixture = (FIXTURES / "pip_lens_wallmarks.cpp").read_text(encoding="utf-8")
    for marker, text in pasted.items():
        assert marker in fixture, marker
        fixture = fixture.replace(marker, text)
    (work / "pip_lens_wallmarks.cpp").write_text(fixture, encoding="utf-8")
    (work / "pip_lens_wallmarks.h").write_text((FIXTURES / "pip_lens_wallmarks.h").read_text(encoding="utf-8"),
                                               encoding="utf-8")
    return build(work, CL + (" /DDEBUG" if debug else " /O2 /DNDEBUG"), [work / "pip_lens_wallmarks.cpp", src / WALLMARK_FILES[0]],
                 work / "pip_lens_wallmarks.exe", includes=[work, src])


@pytest.fixture(scope="module")
def wallmark_slice(module_work):
    return build_wallmarks(module_work / "wallmarks", wallmark_code())


@pytest.fixture(scope="module")
def stock_wallmark_slice(module_work):
    return build_wallmarks(module_work / "wallmarks_stock", stock(wallmark_code()))


@pytest.fixture(scope="module", params=("dx11", "dx12"))
def pass_slice(module_work, request):
    fixture = (FIXTURES / "pip_lens_pass.cpp").read_text(encoding="utf-8")
    render = SRC / "Layers/xrRender"
    pasted = {
        "ACTUAL_TEXTURE_UPKEEP": texture_upkeep(),
        "// ACTUAL_APPLY": code(SRC / "Layers/xrRenderDX10", "void CTexture::Apply(u32 dwStage)"),
        "// ACTUAL_EVICTION": code(render, "void CResourceManager::EvictStalledTextures()"),
        "// ACTUAL_MOTION_STORE": "template <class Matrix>\n" + code(
            SRC / "xrEngine/coop", "typename LensKept<Matrix>::Store& motion_store()"),
        "// ACTUAL_HELD": code(render / "coop", "class Held") + ";",
        "// ACTUAL_LENS_MARKS": code(render / "coop", "struct coop_lens_marks") + ";",
        "// ACTUAL_RETURN_LIGHTS": "\n".join((
            "template <class Light>\n" + code(render / "coop", "struct LightInput") + ";",
            code(render / "coop", "inline auto& light_inputs()"),
            code(render / "coop", "inline void return_lights()"),
            "template <class Renderer>\n" + code(render / "coop", "void capture_lights("),
            "template <class Renderer>\n" + code(render / "coop", "class Given") + ";",
        )),
        "ACTUAL_ADD_LIGHT_ONCE": light_once(),
        "ACTUAL_ACCUMULATOR_MARKED": accumulator_marked(),
    }
    for marker, text in pasted.items():
        assert marker in fixture, marker
        fixture = fixture.replace(marker, text)
    if request.param == "dx12":
        fixture = "#define TEST_DX12_EXPOSURE\n" + fixture
    work = module_work / ("pass_" + request.param)
    for name in ("xrCoop/coop_lens_rules.h", "xrCoop/coop_pip_rules.h"):  # the rules as the engine has them
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(file_code(SRC / name), encoding="utf-8")
    (work / "pip_lens_pass.cpp").write_text(fixture, encoding="utf-8")
    return build(work, CL, [work / "pip_lens_pass.cpp"], work / "pip_lens_pass.exe", includes=[work])


def run(exe, *args):
    done = subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("scenario", [
    "default",  # pip_lens registered 0..1 at 1: the stock second view drawn inside every frame, every frame shown
    "lens",  # pip_lens 1: the stock second view drawn inside every frame at its angle, every frame shown, the lens leads
    "aimed",  # aimed without the zoom: the lens view drawn, the zoom not led
    "hip",  # the weapon at the hip: stock
    "3dss_default",  # a 3D scope under pip_lens 0: the stock zoom, nothing asked
    "3dss",  # a 3D scope aimed and zoomed: its lens view at the stock zoom's angle, the scope-lens materials sample it
    "3dss_stale",  # the main view stops drawing the scope-lens materials: the stock zoom from the frame after
    "iron_sights",
    "see_through",  # iron sights whatever their material: the stock zoom
    "reflex",  # a scope whose scope-lens material does not magnify the frame: the stock zoom
    "overlay",  # a 2D scope overlay: nothing asked
    "optic",  # a section's optic under pip_lens 1: its lens view, the scope-lens materials sample it
    "optic_default",  # the same optic under the default: the same
    "optic_off",  # the same optic under pip_lens 0: stock
    "switch",  # 1, 0, 1: each takes effect at the next frame
])
def test_the_chain_runs_each_setting_from_the_console_to_the_show(chain, scenario):
    run(chain, scenario)


def test_every_process_kind_has_its_command_line():
    assert sorted(mode_cases()) == sorted(COMMAND_LINES)


@pytest.mark.parametrize("kind", mode_cases())
def test_each_process_kind_draws_as_its_mode_answers(chain, kind):
    run(chain, "mode", kind, COMMAND_LINES[kind])


def test_the_main_view_keeps_its_wallmarks_as_stock_and_the_lens_view_draws_those_of_the_bodies_it_draws_in_full(
        wallmark_slice):
    """The matrix of the two views' models (4 m, 40 m and 250 m at 80 and 13 degrees, 25 m at 80 and 120 degrees), the frames
    after, pip_lens 1 -> 0, the body coming close and walking away, a 0.07 m mark across the smallest size the main view draws
    (19.8 m, 19.9 m) and across its frustum's edge, two similar hits, a body every part of which the lens view's culling drops
    (40 degrees, 105 m) or one part of which it lets through, a body whose parts went hidden, a moving body the main view draws
    as its LOD, a body only the lens view's shadow map draws: in every frame the main view draws byte for byte what it draws
    without the lens view (its marks' vertices and the skin's last-frame inputs), and the body's queue, the engine's list,
    every mark's bounds and frame check and the body's motion history stay the same; the lens view draws the marks the main
    view registered before, of a body one part of which its culling let through."""
    run(wallmark_slice)


def test_the_body_slice_also_runs_without_debug_fields(module_work):
    run(build_wallmarks(module_work / "wallmarks_release", wallmark_code(), debug=False))


def test_the_wallmarks_without_the_lens_view_are_the_stock_codes_byte_for_byte(wallmark_slice, stock_wallmark_slice):
    """pip_lens 0: the body's code with its coop hooks runs every scene as the same code with the hooks in their stock form."""
    dumps = [subprocess.run([str(exe), "dump"], capture_output=True, text=True, timeout=60)
             for exe in (wallmark_slice, stock_wallmark_slice)]
    assert all(d.returncode == 0 for d in dumps), [d.stdout + d.stderr for d in dumps]
    assert dumps[0].stdout.count("\n") > 40
    assert dumps[0].stdout == dumps[1].stdout


def test_the_lens_bodies_are_readied_once_after_the_lens_dsgraph_and_before_its_wallmarks():
    """The slice readies the lens view's bodies at the end of its capture. In the engine the scene's capture
    (scene_pass::Capture) readies them once, after its dynamic capture, and CRender::Render captures before it draws the
    wallmarks."""
    capture = code(SRC / "Layers/xrRenderDX12", "inline void Capture(CDSGraphManager& graph, CSector* sector, CFrustum& view)")
    ready = "coop::lens_view::lens_dsgraph_built();"
    assert capture.count(ready) == 1, capture
    assert capture.index("graph.r_dsgraph_capture_dynamic();") < capture.index(ready)
    render = code(SRC / "Layers/xrRenderPC_R4", "void CRender::Render()")
    assert render.count("scene_pass::Capture(") == 1
    assert render.index("scene_pass::Capture(GMBase,") < render.index("Wallmarks->Render();")


def test_lens_texture_use_delays_eviction_until_the_shared_age_limit(pass_slice):
    run(pass_slice, "eviction")


def test_the_texture_upkeep_runs_once_a_frame_in_the_main_view(pass_slice):
    run(pass_slice, "upkeep")


def test_held_turns_off_and_gives_back_what_the_main_view_owns(pass_slice):
    run(pass_slice, "held")


def test_the_main_view_collects_its_lights_and_clears_its_accumulator_after_the_lens_view_at_any_frame_number(pass_slice):
    run(pass_slice, "marks")
