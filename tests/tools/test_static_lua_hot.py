"""tools/check_static.py, the family of copies, wrappers and hot paths of our Lua (tools/static_rules/lua_hot.py): the
Lua parts of S2 and S3, and S4 to S9.

Each rule has catch / pass overlays in tests/tools/fixtures/static (`s4_catch`, `s4_pass`, `s2_lua_catch` ...); the
lines a catch overlay must report are listed here. Ceiling and frozen rules also get the ratchet: the tree's hits
written as the allow list pass, one more fails, one fewer passes with a stale row.
Run: python -B -m pytest -q -p no:cacheprovider tests\\tools\\test_static.py tests\\tools\\test_static_lua_hot.py
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import pytest

import check_layers
import check_static
from static_rules import RULES, Tree
from static_rules.base import code_line, line_of
from static_support import freeze, make, run, scan_hits, violations, warned

SCRIPTS = "gamedata/scripts"
LABEL = "-- Ядро: без проверок режима (docs/MODES.md)\n"
ALL = ("S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9")

S2_WHY = "a copy of a registered helper or constant: take it from its owner (CPP-1, LUA-1 registries; OWN-10)"
S3_WHY = ("an empty wrapper adds a call and hides the callee: call the target, or say why on the line above (late "
          "binding:, public API:, facade:; test seam: in C++ only) (OWN-11)")


def lua(*lines: str) -> str:
    """A script of our Lua: the layer label, then the lines."""
    return LABEL + "".join(line + "\n" for line in lines)


def reported(out: str, rule_id: str) -> list[tuple[str, int]]:
    """(path, line) of every failure line of one rule, sorted (a metric reports line 0)."""
    return sorted((path, line) for path, line, rule in violations(out) if rule == rule_id)


def at(name: str, *lines: int) -> list[tuple[str, int]]:
    return [(f"{SCRIPTS}/{name}", n) for n in lines]


def tree_of(root: Path) -> Tree:
    layers = check_layers.parse_layers((root / "tools" / "layers.txt").read_text(encoding="utf-8"), root)
    return Tree(root, layers, check_layers.collect(root, layers))


# ---- registration ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rule_id, kind", [("S2", "ceiling"), ("S3", "frozen"), ("S4", "ceiling"), ("S5", "ceiling"),
                                           ("S6", "ceiling"), ("S7", "refuse"), ("S8", "refuse"), ("S9", "frozen")])
def test_rule_is_registered_with_its_kind(rule_id: str, kind: str) -> None:
    assert rule_id in RULES
    assert RULES[rule_id].kind == kind
    assert any(scan.__module__ == "static_rules.lua_hot" for scan in RULES[rule_id].scans)


def test_shared_ids_carry_the_agreed_text() -> None:
    assert RULES["S2"].why == S2_WHY
    assert RULES["S3"].why == S3_WHY


def test_base_tree_is_clean(work: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(make(work), capsys, "--rules", ",".join(ALL))
    assert code == 0, out
    assert not [v for v in violations(out) if v[2] in ALL]


# ---- what the tree reads of a Lua function --------------------------------------------------------------------------

def test_tree_reads_the_head_of_every_lua_function(work: Path) -> None:
    rel = f"{SCRIPTS}/coop_heads.script"
    tree = tree_of(make(work, files={rel: lua(
        "local function f(a, b) return a end",
        "function M.g() end",
        "function X:update(delta) end",
        "local h = function(...) end",
        'RegisterScriptCallback("x", function(obj) end)')}))
    src = tree.by_path[rel]
    heads = tree.lua_heads(src)
    assert [(h.head, h.params, h.line, h.method) for h in heads] == [
        ("f", ("a", "b"), 2, False), ("M.g", (), 3, False), ("X:update", ("self", "delta"), 4, True),
        ("h", ("...",), 5, False), ("", ("obj",), 6, False)]
    assert all(src.code.startswith("function", h.keyword) for h in heads)
    assert [h.body.strip() for h in heads] == ["return a", "", "", "", ""]
    assert tree.lua_heads(src) is heads
    starts = check_layers.line_starts(src.code)
    assert [line_of(starts, h.keyword) for h in heads] == [2, 3, 4, 5, 6]
    assert code_line(src, 4) == "function X:update(delta) end"
    assert code_line(src, 6) == 'RegisterScriptCallback("", function(obj) end)'
    assert code_line(src, 99) == ""


# ---- catch / pass ---------------------------------------------------------------------------------------------------

CATCH = [
    ("S2", "s2_lua_catch", at("coop_copies.script", 2, 3, 4, 5, 6, 9) + at("coop_mods_core.script", 3)
     + at("coop_globals.script", 2, 3, 4)),
    ("S3", "s3_lua_catch", at("coop_wrappers.script", 2, 3, 4, 8, 10, 11, 12, 13, 18)),
    ("S4", "s4_catch", at("coop_hot.script", 0, 2, 5, 9, 15, 25, 26, 30, 35) + at("coop_hot_inline.script", 0, 2)
     + at("coop_hot_more.script", 0, 9, 13, 17, 18, 22, 33) + at("coop_route.script", 7)),
    ("S5", "s5_catch", [("*", 0)] * 3 + at("coop_ticks.script", 9, 10) + at("coop_ticks_value.script", 11, 12, 13, 14)),
    ("S6", "s6_catch", at("coop_roster.script", 7, 14, 19, 23, 23, 29) + at("coop_roster_more.script", 6, 10, 14, 14)),
    ("S7", "s7_catch", at("coop_rethrow.script", 3, 9) + at("coop_rethrow_more.script", 4, 6, 8)),
    ("S8", "s8_catch", at("coop_fallback.script", 2, 5, 6) + at("coop_fallback_more.script", 2, 3, 6)),
    ("S9", "s9_catch", at("coop_exports.script", 4, 8, 12)),
]


@pytest.mark.parametrize("rule_id, overlay, expected", CATCH, ids=[c[1] for c in CATCH])
def test_catch_reports_every_bad_line(work: Path, capsys: pytest.CaptureFixture[str], rule_id: str, overlay: str,
                                      expected: list[tuple[str, int]]) -> None:
    code, out = run(make(work, overlay), capsys, "--rules", rule_id)
    assert code == 1, out
    assert reported(out, rule_id) == sorted(expected), out


PASS = ["s2_lua_pass", "s3_lua_pass", "s4_pass", "s5_pass", "s6_pass", "s7_pass", "s8_pass", "s9_pass"]


@pytest.mark.parametrize("overlay", PASS)
def test_pass_reports_nothing(work: Path, capsys: pytest.CaptureFixture[str], overlay: str) -> None:
    rule_id = overlay.split("_")[0].upper()
    code, out = run(make(work, overlay), capsys, "--rules", rule_id)
    assert code == 0, out
    assert reported(out, rule_id) == []


# ---- kinds ----------------------------------------------------------------------------------------------------------

def kinds_at(root: Path, rule_id: str) -> dict[tuple[str, int], set[str]]:
    """(file name, line) -> the kinds of the rule's hits there."""
    out: dict[tuple[str, int], set[str]] = {}
    for h in scan_hits(root, rule_id):
        out.setdefault((h.path.rsplit("/", 1)[-1], h.line), set()).add(check_static.kind_of(h))
    return out


