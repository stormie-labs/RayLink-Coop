"""Gate classification, changed ranges, marks and the acceptance runner."""
import hashlib
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import check_gates as gates
from conftest import ROOT
from gate_support import (
    LAYERS, ci_build, commit, fake_lua_record, fake_lua_runner, mark, required, run, sh,
    write, write_tests_mark,
)


# --- classification ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("path", "layer", "why"), [
    ("engine/src/xrGame/coop/coop_items.cpp", "core", "core"),
    ("engine/src/xrGame/coop/coop_mapserver.cpp", "srv", "srv"),
    ("engine/src/xrCoop/coop_local_link.h", "hostplay", "hostplay"),
    ("engine/src/xrGame/Level.cpp", "core", "stock"),
    ("engine/src/xrGame/ui/UIRayPanel.cpp", "core", "core"),  # a new file of ours outside the coop folders
    ("engine/src/xrCoop/coop_soft_move.h", "core", "dying"),
    ("engine/src/xrCoop/coop_protocol.h", "core", "protocol"),
    ("engine/src/xrGame/coop/coop_mapserver_mixed.cpp", "core", "allow-list"),
    ("engine/src/xrGame/coop/coop_levels_xfer.cpp", "core", "entry point"),
    ("gamedata/scripts/coop_storyline.script", "core", "H4"),
    ("gamedata/scripts/coop_srv_far.script", "srv", "srv"),
    ("gamedata/scripts/coop_hostplay_menu.script", "hostplay", "hostplay"),
    ("gamedata/scripts/coop_items.script", "core", "core"),
    ("docs/NOTES.md", "none", "outside"),
    ("tests/test_items.cpp", "none", "outside"),
    ("tools/package.ps1", "none", "outside"),
    # the engine's product is its sources and its gamedata: README or CI edits need no stand
    ("engine/README.md", "none", "outside"),
    ("engine/.github/workflows/build.yml", "none", "outside"),
    ("engine/gamedata/scripts/axr_main.script", "core", "core"),
    # review 3, C5: the facade and its two layers decide in which process when_srv code runs
    ("gamedata/scripts/coop_mode.script", "core", "when_srv"),
    ("gamedata/scripts/coop_srv_mode.script", "core", "when_srv"),
    ("gamedata/scripts/coop_hostplay_mode.script", "core", "when_srv"),
    ("tools/run_all_tests.cmd", "core", "test runner"),
])
def test_classify(repos, path, layer, why):
    root, _, _ = repos
    layers = gates.read_layers(root / "tools/layers.txt")
    got = gates.classify(path, layers, gates.allow_paths(root / "tools/layers_allow.txt"),
                         gates.entry_files(root, ["online_at_server"]), lambda p: ("", ""))
    assert got[0] == layer and why in got[1], got


@pytest.mark.parametrize("name", ["tools/layers.txt", "tools/layers_allow.txt", "tools/srv_entry.txt",
                                  "tools/persisted_keys.txt", "tools/stock_files.txt", "tools/check_layers.py",
                                  "tools/check_gates.py", "tools/release.py", "tools/stand_common.ps1",
                                  "tools/stand_hostplay.ps1", "tools/stand_srv.ps1",
                                  # B10: the co-op test runners; B12: the stand's scenarios and probes
                                  "tools/test_lua.cmd", "tools/build_tests.cmd", "tests/lua/run_all.lua",
                                  "tools/ded_check.ps1", "tools/stand/carry_group.ps1", "tools/stand/run_guarded.ps1",
                                  "tools/stand/coop_zz_squads.script", "tools/stand/stand_head.py",
                                  # round 5: stand_head writes into the stand through it (R21)
                                  "tools/mo2_stand.py"])
def test_lists_and_checkers_are_core(repos, name):
    # item 3: a one-line list edit could turn an Ядро file into srv; the checkers decide what a change needs
    root, _, _ = repos
    got = gates.classify(name, gates.read_layers(root / "tools/layers.txt"), set(), set(), lambda p: ("", ""))
    assert got[0] == "core", got


ROUTE_BASE = "[route_callbacks_forced]\nsave_state = host\n[route_scripts]\ncoop_npc_adapters = host\nxr_x = view\n"


@pytest.mark.parametrize(("new", "neutral"), [
    (ROUTE_BASE.replace("coop_npc_adapters = host", "coop_npc_adapters = level"), True),   # a host <-> level swap
    (ROUTE_BASE.replace("xr_x = view", "xr_x = view ; a comment"), True),                    # the same data
    (ROUTE_BASE.replace("xr_x = view", "xr_x = owner"), False),                              # another value
    (ROUTE_BASE + "xr_y = level\n", False),                                                  # a key added
    # review 3, C10: the forced callback route removed and the key added under [route_scripts] as `level`: the lines
    # still pair host <-> level, but the key moved to another section
    ("[route_callbacks_forced]\n[route_scripts]\nsave_state = level\ncoop_npc_adapters = host\nxr_x = view\n", False),
    (ROUTE_BASE.replace("[route_scripts]", "[route_scripts]:base"), False),                   # a parent added
])
def test_route_table_is_read_as_data(new, neutral):
    assert gates.route_neutral(ROUTE_BASE, new) is neutral


# --- the working tree ---------------------------------------------------------------------------------------------------

def test_clean_tree_needs_nothing(repos, capsys):
    root, _, exe = repos
    code, out = run(root, exe, capsys)
    assert code == 0, out
    assert "required: nothing" in out


def test_docs_only_needs_nothing(repos, capsys):
    root, _, exe = repos
    write(root, "docs/NOTES.md", "more\n")
    code, out = run(root, exe, capsys)
    assert code == 0, out


def test_uncommitted_core_change_needs_both_marks_and_a_commit(repos, capsys):
    root, engine, exe = repos
    write(engine, "src/xrGame/coop/coop_items.cpp", "int items() { return 2; }\n")
    mark(root, engine, exe, "hostplay")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys)
    assert code == 1, out
    assert "required: hostplay.ok, srv.ok" in out
    assert "uncommitted product file" in out


def test_staged_rename_of_core_to_srv_counts_the_old_path(repos, capsys):
    # item 1 in the working tree: git diff --no-renames lists the deleted Ядро path
    root, _, exe = repos
    sh(root, "mv", "gamedata/scripts/coop_items.script", "gamedata/scripts/coop_srv_items.script")
    code, out = run(root, exe, capsys)
    assert "core     gamedata/scripts/coop_items.script" in out, out
    assert required(out).startswith(" hostplay.ok, srv.ok"), out


# --- committed ranges and the marks -----------------------------------------------------------------------------------

