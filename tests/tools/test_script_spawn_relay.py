"""A script create into a player's character on the deciding process reaches the player's machine, a bolt too.

The stock creates of alife_simulator_script.cpp that end in xrServer::Process_spawn (alife():create into an online parent,
alife():register of a temporary object) are cut out of the engine with the relay they hand their entity to and run over stubs
of the stock ALife (fixtures/script_spawn_relay.cpp): an entity the ALife saves goes out with the registry's EntitySpawn, one it
leaves out (a bolt: CSE_ALifeItemBolt::can_save is false) only with EntityLocal, and only when a player's character holds it
(the debug spawner's bolts for a player, a script's reward into his character). One that this process's own actor or an NPC
holds is announced to nobody, as before. One case per process kind, path and holder."""
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, definition


@pytest.fixture(scope="module")
def relay_runner(module_work):
    game = ROOT / "engine/src/xrGame"
    fixture = (Path(__file__).parent / "fixtures/script_spawn_relay.cpp").read_text(encoding="utf-8")
    fixture = fixture.replace("// RELAYS_AS_LOCAL", definition(ROOT / "engine/src/xrCoop/coop_spawn.h", "inline bool relays_as_local("))
    fixture = fixture.replace("// RELAYED_SPAWN", definition(game / "coop", "CSE_Abstract* relayed_spawn(CSE_Abstract* created)\n{"))
    script = game / "alife_simulator_script.cpp"
    fixture = fixture.replace("// STOCK_CREATES", "\n".join(definition(script, signature) for signature in (
        "CSE_Abstract* CALifeSimulator__spawn_item2(", "CSE_Abstract* reprocess_spawn(")))
    source = module_work / "script_spawn_relay.cpp"
    source.write_text(fixture, encoding="utf-8")
    return build(module_work, "cl /nologo /EHsc /std:c++17 /W3 /Od /utf-8", [source], module_work / "script_spawn_relay.exe")


@pytest.mark.parametrize("kind, section, call, holder", [
    # Co-op: the host's script creates into a client's character (the debug spawner, a reward) and into his items
    ("coop_host", "bolt", "create", "player"),
    ("coop_host", "bolt", "register", "player"),
    ("coop_host", "bolt", "create", "player_item"),
    ("coop_host", "weapon", "create", "player"),
    # Co-op: the host's own actor and an NPC keep a bolt to the host, as before
    ("coop_host", "bolt", "create", "own"),
    ("coop_host", "bolt", "create", "npc"),
    # Server: the map server's script creates into the character of a player of its map
    ("map_server", "bolt", "create", "player"),
    ("map_server", "bolt", "register", "player"),
    ("map_server", "bolt", "create", "player_item"),
    ("map_server", "weapon", "create", "player"),
    ("map_server", "weapon", "register", "player"),
    ("map_server", "bolt", "create", "npc"),
    ("world_server", "bolt", "create", "player"),
    # the players' machines ask the decider; single player tells nobody
    ("coop_client", "bolt", "create", "player"),
    ("coop_client", "bolt", "register", "player"),
    ("server_client", "bolt", "create", "player"),
    ("none", "bolt", "create", "player"),
])
def test_script_create_reaches_the_holders_machine(relay_runner, kind, section, call, holder):
    result = subprocess.run([str(relay_runner), kind, section, call, holder], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