def test_hot_handlers_freeze_closures_and_warn_tables_and_first_calls(work: Path) -> None:
    kinds = kinds_at(make(work, "s4_catch"), "S4")
    hot, inline, more, route = "coop_hot.script", "coop_hot_inline.script", "coop_hot_more.script", "coop_route.script"
    assert kinds == {
        (hot, 0): {"ceiling"}, (hot, 2): {"frozen"}, (hot, 26): {"frozen"}, (hot, 5): {"warn"}, (hot, 9): {"warn"},
        (hot, 15): {"warn"}, (hot, 25): {"warn"}, (hot, 30): {"warn"}, (hot, 35): {"warn"},
        (inline, 0): {"ceiling"}, (inline, 2): {"frozen"},
        (more, 0): {"ceiling"}, (more, 9): {"warn"}, (more, 13): {"warn"}, (more, 17): {"warn"}, (more, 18): {"frozen"},
        (more, 22): {"warn"}, (more, 33): {"warn"},
        (route, 7): {"warn"}}


def test_hot_handlers_print_the_number_of_their_warnings(work: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make(work, "s4_catch")
    freeze(root, "S4")
    code, out = run(root, capsys, "--rules", "S4")
    assert code == 0, out
    assert warned(out) == {"S4": 12}


def test_hot_handlers_count_every_closure_pcall_of_a_file(work: Path) -> None:
    root = make(work, files={f"{SCRIPTS}/coop_cold.script": lua(
        "function load_all()",
        "\tlocal ok = pcall(function() return 1 end)",
        "\tlocal ok2 = pcall( function () return 2 end)",
        "\tlocal ok3 = xpcall(function() return 3 end, print)",
        "end")})
    hits = scan_hits(root, "S4")
    assert [(h.path, h.code, h.weight, check_static.kind_of(h)) for h in hits] == [
        (f"{SCRIPTS}/coop_cold.script", "@pcall_function", 3, "ceiling")]


def test_hot_handlers_follow_one_level_of_local_calls_only(work: Path) -> None:
    root = make(work, files={f"{SCRIPTS}/coop_deep.script": lua(
        "local function far() return {} end",
        "local function near() far() end",
        "local function on_update() near() end",
        'RegisterScriptCallback("actor_on_update", on_update)')})
    assert scan_hits(root, "S4") == []


def test_hot_handlers_read_a_name_as_lua_scopes_it(work: Path) -> None:
    root = make(work, files={f"{SCRIPTS}/coop_scope.script": lua(
        "local function w(self) return { 1 } end",
        "stock_a.update = w",
        "local w = function(self) return { 2 } end",
        "stock_a.purge_items = w",
        "local function on_update() helper() end",
        'RegisterScriptCallback("actor_on_update", on_update)',
        "local function helper() return { 3 } end")})
    assert [(h.line, check_static.kind_of(h)) for h in scan_hits(root, "S4")] == [(2, "warn")]


def test_periodic_registration_totals_count_each_registration_once(work: Path) -> None:
    hits = scan_hits(make(work, "s5_catch"), "S5")
    assert {h.code: h.weight for h in hits if h.path == "*"} == {
        "@actor_on_update": 3, "@CreateTimeEvent": 2, "@AddUniqueCall": 2}


def test_unpaired_update_registrations_name_their_event(work: Path) -> None:
    hits = scan_hits(make(work, "s5_catch"), "S5")
    assert sorted((h.line, h.code) for h in hits if h.path == f"{SCRIPTS}/coop_ticks_value.script") == [
        (11, 'start_step("ticks", RegisterScriptCallback, "npc_on_update", on_npc)'),
        (12, 'RegisterScriptCallback("npc_on_update", on_obj)'),
        (13, 'RegisterScriptCallback("monster_on_update", on_obj)'),
        (14, "RegisterScriptCallback(NPC_EV, on_update)")]


def test_sorting_the_shared_player_list_is_refused(work: Path) -> None:
    kinds = kinds_at(make(work, "s6_catch"), "S6")
    roster, more = "coop_roster.script", "coop_roster_more.script"
    assert kinds == {(roster, 7): {"refuse"}, (roster, 14): {"refuse"}, (roster, 19): {"refuse"},
                     (roster, 29): {"refuse"}, (roster, 23): {"ceiling"},
                     (more, 6): {"refuse"}, (more, 10): {"refuse"}, (more, 14): {"ceiling"}}


@pytest.mark.parametrize("overlay, rule_id, kind", [("s2_lua_catch", "S2", "ceiling"), ("s3_lua_catch", "S3", "frozen"),
                                                     ("s5_catch", "S5", "ceiling"), ("s7_catch", "S7", "refuse"),
                                                     ("s8_catch", "S8", "refuse"), ("s9_catch", "S9", "frozen")])
def test_hits_take_the_kind_of_their_rule(work: Path, overlay: str, rule_id: str, kind: str) -> None:
    hits = scan_hits(make(work, overlay), rule_id)
    assert hits
    assert {check_static.kind_of(h) for h in hits} == {kind}


# ---- the ratchet of ceiling and frozen rules ------------------------------------------------------------------------

RATCHET = [
    ("S2", "s2_lua_catch", "local function C() return coop_mods_core end"),
    ("S3", "s3_lua_catch", "local function same(x) return x end"),
    ("S4", "s4_catch", 'RegisterScriptCallback("actor_on_update", function() pcall(function() end) end)'),
    ("S5", "s5_catch", 'RegisterScriptCallback("actor_on_update", on_update)'),
    ("S5", "s5_catch", 'CreateTimeEvent("coop_more", "x", 1, on_update)'),
    ("S5", "s5_catch", "AddUniqueCall(on_update)"),
    ("S5", "s5_catch", 'RegisterScriptCallback("npc_on_update", on_npc)'),
    ("S6", None, "local n = #api.players()"),
    ("S9", "s9_catch", "function _more() end"),
]


@pytest.mark.parametrize("rule_id, overlay, line", RATCHET, ids=[f"{r[0]}-{i}" for i, r in enumerate(RATCHET)])
def test_one_more_fails_and_one_fewer_passes(work: Path, capsys: pytest.CaptureFixture[str], rule_id: str,
                                             overlay: Optional[str], line: str) -> None:
    extra = f"{SCRIPTS}/coop_more.script"
    root = make(work, *([overlay] if overlay else []), files={extra: lua(line)})
    assert freeze(root, rule_id) > 0
    code, out = run(root, capsys, "--rules", rule_id)
    assert code == 0, out

    (root / extra).write_text(lua(line, line), encoding="utf-8", newline="\n")
    code, out = run(root, capsys, "--rules", rule_id)
    assert code == 1, out
    assert any(path == extra or path == "*" for path, _ in reported(out, rule_id)), out

    (root / extra).unlink()
    code, out = run(root, capsys, "--rules", rule_id)
    assert code == 0, out
    assert "warning: stale allow entry" in out


@pytest.mark.parametrize("rule_id, overlay", [("S6", "s6_catch"), ("S7", "s7_catch"), ("S8", "s8_catch")])
def test_refused_hits_fail_even_with_today_frozen(work: Path, capsys: pytest.CaptureFixture[str], rule_id: str,
                                                  overlay: str) -> None:
    root = make(work, overlay)
    freeze(root, rule_id)
    code, out = run(root, capsys, "--rules", rule_id)
    assert code == 1, out
