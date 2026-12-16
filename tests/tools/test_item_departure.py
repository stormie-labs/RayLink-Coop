"""Execute the production handlers with the two mode answers and a delayed transport."""
from pathlib import Path
import subprocess

import pytest
from native_slice import ROOT, build, definition


def upgrade_entries(core, module_work):
    ui = definition(core.parent / "UI", "void CUIInventoryUpgradeWnd::OnMesBoxYes()")
    script = definition(core.parent, "bool CScriptGameObject::InstallUpgrade(")
    (module_work / "entries.inc").write_text(ui + "\n" + script, encoding="utf-8")
    manager = definition(core.parent, "bool Manager::upgrade_install(")
    (module_work / "upgrade.inc").write_text(manager, encoding="utf-8")


def test_upgrade_dialog_can_call_the_item_gate():
    """The dialog and the give menu use this Lua entry before changing inventory."""
    import re

    registration = definition(ROOT / "engine/src/xrGame/coop", "void register_inventory_lua(lua_State* L)\n")
    entries = re.findall(r'\{\s*"can_give_item"\s*,\s*&([\w:]+)\s*\}', registration)
    assert entries == ["lua_can_give_item"]
    assert "lua_api::fill(L, nullptr, fns)" in registration
    modules = definition(ROOT / "engine/src/xrGame/coop", "void register_module_tables(lua_State* L)\n")
    assert "requests::register_inventory_lua(L)" in modules


def test_relocated_upgrade_handlers(module_work):
    tmp_path = module_work / "relocated"
    tmp_path.mkdir()
    core = tmp_path / "coop"
    core.mkdir()
    ui = tmp_path / "UI"
    ui.mkdir()
    (ui / "dialog.cpp").write_text("void CUIInventoryUpgradeWnd::OnMesBoxYes() {}")
    (tmp_path / "items.cpp").write_text("bool CScriptGameObject::InstallUpgrade(int) {}\nbool Manager::upgrade_install(int) {}")
    upgrade_entries(core, tmp_path)
    assert (tmp_path / "entries.inc").read_text().count("{}") == 2
    assert (tmp_path / "upgrade.inc").read_text().endswith("{}")


