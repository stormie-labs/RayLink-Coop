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