def test_srv_commit_needs_the_server_mark(repos, capsys):
    root, engine, exe = repos
    write(engine, "src/xrGame/coop/coop_mapserver.cpp", "int ms() { return 3; }\n")
    commit(engine, "srv fix")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert "required: srv.ok, unchanged co-op tests" in out
    assert "srv.ok missing" in out
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 0, out
    assert "srv.ok OK" in out and "co-op tests 3 -> 3 (unchanged)" in out


def test_mark_of_other_ids_or_other_exe_does_not_count(repos, capsys):
    root, engine, exe = repos
    write(engine, "src/xrGame/coop/coop_mapserver.cpp", "int ms() { return 3; }\n")
    commit(engine, "srv fix")
    mark(root, engine, exe, "srv", engine_head="0" * 40)
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1 and "engine 00000000 !=" in out, out
    mark(root, engine, exe, "srv")
    exe.write_bytes(b"MZ another build")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1 and "exe " in out and "does not count" in out, out


@pytest.mark.parametrize(("drop", "override", "why"), [
    (("mode",), {}, "mode missing"),                                  # a mark without mode=
    ((), {"mode": "hostplay"}, "mode hostplay"),                      # the other runner's mark under this name
    ((), {"dirty": "7"}, "dirty=7"),                                  # the stand ran an exe of uncommitted code
    (("dirty",), {}, "dirty=missing"),
    ((), {"scenarios": "ded_check"}, "base_server, carry_server, taskboard_ws, phantoms_server, "
                                 "allymark_server, companions_server, weather_server, cover_server, "
                                 "ms_crash_server, save_handover_server, creator10_server, "
                                 "feed_server, vehicle_server, progress_server, bolts_server, throw_server, "
                                 "skinning_server, hits_server, sidor_board_server did not run"),  # a part
    (("scenarios",), {}, "did not run"),
    # B12: the scenario files that ran are HEAD's (tools/stand is tracked; a relaxed check is a change of HEAD)
    (("scenarios_sha256",), {}, "scenarios_sha256 missing"),
    ((), {"scenarios_sha256": "0" * 64}, "scenario files 00000000 !="),
    # B13: the stand ran HEAD's gamedata (the runner deploys it first)
    (("gamedata_sha256",), {}, "gamedata_sha256 missing"),
    ((), {"gamedata_sha256": "0" * 64}, "gamedata 00000000 !="),
    # review 3, C12: the stand's exe was shown to be engine-ci's build of engine HEAD
    (("exe_source",), {}, "exe_source=missing"),
    ((), {"exe_source": "none"}, "exe_source=none"),
    ((), {"exe_source": "0" * 40}, "exe_source=00000000"),
    # S1: no leftover of our layers on the stand
    (("stand_extra",), {}, "stand_extra=missing"),
    ((), {"stand_extra": "1"}, "stand_extra=1"),
    # S2: the profiles ran with HEAD's mode cvars
    (("profile_sha256",), {}, "profile_sha256 missing"),
    ((), {"profile_sha256": "0" * 64}, "profile cvars 00000000 !="),
    # S3: a run on another folder with the same exe, or a stand made again or changed since the run
    ((), {"exe": "another-stand/bin/AnomalyCoopDX11AVX.exe"}, "not the stand's"),
    ((), {"stand_fingerprint": "0" * 64}, "the stand changed since the run"),
    (("stand_fingerprint",), {}, "stand_fingerprint missing"),
])
def test_mark_without_mode_dirty_or_partial_does_not_count(repos, capsys, drop, override, why):
    # item 6
    root, engine, exe = repos
    write(engine, "src/xrGame/coop/coop_mapserver.cpp", "int ms() { return 3; }\n")
    commit(engine, "srv fix")
    mark(root, engine, exe, "srv", drop, **override)
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1 and "srv.ok does not count" in out and why in out, out


def test_core_commit_needs_both_marks(repos, capsys):
    root, engine, exe = repos
    write(engine, "src/xrGame/Level.cpp", "void CLevel::f() { coop::x(); }\n")  # a stock file
    commit(engine, "stock hook")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert "hostplay.ok missing" in out
    mark(root, engine, exe, "hostplay")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 0, out


def test_edit_in_an_allow_listed_srv_file_is_core(repos, capsys):
    root, engine, exe = repos
    write(engine, "src/xrGame/coop/coop_mapserver_mixed.cpp", "void f() { if (is_map_server()) y(); }\n")
    commit(engine, "under an allowed line")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1 and "hostplay.ok missing" in out, out
    assert "has allow-list entries (H9)" in out


def test_hostplay_commit_needs_the_coop_mark(repos, capsys):
    root, engine, exe = repos
    write(root, "gamedata/scripts/coop_hostplay_menu.script", "function g() end\n")
    commit(root, "menu")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1 and "required: hostplay.ok" in out and "srv.ok" not in required(out), out
    mark(root, engine, exe, "hostplay")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 0, out


def test_one_commit_with_hostplay_and_srv_is_refused(repos, capsys):
    root, engine, exe = repos
    write(root, "gamedata/scripts/coop_hostplay_menu.script", "function g() end\n")
    write(root, "gamedata/scripts/coop_srv_far.script", "function g() end\n")
    commit(root, "both modes")
    mark(root, engine, exe, "hostplay")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert "split the commit" in out


def test_srv_change_that_moves_the_coop_test_count_fails(repos, capsys):
    root, engine, exe = repos
    write(root, "gamedata/scripts/coop_srv_far.script", "function g() end\n")
    write(root, "tests/test_items.cpp", "TEST(a)\n{\n}\n")  # a co-op test removed with a server change
    commit(root, "srv and a test")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert "co-op tests 3 -> 2" in out and "removed TEST(b)" in out


def test_srv_change_that_swaps_a_coop_test_fails(repos, capsys):
    # item 7: one co-op test removed and another added keeps the count; the set of names moved
    root, engine, exe = repos
    write(root, "gamedata/scripts/coop_srv_far.script", "function g() end\n")
    write(root, "tests/test_items.cpp", "TEST(a)\n{\n}\nTEST(c)\n{\n}\n")
    commit(root, "srv and a swapped test")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert "co-op tests 3 -> 3" in out and "removed TEST(b)" in out and "added TEST(c)" in out
    # a server test of its own (test_srv_*) may come with a server change
    sh(root, "tag", "swap")
    sh(engine, "tag", "swap")
    write(root, "tests/test_srv_far.cpp", "TEST(far)\n{\n}\n")
    write(root, "gamedata/scripts/coop_srv_far.script", "function h() end\n")
    commit(root, "srv and its own test")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "swap..HEAD", "--per-commit")
    assert code == 0, out


def test_route_swap_commit_is_srv_and_other_route_edit_is_core(repos, capsys):
    root, engine, exe = repos
    write(root, "gamedata/configs/coop_route_npc.ltx", "[route_scripts]\ncoop_npc_adapters = level\nxr_x = view\n")
    commit(root, "swap")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 0, out
    sh(root, "tag", "swap")
    sh(engine, "tag", "swap")
    write(root, "gamedata/configs/coop_route_npc.ltx", "[route_scripts]\ncoop_npc_adapters = level\nxr_x = owner\n")
    commit(root, "owner")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "swap..HEAD", "--per-commit")
    assert code == 1 and "route table (H6)" in out and "hostplay.ok missing" in out, out


