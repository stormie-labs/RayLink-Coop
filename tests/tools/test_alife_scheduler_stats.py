"""Regression checks for disabled A-Life scheduled-object timing."""

from native_slice import ROOT, definition


def test_scheduled_object_timing_skips_qpc_when_statistics_are_disabled():
    source = ROOT / "engine/src/xrGame/alife_schedule_registry.h"
    update = definition(source, "IC void operator()(_iterator& i, u64 cycle_count) const")

    assert "const bool gather_stats = g_bEnableStatGather != FALSE;" in update
    assert "const u64 t0 = gather_stats ? CPU::QPC() : 0;" in update
    assert update.index("(*i).second->update();") < update.index("if (gather_stats)")
    assert "lua_sampler::object(lua_sampler::alife, e ? e->name() : nullptr);" in update
    assert "lua_sampler::object(lua_sampler::alife, nullptr);" in update
    assert "double(CPU::QPC() - t0)" in update
