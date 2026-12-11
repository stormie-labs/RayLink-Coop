"""A scope whose lens material samples the frame shows the lens view; the view around it keeps the player's field of view.

The owner: "картинка вокруг прицела не должна приближаться вообще", "сделай это в движке вообще". A scope's lens material
(the sorted scope-lens list, flagged scopelense) draws the image behind the lens from $user$generic_temp, a copy of the main
frame's scene colour, and reads the zoom from ogse_c_screen.x, the main camera's angle. The stock zoom therefore narrowed
the whole main camera (CActor::currentFOV). Now the engine draws the lens view at the stock zoomed angle, captures its scene
colour where the main pass fills $user$generic_temp (before the tonemap), and while the scope-lens materials draw it binds
that capture for $user$generic_temp and reports the lens angle; the main camera keeps g_fov. This reads the code (comments
cut out) and proves those paths and their order.
"""
from native_slice import ROOT, TOKENS, definition

SRC = ROOT / "engine/src"
GAME = SRC / "xrGame"
PIP = GAME / "coop/coop_pip.cpp"
SCENE = SRC / "Layers/xrRender/coop/lens_scene.h"


def code(where, signature):
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), definition(where, signature))


def text(path):
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), path.read_text(encoding="utf-8-sig"))


# ---------------------------------------------------------------- the main camera keeps g_fov


def test_the_main_camera_keeps_g_fov_while_a_lens_leads_the_zoom():
    body = code(GAME / "Actor.cpp", "float CActor::currentFOV(")
    lead = body.find("coop::pip::lens_leads()")
    zoom = body.find("GetZoomFactor() * (0.75f)")
    ironsights = body.find("g_ironsights_factor")
    assert lead >= 0, "the main camera does not ask whether a lens leads the zoom"
    assert lead < zoom and lead < ironsights, "the stock zoom narrows the main camera before the lens is asked"
    assert "return g_fov" in body[lead:min(zoom, ironsights)], "with a lens leading the main camera does not keep g_fov"


def test_a_stock_lens_weapon_leads_the_zoom():
    frame = code(PIP, "void frame(")
    stock = code(PIP, "bool stock_lens_weapon(")
    assert "IsSecondVPZoomPresent()" in stock, "a weapon with the stock second view does not lead the zoom"
    assert "lens_view::scope_lens_drawn()" in stock, "a weapon whose scope draws a lens material does not lead the zoom"
    assert "ZoomTexture()" in stock, "a weapon that hides its model behind a 2D scope overlay could lead the zoom"
    assert "stock_lens_weapon(" in frame and "renderer_draws_pass()" in frame, \
        "the frame does not take the stock lens path, or takes it for a renderer without the lens pass"
    leads = code(PIP, "bool lens_leads(")
    assert "g_leads" in leads, "lens_leads() does not answer the lead frame() keeps"


def test_without_a_lens_weapon_nothing_is_asked_and_nothing_leads():
    off = code(PIP, "void off(")
    assert "g_leads = false" in off and "lens_view::ask({})" in off and "g_stock = StockLens{}" in off, \
        "a frame without a lens weapon keeps the last lead, request or stock lens"
    frame = code(PIP, "void frame(")
    first_off = frame.find("off()")
    stock = frame.find("stock_frame(")
    assert 0 <= first_off < stock, "the stock lens is set up before the last frame's state is dropped"


# ---------------------------------------------------------------- the lens angle is the stock zoomed angle


def test_the_lens_angle_is_the_stock_zoomed_angle():
    body = code(PIP, "void stock_frame(")
    assert "stock_zoom_fov(g_fov, weapon.GetZoomFactor(), g_ironsights_factor)" in body, \
        "the lens angle is not the angle the stock zoom gave the main camera"
    assert "const bool up = lens_view::stock_lens_up(second_view, aimed, zoomed);" in body
    assert "approach(" in body and "kStockFovRate" in body, "the lens angle does not ease toward the zoom"
    assert "lens_view::ask({up, up ? g_stock.fov : target})" in body, \
        "the lens view is not asked at the stock lens angle, or not when the stock path showed the lens"
    assert "GetSecondVPFov()" in body, "a weapon with the stock second view loses the angle its second-view lens samples"


def test_the_rule_repeats_the_stock_formula():
    rule = code(SRC / "xrCoop/coop_pip_rules.h", "inline float stock_zoom_fov(")
    actor = code(GAME / "Actor.cpp", "float CActor::currentFOV(")
    assert "0.75f" in rule and "0.75f" in actor, "the scope's factor of the stock zoom changed on one side only"
    assert "ironsights_factor" in rule and "std::atan(std::tan(" in rule, "the ironsights angle is not the stock one"
    assert "atan(tan(g_fov" in actor, "the stock ironsights formula changed: the rule no longer repeats it"


def test_the_look_speed_stays_the_stock_zoomed_ratio():
    body = code(PIP, "float look_scale(")
    assert "stock_look_scale(camera_fov, g_stock.look_fov)" in body, \
        "the mouse look behind a stock lens is not the stock zoomed ratio"
    rule = code(SRC / "xrCoop/coop_pip_rules.h", "inline float stock_look_scale(")
    assert "stock_fov_deg / camera_fov_deg" in rule, "the stock look ratio is not the zoomed angle over the camera's"
    look = code(GAME / "ActorInput.cpp", "void CActor::IR_OnMouseMove(")
    assert "(C->f_fov / g_fov)" in look and "coop::pip::look_scale(C->f_fov)" in look, \
        "the mouse look no longer multiplies the stock ratio by the lens factor"


