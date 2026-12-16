"""Exercise the actor's load against local controls and the incoming host packet."""
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, _source, build, code, definition

GAME = ROOT / "engine/src/xrGame"
CORE = GAME / "coop"


@pytest.fixture(scope="module")
def actor_controls(module_work):
    source = (Path(__file__).parent / "fixtures/client_controls.cpp").read_text(encoding="utf-8")
    actor = definition(GAME, "void CActor::load(IReader& input_packet)")
    join = code(CORE, "void client_load_world(std::vector<u8>& data)\n{")
    assert join.index("client_controls::before_world_load();") < join.index("mgr().set_phase(Phase::LoadingWorld)")
    assert join.index("mgr().set_phase(Phase::LoadingWorld)") < join.index("start server(")
    header = definition(_source(CORE, "void before_world_load();"), "namespace coop::client_controls")
    impl = definition(_source(CORE, "void before_world_load()\n"), "namespace coop::client_controls")
    source = source.replace("// CONTROLS", header + "\n" + impl)
    path = module_work / "actor.cpp"
    path.write_text(source.replace("// ACTOR", actor), encoding="utf-8")
    return build(module_work, "cl /nologo /std:c++17 /O2 /utf-8 /EHsc", [path], module_work / "actor.exe")


@pytest.mark.parametrize("role", ["client", "reconnect", "transition", "single", "host", "other", "outside"])
def test_actor_controls(actor_controls, role):
    result = subprocess.run([actor_controls, role], capture_output=True, timeout=10)
    assert result.returncode == 0, (role, result.returncode, result.stderr)


def test_gear_restored_before_live_reset():
    live = code(_source(CORE, "entities::on_client_live();"), "void on_client_live()")
    reset = code(_source(CORE, "\tinstrument_reset();"), "void reset()")
    gear = code(CORE, "void equip_reset()\n{")
    assert "equip_reset();" in reset
    assert "g_gear_table.clear();" in gear
    assert live.index("players::restore_gear_modes();") < live.index("players::reset();")
