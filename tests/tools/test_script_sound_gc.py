"""Run script-sound finalizers inside the engine's parallel collector and drain at its frame join."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, declaration, definition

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
    scheduling = (ENGINE / "frame_trace_scope.h").read_text(encoding="utf-8")
    assert scheduling.index("RL_FRAME_QUEUE(LuaGC)") < scheduling.index("tasks.run(task)")
    assert game_thread.index("RunLuaGC(Device.secondary_tasks, LuaGC)") < game_thread.index("seqFrameMT.Process")


def check_joined_drain(body: str, *, timed: bool) -> None:
    join = r"secondary_tasks\.wait\(\);\s*"
    drain = r"script_sound_deferred::drain\(\);"
    if timed:
        join = r"\{\s*RL_FRAME_SPAN\(Join\);\s*" + join + r"}\s*"
        drain = r"\{\s*RL_FRAME_SPAN\(Sound\);\s*" + drain
    match = re.search(join + drain, body)
    assert match, "deferred sounds must drain immediately after the task join"
    assert body.count("script_sound_deferred::drain();") == 1


@pytest.mark.parametrize("function", ["on_idle", "Run"])
def test_drain_follows_frame_and_shutdown_joins(function):
    body = definition(ENGINE / "device.cpp", f"void CRenderDevice::{function}()")
    check_joined_drain(body, timed=function == "on_idle")


@pytest.mark.parametrize("debug", [False, True], ids=["release", "debug"])
def test_sound_finalization_on_gc_and_ordinary_threads(tmp_path, debug):
    fixture = (Path(__file__).parent / "fixtures/script_sound_gc.cpp").read_text(encoding="utf-8")
    destructor = definition(GAME / "script_sound.cpp", "CScriptSound::~CScriptSound()")
    idle = definition(ENGINE / "device.cpp", "void CRenderDevice::on_idle()")
    check_joined_drain(idle, timed=True)
    header = (ENGINE / "device.h").read_text(encoding="utf-8-sig")
    fields = header.split("xr_delegate<void()> ModelDefferClear;", 1)[1].split("// LuaGC", 1)[0]
    includes = "\n".join(line for line in header.splitlines()
                         if line.startswith(('#include "frame_work.h"', "#include <atomic>")))
    limit = declaration(ENGINE / "EngineThreading.cpp", "int psLua_ParallelGC_CallAmount =")
    begin = idle.index("Device.isRendering = true;")
    dispatch = idle.index("secondary_tasks.run(&XRay::Engine::GameThread)")
    end = idle.index("Device.isRendering = false;")
    assert begin < dispatch < idle.index("seqRender.Process") < end < idle.index("secondary_tasks.wait();")
    begin_frame = idle[begin:idle.index("Device.LuaGCCount = 0;") + len("Device.LuaGCCount = 0;")]
    end_frame = declaration(idle, "Device.isRendering = false")
    # The fixture joins its own worker. Preserve everything up to the next frame step,
    # including both timing scopes, and remove only the join already performed.
    start = idle.index("RL_FRAME_SPAN(Join);")
    block = idle[idle.rindex("{", 0, start):idle.index("if (psLua_ParallelGC_debug", start)]
    assert block.count("secondary_tasks.wait();") == 1
    after_join = block.replace("secondary_tasks.wait();", "")
    for source in GAME.glob("script_sound_deferred.*"):
        if source.suffix in (".h", ".cpp"):
            shutil.copyfile(source, tmp_path / source.name)
    (tmp_path / "stdafx.h").write_text("", encoding="ascii")
    path = tmp_path / "script_sound_gc.cpp"
    path.write_text(fixture.replace("// SCRIPT_DESTRUCTOR", destructor)
                    .replace("// DEVICE_INCLUDES", includes).replace("// DEVICE_FIELDS", fields)
                    .replace("// BEGIN_FRAME", begin_frame).replace("// END_FRAME", end_frame)
                    .replace("// GC_LIMIT", limit)
                    .replace("// GC_TASK", gc_task() + ";").replace("// AFTER_JOIN", after_join), encoding="utf-8")
    flags = "cl /nologo /EHsc /std:c++17 /W4 /utf-8" + (" /Od /DDEBUG" if debug else " /O2")
    # GAME: coop/coop_vm_entry.h, which script_sound_deferred.h includes for the collector's entry into the Lua state
    exe = build(tmp_path, flags, [path], tmp_path / "script_sound_gc.exe", [ENGINE, GAME])
    result = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
