from native_slice import ROOT, definition


def test_drawn_walkie_routes_wheel_before_consuming_mod_callbacks():
    handler = definition(ROOT / "engine/src/xrGame/Level_input.cpp", "void CLevel::IR_OnMouseWheel")
    route = handler.index("coop::voice::radio_wheel(direction)")
    assert route < handler.index('functor("_G.COnMouseWheel"')
    assert "ui && !ui->TopInputReceiver() && !Device.Paused()" in handler[:route]
    assert handler.index("g_bDisableAllInput") < route


def test_walkie_tuning_is_independent_of_radio_transmission():
    voice = ROOT / "engine/src/xrGame/coop/coop_voice.cpp"
    wheel = definition(voice, "bool radio_wheel(")
    assert "held_detector()" in wheel and "held_radio()" not in wheel
    assert "rf::Kind::Walkie" in wheel
    assert "DIK_LSHIFT" in wheel and "DIK_RSHIFT" in wheel
    assert "shift ? 10 : 1" in wheel
    take_steps = definition(voice, "int take_radio_steps(")
    assert "device->ID() == item" in take_steps


def test_radio_panel_uses_fixed_home_key_not_a_rebindable_action():
    voice = (ROOT / "engine/src/xrGame/coop/coop_voice.cpp").read_text(encoding="utf-8")
    bindings = (ROOT / "engine/src/xrGame/xr_level_controller.cpp").read_text(encoding="utf-8")
    menu = (ROOT / "gamedata/scripts/modxml_coop_menu.script").read_text(encoding="utf-8")

    assert "iGetAsyncKeyState(DIK_HOME)" in voice
    assert "get_action_dik(kCOOP_RADIO_PANEL" not in voice
    assert '"coop_radio_panel", kCOOP_RADIO_PANEL' not in bindings
    assert "kb_coop_radio_panel" not in menu
