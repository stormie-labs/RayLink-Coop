"""coop.sync's queue of Lua calls lets go of a request's callback whatever happens to its answer
(engine/src/xrGame/coop/coop_sync_api.cpp).

A request's callback is a reference kept in the game's Lua state (coop_lua_fn.h). The queue holds at most kMaxCalls calls
and drops the oldest when full; an answer dropped that way kept its reference for good. The reference must be let go where
Lua runs (deliver_calls, the main thread), not in queue_call, which also runs on the ALife thread (on_entity_destroyed), and
never in a newer Lua state than the one it was kept in. The real queue_call, deliver_calls, deliver_answer and forget_lua run
over stubs (tests/tools/fixtures/sync_dropped_answer.cpp).
"""
import re
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, declaration, definition

SOURCE = ROOT / "engine/src/xrGame/coop/coop_sync_api.cpp"
# the queues of calls and of kept functions, as the source declares them
QUEUES = re.compile(r"^std::\w+<(?:Waiting|Call)>\s+g_\w+;.*$", re.M)


@pytest.fixture(scope="module")
def runner(module_work):
    text = SOURCE.read_text(encoding="utf-8-sig")
    types = "\n".join((
        definition(text, "struct Waiting\n{") + ";",
        definition(text, "struct Call\n{") + ";",
        declaration(text, "constexpr size_t kMaxCalls"),
        declaration(text, "constexpr u32 kCallsPerFrame"),
    ))
    queues = "\n".join(QUEUES.findall(text))
    assert "g_calls" in queues, "the queue of Lua calls (g_calls) is no longer a std container of Call: follow it here"
    functions = "\n".join(definition(text, head) for head in (
        "void pump_sync()\n{",
        "void forget_world_calls()\n{",
        "void queue_call(Call&& c)\n{",
        "void deliver_answer(Call& c)\n{",
        "void deliver_calls()\n{",
        "void forget_lua()\n{",
    ))
    fixture = (Path(__file__).parent / "fixtures/sync_dropped_answer.cpp").read_text(encoding="utf-8")
    fixture = (fixture.replace("// SLICE_TYPES", types).replace("// SLICE_GLOBALS", queues)
               .replace("// SLICE_FUNCTIONS", functions))
    path = module_work / "sync_dropped_answer.cpp"
    path.write_text(fixture, encoding="utf-8")
    return build(module_work, "cl /nologo /EHsc /std:c++17 /W3 /Od /utf-8", [path], module_work / "sync_dropped_answer.exe")


@pytest.mark.parametrize("mode", [
    "answer-pushes-answer-out",
    "change-pushes-answer-out",
    "dropped-then-new-state",
    "dropped-without-callback",
    "disconnected-before-delivery",
])
def test_a_dropped_answer_lets_its_callback_go_on_the_main_thread(runner, mode):
    result = subprocess.run([str(runner), mode], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