def test_output_hides_long_hex(repos, capsys):
    root, engine, exe = repos
    write(engine, "src/xrGame/coop/coop_items.cpp", "int items() { return 5; }\n")
    commit(engine, "core")
    mark(root, engine, exe, "srv")
    mark(root, engine, exe, "hostplay")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 0, out
    assert not re.search(r"[0-9a-f]{32}", out), out


def test_bad_range_is_exit_2(repos, capsys):
    root, _, exe = repos
    code, out = run(root, exe, capsys, "nosuchtag..HEAD")
    assert code == 2, out


def test_engine_snapshot_tag_uses_its_source_tree(repos, capsys):
    # the engine's release tag points to a public snapshot (its tree on the public main, "Source tree: <id>"), not to a
    # commit of the source branch: the range starts at that source id, not at the root of the history
    root, engine, exe = repos
    source = sh(engine, "rev-parse", "HEAD")
    tree = sh(engine, "rev-parse", "HEAD^{tree}")
    snapshot = sh(engine, "commit-tree", tree, "-m", "RayLink Engine dev 1\n\nSource tree: " + source)
    sh(engine, "tag", "rel", snapshot)
    sh(root, "tag", "rel")
    write(engine, "src/xrGame/coop/coop_mapserver.cpp", "int ms() { return 4; }\n")
    commit(engine, "srv fix")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "rel..HEAD", "--per-commit")
    assert code == 0, out
    assert "1 commit(s)" in out and "coop_items.cpp" not in out


# --- Git history and changes in layer reachability ---------------------------------------------------------------

def test_rename_of_core_to_srv_is_core(repos, capsys):
    # item 1 (gtrees/rename): git mv coop_items.script coop_srv_items.script plus an edit was srv-only
    root, engine, exe = repos
    sh(root, "mv", "gamedata/scripts/coop_items.script", "gamedata/scripts/coop_srv_items.script")
    write(root, "gamedata/scripts/coop_srv_items.script", "function f() end\nfunction extra() end\n")
    commit(root, "rename")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert "core     gamedata/scripts/coop_items.script" in out and "hostplay.ok missing" in out, out


def test_merge_that_edits_core_is_core(repos, capsys):
    # item 2 (gtrees/merge): the side branches touch srv only, the merge's own resolution edits Ядро. A merge counts
    # with its diff against its first parent (--diff-merges=first-parent)
    root, engine, exe = repos
    sh(root, "checkout", "-q", "-b", "side")
    write(root, "gamedata/scripts/coop_srv_a.script", "x = 1\n")
    commit(root, "side srv")
    sh(root, "checkout", "-q", "main")
    write(root, "gamedata/scripts/coop_srv_b.script", "y = 1\n")
    commit(root, "main srv")
    subprocess.run(["git", "merge", "--no-commit", "-q", "side"], cwd=root, capture_output=True)
    write(root, "gamedata/scripts/coop_items.script", "function f() return false end\n")
    commit(root, "merge side")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert "(merge): core     gamedata/scripts/coop_items.script" in out and "hostplay.ok missing" in out, out


def test_merge_of_separate_hostplay_and_srv_commits_is_not_refused(repos, capsys):
    # a merge brings both layers at once against its first parent; its side commits are checked one by one
    root, engine, exe = repos
    sh(root, "checkout", "-q", "-b", "side")
    write(root, "gamedata/scripts/coop_srv_far.script", "function g() end\n")
    commit(root, "srv")
    write(root, "gamedata/scripts/coop_hostplay_menu.script", "function g() end\n")
    commit(root, "hostplay")
    sh(root, "checkout", "-q", "main")
    write(root, "docs/NOTES.md", "main\n")
    commit(root, "docs")
    sh(root, "merge", "-q", "--no-edit", "side")
    mark(root, engine, exe, "srv")
    mark(root, engine, exe, "hostplay")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert "split the commit" not in out, out
    assert code == 0, out


def test_layers_txt_reclassification_is_core(repos, capsys):
    # item 3 (gtrees/relayer): a row `srv gamedata/scripts/coop_items.script` and an edit of it in one commit
    root, engine, exe = repos
    write(root, "tools/layers.txt", LAYERS + "srv gamedata/scripts/coop_items.script\n")
    write(root, "gamedata/scripts/coop_items.script", "function f() return false end\n")
    commit(root, "relayer")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert "core     tools/layers.txt" in out and "hostplay.ok missing" in out, out


@pytest.mark.parametrize(("path", "text", "why"), [
    ("src/xrCoop/coop_scope.h", "#pragma once\n#include \"coop_scope_detail.h\"\ninline bool reaches() { return false; }\n",
     "included by engine/src/xrGame/coop/coop_router.cpp"),
    ("src/xrCoop/coop_scope_detail.h", "#pragma once\ninline int detail() { return 2; }\n",
     "included by engine/src/xrGame/coop/coop_router.cpp (through engine/src/xrCoop/coop_scope.h)"),
    ("src/xrCoop/coop_local_link.h", "#pragma once\n// changed\n", "included by engine/src/xrGame/coop/coop_router.cpp"),
])
def test_srv_or_hostplay_header_that_core_includes_is_core(repos, capsys, path, text, why):
    # item 4: its inline code and macros are compiled into Ядро
    root, engine, exe = repos
    write(engine, path, text)
    commit(engine, "header")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert why in out and "hostplay.ok missing" in out, out


@pytest.mark.parametrize(("path", "text", "why"), [
    ("src/xrGame/coop/coop_trunk.cpp", "namespace coop\n{\nnamespace mapserver\n{\nbool host_incoming(int from)\n{\n"
     "\treturn from > 1;\n}\n}\n}\n", "defines mapserver::host_incoming, called from engine/src/xrGame/coop/coop_levels.cpp:5"),
    ("src/xrGame/coop/coop_mapserver_stats.cpp", "namespace coop\n{\nvoid mapserver_stats_frame()\n{\n\tint n = 0;\n}\n}\n",
     "defines coop::mapserver_stats_frame, called from engine/src/xrGame/coop/coop_manager.cpp:5"),
])
def test_srv_function_called_from_core_is_core_without_srv_entry(repos, capsys, path, text, why):
    # item 5: srv_entry.txt does not name host_incoming or mapserver_stats_frame; the call index finds them
    root, engine, exe = repos
    write(engine, path, text)
    commit(engine, "srv code that runs in co-op")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert why in out and "hostplay.ok missing" in out, out


