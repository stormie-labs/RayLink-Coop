"""The lens view's cost and what it leaves of the stock frame: the wiring of the production code to its rules.

pip_lens 0 keeps the whole stock path: the stock second view takes every other frame at hud_params.y
(CWeapon::GetSecondVPZoomFactor, degrees), that frame is not shown, and nothing of the lens pass runs. pip_lens 1 (the default)
draws three lenses inside the frame: a weapon's optic, the stock second view (scope_lense_fov) and a 3D scope. The second view's
lens takes the stock second view's angle at once; per shown frame it draws two scenes, as the stock second view does. A 3D scope's
lens takes the angle the stock zoom gives the main camera, eased as the stock camera eases it, while the player aims and zooms.
Any other scope-lens material keeps the stock zoom and one scene a frame in both settings. The lens pass holds what the main view owns and gives it
back, also when it throws: the camera, drawing(), the grass, the occlusion, each light's visibility and static-caster count (a
light that moved keeps its reset), the shared random sequence, the round of the objects' lighting probes, the player's own body's
shadow, the luminance pool and Device.isRendering. The frame's texture upkeep runs in the main view alone. The main view
registers a body's wallmarks and draws them as stock; the lens view registers none and draws the marks the main view
registered, of the bodies it draws in full, putting back the bounds its draw moves. The lens target is made at the first lens
view the scope lenses look through.

The production chain runs in tests/tools/test_pip_lens_chain.py (the console, the request, the camera, the pass, the show, each
process kind; the wallmarks, the upkeep and Held) and the pure rules in tests/test_pip_rules.cpp. This reads the code (comments
cut out) for what those runs take as given: the stock code the driver stands in for and the order of the production path.
Each function is found by its signature anywhere under its folder (native_slice.definition).
"""
import re

from native_slice import ROOT, code, declaration, file_code

SRC = ROOT / "engine/src"
GAME = SRC / "xrGame"
ENGINE = SRC / "xrEngine"
RENDER = SRC / "Layers/xrRender"
PASS = RENDER / "coop"  # lens_pass.h, lens_scene.h
RULES = SRC / "xrCoop"
R4 = SRC / "Layers/xrRenderPC_R4"


def pip():
    """The game's side: the namespace coop::pip of its .cpp (its header declares the same namespace)."""
    return code(GAME / "coop", "namespace pip\n{\nnamespace\n{")


def view():
    """The lens view's state: the namespace coop::lens_view of its .cpp (its header declares the same namespace)."""
    return code(ENGINE / "coop", "namespace lens_view\n{\nnamespace\n{")


def ordered(body, *parts):
    at = [body.find(part) for part in parts]
    return all(a >= 0 for a in at) and at == sorted(at)


# ---------------------------------------------------------------- the request


def test_pip_lens_is_on_by_default():
    assert declaration(RULES, "constexpr int kPipLensDefault =") == "constexpr int kPipLensDefault = 1;", \
        "pip_lens does not default to the lens view"
    assert "int g_pip_lens = lens_view::kPipLensDefault;" in pip(), "the console's pip_lens has another default"
    reg = code(pip(), "void register_console(")
    assert 'CMD4(CCC_Integer, "pip_lens", &g_pip_lens, 0, 1)' in reg, "no console switch pip_lens 0|1"


def test_the_game_asks_through_the_second_view_rule_at_the_stock_angle():
    body = code(pip(), "void stock_frame(")
    assert "lens_view::second_view_lens(second_view, aimed, zoomed, weapon.GetSecondVPZoomFactor())" in body, \
        "the game does not ask through second_view_lens at the stock second view's angle"
    assert ordered(body, "lens_view::ask(lens.ask)", "if (!lens.leads)", "return;", "stock_zoom_fov("), \
        "the rule's answer is not what the game asks, or the look angle is worked out for a weapon that does not lead"
    for gone in ("GetSecondVPFov", "approach(", "ZoomTexture", "magnifying_lens"):
        assert gone not in body, f"the second view's lens reads {gone}: not the stock second view's angle"
    frame = code(pip(), "void frame(")
    assert ordered(frame, "lens_view::set_pip_lens(g_pip_lens)", "if (!lens_view::renderer_draws_pass())", "off();", "return;",
                   "weapon_in_hands(", "stock_frame(*weapon, aimed, zoomed)"), \
        "pip_lens is applied after the frame asked whether the renderer draws the lens, the weapon is read without the pass, " \
        "or a weapon skips the rule"
    assert "lens_pass_on(g_renderer_draws, g_pip_lens)" in code(view(), "bool renderer_draws_pass("), \
        "with pip_lens 0 the renderer still says it draws the lens pass"


