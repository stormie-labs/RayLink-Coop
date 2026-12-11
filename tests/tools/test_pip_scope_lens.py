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
    assert "lens_view::ask({up, up ? g_stock.fov : target, up && screen_lens})" in body, \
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
    assert "t.rt_Generic_temp" in body and "t.coop_lens.view" in body, "the capture does not copy the frame's scene colour"
    assert "captured = Device.dwFrame" in body, "the capture does not say which frame's lens view it holds"
    for late in ("pBaseRT", "m_pSwapChain", "rt_secondVP"):
        assert late not in body, f"the capture reads {late}: a tonemapped image would be tonemapped again"


def test_the_capture_follows_the_fill_of_generic_temp_before_the_tonemap():
    reticle = code(SRC / "Layers/xrRender/rendertarget_phase_nightvision.cpp", "void CRenderTarget::phase_3DSSReticle(")
    hook = reticle.find("coop_render::lens_scene::Scope lens(RImplementation, *this)")
    draw = reticle.find("render_Reticle()")
    assert 0 <= hook < draw, "the lens scene is not taken before the lens draws"
    scope = code(SCENE, "Scope(Renderer& r, RenderTarget& t)")
    fill = "CopyResource(t.rt_Generic_temp->pTexture->surface_borrow(), t.rt_Generic_0->pTexture->surface_borrow())"
    assert 0 <= scope.find(fill) < scope.find("capture(t)") < scope.find("redirect(t)"), \
        "the scope must fill generic_temp with the scene colour before capturing or redirecting it"
    combine = code(SRC / "Layers/xrRenderPC_R4/r4_rendertarget_phase_combine.cpp", "void CRenderTarget::phase_combine(")
    scope = combine.find("phase_3DSSReticle()")
    tonemap = combine.find("PIX_EVENT_C(combine_2")
    assert 0 <= scope < tonemap and "s_combine->E[" in combine[tonemap:], \
        "the scope's scene colour is no longer taken before the tonemapping combine (combine_2)"


def test_the_lens_view_target_matches_generic_temp():
    created = text(SRC / "Layers/xrRenderPC_R4/r4_rendertarget.cpp")
    temp = created.find('rt_Generic_temp.create("$user$generic_temp"')
    lens = created.find("coop_render::create_secondary_views(*this, RImplementation.o.dx10_msaa ? SampleCount : 1, w, h)")
    assert 0 <= temp < lens, "the lens target is not created after generic_temp, like it"
    views = code(SRC / "Layers/xrRender/coop/device_output_views.h", "void create_secondary_views(")
    assert "lens_scene::create(target.coop_lens, target.rt_Generic_temp, samples)" in views, \
        "the lens target is not created from generic_temp with its sample count"
    body = code(SCENE, "inline void create(")
    view = body.find("lens.view.create(")
    assert view >= 0 and "source->dwWidth" in body[view:] and "source->fmt" in body[view:], \
        "the lens view's copy does not take generic_temp's size and format: the copy between them would fail"
    member = text(SRC / "Layers/xrRenderPC_R4/r4_rendertarget.h")
    assert "coop_render::lens_scene::Scene coop_lens;" in member, \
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
    outer = compose.find("t.rt_Generic_temp")
    inner = compose.find("lens.view->pTexture")
    assert 0 <= outer < inner, "the main view's scene does not fill the target first and the lens view on top of it"
    assert compose.count("RayLinkFsr::StretchCentred(") == 2, "the target is not filled by the two centred stretches"
    assert "lens.cover" in compose and "projection_scale(" in compose, \
        "the lens view is not stretched over its cover, or the main view not to the lens angle"
    scope = code(SCENE, "Scope(Renderer& r, RenderTarget& t)")
    rule = scope.find("redirect_scene(")
    assert 0 <= rule < scope.find("compose(t)") < scope.find("redirect(t)"), \
        "the scope lenses sample the target before it holds this frame's lens view"