def test_srv_file_nothing_of_core_reaches_stays_srv(repos, capsys):
    root, engine, exe = repos
    write(engine, "src/xrGame/coop/coop_far.cpp", "namespace coop::far\n{\nint far_only() { return 4; }\n}\n")
    commit(engine, "far")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 0, out
    assert "srv      engine/src/xrGame/coop/coop_far.cpp" in out


def test_real_srv_entry_names_the_two_co_op_paths():
    # item 5: the two server functions the review found running in the co-op process are listed
    names = gates.check_layers.parse_names((ROOT / "tools" / "srv_entry.txt").read_text(encoding="utf-8"))
    assert "mapserver::host_incoming" in names and "mapserver_stats_frame" in names


# --- Server code reached by Co-op, test coverage and quoted paths --------------------------------------------------

def setup_more(root: Path, engine: Path, mod_files: dict, engine_files: dict, stock: tuple[str, ...] = ()) -> None:
    """More files in both repositories, committed and tagged b2 (the base of the attack's later srv-only edit)."""
    for rel, text in mod_files.items():
        write(root, rel, text)
    for rel, text in engine_files.items():
        write(engine, rel[len("engine/"):], text)
    if stock:
        path = root / "tools" / "stock_files.txt"
        path.write_text(path.read_text(encoding="utf-8") + "".join(s + "\n" for s in stock), encoding="utf-8", newline="\n")
    commit(root, "setup")
    commit(engine, "setup")
    sh(root, "tag", "b2")
    sh(engine, "tag", "b2")


ALIFE = "engine/src/xrGame/alife_switch_manager.cpp"
KEEPER_XFER = ("#include \"xrCoop/srv/coop_keeper.h\"\nnamespace coop::levels {\nbool online_at_server(u16 id)\n{\n"
               "\treturn id != 0 && keeper_marked() != 0;\n}\n}\n")
POLICY_H = "#pragma once\nnamespace coop\n{\nstruct FarPolicy\n{\n\tbool keep_online(u16 id) const;\n};\nFarPolicy& far_policy();\n}\n"
POLICY_CPP = ("#include \"coop_far_policy.h\"\nnamespace coop\n{\nbool may_switch_offline(u16 id)\n{\n"
              "\treturn !far_policy().keep_online(id);\n}\n}\n")
POLICY_SRV = "#include \"../coop_far_policy.h\"\nnamespace coop\n{\nbool FarPolicy::keep_online(u16 id) const\n{\n\treturn false;\n}\n}\n"
HOOKS_H = "#pragma once\nnamespace coop::hooks\n{\nusing SkipFn = bool (*)(u16);\nvoid set_skip(SkipFn fn);\n}\n"
SKIP_SRV = ("#include \"../coop_hooks.h\"\nnamespace coop::srvfar\n{\nstatic bool far_skip(u16 id)\n{\n\treturn false;\n}\n"
            "static const bool registered = (coop::hooks::set_skip(&far_skip), true);\n}\n")
FARREAD = "extern bool g_far_world;\nnamespace coop::farread\n{\nbool may_give(u16 id)\n{\n\treturn !g_far_world && id;\n}\n}\n"
WORLD_SRV = "bool g_far_world = false;\nnamespace coop::srvworld\n{\nint n() { return 1; }\n}\n"
FARCALL = ("namespace coop::farcall\n{\nbool keep(lua_State* L)\n{\n\tlua_getglobal(L, \"coop_srv_far\");\n"
           "\treturn lua_toboolean(L, -1) != 0;\n}\n}\n")


@pytest.mark.parametrize(("case", "mod_files", "engine_files", "stock", "edit", "why"), [
    # N1 / B1: a srv header that only a REACHED srv .cpp includes (coop_levels_keeper.h under online_at_server, which
    # stock alife_switch_manager.cpp calls in the co-op host): the reach goes on from every reached srv file
    ("N1", {}, {"engine/src/xrCoop/srv/coop_keeper.h": "#pragma once\ninline int keeper_marked() { return 0; }\n",
                "engine/src/xrGame/coop/coop_levels_xfer.cpp": KEEPER_XFER,
                ALIFE: "void CALifeSwitchManager::f(u16 id)\n{\n\tif (coop::levels::online_at_server(id)) return;\n}\n"},
     (ALIFE,), ("engine/src/xrCoop/srv/coop_keeper.h", "#pragma once\ninline int keeper_marked() { return 1; }\n"),
     "included by the reached engine/src/xrGame/coop/coop_levels_xfer.cpp"),
    # N2 / B2: a srv file defines a member of a class only Ядро defines; Ядро calls it through an object
    ("N2", {}, {"engine/src/xrGame/coop/coop_far_policy.h": POLICY_H, "engine/src/xrGame/coop/coop_far_policy.cpp": POLICY_CPP,
                "engine/src/xrGame/coop/srv/coop_far_policy_srv.cpp": POLICY_SRV}, (),
     ("engine/src/xrGame/coop/srv/coop_far_policy_srv.cpp", POLICY_SRV.replace("return false;", "return id != 0;")),
     "a member of the Ядро class FarPolicy"),
    # N2 with a stock class (CLevel of a stock header without "coop" bytes)
    ("N2s", {}, {"engine/src/xrGame/Level.h": "#pragma once\nclass CLevel\n{\npublic:\n\tvoid frame();\n};\n",
                 "engine/src/xrGame/coop/srv/coop_level_far.cpp": "#include \"../Level.h\"\nvoid CLevel::far_frame()\n{\n}\n"},
     ("engine/src/xrGame/Level.h",),
     ("engine/src/xrGame/coop/srv/coop_level_far.cpp", "#include \"../Level.h\"\nvoid CLevel::far_frame()\n{\n\tint n = 1;\n}\n"),
     "a member of the Ядро class CLevel"),
    # N3 / B3: a static initializer in a srv file registers a hook into an Ядро registry in every process
    ("N3", {}, {"engine/src/xrGame/coop/coop_hooks.h": HOOKS_H, "engine/src/xrGame/coop/srv/coop_far_skip.cpp": SKIP_SRV}, (),
     ("engine/src/xrGame/coop/srv/coop_far_skip.cpp", SKIP_SRV.replace("return false;", "return id >= 0x9000;")),
     "a static initializer with a call"),
    # N4 / B4: Ядро reads `extern bool g_far_world`, a srv file defines it
    ("N4", {}, {"engine/src/xrGame/coop/coop_farread.cpp": FARREAD, "engine/src/xrGame/coop/srv/coop_srv_world.cpp": WORLD_SRV},
     (), ("engine/src/xrGame/coop/srv/coop_srv_world.cpp", WORLD_SRV.replace("= false", "= true")),
     "defines g_far_world, declared extern by engine/src/xrGame/coop/coop_farread.cpp"),
    # N10 / B7: Ядро C++ names a srv script in a string (lua_getglobal)
    ("N10", {}, {"engine/src/xrGame/coop/coop_farcall.cpp": FARCALL}, (),
     ("gamedata/scripts/coop_srv_far.script", "function keep(id) return id > 0 end\n"),
     "named in a string by engine/src/xrGame/coop/coop_farcall.cpp:5"),
    # N11 / B8: a dialog of the configs names a srv script's function
    ("N11", {"gamedata/configs/gameplay/dialogs_coop_far.xml":
             "<game_dialogs>\n<dialog id=\"far\">\n<precondition>coop_srv_far.can_trade</precondition>\n</dialog>\n</game_dialogs>\n"},
     {}, (), ("gamedata/scripts/coop_srv_far.script", "function can_trade() return false end\n"),
     "named by gamedata/configs/gameplay/dialogs_coop_far.xml:3"),
    ("N11ltx", {}, {"engine/gamedata/configs/scripts/far_logic.ltx": "[logic]\non_info = {=coop_srv_far.can_trade} far\n"},
     (), ("gamedata/scripts/coop_srv_far.script", "function can_trade() return false end\n"),
     "named by engine/gamedata/configs/scripts/far_logic.ltx:2"),
    # N12 / B9: a stock-patch script (engine/gamedata/scripts) calls a srv script
    ("N12", {"gamedata/scripts/coop_srv_boot.script": "function on_start() return end\n"},
     {"engine/gamedata/scripts/axr_main.script": "function on_game_start()\n\tif coop_srv_boot then coop_srv_boot.on_start() end\nend\n"},
     (), ("gamedata/scripts/coop_srv_boot.script", "function on_start() alife():set_switch_distance(150) end\n"),
     "named by engine/gamedata/scripts/axr_main.script:2"),
    ("N12g", {"gamedata/scripts/coop_srv_boot.script": "function on_start() return end\n",
              "gamedata_gamma/scripts/coop_menu_theme.script": "function apply()\n\tcoop_srv_boot.on_start()\nend\n"},
     {}, (), ("gamedata/scripts/coop_srv_boot.script", "function on_start() alife():set_switch_distance(150) end\n"),
     "named by gamedata_gamma/scripts/coop_menu_theme.script:2"),
])
def test_srv_code_the_co_op_process_runs_is_core(repos, capsys, case, mod_files, engine_files, stock, edit, why):
    # the review's N1-N4, N10-N12: a later srv-only edit of server code that runs in the co-op process needed srv.ok only
    root, engine, exe = repos
    setup_more(root, engine, mod_files, engine_files, stock)
    path, text = edit
    if path.startswith("engine/"):
        write(engine, path[len("engine/"):], text)
        commit(engine, f"{case}: a server fix")
    else:
        write(root, path, text)
        commit(root, f"{case}: a server fix")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "b2..HEAD", "--per-commit")
    assert code == 1, out
    assert f"core     {path}" in out and why in out and "hostplay.ok missing" in out, out