def test_a_3d_scope_asks_through_its_rule_at_the_stock_zoom_angle_eased_as_the_stock_camera():
    body = code(pip(), "lens_view::LensAsk scope_lens(")
    assert "const bool overlay = zoomed && weapon.ZoomTexture() != nullptr;" in body, \
        "ZoomTexture() is asked while the player does not zoom (it resets the 2D scope flag), or not at all"
    assert ordered(body, "const float target = stock_zoom_fov(g_fov, weapon.GetZoomFactor(), g_ironsights_factor);",
                   "approach(g_stock.fov > 0.f ? g_stock.fov : g_fov, target, kStockFovRate, Device.fTimeDelta)",
                   "lens_view::scope_lens_view(weapon.IsScopeAttached(),", "overlay, aimed, zoomed, eased)",
                   "g_stock.fov = lens.ask.wanted ? eased : 0.f;"), \
        "the 3D scope's lens is not at the stock zoom's angle, does not ease from g_fov, or keeps its angle while it is down"
    assert "constexpr float kStockFovRate = 10.f;" in pip(), "the ease is not the stock camera's (10 * dt)"
    assert "float src = 10 * Device.fTimeDelta;" in code(ENGINE, "void CCameraManager::Update(const Fvector& P"), \
        "the stock camera's ease changed: recheck kStockFovRate"
    frame = code(pip(), "void frame(")
    kept = frame[frame.find("const float eased = g_stock.fov;"):]
    assert ordered(kept, "const float eased = g_stock.fov;", "off();", "g_stock.fov = eased;", "stock_frame(*weapon, aimed, zoomed)"), \
        "the eased angle does not live across frames"


def test_the_aim_and_the_zoom_come_apart_as_the_rule_takes_them():
    hands = code(pip(), "CWeapon* weapon_in_hands(")
    assert "aimed = sight && weapon->GetZRotatingFactor() > kAimedRotation;" in hands, "aimed is not the stock second view's turn"
    assert "zoomed = sight && weapon->IsZoomed();" in hands, "zoomed is not the weapon's own zoom"
    # the chain's driver turns the stock second view on as CWeapon::UpdateSecondVP does
    second_view = code(GAME, "void CWeapon::UpdateSecondVP(")
    assert "SetSVPActive(m_zoomtype == 0 && pActor->cam_Active() == pActor->cam_FirstEye() && IsSecondVPZoomPresent() && " \
           "m_zoom_params.m_fZoomRotationFactor > 0.05f)" in second_view, \
        "the stock second view turns on otherwise: recheck the chain's driver (fixtures/pip_lens_chain.cpp step)"


# ---------------------------------------------------------------- the camera and the show of a frame


def test_the_second_views_frame_is_the_rules_answer():
    svp = code(ENGINE, "bool CRenderDevice::CSecondVPParams::IsSVPFrame(")
    assert "coop::lens_view::second_view_frame(IsSVPActive(), Device.dwFrame, frameDelay)" in svp, \
        "IsSVPFrame does not ask the rule"
    assert "renderer_draws_pass()" in code(view(), "bool second_view_frame("), "IsSVPFrame ignores pip_lens"
    assert "renderer_draws_pass()" in code(view(), "bool frames_alternate("), "the second view's alternation ignores pip_lens"


def test_the_camera_takes_the_second_views_angle_on_its_frame_and_marks_it_ready():
    camera = code(ENGINE, "void CCameraManager::ApplyDevice(")
    assert ordered(camera, "if (Device.m_SecondViewport.IsSVPFrame())",
                   "Device.fFOV = g_pGamePersistent->m_pGShaderConstants->hud_params.y",
                   "Device.m_SecondViewport.isCamReady = true", "else", "Device.m_SecondViewport.isCamReady = false"), \
        "the stock second view's frame no longer takes hud_params.y and isCamReady as the test's frames do"
    actor = code(GAME, "void CActor::UpdateCL(")
    assert "hud_params.y = pWeapon->GetSecondVPZoomFactor()" in actor, \
        "hud_params.y is no longer scope_lense_fov: recheck the angle the lens view takes"


