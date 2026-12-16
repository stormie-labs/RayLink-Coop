"""A lens the engine draws leads the zoom; the view around it keeps the player's field of view.

With pip_lens 1 (the default; pip_lens 0 keeps the whole stock path) three lenses lead the zoom: a weapon's optic (coop.pip,
pip_magnification), the stock second view (scope_lense_fov) and a 3D scope, whose scope-lens material magnifies the frame
behind it (it samples $user$generic_temp and reads the view angle; the main view says so each frame). While one leads, the main
camera keeps g_fov (CActor::currentFOV) and the look keeps the stock zoomed speed. Iron sights whatever their material, a
scope-lens material that does not magnify the frame (a see-through sight, a reflex reticle) and a 2D scope keep the stock zoom:
the main camera narrows and the material samples the main frame. An optic's and a 3D scope's lens view is also what the main
view's scope-lens materials look through: its pass captures its scene colour where the main pass fills $user$generic_temp
(before the tonemap), and while those materials draw, the main view binds that capture for $user$generic_temp and reports the
lens angle. The stock second view's lens samples $user$viewport2; its scope-lens materials keep the main frame, as stock. This reads the code (comments cut out) and proves those paths and their order. Each function is found by its
signature anywhere under its folder (native_slice.definition).
"""
import subprocess
from pathlib import Path

from native_slice import ROOT, build, code, declaration

SRC = ROOT / "engine/src"
GAME = SRC / "xrGame"
ENGINE = SRC / "xrEngine"
RENDER = SRC / "Layers/xrRender"
SCENE = RENDER / "coop"  # lens_scene.h, scene_bindings.h, device_output_views.h
R4 = SRC / "Layers/xrRenderPC_R4"
RULES = SRC / "xrCoop"
FSR = SRC / "Layers/RayLinkFsr"
FIXTURES = Path(__file__).parent / "fixtures"


def pip():
    """The game's side: the namespace coop::pip of its .cpp (its header declares the same namespace)."""
    return code(GAME / "coop", "namespace pip\n{\nnamespace\n{")


def lens_view_state():
    """The lens view's state: the namespace coop::lens_view of its .cpp (its header declares the same namespace)."""
    return code(ENGINE / "coop", "namespace lens_view\n{\nnamespace\n{")


# ---------------------------------------------------------------- the main camera keeps g_fov


def test_the_main_camera_keeps_g_fov_while_a_lens_leads_the_zoom():
    body = code(GAME, "float CActor::currentFOV(")
    lead = body.find("coop::pip::lens_leads()")
    zoom = body.find("GetZoomFactor() * (0.75f)")
    ironsights = body.find("g_ironsights_factor")
    assert lead >= 0, "the main camera does not ask whether a lens leads the zoom"
    assert lead < zoom and lead < ironsights, "the stock zoom narrows the main camera before the lens is asked"
    assert "return g_fov" in body[lead:min(zoom, ironsights)], "with a lens leading the main camera does not keep g_fov"


def test_the_stock_second_view_and_a_3d_scope_lead_the_zoom_without_an_optic():
    stock = code(pip(), "void stock_frame(")
    assert "const bool second_view = weapon.IsSecondVPZoomPresent() != 0.f;" in stock, \
        "a weapon with the stock second view does not lead the zoom"
    assert "second_view ?\n\t\tlens_view::second_view_lens(" in stock and ": scope_lens(weapon, aimed, zoomed);" in stock, \
        "a weapon without the second view does not ask through the 3D scope's rule"
    rule = code(RULES, "inline LensAsk scope_lens_view(")
    assert "if (!scope || !magnifying_lens || overlay || !(aimed && zoomed) || !coop::pip::sane_fov(zoom_fov_deg))" in rule, \
        "iron sights, a material that does not magnify, a 2D scope, the hip or a zoom that is off ask for the lens view"
    assert "lens.ask = {true, zoom_fov_deg, true};" in rule and "lens.leads = true;" in rule, \
        "a 3D scope's lens view is not asked at the stock zoom's angle for the scope-lens materials, or does not lead"
    rule = code(RULES, "inline LensAsk second_view_lens(")
    assert "if (!second_view || !coop::pip::sane_fov(second_view_fov_deg))" in rule and "return {};" in rule, \
        "a weapon without the second view (a scope-lens material, iron sights) asks for the lens view"
    frame = code(pip(), "void frame(")
    assert 0 <= frame.find("renderer_draws_pass()") < frame.find("weapon_in_hands(") < frame.find("stock_frame("), \
        "the frame reads the weapon before it knows the lens pass is drawn, or does not take the stock lens path"
    leads = code(pip(), "bool lens_leads(")
    assert "g_leads" in leads, "lens_leads() does not answer the lead frame() keeps"