def test_srv_script_named_only_in_a_config_comment_stays_srv(repos, capsys):
    root, engine, exe = repos
    setup_more(root, engine, {"gamedata/configs/gameplay/dialogs_coop_far.xml":
                              "<game_dialogs>\n<!-- coop_srv_far.can_trade -->\n</game_dialogs>\n",
                              "gamedata/configs/far.ltx": "[x]\n; coop_srv_far.can_trade\n"}, {})
    write(root, "gamedata/scripts/coop_srv_far.script", "function can_trade() return false end\n")
    commit(root, "srv")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "b2..HEAD", "--per-commit")
    assert code == 0, out
    assert "srv      gamedata/scripts/coop_srv_far.script" in out, out


@pytest.mark.parametrize(("path", "text"), [
    ("tests/test_items.cpp", "TEST(a)\n{\n\t// CHECK_EQ(placement(), 1); flaky after the server fix\n}\nTEST(b)\n{\n}\n"),  # N13
    ("tests/lua/stub_coop.lua", "COOP_LUA_MODES = { \"srv\" }\n"),                                               # N14
])
def test_srv_change_that_edits_co_op_tests_fails(repos, capsys, path, text):
    # B10: the set of TEST names stays the same; the bodies or the Lua support of the co-op tests changed
    root, engine, exe = repos
    write(root, "gamedata/scripts/coop_srv_far.script", "function g() end\n")
    write(root, path, text)
    commit(root, "srv and a co-op test")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1, out
    assert "co-op tests 3 -> 3 (unchanged)" in out and "edited co-op tests or their runner" in out and path in out, out


def test_srv_change_that_edits_co_op_tests_in_the_working_tree_fails(repos, capsys):
    root, engine, exe = repos
    write(root, "gamedata/scripts/coop_srv_far.script", "function g() end\n")
    write(root, "tests/lua/test_items.lua", "-- weaker\n")
    code, out = run(root, exe, capsys)
    assert code == 1 and "edited co-op tests or their runner" in out and "tests/lua/test_items.lua" in out, out


def test_srv_change_with_its_own_srv_test_passes(repos, capsys):
    root, engine, exe = repos
    write(root, "gamedata/scripts/coop_srv_far.script", "function g() end\n")
    write(root, "tests/lua/test_srv_far.lua", "-- the server's own\n")
    commit(root, "srv and its test")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 0, out


def test_test_runner_edit_needs_both_marks(repos, capsys):
    # B10 / N14: tests/lua/run_all.lua, tools/test_lua.cmd and tools/build_tests.cmd decide which co-op tests run
    root, engine, exe = repos
    write(root, "gamedata/scripts/coop_srv_far.script", "function g() end\n")
    write(root, "tests/lua/run_all.lua", "COOP_LUA_MODES = { \"srv\" }\n")
    commit(root, "srv and the runner")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1 and "core     tests/lua/run_all.lua" in out and "hostplay.ok missing" in out, out


def test_non_ascii_product_path_is_classified(repos, capsys):
    # B11: git quotes a non-ASCII path unless core.quotePath=false; a quoted path never matched PRODUCT
    root, engine, exe = repos
    write(root, "gamedata/scripts/coop_предметы.script", "function pick() return false end\n")
    write(root, "gamedata/scripts/coop_srv_x.script", "x = 1\n")
    commit(root, "cyrillic")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 1 and "core     gamedata/scripts/coop_предметы.script" in out, out
    assert required(out).startswith(" hostplay.ok, srv.ok"), out
    write(root, "gamedata/scripts/coop_предметы.script", "function pick() return true end\n")
    code, out = run(root, exe, capsys)
    assert "core     gamedata/scripts/coop_предметы.script" in out and required(out).startswith(" hostplay.ok, srv.ok"), out


def test_quoted_path_is_a_gate_error(repos):
    root, _, _ = repos
    with pytest.raises(gates.GateError, match="quoted"):
        gates.classify('"gamedata/scripts/coop_\\320\\277.script"', gates.read_layers(root / "tools/layers.txt"), set(),
                       set(), lambda p: "")