@pytest.fixture(scope="module")
def departure(module_work):
    engine = ROOT / "engine/src"
    core = engine / "xrGame/coop"

    def emit(name, *signatures, suffix=""):
        body = "\n".join(definition(core, s) + suffix for s in signatures)
        (module_work / (name + ".inc")).write_text(body, encoding="utf-8")

    emit("ids", "inline bool arg_number(lua_State* L, int idx, double& out)",
         "inline bool arg_whole(lua_State* L, int idx, double lo, double hi, double& out)",
         "inline bool arg_whole_u32(lua_State* L, int idx, double max, uint32_t& out)",
         "inline bool arg_object_id(lua_State* L, int idx, uint16_t& out)")
    emit("spawn", "bool inventory_sealed()\n{", "bool client_forward_spawn(CSE_Abstract* e)\n{")
    spawn = definition(core, "void host_on_spawn(PeerId from, Reader& r)\n{")
    (module_work / "lease_reply.inc").write_text(definition(spawn, "if (s.id != kNoId && s.parent == q.proxy)"), encoding="utf-8")
    emit("grant", "void client_on_lease(PeerId from, Reader& r)\n{")
    emit("diagnostic", "bool filter_spawn(NET_Packet& P)\n{")
    emit("result", "void client_on_result(PeerId, Reader& r)\n{\n\tconst u32 seq = r.u32();\n\tconst bool accepted = r.boolean();")
    apply = definition(core, "ApplyVerdict apply_entry(PeerId author, const journal::Entry& e, uint8_t& why, uint32_t epoch, Origin origin)")
    (module_work / "parent.inc").write_text(definition(apply, "case H::Parent:"), encoding="utf-8")
    emit("states", "struct BoardState\n{", "struct LoadState\n{", suffix=";")
    emit("world", "struct WorldJoin\n{", suffix=";")
    emit("seats", "void host_seat(PeerId peer, LevelId level, bool in_world)\n{",
         "void host_player_moves(PeerId peer, LevelId target)\n{", "void host_player_in_world(PeerId peer)\n{")
    emit("installs", "void join_install_world(Session& s)\n{", "void join_install_map(Endpoint& world)\n{")
    emit("map_done", "bool journal_done(uint32_t origin, uint32_t seq, const std::string& answer, bool probe, uint16_t effect)")
    emit("journal", "void host_take_done(PeerId from, const journal::Entry& e,", "bool journal_object(u8 op, const journal::ObjectHead& h, const Writer& layout)\n{",
         "template <class B>\nbool journal_body(u8 op, const B& body, u16 id)\n{",
         "void client_send_journal()\n{", "static void client_send_markers()\n{", "void host_on_level_journal(PeerId from, Reader& r)\n{")
    emit("world_frame", "lua_errors::LogBudget& flush_refused()\n{", "void print_move_status()\n{",
         "levels::wire::LevelFlushMsg::Parent move_parent_state(u16 item)\n{",
         "bool move_parent_matches(const levels::wire::LevelFlushMsg::Parent& expected)\n{",
         "uint32_t next_move_flush()\n{", "void on_level_move(PeerId from, const levels::wire::LevelMoveMsg& m)\n{",
         "void map_on_move_flush(PeerId from, Reader& r)\n{", "void request_move(PeerId from, Reader& r)\n{",
         "void move_parent_refused(PeerId bridge, Reader layout)\n{", "void move_flushed(PeerId bridge, uint32_t round)\n{", "void join_world_frame()\n{")
    action = definition(core, "void send_action(const Action& a)\n{")
    (module_work / "leased_send.inc").write_text(definition(action, "case Act::Spawn:"), encoding="utf-8")
    (module_work / "transfer.inc").write_text(definition(action, "case Act::Move:"), encoding="utf-8")
    emit("queues", "u32 track(Msg type, u16 item)\n{", "bool inventory_pending_locked()\n{", "bool inventory_pending(u64& timeouts)\n{",
         "bool seal_inventory()\n{", "bool queued_take(const Action& a)\n{",
         "void client_object_destroyed(u16 local_id)\n{", "void reopen_inventory()\n{", "void resume_creates()\n{",
         "bool can_queue_mutation_locked(u16 id, bool mirror_live)\n{",
         "bool client_move(u16 local_item, u16 from, u16 to, const Fvector* pos, u8 flags)\n{")
    emit("take", "inline bool take_move()")
    emit("ask", "void client_ask_entity(u16 id_host, u8 what, u64 birth)\n{")
    emit("roster", "bool host_answer_copy(PeerId from, u16 id, u8& what, u64 birth, CSE_ALifeDynamicObject* e)\n{",
         "void host_on_entity_request(PeerId from, Reader& r)\n{")
    emit("upgrade_gate", "bool can_install_upgrade(u16 local_item) {")
    emit("event_gate", "bool can_start_item_event(u16 local_item)\n{")
    emit("detach", "bool client_detach_silencer(CWeaponMagazined* weapon, const char* section)\n{")
    emit("purchase_type", "struct UpgradePurchase\n{", suffix=";")
    emit("purchase", "UpgradePurchase::UpgradePurchase(CInventoryItem* item, u16 mechanic)",
         "UpgradePurchase::~UpgradePurchase()",
         "bool claim_upgrade_payment(u16 local_item, u16& mechanic, u32& paid, u32& hold)\n{")
    emit("buy_event", "void client_item_event(u16 local_item, u16 ge_type, const void* data, u32 size)\n{")
    emit("money_holds", "void client_expire(u32 key)\n{", "void client_on_balance(PeerId from, Reader& r)\n{", "u32 client_hold(u32 amount)\n{", "void client_release(u32 key)\n{",
         "void reset()\n{\n\tg_book.reset();")
    emit("rebuild", "void client_ask_rebuild(const Rebuild& rb)", "void client_unkeep_rebuild(u16 local_item, const Rebuild& rb)",
         "void client_destroy_for_rebuild(u16 local_item)\n{", "void client_rebuild_act(u16 local_item, rebuild::Act act, u32 hold)\n{",
         "bool client_rebuild_item(u16 local_item, u32 hold)\n{", "void client_pump_rebuilds()\n{",
         "void client_host_has_none(u16 local_id)\n{", "void client_reset_rebuilds()\n{")
    emit("inflight", "struct Rebuild\n{", "struct Inflight\n{", "struct ItemEventBody\n{", suffix=";")
    emit("payment", "bool read_item_event(Reader& r, ItemEventBody& b)")
    (module_work / "event_send.inc").write_text(definition(action, "case Act::ItemEvent:"), encoding="utf-8")
    flush = definition(core, "void client_flush()\n{")
    (module_work / "expire.inc").write_text(definition(flush, "for (auto it = g_inflight.begin(); it != g_inflight.end();)"), encoding="utf-8")
    upgrade_entries(core, module_work)
    emit("admit", "int lua_can_give_item(lua_State* L)\n{")
    emit("refund", "CSE_Abstract* lua_create(const char* section, const Fvector& pos, u32 level_vertex, u16 game_vertex, u16 parent,\n    bool register_now, int ammo)\n{")
    emit("items", "void replay_reports()\n{", 'void frame()\n{\n\tPROF_EVENT("coop/coop_items/frame')
    emit("handlers", "u32 board_signature(const transition::Status& st)\n{",
         "void host_board_send(const transition::Status& st, u64 now)\n{",
         "void client_on_transition_state(PeerId from, Reader& r)\n{",
         "void transition_world_replaced()\n{", "bool transition_cancel()\n{",
         "bool group_moves() {", "bool inventory_departing()\n{", "void host_on_transition_vote(PeerId from, Reader& r)\n{",
         "void move_out(const levels::wire::LevelMoveMsg& m, u64 now)\n{",
         "bool client_send_move(const levels::wire::LevelMoveMsg& m, u64 now)\n{",
         "void client_level_move(u16 changer, u64 now)\n{", "void client_seat_holds(u64 now)\n{",
         "void client_on_level_move_result(PeerId from, Reader& r)\n{",
         "void transition_step(u64 now)\n{", "void host_board_step(u64 now)\n{",
         "void client_request_level_change(NET_Packet& P)\n{")
    fixture = Path(__file__).parent / "fixtures/item_departure.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /utf-8",
                 [fixture, engine / "xrCoop/coop_wire.cpp"],
                 module_work / "departure.exe", includes=[module_work, engine / "xrCoop", engine])