def test_without_a_lens_weapon_nothing_is_asked_and_nothing_leads():
    off = code(pip(), "void off(")
    assert "g_leads = false" in off and "lens_view::ask({})" in off and "g_stock = StockLens{}" in off, \
        "a frame without a lens weapon keeps the last lead, request or stock lens"
    frame = code(pip(), "void frame(")
    first_off = frame.find("off()")
    stock = frame.find("stock_frame(")
    assert 0 <= first_off < stock, "the stock lens is set up before the last frame's state is dropped"


# ---------------------------------------------------------------- the look keeps the stock zoomed speed


def test_the_rule_repeats_the_stock_formula():
    rule = code(RULES, "inline float stock_zoom_fov(")
    actor = code(GAME, "float CActor::currentFOV(")
    assert "0.75f" in rule and "0.75f" in actor, "the scope's factor of the stock zoom changed on one side only"
    assert "ironsights_factor" in rule and "std::atan(std::tan(" in rule, "the ironsights angle is not the stock one"
    assert "atan(tan(g_fov" in actor, "the stock ironsights formula changed: the rule no longer repeats it"


def test_the_look_speed_stays_the_stock_zoomed_ratio():
    body = code(pip(), "float look_scale(")
    assert "stock_look_scale(camera_fov, g_stock.look_fov)" in body, \
        "the mouse look behind a stock lens is not the stock zoomed ratio"
    rule = code(RULES, "inline float stock_look_scale(")
    assert "stock_fov_deg / camera_fov_deg" in rule, "the stock look ratio is not the zoomed angle over the camera's"
    look = code(GAME, "void CActor::IR_OnMouseMove(")
    assert "(C->f_fov / g_fov)" in look and "coop::pip::look_scale(C->f_fov)" in look, \
        "the mouse look no longer multiplies the stock ratio by the lens factor"


# ---------------------------------------------------------------- the capture is the scene colour before the tonemap


def test_the_capture_copies_the_scene_colour_not_the_back_buffer():
    body = code(SCENE, "void capture(")
    assert "t.rt_Generic_temp" in body and "t.coop_lens.view" in body, "the capture does not copy the frame's scene colour"
    assert "captured = {true, Device.dwFrame}" in body, "the capture does not say which frame's lens view it holds"
    for late in ("pBaseRT", "m_pSwapChain", "rt_secondVP"):
        assert late not in body, f"the capture reads {late}: a tonemapped image would be tonemapped again"


def test_the_capture_follows_the_fill_of_generic_temp_before_the_tonemap():
    reticle = code(RENDER, "void CRenderTarget::phase_3DSSReticle(")
    hook = reticle.find("coop_render::lens_scene::Scope lens(RImplementation, *this)")
    draw = reticle.find("render_Reticle()")
    assert 0 <= hook < draw, "the lens scene is not taken before the lens draws"
    scope = code(SCENE, "Scope(Renderer& r, RenderTarget& t)")
    fill = "CopyResource(t.rt_Generic_temp->pTexture->surface_borrow(), t.rt_Generic_0->pTexture->surface_borrow())"
    assert 0 <= scope.find(fill) < scope.find("capture(t)") < scope.find("redirect(t)"), \
        "the scope must fill generic_temp with the scene colour before capturing or redirecting it"
    combine = code(R4, "void CRenderTarget::phase_combine(")
    scope = combine.find("phase_3DSSReticle()")
    tonemap = combine.find("PIX_EVENT_C(combine_2")
    assert 0 <= scope < tonemap and "s_combine->E[" in combine[tonemap:], \
        "the scope's scene colour is no longer taken before the tonemapping combine (combine_2)"