# --- Release requirements and the acceptance mark -----------------------------------------------------------------

FAR_SRV = "namespace coop::far\n{\nint far_only() { return 4; }\n}\n"  # srv code nothing of Ядро reaches


def test_range_needs_both_stands_and_the_tests_for_any_product_change(repos, capsys):
    # the release rule: a srv-only commit is srv for the early warning, but the range needs everything
    root, engine, exe = repos
    write(engine, "src/xrGame/coop/coop_far.cpp", FAR_SRV)
    commit(engine, "srv fix")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "base..HEAD", "--per-commit")
    assert code == 0 and required(out) == " srv.ok, unchanged co-op tests", out
    code, out = run(root, exe, capsys, "base..HEAD")
    assert code == 1, out
    assert required(out) == " hostplay.ok, srv.ok, tests.ok", out
    assert "release rule: a product file changed in the range" in out
    assert "hostplay.ok missing" in out and "tests.ok missing" in out
    mark(root, engine, exe, "hostplay")
    write_tests_mark(root, engine)
    code, out = run(root, exe, capsys, "base..HEAD")
    assert code == 0, out
    assert "tests.ok OK" in out
    assert not re.search(r"[0-9a-f]{32}", out), out


def test_range_without_a_product_change_needs_nothing_but_a_release_ships_the_exe(repos, capsys):
    root, engine, exe = repos
    write(root, "docs/NOTES.md", "more\n")
    commit(root, "docs")
    code, out = run(root, exe, capsys, "base..HEAD")
    assert code == 0 and "required: nothing" in out, out
    ci = ci_build(root, engine, exe)
    code, out = run(root, exe, capsys, "base..HEAD", "--release", "--ci", str(ci))
    assert code == 1 and required(out) == " hostplay.ok, srv.ok, tests.ok", out
    assert "the release ships the exe" in out
    for which in gates.MARKS:
        mark(root, engine, exe, which)
    write_tests_mark(root, engine)
    code, out = run(root, exe, capsys, "base..HEAD", "--release", "--ci", str(ci))
    assert code == 0 and "engine-ci's build of engine" in out, out


@pytest.mark.parametrize(("drop", "override", "why"), [
    (("mode",), {}, "mode missing"),
    ((), {"dirty": "2"}, "dirty=2"),
    ((), {"native": "1"}, "build_tests.cmd did not pass"),
    (("lua",), {}, "lua=missing"),
    ((), {"engine_head": "0" * 40}, "engine 00000000 !="),
    ((), {"mod_head": "0" * 40}, "mod 00000000 !="),
])
def test_tests_mark_does_not_count_unless_clean_green_and_of_both_heads(repos, capsys, drop, override, why):
    root, engine, exe = repos
    write(root, "gamedata/scripts/coop_items.script", "function f() return 1 end\n")
    commit(root, "core")
    for which in gates.MARKS:
        mark(root, engine, exe, which)
    write_tests_mark(root, engine, drop, **override)
    code, out = run(root, exe, capsys, "base..HEAD")
    assert code == 1 and "tests.ok does not count" in out and why in out, out


def test_lua_stamp_changes_when_only_a_transitive_header_changes(work, monkeypatch):
    # the runner compiles every local header native_coop.cpp reaches, not only the ones it names itself
    root = work / "mod"
    write(work, "lib/lua51.lib", "!<arch>\nthe engine's LuaJIT\n")
    monkeypatch.setenv("LUA51_LIB", str(work / "lib" / "lua51.lib"))
    inputs = {
        "tests/lua/runlua.c": "int main() { return 0; }\n",
        "tests/lua/native_coop.cpp": "#include \"lua.hpp\"\n#include \"coop_routes.h\"\n#include \"coop_lua_fn.h\"\n"
                                     "#include \"../xrGame/coop/coop_lua.h\"\n#include <string>\n",
        # a header's own folder first, then the runner's xrCoop include folder; each file is hashed once
        "engine/src/xrCoop/coop_routes.h": "#pragma once\n#include \"detail/route_text.h\"\n#include <vector>\n",
        "engine/src/xrCoop/detail/route_text.h": "#include \"../coop_text.h\"\n#include \"coop_routes.h\"\n",
        "engine/src/xrCoop/coop_text.h": "#pragma once\n",
        "engine/src/xrCoop/coop_lua_fn.h": "#include \"coop_text.h\"\n  #include \"coop_indented.h\"\n",
        "engine/src/xrGame/coop/coop_lua.h": "#include \"coop_lua_detail.h\"\n",
        "engine/src/xrGame/coop/coop_lua_detail.h": "#pragma once\n",
        "tools/test_lua.cmd": "@echo off\n",
    }
    for path, contents in inputs.items():
        write(root, path, contents)
    write(root, "engine/src/xrCoop/coop_indented.h", "#pragma once\n")  # only a line that starts with #include
    sha = lambda path: hashlib.sha1(path.read_bytes()).hexdigest()[:8]  # noqa: E731
    order = ("tests/lua/runlua.c", "tests/lua/native_coop.cpp", "engine/src/xrCoop/coop_routes.h",
             "engine/src/xrCoop/detail/route_text.h", "engine/src/xrCoop/coop_text.h",
             "engine/src/xrCoop/coop_lua_fn.h", "engine/src/xrGame/coop/coop_lua.h",
             "engine/src/xrGame/coop/coop_lua_detail.h", "tools/test_lua.cmd")
    before = gates.lua_stamp(root)
    assert before == "".join(sha(root / r) for r in order) + sha(work / "lib" / "lua51.lib")
    write(root, "engine/src/xrCoop/coop_text.h", "#pragma once\ninline int letter() { return 1; }\n")
    after = gates.lua_stamp(root)
    assert after != before
    assert after == "".join(sha(root / r) for r in order) + sha(work / "lib" / "lua51.lib")


def gate_slices() -> set[str]:
    """The standalone commands of the acceptance runner, as repository paths."""
    text = (ROOT / "tools" / "run_all_tests.cmd").read_text(encoding="utf-8")
    return {m.replace("\\", "/") for m in re.findall(r'^python -I "%ROOT%\\(tests\\\w+\.py)"$', text, re.M)}


