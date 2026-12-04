"""tools/check_static.py, the lua_api family (tools/static_rules/lua_api.py): the shape of our Lua modules, the shared
API they call and dead definitions (S11, S24, S25, S27-S30, S37).

A rule's catch set is the overlay `s<n>_catch` on the base tree (tests/tools/fixtures/static), its pass set `s<n>_pass`.
A ceiling case freezes the hits of a catch tree in its allow list, then adds one hit (it fails) and drops one (it
passes, the row is stale).
Run: python -B -m pytest -q -p no:cacheprovider tests\\tools\\test_static.py tests\\tools\\test_static_lua_api.py
"""
from __future__ import annotations

from pathlib import Path

import pytest

import check_static
from static_support import freeze, hits_of, make, run, scan_hits, violations, warned

FAMILY = ("S11", "S24", "S25", "S27", "S28", "S29", "S30", "S37")
DEAD = "gamedata/scripts/coop_s11_dead.script"
S24 = "gamedata/scripts/coop_s24.script"
S25 = "gamedata/scripts/coop_s25.script"
S27 = "gamedata/scripts/coop_s27.script"
S28 = "gamedata/scripts/coop_s28.script"
S30 = "gamedata/scripts/coop_mods_s30.script"
S30_MORE = "gamedata/scripts/coop_s30_more.script"
S37 = "gamedata/scripts/coop_s37.script"
TOOLS_DEAD = {"tools/s11_orphan.py", "tools/s11_planned.cmd", "tools/s11_loaded.py"}


def found(out: str, rule: str) -> list[tuple[str, int]]:
    return sorted((path, line) for path, line, r in violations(out) if r == rule)


CATCH = [
    ("S11", "s11_catch", [(DEAD, 4), (DEAD, 8), ("engine/src/xrCoop/coop_s11_rules.h", 8),
                          ("engine/src/xrCoop/coop_s11_twin_b.h", 8), *((t, 0) for t in sorted(TOOLS_DEAD))]),
    ("S24", "s24_catch", [(S24, 3), (S24, 8), (S24, 12), (S24, 13), (S24, 17)]),
    ("S25", "s25_catch", [(S25, 3), (S25, 4), (S25, 5), (S25, 6), (S25, 10), (S25, 11), (S25, 12),
                          ("gamedata/scripts/coop_s25_spaces.script", 0)]),
    ("S27", "s27_catch", [(S27, n) for n in (8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 25)]),
    ("S28", "s28_catch", [(S28, 6), (S28, 7), (S28, 8)]),
    ("S29", "s29_catch", [("*", 0)]),
    ("S30", "s30_catch", [(S30, 4), (S30, 5), (S30, 10), (S30_MORE, 2), (S30_MORE, 5), (S30_MORE, 6), (S30_MORE, 7),
                          (S30_MORE, 12)]),
    ("S37", "s37_catch", [(S37, n) for n in (7, 8, 9, 17, 18, 19, 20, 21, 22, 27)]
     + [("gamedata/scripts/coop_srv_s37.script", 3)]),
]
EXPECTED = {rule: lines for rule, _, lines in CATCH}


@pytest.mark.parametrize(("rule", "overlay", "expected"), CATCH, ids=[c[0] for c in CATCH])
def test_catch_set_is_reported_at_its_lines(work, capsys, rule, overlay, expected):
    root = make(work, overlay)
    code, out = run(root, capsys, "--rules", rule)
    assert code == 1, out
    assert found(out, rule) == sorted(expected), out


@pytest.mark.parametrize("rule", FAMILY)
def test_pass_set_is_not_reported(work, capsys, rule):
    root = make(work, f"{rule.lower()}_pass")
    code, out = run(root, capsys, "--rules", rule)
    if rule == "S29":  # a total over the tree: the pass tree has one script with send_event, not zero
        assert [(h.path, h.code, h.weight) for h in scan_hits(root, rule)] == [("*", "@send_event_files", 1)]
        return
    assert code == 0, out
    assert hits_of(root, rule) == []


def test_base_tree_is_clean_under_the_family(work, capsys):
    root = make(work)
    code, out = run(root, capsys, "--rules", ",".join(FAMILY))
    assert code == 0, out
    for rule in FAMILY:
        assert hits_of(root, rule) == [], rule


