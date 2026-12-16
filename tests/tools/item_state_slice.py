"""Build the inventory and travel fixture from complete engine definitions."""
from pathlib import Path
import re
import sys

from native_slice import ROOT, declaration, definition


def generate(root: Path, out: Path) -> None:
    sources = [p.read_text(encoding="utf-8-sig") for p in root.rglob("*.cpp")]
    inventory = next(s for s in sources if "struct ItemData\n{" in s)
    types = [declaration(inventory, "constexpr u8 kBlobVersion"), "using Blob = std::vector<u8>;"]
    for head in ("enum class Op : u8", "enum Tag : u8", "struct ItemData", "struct SpawnReq", "struct Owned",
                 "struct TakeBase", "struct HeldState", "struct Pending", "enum class Access : u8", "enum class Reason : u8",
                 "struct Stats", "struct Stream", "struct Caps"):
        types.append(definition(inventory, head + "\n{") + ";")
    for name in ("xr_map<u16, Owned> g_owned", "xr_vector<u16> g_touched", "xr_vector<SpawnReq> g_spawns",
                 "bool g_scan_now", "xr_map<u16, Blob> g_sent", "xr_map<u16, itemtags::FieldVersions> g_versions",
                 "xr_map<u16, itemtags::FieldVersions> g_applied", "xr_map<u16, u8> g_staged_uses",
                 "xr_map<u16, owner::CounterHistory> g_uses_history"):
        types.append(declaration(inventory, name))
    for name in ("kScanMs", "kModifyScanMs", "kEnforceMs", "kPendingMs", "kTakeBaseMs", "kMadeHereMs",
                 "kFlagAuthority", "kFlagDecider", "kJoinHeldMax"):
        types.append(declaration(inventory, re.search(r"^constexpr \w+ " + name + " =", inventory, re.M)[0]))
    scan = any("struct TravelScan\n{" in source for source in sources)
    # Earlier engines have no scan replies. Supply storage only for the fixture's unused member.
    types.append(definition(root, "struct TravelScan\n{") + ";" if scan else "struct TravelScan {};")
    revisions = "ItemReports g_reports" in inventory
    if revisions:
        types.extend(['#define ITEM_REVISIONS 1', '#include "xrGame/coop/coop_item_reports.h"', declaration(inventory, "ItemReports g_reports")])
        if "evicted" in (root / "coop_item_reports.h").read_text(encoding="utf-8-sig"):
            types.append("#define ITEM_EVICTIONS 1")
    if "bool g_host_precaching" in inventory:
        types.append(declaration(inventory, "bool g_host_precaching"))
    (out / "item_arrival.inc").write_text(definition(root, "struct Arrival\n{") + ";\n", encoding="utf-8")
    if scan:
        types.append("#define ITEM_SCAN_WIRE 1")
    fares = any("bool host_take_fares()" in s for s in sources)
    quoted = any("bool host_quotes_current()" in s for s in sources)
    if fares:
        types.extend(["#define TRANSITION_FARES 1", "#define BOARD_QUOTES 1"])
    (out / "item_state_types.inc").write_text("\n".join(types), encoding="utf-8")

    item_sources = [source for source in sources if re.search(r"^namespace (?:coop::)?items\s*\{", source, re.M)]

    def function(head: str, *, items: bool = False) -> str:
        where = item_sources if items else sources
        match, = ((source, m.group()) for source in where for m in
                      re.finditer("^" + re.escape(head) + r"[^;\n]*\n\{", source, re.M))
        return definition(match[0], match[1][:-1])

    book = root / "coop_money.cpp"
    charges = []
    if fares:
        charges = [definition(book, "struct Debit\n{") + ";",
                   *(declaration(book, name) for name in ("std::vector<Debit> g_debits", "bool g_returning", "u64 g_retry_return",
                                                               "u32 g_return_failures", "constexpr u32 kReturnLogEvery")),
                   *(function(head) for head in ("bool host_can_pay(", "bool host_return_fares(", "bool host_fares_ready(",
                                                  "void host_close_fares(", "bool host_charge_fares("))]
    (out / "item_charges.inc").write_text("\n".join(charges), encoding="utf-8")

    methods = [function(head) for head in (
        "void put(Writer& w, Tag", "void write_data(const ItemData&", "bool read_data(const u8* data, size_t size, ItemData&",
        "void capture_blob(CInventoryItem*", "void attach_versions(ItemData&", "itemtags::FieldVersions versions_in(",
        "void capture_report(u16", "void write_state(Writer& w, u16 host_id, const char* section", "void send_state(CInventoryItem*",
        "void scan_local(bool", "void send_foreign(xr_vector", "void send_spawns(xr_vector", "void touch(CInventoryItem*",
        "bool client_spawn_ammo(", "void writer_set_staged(", "void apply_staged_uses()", "void stage_uses(u16",
        "void item_versions_arrive(u16")]
    if revisions:
        methods[:0] = [function("void send_report(", items=True), function("void replay_reports(", items=True)]
    (out / "item_state_methods.inc").write_text("\n".join(methods), encoding="utf-8")

    receive = [function(head, items=True) for head in (
        "bool same_upgrades(", "u32 carried_tags(", "owner::CounterHistory uses_history_in(", "void apply_entity(CSE_Abstract*",
        "bool client_apply(u16", "void client_on_state(Reader&", "void process_pending(u64",
        "u32 host_rounds(", "void host_on_spawn_ammo(", "bool host_validate_kind(", ("bool " if revisions else "void ") + "host_on_state(PeerId", "bool hold_state_of_joining(",
        "void on_item_state(PeerId", "void host_on_peer_in_world(PeerId")]
    receive.extend(function(head, items=True) for head in ("void on_peer_left(PeerId", "void host_world_replaced()"))
    if scan:
        receive.append(function("void send_travel_scan(PeerId", items=True))
    if revisions and scan:
        receive.extend(function(head, items=True) for head in ("bool reports_applied(", "void answer_travel_scan("))
    receive.insert(0, definition(root, "float dequant(u16 q)"))
    receive.extend(function(signature, items=True) for signature in ("void frame()", "void reset()"))
    (out / "item_receive.inc").write_text("\n".join(receive), encoding="utf-8")

    host = definition(root, "void host_on_level_change(const CSE_ALifeCreatureActor& actor)\n")
    take = function("void condition_carry_take(u32")
    extras = function("bool condition_carry_extras(u32")
    carry = definition(root, "struct ConditionCarry\n{") + ";"
    move = function("void move_out(const levels::wire::LevelMoveMsg&")
    request = function("void client_request_level_change(NET_Packet&")
    # Resolve the item calls made by the hooks. The original hooks have no such dependencies.
    calls = sorted(set(re.findall(r"items::(\w+)\(", host + take + extras + move + request)))
    deps = [function("void " + name + "(") for name in calls]
    if "items::CarriedCondition" in carry:
        deps.insert(0, definition(root, "struct CarriedCondition\n{") + ";")
    if "CALifeObjectRegistry&" not in extras:
        extras += """
bool condition_carry_extras(u32 epoch, u16& stance, u16& torch, CALifeObjectRegistry&)
{
    return condition_carry_extras(epoch, stance, torch);
}
"""
    stored = [function("static void store_actor_conditions(")] if "static void store_actor_conditions(" in "".join(
        source for source in sources) else []
    hooks = ["namespace items {", *deps, "}", *stored, host, carry, "ConditionCarry g_carry;", take, extras, move, request]
    prepared = any("bool host_prepare_destination(" in s for s in sources)
    if any("void host_join_incomplete(" in s for s in sources):
        hooks.extend(["namespace net {", function("void host_join_incomplete("), "}"])
    hooks.extend(["namespace net {", definition(root, "bool host_queue_overflow(PeerId to) {"), "}"])
    served = [function("bool host_serves_current_world()")] if any(
        "bool host_serves_current_world()" in source for source in sources) else []
    session = (ROOT / "engine/src/xrCoop/coop_session.cpp").read_text(encoding="utf-8-sig")
    hooks.extend(["namespace coop {", *(definition(session, sig) for sig in (
        "JoinGate::Verdict JoinGate::request(", "bool JoinGate::loaded(", "void JoinGate::world_replaced(", "void JoinGate::forget(")), "}",
        "namespace net {", function("void host_drop(PeerId"), "}"])
    hooks.extend(["namespace sync {", function("void host_begin_join(PeerId"), function("void host_end_join(PeerId"),
                  definition(root, "bool host_peer_joining(PeerId id) {"), "}",
                  "namespace join {", *served, function("void on_world_created()"), function("u16 proxy_of_peer(PeerId"), function("bool host_player_in_world(u16"),
                  function("CObject* player_body_here(PeerId"), "}", "using namespace join;",
                  function("void transition_step(u64")])
    if quoted:
        hooks.extend([function("float host_distance("), function("bool host_roster_matches("), function("bool host_reoffer("),
                      function("bool host_quotes_current(")])
    hooks.append(function("void host_on_transition_vote(PeerId"))
    if fares:
        hooks.append(function("void host_traveller_gone(PeerId"))
    hooks.extend(["#define PROF_EVENT(x) ((void)0)", "namespace join {",
                  declaration(root, "constexpr const char* kJoinQueueOverflow ="),
                  declaration(root, "constexpr u64 kJoinTimeoutMs ="),
                  definition(root / "coop_join.cpp", "void on_peer_left(PeerId id)"),
                  *(function(head) for head in ("bool host_rejoin_peer(", "void server_player_came(",
                    "void server_player_in_world(", "void player_world_loaded(", "void host_watch_joins(",
                    "void host_join_request(", "void player_join_request(", "void client_on_session_reset(")), "}", "#undef PROF_EVENT",
                  "namespace coop::levels {", function("bool journal_fresh_join("), "}",
                  function("void report_join_overflows()")])
    # Run the world journal's complete FreshJoin branch without unrelated entity operations.
    fresh = definition(function("ApplyVerdict apply_entry(PeerId author,"), "if (e.op == H::FreshJoin)")
    hooks.extend(["namespace coop::levels {",
                  "bool apply_fresh_join(PeerId author, const journal::Entry& e) {",
                  "using H = wire::LevelEntityHead; uint8_t why = 0; const LevelId level = 42;",
                  fresh, "return false;", "}", "}"])
    hooks.extend(["namespace sync {", definition(root, "void forget_joining_peer(PeerId id) {"),
                  definition(root, "const PeerStep kPeerLeft[] = {") + ";",
                  definition(root, "void on_peer_left(PeerId id) { run(kPeerLeft"), "}",
                  definition(root, "struct Mover\n{") + ";",
                  function("xr_vector<Mover> host_pick_movers(")])
    if scan:
        hooks.extend(["namespace join {", function("void on_travel_scan(PeerId"), "}",
                      function("bool host_movers_ready(")])
    if prepared:
        hooks.extend(function(head) for head in ("bool read_destination(", "bool same_destination(",
                                                  "bool host_bind_destination(", "bool host_prepare_destination(",
                                                  "void host_load_watch("))
    hooks.extend([function("bool host_release(u32"), function("u32 board_signature("), function("void host_board_send(")])
    if fares:
        hooks.extend(function(head) for head in ("void host_cancel_attempt(", "bool host_take_fares()", "void host_commit(u64"))
    hooks.extend([function("void host_board_step(u64"),
                  function("void client_on_transition_state(")])
    (out / "item_level_change.inc").write_text("\n".join(hooks), encoding="utf-8")


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
