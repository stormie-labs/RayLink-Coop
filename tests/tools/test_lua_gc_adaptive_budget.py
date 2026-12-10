"""Regression checks for the opt-in adaptive Lua GC worker path."""

from native_slice import ROOT, definition


def test_adaptive_gc_is_opt_in_and_keeps_the_existing_fixed_slice_path():
    level = ROOT / "engine/src/xrGame/Level.cpp"
    commands = ROOT / "engine/src/xrGame/console_commands.cpp"
    source = level.read_text(encoding="utf-8-sig")
    lua_gc = definition(level, "int CLevel::LuaGC()")

    assert "int psLua_GCAdaptiveBudget = 0;" in source
    assert 'CMD4(CCC_Integer, "lua_gc_adaptive_budget", &psLua_GCAdaptiveBudget, 0, 1);' in commands.read_text(
        encoding="utf-8-sig"
    )
    assert "if (adaptive_enabled)" in lua_gc
    assert "lua_gc(L, LUA_GCXRTIMEDSTEP, slice_us)" in lua_gc
    assert "const int userdata_kb = lua_gc(L, LUA_GCXRUDATABYTES, 0) >> 10;" in lua_gc
    assert "adaptive_budget.observe(elapsed_us, debt_kb, heap_kb, userdata_kb);" in lua_gc
    assert "if (psLua_GCWorkerSliceUs)" in lua_gc
    assert "lua_gc(L, LUA_GCXRTIMEDSTEP, psLua_GCWorkerSliceUs)" in lua_gc
    assert "adaptive_was_enabled = adaptive_enabled;" in lua_gc