@pytest.mark.parametrize("rule", ["S11", "S24", "S28"])
def test_warn_rules_print_their_count(work, capsys, rule):
    root = make(work, f"{rule.lower()}_catch")
    freeze(root, rule)
    code, out = run(root, capsys, "--rules", rule)
    assert code == 0, out
    assert warned(out) == {rule: len(EXPECTED[rule])}


# one more hit of the rule: (file, a line appended to it)
MORE = {
    "S11": (DEAD, "function unused_more()\nend"),
    "S24": (S24, "local same = nick == me"),
    "S25": (S25, "x = 1; y = 2"),
    "S27": (S27, "xr_effects.more = function() end"),
    "S28": (S28, "env_more = own_cover"),
    "S30": (S30, "local function trust(name) return name end"),
    "S37": (S37, "coop_mods_core.to_peer(1, V, t)"),
}


@pytest.mark.parametrize("rule", sorted(MORE))
def test_ceiling_one_more_fails_and_one_fewer_passes(work, capsys, rule):
    root = make(work, f"{rule.lower()}_catch")
    hits = hits_of(root, rule)
    freeze(root, rule)
    code, out = run(root, capsys, "--rules", rule)
    assert code == 0, out
    path, added = MORE[rule]
    target = root / path
    text = target.read_text(encoding="utf-8")
    target.write_text(text + added + "\n", encoding="utf-8")
    code, out = run(root, capsys, "--rules", rule)
    assert code == 1, out
    line = next(n for p, n, _ in hits if p == path)
    lines = text.split("\n")
    target.write_text("\n".join(lines[:line - 1] + lines[line:]), encoding="utf-8")
    code, out = run(root, capsys, "--rules", rule)
    assert code == 0, out
    assert "warning: stale allow entry (allowed 1, found 0)" in out


def allow_total(root: Path, n: int) -> None:
    (root / "tools" / "static_allow.txt").write_text(f"# ceiling: {n}\nS29|*|@send_event_files|{n}\n", encoding="utf-8")


def test_send_event_total_counts_scripts_not_calls(work, capsys):
    one = make(work / "one", "s29_pass")
    allow_total(one, 1)
    code, out = run(one, capsys, "--rules", "S29")
    assert code == 0, out
    three = make(work / "three", "s29_catch")  # a member call, a bare call, a reference handed to pcall
    allow_total(three, 2)
    code, out = run(three, capsys, "--rules", "S29")
    assert code == 1, out
    assert "*:0: [S29] @send_event_files 3" in out
    allow_total(three, 3)
    assert run(three, capsys, "--rules", "S29")[0] == 0


def test_trust_wrappers_are_frozen_and_the_ignored_verdicts_are_warnings(work, capsys):
    root = make(work, "s30_catch")
    kinds = sorted((h.path, h.line, check_static.kind_of(h)) for h in scan_hits(root, "S30"))
    assert kinds == [(S30, 4, "frozen"), (S30, 5, "frozen"), (S30, 10, "warn"),
                     (S30_MORE, 2, "frozen"), (S30_MORE, 5, "frozen"), (S30_MORE, 6, "warn"), (S30_MORE, 7, "warn"),
                     (S30_MORE, 12, "warn")]
    freeze(root, "S30")
    code, out = run(root, capsys, "--rules", "S30")
    assert code == 0, out
    assert warned(out) == {"S30": 4}


def test_tools_named_only_by_history_by_themselves_or_by_tests_are_dead(work, capsys):
    root = make(work, "s11_catch")
    notes = {h.path: h.code for h in scan_hits(root, "S11") if h.path.startswith("tools/")}
    assert notes == {path: "@unnamed" for path in TOOLS_DEAD}


def test_space_indented_file_is_one_metric_row_of_its_lines(work, capsys):
    root = make(work, "s25_catch")
    rows = [(h.code, h.weight) for h in scan_hits(root, "S25") if h.path.endswith("coop_s25_spaces.script")]
    assert rows == [("@space_indent", 1)]


def test_dead_definition_note_names_its_remedy(work, capsys):
    root = make(work, "s11_catch")
    notes = {h.path: h.note for h in scan_hits(root, "S11")}
    assert "PUBLIC_LUA_API" in notes[DEAD]
    assert "PUBLIC_CPP_API" in notes["engine/src/xrCoop/coop_s11_twin_b.h"]
    assert "tests" in notes["tools/s11_orphan.py"]