def test_a_frame_is_shown_only_when_it_is_neither_the_second_views_nor_its_camera():
    end = code(RENDER, "void dxRenderDeviceRender::End(")
    show = "if (!Device.m_SecondViewport.IsSVPFrame() && !Device.m_SecondViewport.isCamReady)"
    # one condition per graphics API branch, each ahead of that branch's Present
    assert end.count(show) == 2, "the show of a frame no longer reads IsSVPFrame and isCamReady as the test's frames do"
    first, second = end.find(show), end.rfind(show)
    assert first < end.find("Present(") < second < end.rfind("Present("), "a frame is presented outside the stock condition"


# ---------------------------------------------------------------- the render


def test_the_render_draws_the_lens_first_and_its_upkeep_once():
    render = code(R4, "void CRender::Render(")
    assert render.count("coop_render::lens_pass::draw(*this);") == 1, "the render does not draw the lens pass once"
    assert render.find("coop_render::lens_pass::draw(*this);") < render.find("rmNormal()"), \
        "the lens pass is not the first thing the render draws"
    upkeep = ("if (!coop::lens_view::drawing() && ps_r__tex_evict_interval > 0 && "
              "(Device.dwFrame % (u32)ps_r__tex_evict_interval) == 0) "
              "dxRenderDeviceRender::Instance().Resources->EvictStalledTextures();")
    assert upkeep in " ".join(render.split()), "texture upkeep must skip the lens and a disabled interval"
    assert render.count("EvictStalledTextures()") == 1, "texture upkeep runs more than once"
    draw = code(PASS, "void draw(")
    assert draw.count("coop::lens_view::draw_lens(pass, coop::lens_view::asked())") == 1, "the lens pass does not run draw_lens"
    assert ordered(draw, "if (coop::lens_view::drawing())", "return;", "draw_lens("), "the nested Render() draws the lens again"
    render_step = code(PASS, "void render(")
    assert render_step.count("r.Render()") == 1 and "r.RenderToTarget(Renderer::rtSVP)" in render_step, \
        "the lens pass draws the scene other than once"
    assert ordered(render_step, "if (coop::lens_view::capture_scene(coop::lens_view::drawing(), coop::lens_view::asked()))",
                   "lens_scene::ready(*r.Target);", "r.Calculate();"), \
        "the lens target is not made before the first lens view the scope lenses look through"
    assert "return Drawn<Renderer>(r, fov_deg)" in code(PASS, "Drawn<Renderer> hold("), "the pass holds nothing while it draws"


# ---------------------------------------------------------------- what the main view owns


def test_the_lens_time_holds_the_camera_and_what_the_main_view_owns():
    drawn = code(PASS, "class Drawn")
    assert ordered(drawn, "Given<Renderer> given;", "Held held;", "Camera main;"), \
        "the main view's marks and lights are not given back after Held, or the camera after drawing()"
    assert "use_camera(lens_camera(main, fov_deg))" in drawn and "set_drawing(true)" in drawn, "the lens camera is not held"
    back = drawn[drawn.find("~Drawn("):]
    assert "set_drawing(false)" in back and "use_camera(main)" in back, "the camera or drawing() is not given back"
    given = code(PASS, "class Given")
    assert "return_lights()" in given and "marks.give_back(*r.Target)" in given, "the lights or marks are not given back"


def test_held_keeps_the_occlusion_lights_random_sequence_light_probes_and_the_actors_shadow():
    held = code(PASS, "class Held")
    for member, init, what in (
            ("coop::lens_view::Unoccluded<CHOM> occlusion;", "occlusion(r.HOM)", "the occlusion"),
            ("coop::lens_view::KeptLights<Lights> lights;", "lights(r.v_all_lights, light_store())", "the lights"),
            ("coop::lens_view::Kept<CRandom> random;", "random(::Random)", "the shared random sequence"),
            ("coop::lens_view::Kept<u32> light_probes;", "light_probes(r.uLastLTRACK)", "the round of the lighting probes")):
        assert member in held and init in held, f"{what} is not kept for the main view"
    assert "ps_r__tex_evict_interval" not in held, "Held writes the console's texture upkeep interval as a flag (CPP-14)"
    assert "ps_actor_shadow_flags.set(RFLAG_ACTOR_SHADOW, FALSE)" in held and \
        "ps_actor_shadow_flags.set(RFLAG_ACTOR_SHADOW, actor_shadow)" in held, "the player's body's shadow is drawn in the pass"


