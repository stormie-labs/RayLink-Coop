"""A bolt the deciding process makes by script in a player's character reaches his machine exactly once, through the engine.

The stock script creates of alife_simulator_script.cpp, the relay they hand their entity to (coop_events.cpp relayed_spawn,
host_relay_local_spawn; xrCoop/coop_spawn.h relays_as_local) and his machine's apply of the EntityLocal (coop_events.cpp
client_on_entity_local, coop_join.h to_local) are cut out of the engine and run as two machines over stubs of the stock ALife and
xrServer (fixtures/player_bolt_once.cpp). A bolt cannot be saved (CSE_ALifeItemBolt::can_save is false), so the registry's
EntitySpawn never carries it: in Co-op the host decides for every character, in the server mode the map server of his map; the
world server, which has no game object of his character, makes it with the registering spawn_item. The creates are those of the
scripts: the debug spawner's basic kit (F7, coop_debug_cmds.script BASIC_KIT) and a new character's kit (coop_menu_char.script
apply_kit: a faction's free kit of new_game_loadouts.ltx, one bolt among saved items; tests/lua/test_new_character_bolt.lua
checks the scripts' side). A repeat of every message changes nothing. The decider's own actor and an NPC keep their bolts."""
from pathlib import Path
import re
import subprocess

import pytest

from native_slice import ROOT, build, definition

# the shape of a faction's free kit (one bolt line with value_1 false among items the ALife saves)
KIT = ("novice_outfit", "device_pda_1", "wpn_pm", "bolt", "medkit", "ammo_9x18_fmj")


def basic_kit() -> tuple[str, ...]:
    """The F7 window's basic kit as coop_debug_cmds.script lists it."""
    text = (ROOT / "gamedata/scripts/coop_debug_cmds.script").read_text(encoding="utf-8")
    body = re.search(r"^BASIC_KIT = \{(.*?)^\}", text, re.S | re.M)
    assert body, "coop_debug_cmds.script: no BASIC_KIT table"
    items = tuple(re.findall(r'"([^"]+)"', body.group(1)))
    assert items.count("bolt") == 1, f"the basic kit has {items.count('bolt')} bolt(s): {items}"
    return items


@pytest.fixture(scope="module")
def bolt_runner(module_work):
    game = ROOT / "engine/src/xrGame"
    events = game / "coop/coop_events.cpp"
    join = game / "coop/coop_join.h"
    fixture = (Path(__file__).parent / "fixtures/player_bolt_once.cpp").read_text(encoding="utf-8")
    for mark, where, signature in (
        ("// RELAYS_AS_LOCAL", ROOT / "engine/src/xrCoop/coop_spawn.h", "inline bool relays_as_local("),
        ("// TO_LOCAL", join, "inline u16 to_local(u16 host_id)"),
        ("// TO_HOST", join, "inline u16 to_host(u16 local_id)"),
        ("// HOST_RELAY_LOCAL_SPAWN", events, "void host_relay_local_spawn(CSE_Abstract* entity)\n{"),
        ("// RELAYED_SPAWN", events, "CSE_Abstract* relayed_spawn(CSE_Abstract* created)\n{"),
        ("// CLIENT_ON_ENTITY_LOCAL", events, "void client_on_entity_local(PeerId, Reader& r)\n{"),
    ):
        fixture = fixture.replace(mark, definition(where, signature))
    script = game / "alife_simulator_script.cpp"
    fixture = fixture.replace("// STOCK_CREATES", "\n".join(definition(script, signature) for signature in (
        "CSE_Abstract* CALifeSimulator__spawn_item2(", "CSE_Abstract* reprocess_spawn(")))
    source = module_work / "player_bolt_once.cpp"
    source.write_text(fixture, encoding="utf-8")
    include = ROOT / "engine/src/xrCoop"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /W3 /Od /utf-8", [source, include / "coop_wire.cpp"],
                 module_work / "player_bolt_once.exe", includes=[include])


@pytest.mark.parametrize("game, scenario, times, items", [
    # Co-op: the host's kit of a client's new character and his F7 bolt reach the client once, a repeat changes nothing
    ("coop", "player", 1, "kit"),
    ("coop", "player", 2, "kit"),
    ("coop", "player", 1, "f7"),
    ("coop", "player", 2, "f7"),
    ("coop", "register", 1, "bolt"),
    # Co-op: a kit made while his character is offline at the host takes the registry's way, nothing with EntityLocal
    ("coop", "before_world", 1, "kit"),
    # Co-op: the host's own F7 bolt and an NPC's bolt stay at the host
    ("coop", "own", 1, "f7"),
    ("coop", "npc", 1, "bolt"),
    # Server: the map server of his map gives his F7 bolt once; the world server's kit for a character at a map server is
    # registered; an NPC's bolt stays at the map server
    ("server", "player", 1, "f7"),
    ("server", "player", 2, "f7"),
    ("server", "register", 1, "bolt"),
    ("server", "before_world", 1, "kit"),
    ("server", "npc", 1, "bolt"),
])
def test_a_players_bolt_reaches_his_machine_once(bolt_runner, game, scenario, times, items):
    sections = {"kit": KIT, "f7": basic_kit(), "bolt": ("bolt",)}[items]
    result = subprocess.run([str(bolt_runner), game, scenario, str(times), *sections], capture_output=True, text=True,
                            timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