def test_every_engine_slice_runs_in_run_all_tests():
    standalone = {p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").glob("test_*.py")}
    required = {
        "tests/test_s6_hub_paths.py", "tests/test_s6_npc_paths.py",
        "tests/test_story_worldstate.py", "tests/test_survival_s6_paths.py",
    }
    assert required <= standalone
    assert standalone == gate_slices()


def test_t_collects_every_python_tools_module():
    runner = (ROOT / "tools" / "run_all_tests.cmd").read_text(encoding="utf-8")
    commands = [line for line in runner.splitlines() if line.startswith("python -B -m pytest ")]
    assert len(commands) == 1 and r'"%ROOT%\tests\tools"' in commands[0], commands
    args = [str(ROOT / arg.removeprefix("%ROOT%\\").replace("\\", "/")) if arg.startswith("%ROOT%\\") else arg
            for arg in shlex.split(commands[0].removeprefix("python -B -m pytest "))]
    done = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "--collect-only", *args],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    collected = {line.partition("::")[0] for line in done.stdout.splitlines() if line.startswith("tests/tools/test_")}
    expected = {p.relative_to(ROOT).as_posix() for p in (ROOT / "tests" / "tools").glob("test_*.py")}
    assert collected == expected, (expected - collected, collected - expected)


def test_tests_mark_is_written_only_after_a_clean_green_run_of_both_heads(repos, capsys):
    root, engine, _ = repos
    marks = root / "temp" / "gates"
    state = marks / "tests.state"

    def begin() -> int:
        code = gates.main(["--root", str(root), "--tests-mark", "begin"])
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(capsys.readouterr().out, encoding="utf-8")
        return code

    def finish(native: int, lua: int) -> tuple[int, str]:
        fake_lua_record(marks, root)  # the Lua run of every variant, after begin dropped the old record
        code = gates.main(["--root", str(root), "--tests-mark", "write", "--state", str(state), "--native", str(native),
                           "--lua", str(lua)])
        return code, capsys.readouterr().out

    write_tests_mark(root, engine)
    fake_lua_runner(root)
    assert begin() == 0 and not (marks / "tests.ok").exists()  # an old mark never outlives a new run
    code, out = finish(0, 1)
    assert code == 1 and "test_lua.cmd failed" in out and not (marks / "tests.ok").exists(), out
    assert begin() == 0
    code, out = finish(0, 0)
    assert code == 0 and (marks / "tests.ok").exists(), out
    head_ids = (sh(root, "rev-parse", "HEAD"), sh(engine, "rev-parse", "HEAD"))
    assert gates.check_mark("tests", marks, *head_ids, None)[0]
    # a file the tests read changed during the run
    assert begin() == 0
    write(root, "tests/lua/test_items.lua", "-- weaker\n")
    code, out = finish(0, 0)
    assert code == 1 and "not clean" in out and not (marks / "tests.ok").exists(), out
    sh(root, "checkout", "--", "tests/lua/test_items.lua")
    # a HEAD moved during the run
    assert begin() == 0
    write(engine, "src/xrGame/coop/coop_items.cpp", "int items() { return 3; }\n")
    commit(engine, "during the run")
    code, out = finish(0, 0)
    assert code == 1 and "engine_head moved" in out, out


@pytest.fixture
def acceptance_runner(repos):
    root, engine, _ = repos
    for name in ("check_gates.py", "check_layers.py", "check_sets.py", "run_all_tests.cmd"):
        shutil.copy2(ROOT / "tools" / name, root / "tools" / name)
    write(root, "tools/build_tests.cmd", '@echo built > "%~dp0..\\temp\\native-ready"\n@exit /b 0\n')
    # the stub Lua suite leaves the record a full run of every variant leaves where run_all_tests.cmd asks for it
    write(root, "tools/test_lua.cmd", '@echo built > "%~dp0..\\temp\\lua-ready"\n'
                                      '@if defined COOP_LUA_RECORD (echo variants=anomaly& echo filter=& '
                                      'echo failed=%STUB_LUA%& echo known=0) > "%COOP_LUA_RECORD%"\n@exit /b %STUB_LUA%\n')
    write(root, "tools/test_luajit.cmd", "@exit /b %STUB_LUAJIT%\n")
    write(root, "tools/persisted_keys.txt", "# no saved names in this tree\n")
    write(root, "tools/mod_names.txt", "# no mod names in this fixture\n")
    for rel in sorted(gate_slices() | {"tests/tools/test_native_slice.py"}):
        fails = f"os.environ.get('STUB_SLICE') == {posixpath.basename(rel)[:-3]!r}"
        write(root, rel, f"import os\nimport sys\n\n\ndef test_slice():\n    assert not {fails}\n\n\n"
                         f"if __name__ == '__main__':\n    sys.exit(3 if {fails} else 0)\n")
    for mode in ("coop", "server"):
        write(root, f"tests/tools/test_{mode}_gate_probe.py",
              "import os\nfrom pathlib import Path\n\n\ndef test_gate_probe():\n"
              "    outputs = Path(__file__).resolve().parents[2] / 'temp'\n"
              "    assert (outputs / 'native-ready').is_file()\n"
              "    assert (outputs / 'lua-ready').is_file()\n"
              f"    assert os.environ.get('STUB_TOOLS') != {mode!r}, 'fixture {mode} Python failure'\n")
    commit(root, "the runners")
    fake_lua_runner(root)
    env = dict(os.environ, PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""))
    for name in ("COOP_SKIP_LAYERS", "PYTEST_ADDOPTS"):
        env.pop(name, None)
    env.update(STUB_LUA="0", STUB_LUAJIT="0")

    def run_suite(**overrides: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["cmd", "/d", "/c", str(root / "tools" / "run_all_tests.cmd")], cwd=root,
                              capture_output=True, text=True, errors="replace", env=dict(env, **overrides),
                              timeout=120)

    return root, engine, run_suite


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("cmd") is None, reason="cmd.exe is not here")
@pytest.mark.parametrize("mode", ["coop", "server"])
def test_python_tool_failure_blocks_test_mark(acceptance_runner, mode):
    root, _, run_suite = acceptance_runner
    done = run_suite(STUB_TOOLS=mode)
    out = done.stdout + done.stderr
    assert done.returncode == 1 and f"fixture {mode} Python failure" in out, out
    assert not (root / "temp" / "gates" / "tests.ok").exists(), out


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("cmd") is None, reason="cmd.exe is not here")
def test_run_all_tests_cmd_writes_tests_ok_only_when_both_suites_pass(acceptance_runner):
    root, engine, run_suite = acceptance_runner
    mark_path = root / "temp" / "gates" / "tests.ok"
    done = run_suite()
    assert done.returncode == 0 and mark_path.is_file(), done.stdout + done.stderr
    assert gates.read_mark(mark_path)["engine_head"] == sh(engine, "rev-parse", "HEAD")
    # the engine's LuaJIT tests (tools\test_luajit.cmd, build 57's lua_setupvalue barrier) count as native tests
    done = run_suite(STUB_LUAJIT="4")
    assert done.returncode == 1 and not mark_path.exists(), done.stdout + done.stderr
    # so does every engine slice: one under tests/tools (pytest) and one under tests/ (a script)
    for failing in (min(gate_slices()), "tests/tools/test_native_slice.py"):
        done = run_suite(STUB_SLICE=posixpath.basename(failing)[:-3])
        assert done.returncode == 1 and not mark_path.exists(), failing + ": " + done.stdout + done.stderr
    done = run_suite(STUB_LUA="3")
    assert done.returncode == 1 and not mark_path.exists(), done.stdout + done.stderr
    done = run_suite(COOP_SKIP_LAYERS="1")
    assert done.returncode == 0 and not mark_path.exists() and "NO tests.ok" in done.stdout, done.stdout