def test_what_held_keeps_is_what_the_stock_code_changes():
    hom = code(RENDER, "BOOL CHOM::visible(vis_data& vis)")
    assert ordered(hom, "if (!bEnabled) return TRUE;", "::Random.randI(", "vis.hom_frame ="), \
        "an occlusion that is off no longer writes nothing: recheck Unoccluded"
    for folder in ("Layers/xrRenderPC_R4", "Layers/xrRenderDX12"):
        for path in sorted((SRC / folder).rglob("*")):
            if path.suffix in (".cpp", ".h"):
                assert "HOM.Disable()" not in file_code(path), \
                    f"{path.name} turns the occlusion off: Enable would not give it back"
    probes = code(RENDER, "void CDSGraphManager::r_dsgraph_capture_dynamic(")
    assert "RImplementation.uLastLTRACK++" in probes, "the probes' round moved elsewhere: recheck what is kept"
    track = code(RENDER, "void CROS_impl::update(")
    assert ordered(track, "if (dwFrame == Device.dwFrame) return;", "dwFrame = Device.dwFrame;"), \
        "an object's lighting probe no longer runs once a frame: the lens pass's probe would add to the main view's"
    moved = code(RENDER, "void light::spatial_move(")
    assert "m_moving_frames = 0;" in moved, "a light's move no longer resets its count: recheck kept_moving_frames"
    counted = code(RENDER, "inline void draw_local_shadow(")
    assert ordered(counted, "if (L->m_moving_frames < 32u)", "L->m_moving_frames++"), \
        "the local shadow draw no longer counts static-caster frames up to 32: recheck kept_moving_frames"
    assert "::Random.randI(" in code(RENDER, "void light::vis_prepare(") + code(RENDER, "void light::vis_update("), \
        "a light's visibility test no longer draws from ::Random: recheck what is kept"
    upkeep = code(RENDER, "void CResourceManager::EvictStalledTextures(")
    assert "textureRegistry.Collect();" in upkeep and "s_evict_cursor" in upkeep, \
        "the texture upkeep changed: recheck that it runs once a frame"
    # the main view alone registers a body's queued wallmarks (CKinematics::CalculateWallmarks, run in test_pip_lens_chain.py);
    # the engine keeps what it registered until it expires, so the lens view draws the marks the main view registered before
    kept = code(RENDER, "void CWallmarksEngine::UpdateWallmarks(")
    assert "wm->TimeEnd() != -1.f && RDEVICE.fTimeGlobal > (wm->TimeStart() + wm->TimeEnd())" in kept, \
        "registered wallmarks no longer stay until they expire: the lens view would lose them"
    # drawing a mark moves its bounds and changes nothing else of it: the bounds are what the lens view puts back
    # (WallmarksEngine.cpp Render)
    drawn = code(RENDER, "void CKinematics::RenderWallmark(")
    assert "wm->XFORM()->transform_tiny(wm->m_Bounds.P, wm->m_LocalBounds.P);" in drawn, \
        "a mark's draw no longer moves its bounds: recheck what the lens view puts back"
    assert not re.search(r"\bwm->[\w.]+\s*=[^=]", drawn) and drawn.count("wm->") == drawn.count("wm->m_Faces") + \
        drawn.count("wm->TimeEnd()") + drawn.count("wm->TimeStart()") + drawn.count("wm->XFORM()") + \
        drawn.count("wm->m_Bounds.P") + drawn.count("wm->m_LocalBounds.P"), \
        "a mark's draw touches more of the mark than its bounds: recheck what the lens view puts back"


def test_the_rules_give_back_what_they_keep():
    lights = code(RULES, "class KeptLights")
    assert "kept_moving_frames(k.moving_frames, k.light->m_moving_frames)" in lights and "k.light->vis = k.vis;" in lights, \
        "the lights are not given back through kept_moving_frames"
    occlusion = code(RULES, "class Unoccluded")
    assert "occlusion.Disable();" in occlusion and "occlusion.Enable();" in occlusion, "the occlusion is not turned off and on"


def test_the_luminance_pool_and_the_rendering_flag_go_back_as_they_were():
    marks = code(PASS, "struct coop_lens_marks")
    assert "std::swap" not in marks, "the luminance pool is swapped back even when the lens draw did not swap it"
    assert "t.rt_LUM_pool[0] = luminance_pool[0];" in marks and "t.rt_LUM_pool[1] = luminance_pool[1];" in marks, \
        "the luminance pool is not put back in the main view's order"
    join = code(PASS, "void join(")
    assert ordered(join, "const Waiting waiting;", "Device.secondary_tasks.wait();", "r.HOM.MT_RENDER();"), \
        "Device.isRendering is not held while the main thread waits"
    assert "Device.isRendering =" not in join, "join sets Device.isRendering by hand: a throw from the wait keeps it down"
    waiting = code(PASS, "class Waiting")
    assert "Device.isRendering = false;" in waiting and "Device.isRendering = rendering;" in waiting, \
        "Device.isRendering does not go back as it was"


