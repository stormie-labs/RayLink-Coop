"""Compile the NPC production paths with a local xrGame fixture.

Run with python -I tests/test_s6_npc_paths.py. Use --head to check behavioral
parity against engine HEAD, or --source-dir for a copy with probe edits.
"""

import argparse
import io
import re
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


class Tree:
    """The engine sources a run reads: each definition is found by its signature in the source directories, never by file name."""

    ROOTS = ("src/xrGame/coop/", "src/xrGame/", "src/xrCoop/")

    def __init__(self, read, names):
        self.read = read  # relative name -> text
        self.names = sorted(n for n in names if n.endswith((".cpp", ".h")) and self._searched(n))
        self.cache = {}

    def _searched(self, name):
        # the co-op directory whole, the stock files beside it and the shared wire, one level each
        return name.startswith(self.ROOTS[0]) or any(name.startswith(r) and "/" not in name[len(r):] for r in self.ROOTS[1:])

    def text(self, name):
        if name not in self.cache:
            self.cache[name] = self.read(name)
        return self.cache[name]

    def owner(self, head, indent="", scope=None, optional=False, header=False):
        # the one file with a line that starts with `head` at `indent`; `scope`: only a file that opens that namespace;
        # `header`: a declaration other units see (a definition's file is passed over)
        pattern = re.compile("^" + re.escape(indent + head), re.M)
        key = head.split("(")[0].split()[-1].split("::")[-1]
        found = [n for n in self.names if (not header or n.endswith(".h")) and key in self.text(n)
                 and pattern.search(self.text(n)) and (scope is None or re.search(rf"namespace (\w+::)*{scope}\b", self.text(n)))]
        if not header and len(found) > 1:
            # a definition and the declaration its header gives the other units: the definition's file
            found = [n for n in found if n.endswith(".cpp")] or found
        if optional and not found:
            return None
        assert len(found) == 1, (head, scope, found)
        return self.text(found[0])

    def defs(self, *heads, indent="", scope=None):
        return "\n\n".join(block(self.owner(h, indent, scope), h, indent) for h in heads)

    def present(self, *heads):
        # the definitions a tree has: a snapshot from before a helper came has none of it, and its callers do without
        return "\n\n".join(block(src, h) for h in heads if (src := self.owner(h, optional=True)) is not None)

    def decl(self, head, scope=None, header=False):
        return declaration(self.owner(head, scope=scope, header=header), head)

    def defn(self, head, scope=None):
        return definition(self.owner(head, scope=scope), head)