# ---------------------------------------------------------------- the capture is the scene colour before the tonemap


def test_the_capture_copies_the_scene_colour_not_the_back_buffer():
    body = code(SCENE, "void capture(")
    assert "t.rt_Generic_temp" in body and "t.coop_lens.rt" in body, "the capture does not copy the frame's scene colour"
    assert "captured = Device.dwFrame" in body, "the capture does not say which frame's lens view it holds"
    for late in ("pBaseRT", "m_pSwapChain", "rt_secondVP"):
        assert late not in body, f"the capture reads {late}: a tonemapped image would be tonemapped again"


def test_the_capture_follows_the_fill_of_generic_temp_before_the_tonemap():
    reticle = code(SRC / "Layers/xrRender/rendertarget_phase_nightvision.cpp", "void CRenderTarget::phase_3DSSReticle(")
    fill = reticle.find("CopyResource(rt_Generic_temp")
    hook = reticle.find("coop_render::lens_scene::Scope")
    draw = reticle.find("render_Reticle()")
    assert 0 <= fill < hook < draw, "the lens scene is not taken after generic_temp is filled and before the lens draws"
    assert "rt_Generic_0" in reticle[fill:hook], "generic_temp is no longer the scene colour of rt_Generic_0"
    combine = code(SRC / "Layers/xrRenderPC_R4/r4_rendertarget_phase_combine.cpp", "void CRenderTarget::phase_combine(")
    scope = combine.find("phase_3DSSReticle()")
    tonemap = combine.find("PIX_EVENT_C(combine_2")
    assert 0 <= scope < tonemap and "s_combine->E[" in combine[tonemap:], \
        "the scope's scene colour is no longer taken before the tonemapping combine (combine_2)"


def test_the_lens_target_matches_generic_temp():
    created = text(SRC / "Layers/xrRenderPC_R4/r4_rendertarget.cpp")
    temp = created.find('rt_Generic_temp.create("$user$generic_temp"')
    lens = created.find("coop_render::lens_scene::create(coop_lens, rt_Generic_temp")
    assert 0 <= temp < lens, "the lens target is not created after generic_temp, like it"
    body = code(SCENE, "inline void create(")
    assert "source->dwWidth" in body and "source->dwHeight" in body and "source->fmt" in body, \
        "the lens target does not take generic_temp's size and format: the copy between them would fail"
    member = text(SRC / "Layers/xrRenderPC_R4/r4_rendertarget.h")
    assert "coop_render::lens_scene::Scene coop_lens;" in member, \
        "the render target does not own the lens target (released and created again with it)"


# ---------------------------------------------------------------- the redirect lives only while the lens view was drawn


def test_the_scope_lens_binding_is_redirected_only_after_this_frames_lens_view():
    scope = code(SCENE, "Scope(Renderer& r, RenderTarget& t)")
    drawing = scope.find("coop::lens_view::drawing()")
    capture = scope.find("capture(t)")
    publish = scope.find("set_scope_lens_drawn(")
    rule = scope.find("coop::lens_view::redirect_scene(drawing, t.coop_lens.captured, Device.dwFrame, scope_lenses)")
    swap = scope.find("redirect(t)")
    assert 0 <= drawing < capture, "the lens view's own pass does not take its scene colour"
    assert capture < publish and "else" in scope[capture:publish], \
        "the lens view's pass, not only the main view, says whether a scope lens was drawn"
    assert 0 <= rule < swap, "the binding is redirected without the rule: on a frame without the lens view"
    assert "mapScopeHUDSorted" in scope, "the scope lenses are not the sorted scope-lens list"
    rules = code(SRC / "xrCoop/coop_lens_rules.h", "inline bool redirect_scene(")
    assert "!drawing" in rules and "captured_frame == frame" in rules and "scope_lenses" in rules, \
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


def test_only_the_sorted_scope_lens_list_draws_inside_the_redirect():
    reticle = code(SRC / "Layers/xrRender/rendertarget_phase_nightvision.cpp", "void CRenderTarget::phase_3DSSReticle(")
    hook = reticle.find("coop_render::lens_scene::Scope")
    tail = reticle[hook:]
    assert tail.count("render_") == 1 and "RImplementation.render_Reticle()" in tail, \
        "something other than the scope-lens list draws while generic_temp is the lens view"
    reticle_list = code(SRC / "Layers/xrRender/r__dsgraph_render.cpp", "void CDSGraphManager::r_dsgraph_render_ScopeSorted(")
    assert "mapScopeHUDSorted" in reticle_list, "render_Reticle no longer draws the sorted scope-lens list"


def test_the_screen_angle_is_the_lens_angle_only_inside_the_redirect():
    binding = code(SRC / "Layers/xrRender/Blender_Recorder_StandartBinding.cpp", "class cl_screen_params")
    assert "coop::lens_view::material_fov(float(Device.fFOV))" in binding, \
        "ogse_c_screen.x does not report the lens angle to the scope lens materials"
    view = code(SRC / "xrEngine/coop/coop_lens_view.cpp", "float material_fov(")
    assert "g_lens_materials" in view and "g_asked.fov_deg" in view, "the reported angle is not the lens view's"
    rule = code(SRC / "xrCoop/coop_lens_rules.h", "inline float material_fov(")
    assert "lens_materials ? lens_fov : device_fov" in rule, "outside the redirect the angle is not the main camera's"
