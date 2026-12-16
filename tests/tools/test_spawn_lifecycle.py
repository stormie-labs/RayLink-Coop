"""Run the level sender, stalker export, ALife squad rollback and profile resolver on the same mode answers as native."""
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, declaration, definition, _source


@pytest.fixture(scope="module")
def spawn_runner(module_work: Path) -> Path:
    engine = ROOT / "engine/src"
    game = engine / "xrGame"
    core = game / "coop"
    server = engine / "xrServerEntities"

    def cut(name, where, *signatures):
        bodies = [definition(where, sig) + (";" if sig.startswith("struct ") else "") for sig in signatures]
        (module_work / (name + ".inc")).write_text("\n".join(bodies), encoding="utf-8")

    debug = _source(core, "bool keeps_debug_flags() {")
    cut("landing_cancel", core, "void cancel() {")
    state = debug[debug.index("ServerState g_server;"):debug.index("Stats g_stats;") + len("Stats g_stats;")]
    state += "\n" + declaration(debug, "u32 g_story_lines = ")
    (module_work / "debug_state.inc").write_text(state, encoding="utf-8")
    cut("debug", debug, "bool keeps_debug_flags()", "const StateMsg& seen_or_empty()", "void server_changed()",
        "void client_on_state(", "void keep_own_flags_through_next_reset()", "void reset()\n", "bool on()",
        "bool diagnostics_on()", "uint8_t flags(PeerId peer)", "bool anyone_has(uint8_t flag)", "void write_with_world(Writer& w)",
        "void client_on_world_state(const StateMsg& m)")
    cut("crash", core, "void on_crash()\n")
    cut("load", core, "void client_load_world(std::vector<u8>& data)\n")
    cut("prepared", core, "std::vector<u8> prepared_blob(u16 proxy,")
    # A save that arrives while this player sits in a car waits for his detach, then loads.
    cut("arrival", core, "bool prepared_save_awaited()\n", "void on_blob_complete(PeerId from, u32, u32 kind, std::vector<u8>& data)\n",
        "void client_seat_holds(u64 now)\n")
    cut("blob", core, "std::vector<u8> world_blob(u16 proxy, const xr_vector<u16>& online, const std::vector<u8>& engine_part,\n"
        "    const std::vector<u8>& script_part)\n")
    # Each sender's own statement: a route that writes its save another way is a route the state may miss.
    for route, signature in [("player", "bool host_send_save(PeerId from, const PeerInfo& p_ref, CSE_ALifeHumanStalker& proxy_ref)\n"),
                             ("bridge", "void serve_bridge(PeerId bridge)\n")]:
        (module_work / (route + ".inc")).write_text(declaration(definition(core, signature), "std::vector<u8> blob = "),
                                                    encoding="utf-8")
    cut("world", core, "CSE_Abstract* alife_entity(u16 id)\n", "CGameObject* object_here(u16 id)\n")
    cut("save", core, "bool world_save(const char* name, std::vector<u8>& engine_part, std::vector<u8>& script_part)\n")
    cut("join", core, "bool world_is_mirror()\n")
    cut("lookup", game, "IC CSE_ALifeDynamicObject* CALifeObjectRegistry::object(")
    cut("iterator", game, "IC void CSSafeMapIterator::remove(",
        "IC void CSSafeMapIterator::update_next(")
    cut("level", game, "IC void CALifeLevelRegistry::remove(",
        "IC CSE_ALifeDynamicObject* CALifeLevelRegistry::object(")
    cut("scheduled", game, "IC CSE_ALifeSchedulable* CALifeScheduleRegistry::object(")
    cut("scheduler", game, "void CALifeScheduleRegistry::add(",
        "void CALifeScheduleRegistry::remove(")
    cut("vertex", core, "bool game_vertex_known(u16 vertex)\n")
    cut("graph", game, "void CALifeGraphRegistry::add(",
        "void CALifeGraphRegistry::remove(", "void CALifeGraphRegistry::attach(")
    cut("group", game, "CSE_ALifeOnlineOfflineGroup::MEMBER* CSE_ALifeOnlineOfflineGroup::member(",
        "void CSE_ALifeOnlineOfflineGroup::switch_offline(", "void CSE_ALifeOnlineOfflineGroup::switch_online(")
    cut("switch", game, "struct remove_non_alife_controlled_predicate",
        "void CALifeSwitchManager::remove_online(", "void CALifeSwitchManager::add_online(")
    cut("children", game, "void add_offline_impl(CSE_ALifeDynamicObject* object, const xr_vector<ALife::_OBJECT_ID>& saved_children,\n"
        "                      const bool& update_registries)\n",
        "void add_online_impl(CSE_ALifeDynamicObject* object, const bool& update_registries)\n")
    # reset, frame and Pending have homonyms in other namespaces.
    commit = _source(core, "void finish_squad(CSE_ALifeOnlineOfflineGroup& group)\n")
    events = _source(core, "IdentityCounters g_ic;")
    cut("records", commit, "struct Pending\n", "struct Held\n")
    cut("commit", core, "Pending* pending(u16 id)\n",
        "Pending* pending(const CSE_ALifeDynamicObject* e)\n",
        "CSE_ALifeOnlineOfflineGroup* squad_of(const CSE_ALifeDynamicObject* e)\n",
        "Result body_result(const CSE_ALifeDynamicObject* e)\n",
        "Why cause(const CSE_ALifeDynamicObject* e)\n",
        "u32 retries_of(const CSE_ALifeDynamicObject* e)\n",
        "Hold* hold_of(const CSE_ALifeDynamicObject& squad, bool make)\n",
        "void forget(u16 id)\n",
        "bool respawn_body(CSE_ALifeDynamicObject& e, bool update_registries, u32 tries)\n",
        "bool respawn_member(CSE_ALifeOnlineOfflineGroup& group, CSE_ALifeMonsterAbstract& member, u32 came)\n",
        "void finish_squad(CSE_ALifeOnlineOfflineGroup& group)\n")
    cut("spawn", core, "void check_profile(CSE_Abstract* entity)\n", "void BodySpawn::close()\n",
        "BodySpawn::~BodySpawn()",
        "bool BodySpawn::run(CObject* object, CSE_Abstract* entity)\n",
        "bool export_pending(CObject* object)\n",
        "void trace_squad_offline(const CSE_ALifeOnlineOfflineGroup& squad)\n",
        "bool bound_offline_member(const CSE_ALifeDynamicObject* member)\n",
        "bool restore_member(CSE_ALifeDynamicObject* e)\n",
        "bool mirror_body(const CSE_ALifeDynamicObject* e)\n",
        "bool mirror_desired(const CSE_ALifeDynamicObject* e)\n",
        "u64 begin(const CSE_ALifeDynamicObject* e, bool squad)\n",
        "void fail(Pending& p, Why why)\n", "void log_failure(const CSE_ALifeDynamicObject& e, Why why)\n",
        "SwitchScope::SwitchScope(CSE_ALifeDynamicObject* e, bool update_registries)",
        "SwitchScope::SwitchScope(CSE_ALifeOnlineOfflineGroup* squad)", "SwitchScope::~SwitchScope()\n")
    cut("session", commit, "void reset()\n", "void frame()\n")
    cut("counters", core, "struct IdentityCounters\n")
    cut("event_reset", events, "void host_discard()\n", "void reset()\n")
    cut("stale", core, "void log_stale_export(u16 id, const CObject& object, const CSE_Abstract* entity, bool unregistered)\n")
    cut("make", game, "void CLevel::g_sv_Spawn(CSE_Abstract* E, coop::spawn_commit::Receipt* receipt)")
    cut("location", game, "bool CSE_ALifeDynamicObject::synchronize_location()\n",
        "IC void CALifeGraphRegistry::change(")
    cut("diagnostics", core, "namespace spawn_diagnostics\n{\nnamespace\n")
    cut("source", core, "const char*& current()\n", "bool filter() {", "bool control_ready(CObject* object) {")
    cut("remote", core, "void log_empty_export(CGameObject* obj)\n")
    cut("events", core, "bool client_export_allowed(CObject* obj)\n",
        "bool client_update_mismatch(CSE_Abstract* e, u32 read, u32 size)\n")
    cut("send", game, "void CLevel::ClientSend()")
    cut("stalker", game, "void CAI_Stalker::net_Export(")
    stock = _source(server, "shared_str CSE_ALifeTraderAbstract::specific_character()")
    limits = [line for line in stock.splitlines() if line.startswith(("#define RANK_DELTA", "#define REPUTATION_DELTA"))]
    (module_work / "limits.inc").write_text("\n".join(limits), encoding="utf-8")
    cut("trader", server, "void CSE_ALifeTraderAbstract::STATE_Write(",
        "void CSE_ALifeTraderAbstract::STATE_Read(",
        "shared_str CSE_ALifeTraderAbstract::specific_character()")
    cut("init", server, "void CCharacterInfo::Init(CSE_ALifeTraderAbstract* trader)")
    fixture = Path(__file__).with_name("fixtures") / "spawn_lifecycle.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /utf-8 /O2", [fixture, engine / "xrCoop" / "coop_wire.cpp"], module_work / "spawn.exe",
                 includes=[module_work, engine, engine / "xrCoop", ROOT / "tests"])


@pytest.mark.parametrize("mode", ["coop_host", "coop_client", "world_server", "map_server", "server_client", "none"])
@pytest.mark.parametrize("scenario", ["disconnect", "mixed", "scheduler", "graph", "spawn", "assertion",
                                      "selection", "sender", "budget", "reject", "quiet", "within", "across",
                                      "authority", "mass", "session", "first_load", "allocations", "thresholds",
                                      "independent", "index", "reused", "overflow", "cause", "ring_reset", "ring_race",
                                      "held_lock", "seated_load", "crash_permission", "crash_next", "crash_reset", "crash_output"])
def test_spawn_lifecycle(spawn_runner, mode, scenario):
    done = subprocess.run([spawn_runner, mode, scenario], capture_output=True, text=True, timeout=15)
    assert done.returncode == 0, done.stdout + done.stderr
