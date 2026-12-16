"""Exercise Release inventory and server handlers with the project's LuaJIT and mode answers."""
import os
from pathlib import Path
import subprocess

import pytest

from inventory_slice import inventory_lifetime
from native_slice import ROOT, build, definition
import check_gates

HANDLERS = {
    "inventory": [
        "void CInventory::Take(", "bool CInventory::Ruck(", "bool CInventory::DropItem(",
        "bool CInventory::Slot(", "bool CInventory::Belt(", "bool CInventory::InSlot(",
        "bool CInventory::CanPutInSlot(", "bool CInventory::CanPutInBelt(",
        "void CInventory::Activate(", "void CInventory::UpdateDropTasks(", "void CInventory::UpdateDropItem(",
        "bool CInventory::CanTakeItem(", "bool CInventory::CanPutInRuck(",
        "void CInventoryItem::net_Destroy()", "void CScriptGameObject::IterateRuck(",
    ],
    "alife": [
        "void CALifeSimulatorBase::release(", "void CALifeSimulatorBase::unregister_object(",
        "void CALifeGraphRegistry::detach(", "void CSE_ALifeDynamicObject::detach(",
        "IC void CALifeLevelRegistry::add(", "IC void CALifeLevelRegistry::remove(",
        "void CALifeGraphRegistry::remove(",
    ],
    "destroy": [
        "xr_string xrServer::ent_name_safe(",
        "void game_sv_GameState::u_EventGen(", "bool xrServer::Process_event_reject(", "void xrServer::Process_event_destroy(",
    ],
    "events": [
        "void host_discard()", "container::DestroyRecord last_destroy(u16 id)\n{",
        "void host_on_destroy(const CSE_Abstract* entity)\n{",
    ],
    "reservation": ["u16 reserved(u16 id)\n{"],
    "moves": [
        "bool item_dying(u16 item)", "void log_script_move_refused(",
        "bool host_transfer_item(u16 item, u16 from, u16 to)\n{",
    ],
}


@pytest.fixture(scope="module")
def lifetime(module_work):
    engine = Path(os.environ.get("COOP_ENGINE_SRC") or ROOT / "engine/src")
    coop = engine / "xrGame/coop"
    lifetime = inventory_lifetime(coop)
    (module_work / "lifetime.inc").write_text(lifetime, encoding="utf-8")
    destroy_log = definition(coop, "struct DestroyLog")
    (module_work / "destroy_log.inc").write_text(destroy_log + ";", encoding="utf-8")
    counters = definition(coop, "struct ScriptMoveCounters")
    (module_work / "counters.inc").write_text(counters + ";", encoding="utf-8")
    entity_hooks = [
        definition(coop, "bool game_vertex_known(u16 vertex)\n{"),
        definition(coop, "void detach_on_release(CALifeGraphRegistry& graph, CSE_ALifeDynamicObject* parent,\n"
                         "    CSE_ALifeInventoryItem* item, bool alife_query)\n{"),
        # The comment above the definition keeps the header's declaration out of the search.
        definition(coop, "// authorize destroying an offline item, or the new occupant of a reused id.\n"
                         "bool destroy_children("),
    ]
    (module_work / "entity_hooks.inc").write_text("\n".join(entity_hooks), encoding="utf-8")
    for part, signatures in HANDLERS.items():
        bodies = [definition(engine / "xrGame", signature) for signature in signatures]
        (module_work / f"{part}.inc").write_text("\n".join(bodies), encoding="utf-8")
    game = engine / "xrGame"
    actor = definition(game, "void CActor::OnEvent(")
    obj = definition(game, "void CGameObject::OnEvent(")
    # Only ownership and destroy events are delivered here. Omit unrelated input and hit cases.
    handlers = [
        actor[:actor.index("case GE_INV_ACTION:")] + "}}",
        obj[:obj.index("case GE_HIT:")] + obj[obj.index("case GE_DESTROY:"):],
        definition(game, "bool CLevel::IsServer()"),
        definition(game, "void CAI_Trader::OnEvent("),
        definition(game, "void CInventoryBox::OnEvent("),
        definition(game, "void CInventoryBox::net_Relcase("),
        definition(game, "void CInventoryBox::AddAvailableItems("),
        definition(game, "bool InventoryUtilities::GreaterRoomInRuck("),
        definition(game, "void CUIActorMenu::UpdateDeadBodyBag("),
        definition(game, "void CAI_Stalker::OnEvent("),
        definition(game, "void CAI_Stalker::on_ownership_reject("),
        definition(game, "void CLevel::cl_Process_Event("),
    ]
    (module_work / "delivery.inc").write_text("\n".join(handlers), encoding="utf-8")
    # The initiator's own destroy request and its message to the local server.
    initiator = [definition(game, f"void CGameObject::{name}(") for name in ("u_EventGen", "u_EventSend", "DestroyObject")]
    (module_work / "game_object.inc").write_text("\n".join(initiator), encoding="utf-8")
    switch = [definition(coop, sig) for sig in ("bool keeps_debug_flags() {", "bool on() { return keeps_debug_flags()")]
    (module_work / "switch.inc").write_text("\n".join(switch), encoding="utf-8")
    mirror = [definition(coop, sig) for sig in ("bool lua_client()\n{", "bool lua_mirror() {")]
    (module_work / "mirror.inc").write_text("\n".join(mirror), encoding="utf-8")
    stack = definition(coop, "void frames_of(lua_State* L, xr_vector<xr_string>& frames, size_t limit)\n{")
    (module_work / "stack.inc").write_text("namespace coop::lua_errors {\n" + stack + "\n}", encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/inventory_lifetime.cpp"
    return build(module_work, "cl /nologo /MD /EHsc /std:c++17 /O2 /utf-8 /W3", [fixture],
                 module_work / "lifetime.exe",
                 includes=[module_work, ROOT / "tests", engine / "xrCoop", engine / "xrServerEntities", engine / "3rd party/luajit-2/src"],
                 libs=[check_gates.lua51_lib(ROOT)])


@pytest.mark.parametrize("scenario", [
    "reservation", "retry-destroy", "remote-destroy", "remote-permanent", "remote-exhausted", "remote-nested", "alife-vertex", "alife-graph", "alife-release", "alife-release-vertex", "alife-release-graph", "stale-budget", "box-cost",
    "offline-child", "reused-child", "blocked-child", "wire", "alife", "stale", "lost", "orphan", "undefined", "box", "box-failed", "box-legacy", "box-release",
    "trader", "handover", "ordered", "foreign", "direct-foreign", "pure", "demo",
    "drop", "off", "mismatch", "other", "absent", "npc-parent", "pack", "release", "budget", "history", "quiet",
    "clean", "mixed", "active", "inactive", "belt", "damaged", "direct", "quickswitch", "retake", "combined", "reuse", "bulk", "trade", "npc", "actor",
])
@pytest.mark.parametrize("role", ["coop_host", "coop_client", "map_server", "world_server", "server_client", "none"])
def test_lifetime(lifetime, scenario, role):
    env = {**os.environ, **{k: str(v) for k, v in check_gates.script_inputs(ROOT)}}
    run = subprocess.run([lifetime, scenario, role], cwd=ROOT, capture_output=True, text=True, timeout=15, env=env)
    if scenario in ("bulk", "box-cost"):
        print(role, run.stdout)
    assert run.returncode == 0, f"{role} {scenario} exit {run.returncode:#x}\n" + run.stdout + run.stderr


@pytest.mark.parametrize("args", [("unknown", "none"), ("clean", "unknown")])
def test_bad_input(lifetime, args):
    assert subprocess.run([lifetime, *args], timeout=15).returncode == 2