def test_the_stretch_draws_the_source_over_a_centred_viewport():
    body = code(SRC / "Layers/RayLinkFsr/Fsr.cpp", "bool StretchCentred(")
    assert "(float(width) - w) * 0.5f" in body and "(float(height) - h) * 0.5f" in body, \
        "the stretch is not centred on the target"
    assert "s.linear" in body and "PSSetShaderResources(1, 1, &source)" in body, "the stretch does not filter the source"
    assert "kViewportBound" in body, "a viewport past the bounds of D3D12 could be set"
    assert "bool StretchCentred(" in text(SRC / "Layers/RayLinkFsr/Scene.h"), "the renderer cannot call the stretch"


def test_the_lens_pass_narrows_to_the_part_of_the_lens_angle_it_covers():
    body = code(SRC / "Layers/xrRender/coop/lens_pass.h", "void draw(")
    cover = body.find("coop::pip::lens_cover(asked.screen_lens, r.Target->rt_Generic_temp->dwHeight, r.Target->coop_lens.rt->dwHeight)")
    keep = body.find("r.Target->coop_lens.cover = cover")
    camera = body.find("lens_camera(main, coop::pip::cover_fov(asked.fov_deg, cover))")
    render = body.find("r.Render()")
    assert 0 <= cover < keep < camera < render, \
        "the lens pass does not draw the covered part of the lens angle, or the capture does not know the cover"
    wanted = body.find("!asked.wanted")
    assert 0 <= wanted < cover, "the cover is worked out on a frame nobody aims"


def test_only_a_settled_screen_lens_is_narrowed():
    body = code(PIP, "void stock_frame(")
    assert "!second_view" in body and "GetZRotatingFactor() >= kSettledAim" in body and "screen_lens" in body, \
        "the game lets the renderer narrow a lens that has another reader or is still turning into its aim"
    view = text(SRC / "xrEngine/coop/coop_lens_view.h")
    assert "bool screen_lens = false;" in view, "the request does not say whether only screen-space lenses read it"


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


# ---------------------------------------------------------------- the lens view draws the world, never the HUD


def test_the_lens_pass_captures_no_hud():
    render = code(SRC / "Layers/xrRenderPC_R4/r4_R_render.cpp", "void CRender::Render(")
    capture = render.find("GMBase.r_dsgraph_capture_hud()")
    assert capture >= 0, "the main view no longer captures the HUD"
    line = render[render.rfind("\n", 0, capture):capture]
    assert "if (!coop::lens_view::drawing())" in line, \
        "the lens pass captures the HUD: its hands land in the lens scene the scope lenses sample, scaled by the lens"
    assert render.count("r_dsgraph_capture_hud()") == 1, "the HUD is captured on another path the lens pass also takes"


def test_the_lens_pass_draws_no_hud_ui():
    render = code(SRC / "Layers/xrRenderPC_R4/r4_R_render.cpp", "void CRender::Render(")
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
    body = text(SRC / "Layers/xrRender/Blender_Recorder_StandartBinding.cpp")
    start = body.index("class ssfx_jitter")
    jitter = body[start:body.index("}    ssfx_jitter;", start)]
    lens = "if (coop_render::bind_unjittered_view(C, ps_ssfx_taa)) return;"
    taa = "if (ps_ssfx_taa.x > 0 && RImplementation.o.ssfx_taa)"
    assert 0 <= jitter.find(lens) < jitter.find(taa), "the lens view must leave before the main view's TAA"
    bind = code(SRC / "Layers/xrRender/coop/scene_bindings.h", "inline bool bind_unjittered_view(")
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
    body = text(SRC / "Layers/xrRenderPC_R4/r4_R_render.cpp")
    assert "if (RImplementation.o.ssfx_motionvectors && !coop::lens_view::drawing())" in body, \
        "the lens pass draws the sky's motion vectors and overwrites its last-frame matrix"
