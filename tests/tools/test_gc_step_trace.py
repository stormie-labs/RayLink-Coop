"""Measure both Lua GC paths with the frame probe's one measurer: the regular step of the level and the parallel task's loop.

The real CLevel::script_gc, CLevel::LuaGC and the engine's GC task run against a scripted lua_gc, clock and cycle counter.
The level part builds without the renderer define, as xrGame does, and writes into the sample the engine part binds.
"""
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, declaration, definition, scratch

pytestmark = pytest.mark.native

ENGINE = ROOT / "engine/src/xrEngine"
GAME = ROOT / "engine/src/xrGame"
FIXTURE = Path(__file__).parent / "fixtures/gc_step_trace.cpp"


def test_both_gc_paths_fill_one_frame_sample_and_cost_nothing_unbound():
    steps = "\n".join(declaration(GAME, signature) for signature in ("int psLUA_GCSTEP =", "int psLua_ParallelGCStep ="))
    lens = ENGINE.parent / "Layers/xrRender/coop"
    code = (FIXTURE.read_text(encoding="utf-8")
            .replace("// LENS_WAIT", definition(lens, "class Waiting") + ";")
            .replace("// LEVEL_STEPS", steps)
            .replace("// SCRIPT_GC", definition(GAME, "void CLevel::script_gc()"))
            .replace("// PARALLEL_STEP", definition(GAME, "int CLevel::LuaGC()"))
            .replace("// GC_LIMIT", declaration(ENGINE, "int psLua_ParallelGC_CallAmount ="))
            .replace("// GC_TASK", definition(ENGINE, "static auto LuaGC = []()") + ";"))
    with scratch("gc-step-trace") as work:
        units = []
        for unit in ("level", "engine"):
            path = work / f"{unit}.cpp"
            path.write_text(f"#define GC_{unit.upper()}_UNIT\n" + code, encoding="utf-8")
            units.append(path)
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX /utf-8 /DRAYLINK_DX12", units, work / "gc_step_trace.exe",
                    [ENGINE, GAME])
        done = subprocess.run([exe], cwd=work, capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stdout + done.stderr
