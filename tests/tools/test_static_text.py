"""tools/check_static.py, the text family (tools/static_rules/text.py): the catch / pass sets of the checks on comments
and on the text of tools and tests (docs/CODE_RULES.md section 14).

Each check has its overlays under tests/tools/fixtures/static (<id>_catch, <id>_pass, ...). Every case with history in a
comment, a machine path, a TAB byte or a port number lies only there: this file is itself read by the checks it tests.
Run: python -B -m pytest -q -p no:cacheprovider tests\\tools\\test_static.py tests\\tools\\test_static_text.py
"""
from __future__ import annotations

import ast
import re
import shutil
from pathlib import Path

import pytest

from gate_support import commit, init
from static_support import FIXTURES, hits_of, make, run, violations

LUA_LABEL = "-- Ядро: без проверок режима (docs/MODES.md)\n"


Found = tuple[int, list[tuple[str, int]], str]


def found(root: Path, capsys: pytest.CaptureFixture[str], rule: str, *extra: str) -> Found:
    """(exit code, sorted (path, line) of the rule's failure lines, output) of a run of one rule on the tree's list."""
    code, out = run(root, capsys, "--rules", rule, *extra)
    return code, sorted((path, line) for path, line, r in violations(out) if r == rule), out


def allow_rows(root: Path) -> list[str]:
    return [line for line in (root / "tools/static_allow.txt").read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")]


def first_freeze(root: Path, capsys: pytest.CaptureFixture[str]) -> list[str]:
    """Write the list of a tree that has none (every row enters) and return its rows."""
    (root / "tools/static_allow.txt").unlink()
    code, out = run(root, capsys, "--write-allow")
    assert code == 0, out
    return allow_rows(root)


# ---- history in comments ---------------------------------------------------------------------------------------------

HISTORY_CAUGHT = [
    ("engine/src/xrCore/raylink_version.h", 2),  # ours outside the coop folders (core by tools/layers.txt)
    ("engine/src/xrGame/coop/README.md", 2),
    ("engine/src/xrGame/coop/coop_history.cpp", 2),
    ("engine/src/xrGame/coop/coop_history.cpp", 4),
    ("engine/src/xrGame/coop/coop_history.cpp", 5),
    ("engine/src/xrGame/coop/coop_history.cpp", 6),
    ("engine/src/xrGame/coop/coop_history.cpp", 7),
    ("engine/src/xrGame/coop/coop_history.cpp", 8),
    ("engine/src/xrGame/coop/coop_history.cpp", 9),
    ("gamedata/configs/coop_history.ltx", 2),
    ("gamedata/configs/coop_history.ltx", 3),
    ("gamedata/scripts/coop_history.script", 2),
    ("gamedata/scripts/coop_history.script", 4),
    ("gamedata/scripts/coop_history.script", 5),
    ("tests/lua/test_history.lua", 1),
    ("tests/support/history.h", 2),
    ("tests/test_history.cpp", 1),
    ("tests/tools/test_history.py", 1),
    ("tools/history.cmd", 2),
    ("tools/history.cmd", 3),
    ("tools/history.cmd", 4),
    ("tools/history.mjs", 1),
    ("tools/history.mjs", 2),
    ("tools/history.ps1", 3),
    ("tools/history.ps1", 6),
    ("tools/history_probe.lua", 1),
    ("tools/history_tool.py", 1),
    ("tools/history_tool.py", 4),
    ("tools/history_tool.py", 10),
]


def test_history_in_every_comment_form_is_caught(work, capsys):
    root = make(work, "s1_catch")
    code, hits, out = found(root, capsys, "S1")
    assert code == 1, out
    assert sorted(set(hits)) == HISTORY_CAUGHT, out


def history_kinds(out: str) -> list[str]:
    """The kinds of the history rows a run reports, in order."""
    return re.findall(r"\[S1\] @history:(\w+) ", out)


@pytest.mark.parametrize("comment, kinds", [
    ("// lead 2026-11-18: one owner", ["date"]),
    ("// asked in \N{CYRILLIC CAPITAL LETTER TE}\N{CYRILLIC CAPITAL LETTER ZE} 6.35", ["task"]),
    ("// R32 asks for it", ["owner"]),
    ("// Dev 57 stand", ["build"]),
    ("// the dev66 stand", ["build"]),
    ("// the dev65b stand", ["build"]),
    ("// P5: the facade", ["work"]),
    ("// T12b: the workshop", ["work"]),
    ("// F2a-3: the bucket", ["work"]),
    ("// F3a T7 the host player", ["work"]),
    ("// a world object since F2 Task 12b", ["work"]),
    ("// the renderers R2-R4 blur the frame", []),
    ("// only R1 renders glows and the game ships R4", []),
    ("// the device dev_x and the bus b100", []),
])
def test_each_mark_counts_in_its_own_row(work, capsys, comment, kinds):
    rel = "engine/src/xrGame/coop/coop_marks.cpp"
    root = make(work, files={rel: f"#include \"stdafx.h\"\n{comment}\n"})
    code, out = run(root, capsys, "--rules", "S1")
    assert history_kinds(out) == kinds, out


@pytest.mark.parametrize("rel, lines", [
    ("tools/check_names.py", [2]),
    ("tools/static_rules/names.py", [2]),
    ("tools/layers/names.py", [2]),
    ("tests/tools/test_static_names.py", [2]),
    ("tests/tools/test_layers_names.py", [2]),
    ("tools/names.py", [1, 2]),
    ("tests/tools/test_names_rule.py", [1, 2]),
])
def test_a_check_id_names_a_check_in_the_checkers(work, capsys, rel, lines):
    """A check id with its colon names that check in a checker and in its tests; anywhere else it is a work code, and
    a W code is one everywhere."""
    root = make(work, files={rel: "# S4: the hot handlers of our Lua\n# W5: the bindings\nX = 1\n"})
    code, hits, out = found(root, capsys, "S1")
    assert hits == [(rel, n) for n in lines], out


def test_invariant_comments_and_history_in_strings_pass(work, capsys):
    """Strings, here-strings, raw strings, regex literals, the LUA-7 label on line 1 and the plain English "until"."""
    root = make(work, "s1_pass")
    code, hits, out = found(root, capsys, "S1")
    assert (code, hits) == (0, []), out


def test_a_cyrillic_code_label_is_refused_and_its_latin_spelling_is_a_row(work, capsys):
    script = "gamedata/scripts/coop_label.script"
    root = make(work, files={script: LUA_LABEL + "-- \N{CYRILLIC CAPITAL LETTER ER}32 rule\nfunction f() end\n"})
    (root / "tools/static_allow.txt").write_text(f"# ceiling: 1\nS1|{script}|@history:owner|1\n", encoding="utf-8")
    code, hits, out = found(root, capsys, "S1")
    assert (code, hits) == (1, [(script, 2)]), out
    assert "@cyrillic_code" in out
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 1 and "fix the lines first" in out and f"{script}:2: [S1] @cyrillic_code" in out, out
    (root / script).write_text(LUA_LABEL + "-- R32 rule\nfunction f() end\n", encoding="utf-8")
    code, hits, out = found(root, capsys, "S1")
    assert (code, hits) == (0, []), out
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 0, out


def test_history_in_our_added_stock_lines_is_caught(work, capsys):
    root = make(work)
    level = root / "engine/src/xrGame/Level.cpp"
    level.write_text('#include "stdafx.h"\n// GSC 2007-01-12: the frame of the level\nvoid CLevel::OnFrame()\n{\n'
                     "\tcoop::frame();\n}\n", encoding="utf-8", newline="\n")
    init(root / "engine")
    base = commit(root / "engine", "fork base")
    level.write_text('#include "stdafx.h"\n// GSC 2007-01-12: the frame of the level\nvoid CLevel::OnFrame()\n{\n'
                     "\t// coop: build 51 hook\n\tcoop::tick(); // the tick runs first\n\tcoop::frame();\n}\n",
                     encoding="utf-8", newline="\n")
    code, hits, out = found(root, capsys, "S1", "--fork-base", base)
    assert (code, hits) == (1, [("engine/src/xrGame/Level.cpp", 5)]), out


def test_history_is_a_ceiling_per_file_and_mark(work, capsys):
    """A row counts the comment lines of a file with one kind of mark: the lines may move and be reworded, another
    history may not take the place of a removed one."""
    tool = "tools/notes_tool.py"
    date, review = "# 2026-11-18 one", "# review two"

    def write(*lines: str) -> None:
        (root / tool).write_text("\n".join(lines) + "\n", encoding="utf-8")

    root = make(work, files={tool: f"{date}\n{review}\nX = 1\n"})
    assert [r for r in first_freeze(root, capsys) if r.startswith("S1|")] == [
        f"S1|{tool}|@history:date|1", f"S1|{tool}|@history:review|1"]
    write("X = 1", review.replace("two", "of the rows"), "", date)
    code, out = run(root, capsys, "--rules", "S1")
    assert code == 0, out
    write("# R32 one", review, "X = 1")
    code, out = run(root, capsys, "--rules", "S1")
    assert code == 1 and f"{tool}:1: [S1] @history:owner 1" in out, out
    write(date, "# 2026-11-19 more", review, "X = 1")
    code, out = run(root, capsys, "--rules", "S1")
    assert code == 1 and "[2 found, 1 allowed]" in out, out
    write(review, "X = 1")
    code, out = run(root, capsys, "--rules", "S1")
    assert code == 0 and "stale allow entry (allowed 1, found 0)" in out, out
    code, out = run(root, capsys, "--write-allow")
    assert code == 0, out
    assert [r for r in allow_rows(root) if r.startswith("S1|")] == [f"S1|{tool}|@history:review|1"]


@pytest.mark.parametrize("comment, caught", [
    ("// both names answer until the module moves over", True),
    ("// kept until package P5 lands", True),
    ("// until P3", True),
    ("// until the header gets it", True),
    ("// read by today's scripts until step S8", True),
    ("// every player is on it until split levels", True),
    ("// the last reader keeps it until the reader moves", True),
    ("// the loop runs until the queue is empty", False),
    ("// a request waits until its answer comes", False),
    ("// it belongs to the player who dropped it until it lands", False),
    ("// reject replays until the source is gone", False),
    ("// a word waits until that view moved", False),
    ("// the way in waits until the gear the authority moved has left", False),
    ("// the test fails until it has one", False),
    ("// held until the caller sends it again", False),
    ("// g_mine names the car until step_leave", False),
])
def test_transitional_until_is_told_from_the_plain_word(work, capsys, comment, caught):
    rel = "engine/src/xrGame/coop/coop_wait.cpp"
    root = make(work, files={rel: f"#include \"stdafx.h\"\n{comment}\n"})
    code, hits, out = found(root, capsys, "S1")
    assert hits == ([(rel, 2)] if caught else []), out


# ---- file size -------------------------------------------------------------------------------------------------------

def lines_of(n: int, end: str = "\n") -> str:
    return "x = 1\n" * (n - 1) + "x = 1" + end


@pytest.mark.parametrize("rel, text, caught", [
    ("tests/tools/test_big.py", lines_of(1501), True),
    ("tests/tools/test_big.py", lines_of(1500), False),
    ("tests/tools/test_big.py", lines_of(1501, end=""), True),
    ("tests/lua/test_big.lua", lines_of(1501), True),
    ("tests/test_big.cpp", lines_of(1501), True),
    ("engine/src/xrCoop/coop_big.h", lines_of(1501), True),
    ("engine/src/xrGame/coop/coop_big.cpp", lines_of(1501), True),
    ("gamedata/scripts/coop_big.script", LUA_LABEL + lines_of(1500), True),
    ("tools/big_tool.py", lines_of(1600), False),
    ("tests/tools/big.txt", lines_of(1600), False),
])
def test_a_file_over_1500_lines_is_found(work, capsys, rel, text, caught):
    root = make(work, files={rel: text})
    code, hits, out = found(root, capsys, "S10")
    assert hits == ([(rel, 0)] if caught else []), out


def test_a_listed_long_file_only_shrinks_and_no_new_one_enters(work, capsys):
    rel = "tests/tools/test_big.py"
    root = make(work, files={rel: lines_of(1600)})
    assert f"S10|{rel}|@lines|1600" in first_freeze(root, capsys)
    (root / rel).write_text(lines_of(1601), encoding="utf-8")
    code, hits, out = found(root, capsys, "S10")
    assert (code, hits) == (1, [(rel, 0)]), out
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 1 and "only the run that lands S10 freezes its debt" in out, out
    (root / rel).write_text(lines_of(1590), encoding="utf-8")
    code, hits, out = found(root, capsys, "S10")
    assert (code, hits) == (0, []), out
    assert run(root, capsys, "--write-allow")[0] == 0
    assert f"S10|{rel}|@lines|1590" in allow_rows(root)
    (root / "tests/tools/test_other_big.py").write_text(lines_of(1501), encoding="utf-8")
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 1 and "S10|tests/tools/test_other_big.py|@lines" in out, out


# ---- machine paths and removed stands --------------------------------------------------------------------------------

def test_machine_paths_and_removed_stands_are_caught(work, capsys):
    root = make(work, "s15_catch")
    code, hits, out = found(root, capsys, "S15")
    assert code == 1, out
    assert hits == [
        ("tests/lua/support/old_root.lua", 2), ("tests/lua/support/old_root.lua", 3),
        ("tests/lua/test_stand_root.lua", 1),
        ("tests/test_paths.cpp", 2), ("tests/test_paths.cpp", 3), ("tests/test_paths.cpp", 4),
        ("tools/old_root.py", 4), ("tools/old_root.py", 5), ("tools/old_root.py", 6),
        ("tools/stand/old_stand.ps1", 1), ("tools/stand/old_stand.ps1", 3), ("tools/stand/old_stand.ps1", 4),
        ("tools/stand/old_stand.ps1", 5),
    ], out


def test_paths_from_the_file_and_the_named_homes_pass(work, capsys):
    """check_gates.DEFAULT_STAND, the one stand default of stand_common.ps1, the vcvars lookup; no comment is read.
    Made-up paths a native or a Lua test feeds the code it tests, Lua chunk names, one-letter Lua tags, the game's
    process name and a clock in a regex are no machine paths."""
    root = make(work, "s15_pass")
    code, hits, out = found(root, capsys, "S15")
    assert (code, hits) == (0, []), out


def test_each_home_holds_one_path(work, capsys):
    root = make(work, "s15_twice")
    code, hits, out = found(root, capsys, "S15")
    assert hits == [("tools/check_gates.py", 5), ("tools/check_gates.py", 12), ("tools/stand_common.ps1", 7)], out


def test_machine_paths_are_a_ceiling(work, capsys):
    root = make(work, "s15_catch")
    rows = first_freeze(root, capsys)
    assert sum(1 for r in rows if r.startswith("S15|")) == 13
    rel = "tests/lua/support/old_root.lua"
    shutil.copyfile(FIXTURES / "s15_more" / rel, root / rel)  # the same file and one more glued drive
    code, hits, out = found(root, capsys, "S15")
    assert (code, hits) == (1, [("tests/lua/support/old_root.lua", 4)]), out


# ---- one helper per job in tests -------------------------------------------------------------------------------------

def test_copies_of_the_test_helpers_are_caught(work, capsys):
    root = make(work, "s16_catch")
    code, hits, out = found(root, capsys, "S16")
    assert code == 1, out
    assert hits == [
        ("tests/build_own.cmd", 2),
        ("tests/lua/test_own_check.lua", 1),
        ("tests/tools/test_build_slice.py", 4), ("tests/tools/test_build_slice.py", 5),
        ("tests/tools/test_build_slice.py", 8), ("tests/tools/test_build_slice.py", 13),
        ("tests/tools/test_build_slice.py", 14),
    ], out


def test_the_helpers_in_their_support_modules_pass(work, capsys):
    root = make(work, "s16_pass")
    code, hits, out = found(root, capsys, "S16")
    assert (code, hits) == (0, []), out


# ---- work codes in test names ----------------------------------------------------------------------------------------

def test_work_codes_in_test_names_are_caught(work, capsys):
    root = make(work, "s17_catch")
    code, hits, out = found(root, capsys, "S17")
    assert code == 1, out
    assert hits == [
        ("tests/lua/test_titles.lua", 1), ("tests/lua/test_titles.lua", 2),
        ("tests/test_protocol_f3.cpp", 0), ("tests/test_protocol_f3.cpp", 3), ("tests/test_protocol_f3.cpp", 7),
        ("tests/tools/test_names.py", 1), ("tests/tools/test_names.py", 5), ("tests/tools/test_names.py", 9),
    ], out


def test_names_by_subject_pass(work, capsys):
    root = make(work, "s17_pass")
    code, hits, out = found(root, capsys, "S17")
    assert (code, hits) == (0, []), out


# ---- TAB in Python ---------------------------------------------------------------------------------------------------

def test_a_tab_byte_in_python_is_refused(work, capsys):
    root = make(work, "s18_catch")
    code, hits, out = found(root, capsys, "S18")
    assert (code, hits) == (1, [("tests/lua/support/gen_shapes.py", 4), ("tools/gen_rows.py", 2)]), out
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 1 and "fix the lines first" in out, out


def constant(path: Path, name: str) -> str:
    """The value of a module-level string constant of a Python file."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            value = ast.literal_eval(node.value)
            assert isinstance(value, str)
            return value
    raise AssertionError(f"{name} is not in {path}")


def test_the_escaped_tab_passes_and_writes_the_same_text(work, capsys):
    root = make(work, "s18_pass")
    code, hits, out = found(root, capsys, "S18")
    assert (code, hits) == (0, []), out
    escaped = constant(root / "tools/gen_rows.py", "ROW")
    assert escaped == constant(FIXTURES / "s18_catch/tools/gen_rows.py", "ROW")
    assert "\t" in escaped


# ---- stand helper copies ---------------------------------------------------------------------------------------------

def test_copies_of_the_stand_helpers_are_caught(work, capsys):
    root = make(work, "s19_catch")
    code, hits, out = found(root, capsys, "S19")
    assert (code, hits) == (1, [("tools/stand/copy_group.ps1", 5), ("tools/stand/copy_group.ps1", 9)]), out


def test_calls_of_the_stand_helpers_pass(work, capsys):
    root = make(work, "s19_pass")
    code, hits, out = found(root, capsys, "S19")
    assert (code, hits) == (0, []), out


# ---- port literals in native tests -----------------------------------------------------------------------------------

def test_raw_ports_in_native_tests_are_refused(work, capsys):
    root = make(work, "s32_catch")
    code, hits, out = found(root, capsys, "S32")
    assert code == 1, out
    assert hits == [("tests/test_ports.cpp", n) for n in (5, 6, 7, 8)], out
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 1 and "fix the lines first" in out, out


def test_allocated_ports_comments_and_the_allocator_pass(work, capsys):
    root = make(work, "s32_pass")
    code, hits, out = found(root, capsys, "S32")
    assert (code, hits) == (0, []), out


# ---- the temp folder as an input of tests ----------------------------------------------------------------------------

def test_temp_inputs_and_fixed_temp_names_in_tests_are_caught(work, capsys):
    root = make(work, "s33_catch")
    code, hits, out = found(root, capsys, "S33")
    assert code == 1, out
    assert hits == [
        ("tests/lua/test_reads_temp.lua", 1), ("tests/lua/test_reads_temp.lua", 2),
        ("tests/test_out_dir.cpp", 2),
        ("tests/tools/native_slice.py", 11),
        ("tests/tools/test_notes_input.py", 5), ("tests/tools/test_notes_input.py", 7),
    ], out


def test_the_work_fixture_and_the_harness_folders_pass(work, capsys):
    root = make(work, "s33_pass")
    code, hits, out = found(root, capsys, "S33")
    assert (code, hits) == (0, []), out


def test_temp_inputs_are_a_ceiling(work, capsys):
    root = make(work, "s33_catch")
    assert sum(1 for r in first_freeze(root, capsys) if r.startswith("S33|")) == 6
    assert sorted(h[:2] for h in hits_of(root, "S33")) == [
        ("tests/lua/test_reads_temp.lua", 1), ("tests/lua/test_reads_temp.lua", 2), ("tests/test_out_dir.cpp", 2),
        ("tests/tools/native_slice.py", 11), ("tests/tools/test_notes_input.py", 5),
        ("tests/tools/test_notes_input.py", 7)]
    rel = "tests/test_out_dir.cpp"
    shutil.copyfile(FIXTURES / "s33_more" / rel, root / rel)  # the same line with another fixed folder
    code, hits, out = found(root, capsys, "S33")
    assert (code, hits) == (1, [("tests/test_out_dir.cpp", 2)]), out


# ---- PowerShell stop on error ----------------------------------------------------------------------------------------

def test_scripts_without_an_early_stop_are_caught(work, capsys):
    root = make(work, "s38_catch")
    code, hits, out = found(root, capsys, "S38")
    assert code == 1, out
    assert hits == [("tools/late_stop.ps1", 2), ("tools/no_stop.ps1", 3), ("tools/stand/fn_first.ps1", 1)], out


def test_scripts_that_stop_first_pass(work, capsys):
    """Comment help, attributes, a param block and using lines may come before the stop; a library the scenarios
    dot-source (stand_common.ps1) leaves the error mode to its caller."""
    root = make(work, "s38_pass")
    code, hits, out = found(root, capsys, "S38")
    assert (code, hits) == (0, []), out


# ---- the family on the clean tree ------------------------------------------------------------------------------------

def test_the_base_tree_is_clean_under_the_family(work, capsys):
    root = make(work)
    code, out = run(root, capsys, "--rules", "S1,S10,S15,S16,S17,S18,S19,S32,S33,S38")
    assert code == 0, out
