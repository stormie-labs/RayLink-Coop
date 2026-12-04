"""A holder change from the decider and a hand-over the level holds, cut out of the engine and run over stubs.

coop_events.cpp step_parent applies the decider's EntityParent on a mirror (a co-op client, a server player's client, a map
server): it gives the ownership event to this machine's server at once, which accepts it when SOME game object not marked
for destruction stands under the holder's id (is_object_valid_on_svclient). A stale copy under the id of a new entity passes
that check. The step now asks xrCoop/coop_spawn_wait_rules.h parent_step_end about the game object under the item's id and
under the new holder's id, and waits while a copy stands, while an object is on its way out, or while an online holder's own
object is still to come; a copy that stands for an entity offline here is passed by (the ALife way). client_hold_event holds
a hand-over while the level's server has the entity of its id registered and its object is still to come (SPAWN_ANTIFREEZE).
The rules have their own tests (tests/test_spawn_wait_rules.cpp); this pins the engine's use of them
(fixtures/parent_step_wait.cpp)."""
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, definition

EVENTS = ROOT / "engine/src/xrGame/coop/coop_events.cpp"


@pytest.fixture(scope="module")
def parent_step_runner(module_work):
    parts = [definition(EVENTS, "enum class Step : u8") + ";", definition(EVENTS, "struct ParentTarget") + ";"]
    parts += [definition(EVENTS, signature) for signature in (
        "CGameObject* valid_go(u16 id)",
        "spawn_wait::StepEnd step_end_of(u16 id)",
        "Step parent_step_waits(u16 item, u16 id, u16 holder)",
        "Step step_parent(u16 item, const ParentTarget& t)",
        "spawn_wait::EventKind event_kind(u16 type)",
        "bool client_hold_event(u16 dest, u16 type)",
    )]
    (module_work / "parent_step.inc").write_text("\n".join(parts), encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/parent_step_wait.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /W3 /Od /utf-8", [fixture], module_work / "parent_step_wait.exe",
                 includes=[module_work, ROOT / "engine/src/xrCoop"])


@pytest.mark.parametrize("scenario", [
    # the bug: a stale copy (or an object on its way out) under the new holder's or the item's id
    "copy-holder-online", "copy-holder-offline", "copy-item-online", "copy-item-offline", "transfer-after-wait",
    # an online holder whose object is still to come: no offline-online round of the item
    "holder-to-come",
    # as before: a copy that may not leave, a live holder, an offline holder, outside a mirror
    "player-copy", "live-holder", "offline-holder", "not-a-mirror",
    # the level's hold of a hand-over whose new object is still to come
    "hold-coming", "hold-gone", "hold-copy", "hold-bounded", "hold-not-a-mirror",
])
def test_a_move_waits_for_the_object_in_its_way(parent_step_runner, scenario):
    run = subprocess.run([str(parent_step_runner), scenario], capture_output=True, text=True, timeout=10)
    assert run.returncode == 0, run.stdout + run.stderr