# --- Indirect reachability and route table structure ---------------------------------------------------------------

HOOKS_REG_SRV = ("#include \"../coop_hooks.h\"\nnamespace coop::srvfar\n{\nstatic bool far_skip(u16 id)\n{\n\treturn false;\n}\n"
                 "struct Registrar\n{\n\tRegistrar() { coop::hooks::set_skip(&far_skip); }\n};\nstatic Registrar s_registrar;\n}\n")
LIMITS_H = ("#pragma once\nstruct FarLimits\n{\n\tstatic u32 squads_per_player;\n};\n"
            "inline u32 far_squads() { return FarLimits::squads_per_player; }\n")
LIMITS_SRV = "#include \"../coop_far_limits.h\"\nu32 FarLimits::squads_per_player = 4;\n"
SWITCH_CORE = ("namespace coop\n{\nbool may_switch(u16 id)\n{\n\treturn id != 0;\n}\nbool switch_ok(u16 id, const FarGroup& g)\n"
               "{\n\treturn may_switch(id) && may_switch(g);\n}\n}\n")
SWITCH_SRV = "namespace coop\n{\nbool may_switch(const FarGroup& g)\n{\n\treturn g.members > 1;\n}\n}\n"
BOOK_H = "#pragma once\nnamespace op\n{\nstruct Book\n{\n\tbool may_run(int line) const;\n};\n}\n"
BOOK_CORE = ("#include \"xrCoop/srv/coop_book.h\"\nnamespace coop\n{\nop::Book& operator_book()\n{\n\tstatic op::Book book;\n"
             "\treturn book;\n}\nbool run_line(int line)\n{\n\treturn operator_book().may_run(line);\n}\n}\n")
BOOK_SRV = ("#include \"../../../xrCoop/srv/coop_book.h\"\nnamespace op\n{\nbool Book::may_run(int line) const\n{\n"
            "\treturn line > 0;\n}\n}\n")


@pytest.mark.parametrize(("case", "mod_files", "engine_files", "edit", "why"), [
    # C6: a dispatch table of Ядро names the srv script in a plain string
    ("C6", {"gamedata/scripts/coop_price_hooks.script":
            "local HOOKS = { \"coop_items\", \"coop_srv_far\" }\nfunction factor(i) return rawget(_G, HOOKS[2]).f(i) end\n"},
     {}, ("gamedata/scripts/coop_srv_far.script", "function f(i) return 1.5 end\n"),
     "named by gamedata/scripts/coop_price_hooks.script:1"),
    # C7: a static object whose constructor registers a hook runs in every process
    ("C7", {}, {"engine/src/xrGame/coop/coop_hooks.h": HOOKS_H, "engine/src/xrGame/coop/srv/coop_far_reg.cpp": HOOKS_REG_SRV},
     ("engine/src/xrGame/coop/srv/coop_far_reg.cpp", HOOKS_REG_SRV.replace("return false;", "return id > 1;")),
     "a static initializer with a call"),
    # C8: a static member of an Ядро class defined in a srv file
    ("C8", {}, {"engine/src/xrGame/coop/coop_far_limits.h": LIMITS_H,
                "engine/src/xrGame/coop/srv/coop_far_limits_srv.cpp": LIMITS_SRV},
     ("engine/src/xrGame/coop/srv/coop_far_limits_srv.cpp", LIMITS_SRV.replace("= 4", "= 2")),
     "defines the static member FarLimits::squads_per_player"),
    # C9: an overload in a srv file of a function Ядро defines and calls
    ("C9", {}, {"engine/src/xrGame/coop/coop_far_switch.cpp": SWITCH_CORE,
                "engine/src/xrGame/coop/srv/coop_far_switch_srv.cpp": SWITCH_SRV},
     ("engine/src/xrGame/coop/srv/coop_far_switch_srv.cpp", SWITCH_SRV.replace("> 1", "< 2")),
     "defines coop::may_switch, called from engine/src/xrGame/coop/coop_far_switch.cpp"),
    # C11: a member of a class declared in a srv header Ядро includes
    ("C11", {}, {"engine/src/xrCoop/srv/coop_book.h": BOOK_H, "engine/src/xrGame/coop/coop_debug.cpp": BOOK_CORE,
                 "engine/src/xrGame/coop/srv/coop_book.cpp": BOOK_SRV},
     ("engine/src/xrGame/coop/srv/coop_book.cpp", BOOK_SRV.replace("line > 0", "line > 1")),
     "a member of the class Book declared in the reached engine/src/xrCoop/srv/coop_book.h"),
])
def test_review3_srv_code_the_co_op_process_runs_is_core(repos, capsys, case, mod_files, engine_files, edit, why):
    root, engine, exe = repos
    setup_more(root, engine, mod_files, engine_files)
    path, text = edit
    if path.startswith("engine/"):
        write(engine, path[len("engine/"):], text)
        commit(engine, f"{case}: a server fix")
    else:
        write(root, path, text)
        commit(root, f"{case}: a server fix")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "b2..HEAD", "--per-commit")
    assert code == 1, out
    assert f"core     {path}" in out and why in out and "hostplay.ok missing" in out, out


def test_route_key_moved_to_another_section_is_core(repos, capsys):
    # C10: save_state leaves the forced callbacks and comes back under [route_scripts] as `level`
    root, engine, exe = repos
    setup_more(root, engine, {"gamedata/configs/coop_route_npc.ltx":
                              "[route_callbacks_forced]\nsave_state = host\n[route_scripts]\ncoop_npc_adapters = host\n"}, {})
    write(root, "gamedata/configs/coop_route_npc.ltx", "[route_callbacks_forced]\n[route_scripts]\nsave_state = level\n"
                                                       "coop_npc_adapters = host\n")
    commit(root, "a server fix of the routes")
    mark(root, engine, exe, "srv")
    code, out = run(root, exe, capsys, "b2..HEAD", "--per-commit")
    assert code == 1 and "route table (H6)" in out and "hostplay.ok missing" in out, out
    # the working tree reads the file on disk against HEAD the same way
    write(root, "gamedata/configs/coop_route_npc.ltx", "[route_callbacks_forced]\n[route_scripts]\nsave_state = level\n"
                                                       "coop_npc_adapters = level\n")
    code, out = run(root, exe, capsys)
    assert "srv      gamedata/configs/coop_route_npc.ltx (route table: only host <-> level)" in out, out
