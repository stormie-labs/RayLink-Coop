"""Compile the NPC production paths with a local xrGame fixture.

Run with python -I tests/test_s6_npc_paths.py. Use --head to check behavioral
parity against engine HEAD, or --source-dir for a copy with probe edits.
"""

import argparse
import io
import posixpath
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "tools"))
from native_slice import block, build, declaration, definition, scratch  # noqa: E402
ENGINE = ROOT / "engine"
SOURCE = ENGINE / "src/xrGame/coop"
FIXTURE = Path(__file__).with_suffix(".inc")


def definitions(source, *heads, indent=""):
    return "\n\n".join(block(source, head, indent) for head in heads)


def fixture(source):
    entities = source("coop_entities.cpp")
    events = source("coop_events.cpp")
    level_mode = source("srv/coop_srv_mode.cpp")
    dispatch = definitions(level_mode, "void level_entity_up(", indent="\t")
    xfer = source("srv/coop_levels_xfer.cpp") + source("srv/coop_levels_xfer_state.h") + source("srv/coop_levels_xfer_send.cpp")
    spawn_commit = source("coop_spawn_commit.cpp")
    process_spawn = source("../xrServer_process_spawn.cpp")
    spawn_send = process_spawn[process_spawn.index("NET_Packet Packet;"):process_spawn.index("\n\tif (!tpExistedEntity)", process_spawn.index("NET_Packet Packet;"))]
    parts = {
        "ONLINE_SET_WIRE": "namespace coop {\n" + definitions(source("../../xrCoop/coop_protocol.cpp"), "bool OnlineSetCompleteMsg::write(", "bool OnlineSetCompleteMsg::read(") + "\n}",
        "OBSERVER": definitions(source("coop_alife.cpp"), "float observer_distance("),
        "APPLY": definitions(entities, "bool client_applying(", "ClientApply::ClientApply(", "ClientApply::~ClientApply("),
        "SPAWN": definitions(entities, "bool online_here(", "bool read_packet(", "void read_placement(",
                             "void client_on_spawn(") + "\n" + definition(entities, "void apply_switch(") + "\n" + definition(entities, "void apply_group_switch(") + "\n" + definition(entities, "void host_send_online_to("),
        "ALIFE_ENTITY": definition(source("coop_world.cpp"), "CSE_Abstract* alife_entity("),
        "SQUAD_BOUND": definition(source("coop_alife.cpp"), "bool squad::bound("),
        "ROSTER_HASH": definition(source("coop_roster.cpp"), "void client_on_hash("),
        "ROSTER_APPLY": definition(source("coop_roster.cpp"), "void client_on_roster("),
        "ROSTER_COLLECT": definition(source("coop_roster.cpp"), "struct MirrorBodyGap") + ";\n" + definition(source("coop_roster.cpp"), "void collect_rows(") + "\n" + definition(source("coop_roster.cpp"), "void queue_body_confirmations("),
        "COMMIT_STATE": "\n\n".join([
            definition(spawn_commit, "struct Pending") + ";",
            declaration(spawn_commit, "xr_map<u16, Pending> g_pending"),
            declaration(spawn_commit, "xr_map<u16, std::pair<const CSE_ALifeDynamicObject*, u16>> g_mirror_spent"),
            definition(spawn_commit, "struct Held") + ";",
            declaration(spawn_commit, "xr_map<u16, Held> g_held"),
            declaration(spawn_commit, "u32 g_held_full"),
            declaration(spawn_commit, "u64 g_token"),
            declaration(spawn_commit, "constexpr u64 kMaxWaitMs"),
            declaration(spawn_commit, "constexpr u64 kTrailerMagic"),
            declaration(spawn_commit, "constexpr u32 kTrailerSize"),
            definition(spawn_commit, "struct Ticket") + ";",
            *(definition(spawn_commit, signature) for signature in (
                "Pending* pending(u16 id)", "Pending* pending(const CSE_ALifeDynamicObject* e)",
                "CSE_ALifeOnlineOfflineGroup* squad_of(", "bool mirror_body(", "bool mirror_desired(", "u64 begin(", "Ticket ticket(", "void fail(", "void report(",
                "Result body_result(", "bool has_pending_member(", "Why cause(", "u32 retries_of(", "void log_failure(",
                "Hold* hold_of(", "bool respawn_body(", "bool respawn_member(", "void finish_squad(",
            )),
        ]),
        "COMMIT_DECLARATIONS": "\n\n".join([
            definition(source("coop_spawn_commit.h"), "class SwitchScope") + ";",
            definition(source("coop_spawn_commit.h"), "class Receipt") + ";",
            declaration(source("coop_spawn_commit.h"), "bool stamp_local_spawn("),
        ]),
        "COMMIT_HOOKS": "\n\n".join([
            *(definition(spawn_commit, signature) for signature in (
                "SwitchScope::SwitchScope(CSE_ALifeDynamicObject*", "SwitchScope::SwitchScope(CSE_ALifeOnlineOfflineGroup*",
                "SwitchScope::~SwitchScope(", "bool stamp_local_spawn(", "void discard(", "Receipt::Receipt(",
                "Receipt::~Receipt(", "bool Receipt::no_factory(", "bool Receipt::bad_read(", "void Receipt::defer(",
                "bool mirror_body_missing(", "bool mirror_spawn_pending(", "void repair_mirror(", "void forget(u16 id)\n{", "bool online_for_publication(", "void reset()", "void frame()",
            )),
            *(definition(spawn_commit, signature) for signature in ("bool defer_local_spawn(",) if signature in spawn_commit),
        ]),
        "STOCK_SEND": spawn_send.replace("coop::spawn_commit::", "npc_fixture::spawn_commit::"),
        "CONNECT_SPAWN": definition(source("../xrServer_CL_connect.cpp"), "void xrServer::Perform_connect_spawn(").replace(
            "coop::spawn_commit::", "npc_fixture::spawn_commit::"),
        "ENTITY_HOOKS": definitions(entities, "bool host_records(", "void host_on_entity_registered(",
                                    "void host_on_entity_released("),
        "EVENT_RECORDS": definitions(events, "struct ParentChange", "struct Death"),
        "EVENT_HOOKS": definitions(events, "void host_on_parent_changed(", "void host_on_death("),
        "UP_RECORD": definitions(xfer, "struct Up", indent="\t"),
        "UP_HOOKS": definitions(xfer, "void up_spawned(", "void xfer_on_released(", "void up_parent(", "void up_died("),
        "BIND_SQUAD": definition(source("srv/coop_levels_alife.cpp"), "grant::Refusal bind_squad("),
        "LEVEL_DISPATCH": dispatch,
    }
    cpp = FIXTURE.read_text(encoding="utf-8")
    for name, body in parts.items():
        marker = f"// PRODUCTION_{name}"
        assert cpp.count(marker) == 1, marker
        cpp = cpp.replace(marker, body)
    return cpp