def test_the_lens_view_target_matches_generic_temp():
    created = code(R4, "CRenderTarget::CRenderTarget()")
    temp = created.find('rt_Generic_temp.create("$user$generic_temp"')
    lens = created.find("coop_render::create_secondary_views(*this, RImplementation.o.dx10_msaa ? SampleCount : 1, w, h)")
    assert 0 <= temp < lens, "the lens target does not learn generic_temp's sample count after generic_temp is made"
    views = code(SCENE, "void create_secondary_views(")
    assert "target.coop_lens.samples = samples;" in views, "the lens target does not take generic_temp's sample count"
    ready = code(SCENE, "void ready(RenderTarget& t)")
    assert "create(t.coop_lens, t.rt_Generic_temp, t.coop_lens.samples)" in ready, \
        "the lens target is not made from generic_temp with its sample count"
    body = code(SCENE, "inline void create(")
    view = body.find("lens.view.create(")
    assert view >= 0 and "source->dwWidth" in body[view:] and "source->fmt" in body[view:], \
        "the lens view's copy does not take generic_temp's size and format: the copy between them would fail"
    member = declaration(R4, "coop_render::lens_scene::Scene coop_lens")
    assert member == "coop_render::lens_scene::Scene coop_lens;", \
        "the render target does not own the lens target (released and created again with it)"


def test_the_target_the_scope_lenses_sample_has_the_display_size():
    body = code(SCENE, "inline void create(")
    assert "Device.dwWidth" in body and "Device.dwHeight" in body, \
        "the target the scope lenses sample has the scene's size: an upscaled scene leaves the lens coarse"
    assert "lens.rt = lens.view" in body, "a scene at the display's size gets a second copy it does not need"
    assert "samples" in body.split("Device.dwWidth")[0], "a multisampled generic_temp would get a single-sample twin"


def test_the_lens_view_is_stretched_into_the_display_target_in_the_main_view():
    compose = code(SCENE, "bool compose(")
    assert "lens.rt == lens.view" in compose, "a scene at the display's size is stretched instead of bound as it is"
    assert "lens.view->pTexture" in compose and "lens.rt->pRT" in compose, "the lens view is not what fills the target"
    assert compose.count("RayLinkFsr::StretchCentred(") == 1, "the target is not filled by one stretch of the lens view"
    scope = code(SCENE, "Scope(Renderer& r, RenderTarget& t)")
    rule = scope.find("redirect_scene(")
    assert 0 <= rule < scope.find("compose(t)") < scope.find("redirect(t)"), \
        "the scope lenses sample the target before it holds this frame's lens view"


def test_the_stretch_draws_the_source_over_a_centred_viewport():
    body = code(FSR, "bool StretchCentred(ShaderResourceView* source,")
    assert "(float(width) - w) * 0.5f" in body and "(float(height) - h) * 0.5f" in body, \
        "the stretch is not centred on the target"
    assert "s.linear" in body and "PSSetShaderResources(1, 1, &source)" in body, "the stretch does not filter the source"
    assert "kViewportBound" in body, "a viewport past the bounds of D3D12 could be set"
    assert declaration(FSR, "bool StretchCentred(dx12::scene::ShaderResourceView* source,").endswith(");"), \
        "the renderer cannot call the stretch"


# ---------------------------------------------------------------- the main view says which scope lens magnifies the frame


def test_the_main_view_says_when_its_scope_lens_magnifies_the_frame():
    scope = code(SCENE, "Scope(Renderer& r, RenderTarget& t)")
    said = scope.find("coop::lens_view::set_magnifying_lens(Device.dwFrame)")
    assert said >= 0, "the main view does not tell the game that its scope lens magnifies the frame"
    gate = scope.rfind("if (", 0, said)
    assert scope[gate:said].replace("\n\t\t\t", " ").startswith(
        "if (!drawing && scope_lenses && coop::lens_view::renderer_draws_pass() && "
        "magnifies(r.GMBase.RGraph.mapScopeHUDSorted, &*t.rt_Generic_temp->pTexture))"), \
        "the fact is said inside the lens pass, without a scope lens, under pip_lens 0 or for a material that does not magnify"
    view = code(lens_view_state(), "bool magnifying_lens(")
    assert "lens_drawn_lately(g_magnifying_lens, frame)" in view, "the game reads the fact without its frame"
    rule = code(RULES, "inline bool lens_drawn_lately(")
    assert "drawn.held && frame - drawn.frame <= 1u" in rule, "a stale fact still says the scope lens magnifies"
    hands = code(pip(), "lens_view::LensAsk scope_lens(")
    assert "lens_view::magnifying_lens(Device.dwFrame)" in hands and "weapon.IsScopeAttached()" in hands, \
        "the 3D scope's rule is not given the renderer's fact and the weapon's scope"