def fixture(tree):
    stock = tree.owner("CSE_Abstract* xrServer::Process_spawn(")
    send_at = stock.index("NET_Packet Packet;")
    spawn_send = stock[send_at:stock.index("\n\tif (!tpExistedEntity)", send_at)]
    commit = "spawn_commit"  # the module's own helpers share common names (reset, frame, Pending) with others
    parts = {
        "ONLINE_SET_WIRE": "namespace coop {\n" + tree.defs("bool OnlineSetCompleteMsg::write(", "bool OnlineSetCompleteMsg::read(") + "\n}",
        "OBSERVER": tree.defs("float observer_distance("),
        "APPLY": tree.defs("bool client_applying(", "ClientApply::ClientApply(", "ClientApply::~ClientApply("),
        "SPAWN": tree.defs("bool online_here(", "bool read_packet(", "void read_placement(") + "\n" +
                 tree.defs("lifetime::Admit admit_spawn(") + "\n" +
                 tree.defs("void client_on_spawn(") + "\n" + tree.defn("void apply_switch(") + "\n" +
                 tree.defn("void apply_group_switch(") + "\n" + tree.defn("void host_send_online_to("),
        "ALIFE_ENTITY": tree.defn("CSE_Abstract* alife_entity("),
        "SQUAD_BOUND": tree.defn("bool squad::bound("),
        "ROSTER_HASH": tree.defn("void client_on_hash(PeerId, Reader& r)"),
        "ROSTER_APPLY": tree.defn("void client_on_roster("),
        # the copy's removal and the world's answer to a request, as the engine runs them
        "DESTROY": tree.defs("void client_remove(", "void client_apply_mirror_remove(", "void client_on_destroy("),
        "ITEM_REQUESTS": "\n".join([
            tree.decl("constexpr u64 kCopyNow", header=True),
            tree.decl("void client_ask_entity(", header=True),
            tree.defn("void client_ask_entity("),
        ]),
        "REBUILD_REQUEST": "\n".join([
            tree.decl("constexpr size_t kMaxRebuildChildren"),
            tree.defn("void client_ask_rebuild("),
        ]),
        "FLUSH_REQUEST": tree.defn("uint32_t next_move_flush("),
        "HOST_ANSWER": "\n\n".join([
            tree.decl("bool send_subtree(", header=True),
            tree.defs("void write_packet(", "Fvector placement_position(", "void write_placement(", "bool write_spawn(",
                      "bool host_send_spawn_to("),
            tree.decl("constexpr u32 kSubtreeDepth"),
            tree.defs("void send_below(", "bool send_subtree("),
            tree.present("bool host_answer_copy("),
            tree.defs("void host_on_entity_request("),
        ]),
        "ROSTER_COLLECT": tree.defn("struct MirrorBodyGap") + ";\n" + tree.defn("void collect_rows(") + "\n" +
                          tree.defn("void queue_body_confirmations("),
        "COMMIT_STATE": "\n\n".join([
            tree.defn("bool prefetch_with_owner(", commit),
            tree.defn("struct Pending", commit) + ";",
            tree.decl("xr_map<u16, Pending> g_pending", commit),
            tree.decl("xr_map<u16, std::pair<const CSE_ALifeDynamicObject*, u16>> g_mirror_spent", commit),
            tree.defn("struct Held", commit) + ";",
            tree.decl("xr_map<u16, Held> g_held", commit),
            tree.decl("u32 g_held_full", commit),
            tree.decl("u64 g_token", commit),
            tree.decl("constexpr u64 kMaxWaitMs", commit),
            tree.decl("constexpr u64 kTrailerMagic", commit),
            tree.decl("constexpr u32 kTrailerSize", commit),
            tree.defn("struct Ticket", commit) + ";",
            *(tree.defn(signature, commit) for signature in (
                "Pending* pending(u16 id)", "Pending* pending(const CSE_ALifeDynamicObject* e)",
                "CSE_ALifeOnlineOfflineGroup* squad_of(", "bool mirror_body(", "bool mirror_desired(", "u64 begin(", "Ticket ticket(", "void fail(", "void report(",
                "Result body_result(", "bool has_pending_member(", "Why cause(", "u32 retries_of(", "void log_failure(",
                "Hold* hold_of(", "bool respawn_body(", "bool respawn_member(", "void finish_squad(",
            )),
        ]),
        "COMMIT_DECLARATIONS": "\n\n".join([
            tree.defn("class SwitchScope", commit) + ";",
            tree.defn("class Receipt", commit) + ";",
            tree.decl("bool stamp_local_spawn(", commit, header=True),
        ]),
        "COMMIT_HOOKS": "\n\n".join([
            *(tree.defn(signature, commit) for signature in (
                "SwitchScope::SwitchScope(CSE_ALifeDynamicObject*", "SwitchScope::SwitchScope(CSE_ALifeOnlineOfflineGroup*",
                "SwitchScope::~SwitchScope(", "bool stamp_local_spawn(", "void discard(", "Receipt::Receipt(",
                "Receipt::~Receipt(", "bool Receipt::no_factory(", "bool Receipt::bad_read(", "void Receipt::defer(",
                "bool mirror_body_missing(", "bool mirror_spawn_pending(", "void repair_mirror(", "void forget(u16 id)\n{", "bool online_for_publication(", "void reset()", "void frame()",
            )),
            *(tree.defn(signature, commit) for signature in ("bool defer_local_spawn(",) if tree.owner(signature, scope=commit, optional=True)),
        ]),
        "STOCK_SEND": spawn_send.replace("coop::spawn_commit::", "npc_fixture::spawn_commit::"),
        "CONNECT_SPAWN": tree.defn("void xrServer::Perform_connect_spawn(").replace("coop::spawn_commit::", "npc_fixture::spawn_commit::"),
        "ENTITY_HOOKS": tree.defs("bool host_records(", "void host_on_entity_registered(", "void host_on_entity_released(", scope="entities"),
        "EVENT_RECORDS": tree.defs("struct ParentChange", "struct Death"),
        "EVENT_HOOKS": tree.defs("void host_on_parent_changed(", "void host_on_death("),
        "WORLD_APPLY": tree.defn("void object_facts(") + "\n" + tree.defn("ApplyVerdict apply_entry("),
        "JOURNAL": tree.defs("void client_flush_up()", "void client_on_journal_ack(", "void retry_restores("),
        "UP_RECORD": tree.defs("struct Up", indent="\t"),
        "UP_HOOKS": tree.defs("void pin_owner(", "journal::CreaturePlace place_of_creature(", "void restored(",
                              "void up_spawned(", "void xfer_on_released(", "void up_parent(", "void up_died("),
        "BIND_SQUAD": tree.defn("grant::Refusal bind_squad("),
        "LEVEL_DISPATCH": tree.defs("void level_restored(", "void level_entity_up(", indent="\t"),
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

    if args.head:
        archive = subprocess.check_output(["git", "-C", str(ENGINE), "archive", "--format=zip", "HEAD", "src/xrGame", "src/xrCoop"])
        files = zipfile.ZipFile(io.BytesIO(archive))
        tree_files = Tree(lambda name: files.read(name).decode("utf-8-sig").replace("\r\n", "\n"), files.namelist())
    else:
        src = args.source_dir.resolve().parents[1]
        names = [p.relative_to(src.parent).as_posix() for p in src.rglob("*") if p.is_file()
                 and p.relative_to(src).parts[0] in ("xrGame", "xrCoop")]
        tree_files = Tree(lambda name: (src.parent / name).read_text(encoding="utf-8-sig", errors="replace"), names)

    code = fixture(tree_files)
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