# ---------------------------------------------------------------- the hand and the scope-lens materials


def test_the_actors_shadow_cause_is_where_it_was():
    legs = code(GAME, "void player_legs_controller::copy_bones_from_actor(")
    copy = legs.find("LL_GetTransform_R(i).set(actor_K->LL_GetTransform_R(i))")
    hide = legs.find("LL_SetBoneVisible(bone_id, false, true)")
    assert copy >= 0 and hide > copy and "if (!isShadowPass)" in legs[copy:hide], \
        "the legs model's shadow pass no longer copies the arm bones without hiding them: recheck the cause"
    actor = code(GAME, "void CActor::renderable_Render(")
    assert "AllowActorShadow()" in actor and "m_legs_controller.update(this, true)" in actor, \
        "the actor's shadow branch no longer updates the legs model: recheck the cause"
    assert "ps_actor_shadow_flags.test(1)" in code(GAME, "bool CActor::AllowActorShadow("), \
        "the actor's shadow no longer follows the flag the lens pass holds"


def test_only_a_lens_view_the_scope_lenses_look_through_is_captured():
    scope = code(PASS, "Scope(Renderer& r, RenderTarget& t)")
    assert "if (coop::lens_view::capture_scene(drawing, coop::lens_view::asked()))" in scope, \
        "the capture does not ask the rule: the second view's lens view could reach the scope-lens materials"


def test_the_lens_target_is_made_at_its_first_use():
    views = code(PASS, "void create_secondary_views(")
    assert "target.coop_lens.samples = samples;" in views and "lens_scene::create(" not in views, \
        "the render target makes the lens target with itself: a game without a lens view pays for it"
    ready = code(PASS, "void ready(RenderTarget& t)")
    assert "if (!t.coop_lens.view)" in ready and "create(t.coop_lens, t.rt_Generic_temp, t.coop_lens.samples);" in ready, \
        "the lens target is not made once, at generic_temp's size"


def test_the_passive_view_cannot_update_game_objects_or_particle_interpolation():
    capture = code(RENDER, "void CDSGraphManager::r_dsgraph_capture_dynamic(")
    assert ordered(capture, "&& !coop::lens_view::drawing()", "R->update(O);", "T->update(renderable);",
                   "coop::lens_view::submit(renderable,")
    shadow = code(RENDER, "inline void draw_local_shadow(")
    assert "coop::lens_view::submit(object," in shadow
    assert "->renderable_Render(" not in capture + shadow
    stream = code(RENDER, "bool ParticleRenderStream(")
    assert ordered(stream, "if (!coop::lens_view::drawing())", "flRT_LiveUpdate", "m.posI.set(", "m.posI.inertion(")


def test_the_lens_never_issues_the_main_lights_queries():
    render = code(R4, "void CRender::Render(")
    assert "coop_render::lens_pass::capture_lights(*this)" in render
    collect = code(PASS, "void capture_lights(")
    assert ordered(collect, "if (!coop::lens_view::drawing())", "r.GMBase.r_dsgraph_capture_lights();", "return;")
    assert "vis_prepare(" not in collect and "export_(" not in collect


def test_lens_reuses_main_grass_without_consuming_lists_or_advancing_history():
    join = code(PASS, "void join(")
    assert ordered(join, "Device.secondary_tasks.wait();", "r.HOM.MT_RENDER();", "if (r.Details) r.Details->MT_CALC();")
    manager = RENDER.parent / "xrRenderDX10"
    dump = code(manager, "void CDetailManager::hw_Render_dump(")
    assert "const bool lens = coop::lens_view::drawing();" in dump
    assert "if (!lens) Instance.alpha += GoToValue(" in dump
    assert ordered(dump, "if (!lens && ps_ssfx_grass_shadows.x <= 0)", "vis.clear_not_free();")
    assert dump.count("vis.clear") == 1
    wind = code(manager, "void CDetailManager::hw_Render(")
    assert ordered(wind, "if (prev_frame != Device.dwFrame && !coop::lens_view::drawing())", "prev_time = m_time_pos;")
    clear = code(RENDER, "void CDetailManager::details_clear(")
    assert ordered(clear, "if (ps_ssfx_grass_shadows.x <= 0)", "return;", "vis.clear_not_free();")
