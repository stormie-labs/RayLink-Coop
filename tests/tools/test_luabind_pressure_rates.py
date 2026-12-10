from native_slice import ROOT


def test_luabind_object_capture_reports_safe_per_class_pressure_rates():
    source = ROOT / "engine/src/xrGame/lua_sampler.cpp"
    header = ROOT / "engine/src/xrGame/lua_sampler.h"
    implementation = source.read_text(encoding="utf-8-sig")

    assert "const double rate = s > 0.0 ? 1.0 / s : 0.0;" in implementation
    assert "objects made (%.1f/s)" in implementation
    assert "net uncollected (%7.1f/s)" in implementation
    assert "live object_rep userdata in this library instance %llu" in implementation
    object_rep = (ROOT / "engine/src/3rd party/luabind/luabind/src/object_rep.cpp").read_text(encoding="utf-8-sig")
    assert "s_live_object_reps.fetch_add(1, std::memory_order_relaxed);" in object_rep
    assert "s_live_object_reps.fetch_sub(1, std::memory_order_relaxed);" in object_rep
    assert "*payload_bytes = live * sizeof(object_rep);" in object_rep
    assert "live luabind object_rep count from this library instance" in header.read_text(encoding="utf-8-sig")
