"""Run the client's real move queue and pace a single inventory click over multiple frames."""
from pathlib import Path
import subprocess

import pytest
from native_slice import ROOT, build, definition


@pytest.fixture(scope="module")
def queue(module_work):
    engine = ROOT / "engine/src"
    core = engine / "xrGame/coop"
    flush = definition(core, "void client_flush()\n{")
    dispatch, marker, _ = flush.partition("for (auto it = g_inflight.begin(); it != g_inflight.end();)")
    assert marker and "send_action(a)" in dispatch
    take = definition(core, "bool queued_take(const Action& a)\n{")
    destroyed = definition(core, "void client_object_destroyed(u16 local_id)\n{")
    (module_work / "pace.inc").write_text(take + "\n" + dispatch + "}\n", encoding="utf-8")
    (module_work / "destroy.inc").write_text(destroyed, encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/loot_queue.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /utf-8", [fixture],
                 module_work / "loot.exe", includes=[module_work, engine / "xrCoop"])


@pytest.mark.parametrize("case", ["bulk", "second", "source", "item", "world", "local", "mixed", "reuse", "burst", "loose", "applied"])
def test_loot_queue(queue, case):
    result = subprocess.run([queue, case], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