def test_only_a_material_that_samples_the_frame_and_reads_the_angle_magnifies(work):
    body = code(SCENE, "bool magnifies(")
    func = "namespace coop_render\n{\nnamespace lens_scene\n{\ntemplate <class Items, class Texture>\n" + body + "\n}\n}\n"
    driver = (FIXTURES / "pip_magnifies.cpp").read_text(encoding="utf-8")
    assert "// MAGNIFIES" in driver
    (work / "magnifies.cpp").write_text(driver.replace("// MAGNIFIES", func), encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /W3 /Od /utf-8", [work / "magnifies.cpp"], work / "magnifies.exe")
    done = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


# ---------------------------------------------------------------- the redirect lives only while the lens view was drawn


def test_the_scope_lens_binding_is_redirected_only_after_this_frames_lens_view():
    scope = code(SCENE, "Scope(Renderer& r, RenderTarget& t)")
    drawing = scope.find("coop::lens_view::drawing()")
    capture = scope.find("capture(t)")
    rule = scope.find("coop::lens_view::redirect_scene(drawing, t.coop_lens.captured, Device.dwFrame, scope_lenses)")
    swap = scope.find("redirect(t)")
    assert 0 <= drawing < capture, "the lens view's own pass does not take its scene colour"
    assert "if (coop::lens_view::capture_scene(drawing, coop::lens_view::asked()))" in scope, \
        "a lens view the scope-lens materials do not look through (the stock second view's) is captured"
    assert 0 <= rule < swap, "the binding is redirected without the rule: on a frame without the lens view"
    assert "mapScopeHUDSorted" in scope, "the scope lenses are not the sorted scope-lens list"
    rules = code(RULES, "inline bool redirect_scene(")
    assert "!drawing" in rules and "captured.held && captured.frame == frame" in rules and "scope_lenses" in rules, \
        "the rule redirects inside the lens pass, on a stale capture, or with no scope lens to draw"


def test_the_redirect_binds_the_capture_for_generic_temp_and_gives_it_back():
    on = code(SCENE, "void redirect(")
    assert "t.rt_Generic_temp->pTexture" in on and "temp->bind = xr_make_delegate(&*t.coop_lens.rt->pTexture" in on \
        and "apply_normal" in on, "$user$generic_temp is not bound from the lens target"
    assert "kept = temp->bind" in on, "generic_temp's own bind is not kept for the end of the redirect"
    assert "RCache.set_Textures(unbound)" in on and "RCache.set_Constants" in on, \
        "a texture or constant table bound before the redirect is kept: the main frame or angle would still be drawn"
    assert "set_lens_materials(true)" in on, "the scope lens materials are not told the lens angle"
    back = code(SCENE, "~Scope(")
    assert "temp->bind = kept" in back and "set_lens_materials(false)" in back and "RCache.set_Textures(unbound)" in back \
        and "RCache.set_Constants" in back, \
        "the redirect is not undone after the scope lenses: later draws (the blur reads generic_temp) would sample the lens view"
    scene = code(SCENE, "struct Scene")
    assert "STextureList unbound;" in scene, "the empty texture list is not owned by the render target"


def test_scene_markers_follow_each_view_before_composition():
    combine = code(R4, "void CRenderTarget::phase_combine()")
    assert 0 <= combine.find("lens_scene::draw_markers(*this,") < combine.find("RImplementation.render_forward()")
    draw = code(SCENE, "void draw_markers(RenderTarget& t,")
    # The vector3 overload already divides by depth. Use homogeneous input for a single divide.
    assert "Device.mFullTransform.transform(p, Fvector4().set(m.x, m.y, m.z, 1.f))" in draw
    assert draw.count("p.x / p.w") == draw.count("p.y / p.w") == 1
    assert "p.w > 0" in draw and "fabsf(p.x) < p.w" in draw and "fabsf(p.y) < p.w" in draw


def test_only_the_sorted_scope_lens_list_draws_inside_the_redirect():
    reticle = code(RENDER, "void CRenderTarget::phase_3DSSReticle(")
    hook = reticle.find("coop_render::lens_scene::Scope")
    tail = reticle[hook:]
    assert tail.count("render_") == 1 and "RImplementation.render_Reticle()" in tail, \
        "something other than the scope-lens list draws while generic_temp is the lens view"
    reticle_list = code(RENDER, "void CDSGraphManager::r_dsgraph_render_ScopeSorted(")
    assert "mapScopeHUDSorted" in reticle_list, "render_Reticle no longer draws the sorted scope-lens list"


def test_the_screen_angle_is_the_lens_angle_only_inside_the_redirect():
    binding = code(RENDER, "class cl_screen_params")
    assert "coop::lens_view::material_fov(float(Device.fFOV))" in binding, \
        "ogse_c_screen.x does not report the lens angle to the scope lens materials"
    view = code(lens_view_state(), "float material_fov(")
    assert "g_lens_materials" in view and "g_asked.fov_deg" in view, "the reported angle is not the lens view's"
    rule = code(RULES, "inline float material_fov(")
    assert "lens_materials ? lens_fov : device_fov" in rule, "outside the redirect the angle is not the main camera's"


# ---------------------------------------------------------------- the lens view draws the world, never the HUD


def test_the_lens_pass_captures_no_hud():
    render = code(R4, "void CRender::Render(")
    capture = render.find("GMBase.r_dsgraph_capture_hud()")
    assert capture >= 0, "the main view no longer captures the HUD"
    line = render[render.rfind("\n", 0, capture):capture]
    assert "if (!coop::lens_view::drawing())" in line, \
        "the lens pass captures the HUD: its hands land in the lens scene the scope lenses sample, scaled by the lens"
    assert render.count("r_dsgraph_capture_hud()") == 1, "the HUD is captured on another path the lens pass also takes"


def test_the_lens_pass_draws_no_hud_ui():
    render = code(R4, "void CRender::Render(")
    ui = render.find("r_dsgraph_render_hud_ui()")
    head = render.rfind("if (g_hud ", 0, ui)
    if head < 0:
        head = render.rfind("if (g_hud)", 0, ui)
    assert 0 <= head < ui, "the HUD UI is no longer drawn under the HUD's own check"
    assert "!coop::lens_view::drawing()" in render[head:render.find("\n", head)], \
        "the lens pass draws the item UI into the display it copies into viewport2"


def test_the_lens_view_takes_no_taa_jitter_and_no_taa_flag():
    # The lens pass runs no TAA (CombineStages skips it there): a jittered lens view would shake, and a shader that dithers for
    # the TAA (ssfx_jitter.z) would leave its pattern in the lens.
    jitter = code(RENDER, "class ssfx_jitter")
    lens = "if (coop_render::bind_unjittered_view(C, ps_ssfx_taa)) return;"
    taa = "if (ps_ssfx_taa.x > 0 && RImplementation.o.ssfx_taa)"
    assert 0 <= jitter.find(lens) < jitter.find(taa), "the lens view must leave before the main view's TAA"
    bind = code(SCENE, "inline bool bind_unjittered_view(")
    assert "const bool lens = coop::lens_view::drawing();" in bind, "only the lens clears the TAA flag"
    assert "#if defined(USE_DX11)\n\tconst bool temporal_upscaler = RayLinkFsr::Temporal();" in bind, \
        "the temporal upscaler must remain in charge of its own jitter"
    gate = bind.find("if (!lens && !temporal_upscaler)")
    flags = bind.find("RCache.set_c(constant, 0.f, 0.f, lens ? 0.f : taa.x, taa.w);")
    assert 0 <= gate < bind.find("return false;") < flags < bind.find("return true;"), \
        "only the lens and temporal upscaler skip the stock jitter, and the upscaler keeps the TAA flag"
    assert "RCache.set_c(C, JitterX * ps_ssfx_taa.y, JitterY * ps_ssfx_taa.y, ps_ssfx_taa.x, ps_ssfx_taa.w);" in jitter, \
        "the main view must keep its TAA jitter and flag"


def test_the_lens_view_leaves_the_skys_last_frame_to_the_main_view():
    # RenderSky(true) draws the sky's motion vectors and writes its last-frame matrix: in the lens pass the main view's sky
    # motion would lose the camera's move. The lens view runs no TAA, so it draws no motion vectors at all.
    body = code(R4, "void CRender::Render(")
    assert "if (RImplementation.o.ssfx_motionvectors && !coop::lens_view::drawing())" in body, \
        "the lens pass draws the sky's motion vectors and overwrites its last-frame matrix"
