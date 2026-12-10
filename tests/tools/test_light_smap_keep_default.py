from native_slice import ROOT


def test_lamp_shadow_map_cache_is_disabled_by_default_but_remains_opt_in():
    source = ROOT / "engine/src/Layers/xrRender/lights_render.cpp"
    commands = ROOT / "engine/src/Layers/xrRender/xrRender_console.cpp"

    assert "int ps_keep = 0;" in source.read_text(encoding="utf-8-sig")
    assert 'CMD4(CCC_Integer, "r4_light_smap_keep", &light_smap_keep::ps_keep, 0, 1);' in commands.read_text(
        encoding="utf-8-sig"
    )