def build_runner(work, code, coop):
    cpp = work / "npc_paths.cpp"
    cpp.write_text(code, encoding="utf-8")
    return build(work, "cl /nologo /std:c++17 /EHsc /utf-8 /W4", [cpp, coop / "coop_wire.cpp"], work / "npc_paths.exe",
                 includes=[ROOT / "tests", coop])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--head", action="store_true")
    sources.add_argument("--source-dir", type=Path, default=SOURCE)
    args = parser.parse_args()

    def source(name):
        if args.head:
            path = posixpath.normpath(f"src/xrGame/coop/{name}")
            data = subprocess.check_output(["git", "-C", str(ENGINE), "show", f"HEAD:{path}"])
            return data.decode("utf-8-sig").replace("\r\n", "\n")
        return (args.source_dir / name).read_text(encoding="utf-8-sig")

    code = fixture(source)
    with scratch("npc_paths") as work:
        # Compile the wire implementation and headers from the same tree as the extracted functions.
        tree = args.source_dir.resolve().parents[1]
        if args.head:
            archive = subprocess.check_output(["git", "-C", str(ENGINE), "archive", "--format=zip", "HEAD", "src/xrCoop"])
            with zipfile.ZipFile(io.BytesIO(archive)) as files:
                files.extractall(work)
            tree = work / "src"
        runner = build_runner(work, code, tree / "xrCoop")
        return subprocess.run([str(runner)], cwd=work, timeout=30).returncode


if __name__ == "__main__":
    raise SystemExit(main())
