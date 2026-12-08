"""Run script-sound finalizers inside the engine's parallel collector and drain at its frame join."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, definition

ENGINE = ROOT / "engine/src/xrEngine"
GAME = ROOT / "engine/src/xrGame"


def gc_task():
    return definition(ENGINE / "EngineThreading.cpp", "static auto LuaGC = []()")


def test_only_the_parallel_gc_task_marks_the_steps():
    task = gc_task()
    scope = "script_sound_deferred::ParallelGCScope"
    assert scope in task, "the LuaGC task does not mark its worker"
    assert task.index(scope) < task.index("do\n") < task.index("Device.LuaGC()")
    game_thread = definition(ENGINE / "EngineThreading.cpp", "void XRay::Engine::GameThread()")
    assert game_thread.count(scope) == 1
    assert game_thread.index("secondary_tasks.run(LuaGC)") < game_thread.index("seqFrameMT.Process")


@pytest.mark.parametrize("function", ["on_idle", "Run"])
def test_drain_follows_frame_and_shutdown_joins(function):
    body = definition(ENGINE / "device.cpp", f"void CRenderDevice::{function}()")
    assert re.search(r"secondary_tasks\.wait\(\);\s*script_sound_deferred::drain\(\);", body), (
        f"{function} must drain deferred sounds immediately after joining its tasks"
    )


@pytest.mark.parametrize("debug", [False, True], ids=["release", "debug"])
def test_sound_finalization_on_gc_and_ordinary_threads(tmp_path, debug):
    fixture = (Path(__file__).parent / "fixtures/script_sound_gc.cpp").read_text(encoding="utf-8")
    destructor = definition(GAME / "script_sound.cpp", "CScriptSound::~CScriptSound()")
    idle = definition(ENGINE / "device.cpp", "void CRenderDevice::on_idle()")
    after_join = idle.split("secondary_tasks.wait();", 1)[1].split("if (psLua_ParallelGC_debug", 1)[0]
    # The stock tree has no deferred module. Its real destructor, GC task and empty post-join
    # slice still compile, so a regression reports the worker's sound-core call at runtime.
    for source in GAME.glob("script_sound_deferred.*"):
        if source.suffix in (".h", ".cpp"):
            shutil.copyfile(source, tmp_path / source.name)
    (tmp_path / "stdafx.h").write_text("", encoding="ascii")
    path = tmp_path / "script_sound_gc.cpp"
    path.write_text(fixture.replace("// SCRIPT_DESTRUCTOR", destructor)
                    .replace("// GC_TASK", gc_task() + ";").replace("// AFTER_JOIN", after_join), encoding="utf-8")
    flags = "cl /nologo /EHsc /std:c++17 /W4 /Od /utf-8" + (" /DDEBUG" if debug else "")
    exe = build(tmp_path, flags, [path], tmp_path / "script_sound_gc.exe")
    result = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