@pytest.mark.parametrize("scenario", [
    "server-done", "coop-idle-all", "server-parent-snapshot", "coop-idle-loss", "coop-idle-silence", "server-parent-noop", "server-parent-ground", "server-parent-box", "server-parent-player", "server-parent-left", "server-parent-early", "server-parent-repair", "server-parent-fetched", "server-parent-rejoin", "server-parent-reinstall",
    *[f"{mode}-{case}" for mode in ("coop", "server") for case in (
        "balance-first", "exit-buy", "late-yes", "late-no", "lost-buy", "recycled", "other-world", "replacement", "grant", "diagnostic", "addon", "upgrade", "script-upgrade", "reuse", "probe", "queued", "intermediate", "denied", "invalid-id", "spawn", "child")],
    "coop-wire", "coop-lease-timeout", "server-lease-timeout", "coop-receipt", "server-receipt", "coop-empty", "server-empty",
    "coop-manual", "coop-retry", "coop-paced", "coop-seal", "server-seal", "server-unseal",
    "coop-early-cancel", "coop-lost-cancel", "coop-report-retry",
    "server-failed", "server-not-ready", "coop-malformed", "server-map-log", "coop-world-reset", "coop-foreign",
    "server-stale-item", "server-stale-source", "server-stale-target", "server-wrong-section", "server-short-repair",
    "server-detach", "server-queue", "coop-queue", "server-limit", "server-go", "coop-direct", "coop-force", "server-stale", "server-together", "server-replace", "coop-edge",
    "server-frame", "coop-frame", "server-budget", "server-return", "server-parent-refused", "server-parent-gap",
])
def test_departure(departure, scenario):
    result = subprocess.run([departure, scenario], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, (scenario, result.returncode, result.stdout, result.stderr)
