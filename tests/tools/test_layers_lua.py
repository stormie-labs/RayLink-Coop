"""tools/layers/lua_rules.py through tools/check_layers.py: the Lua is_client part of L2 and L13-L22.

Every overlay of tests/tools/fixtures/layers named lc14_* or l13_* ... l22_* goes on top of the clean tree
(layers_support.make) and holds the catch and pass examples of its rule (docs/CODE_RULES.md section 14). A test names
the lines of each overlay file that its rule must report; every other line of those files is a pass example. The tests
read only the overlay's files.
Run: python -B -m pytest -q -p no:cacheprovider tests\\tools\\test_layers_lua.py tests\\tools\\test_layers.py
"""
import re
import subprocess
import sys
from pathlib import Path

import pytest

import check_layers as check
from layers import lua_rules
from layers_support import SCRIPT, make, run, violations

S = "gamedata/scripts/"
NEW_RULES = ("L13", "L14", "L15", "L16", "L17", "L18", "L19", "L20", "L21", "L22")
MOD_NAMES = (
    "script drx_da_main fixture\n"
    "script arm fixture\n"
    "script larp fixture\n"
    "ignore larp\n"
    "script xcv_phantoms fixture\n"
    "script grok_bo fixture\n"
    "script mod_x fixture\n"
    "script zzzz_wounded_heal_anim_dotmarks fixture\n"
    "script agdd_voiced_actor fixture\n"
    "name DAO\n"
)


def lua_tree(work: Path, *overlays: str) -> Path:
    root = make(work, *overlays)
    (root / "tools/mod_names.txt").write_text(MOD_NAMES, encoding="utf-8")
    return root


def landing(rule: str) -> tuple[str, ...]:
    """The arguments of the run that lands a rule's debt: a refuse-new rule needs --introduce (L18 too, for files
    outside the adapters)."""
    return ("--introduce", rule) if rule in lua_rules.FROZEN_RULES | {"L18"} else ()


def found(out: str, rule: str, files: set[str]) -> dict[str, set[int]]:
    """path -> lines of the rule's findings, for the overlay's files only."""
    out_lines: dict[str, set[int]] = {path: set() for path in files}
    for path, line, r in violations(out):
        if r == rule and path in files:
            out_lines[path].add(line)
    return out_lines


# --- every catch example is found on its line, every pass example is not ---------------------------------------------

@pytest.mark.parametrize(("overlay", "rule", "expected"), [
    ("lc14_lua_client", "L2", {
        # an alias, a wrapper's return, a call, the wrapper's caller, the role as a value (17, 18), an alias of another
        # table's is_client (23)
        S + "coop_client.script": {2, 5, 9, 10, 17, 18, 23},
        S + "coop_srv_client.script": set(),       # the srv layer
    }),
    ("l13_bridges", "L13", {
        S + "coop_bridges.script": {2, 5, 6, 8},   # 0x101, from < 0x100, whole(from, 0x100, …), peer >= 256
        S + "coop_srv_bridges.script": {2, 5},    # every layer: 0X107, 256 == from / owner_peer ~= 0x100
        "gamedata_gamma/scripts/coop_gamma_bridges.script": {2},
    }),
    ("l14_pairs", "L14", {
        # 27-30: a pair after `=`, after `until`, over two lines; 32, 33, 38: leads_here not called; 36: L1's
        # api.levels
        # 46-49, 56: the facade's pair, called directly and through aliases
        S + "coop_pairs.script": {3, 6, 7, 8, 9, 10, 11, 27, 28, 29, 30, 46, 47, 48, 49, 56},
        S + "coop_mods_pairs.script": {3, 4},      # an adapter is core for the mode rules
        S + "coop_srv_pairs.script": set(),
        S + "coop_mode.script": set(),             # the facade composes the pairs by role
    }),
    ("l15_mod_names", "L15", {
        S + "coop_route_x.script": {2, 5, 6},      # a table key, module_of("coop_mods_…"), C().mod("grok_bo")
        S + "coop_srv_route_x.script": {2},
        S + "coop_hostplay_route_x.script": {3},
        S + "coop_mods_route_x.script": set(),     # an adapter may name its mod
    }),
    ("l16_labels", "L16", {
        S + "coop_label_code.script": {1},
        S + "coop_label_block.script": {1},
        S + "coop_label_dot.script": {1},
        S + "coop_srv_label_core.script": {1},
        S + "coop_hostplay_label_empty.script": {1},
        S + "coop_srv_label_english.script": {1},
        "gamedata_gamma/scripts/coop_label_gamma.script": {1},
        S + "coop_label_ok.script": set(),
        S + "modxml_coop_label_ok.script": set(),
        S + "coop_mods_label_ok.script": set(),
        S + "coop_srv_label_ok.script": set(),
        S + "coop_hostplay_label_ok.script": set(),
    }),
    ("l17_machinery", "L17", {
        # on, to_peer, as_player, a wrap, coop_mode.publish; 28-37: an alias of on, core:on, pcall(core.to_peer, …),
        # debug.get/setupvalue, the raw handlers, a callback swap, an alias of wrap, core["to_host"]
        S + "coop_mods_radio_x.script": {11, 12, 13, 15, 18, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37},
        S + "coop_radio_x.script": set(),                       # not an adapter
        S + "coop_mods_core.script": set(),                     # the owner of the verbs
    }),
    ("l18_rewrite", "L18", {
        # 14, 15: aliases of loadstring / setfenv, 18, 19: their calls, _G["loadstring"], package["searchers"],
        # load of a name, loadfile, dofile
        S + "coop_npc_x.script": {6, 7, 8, 9, 10, 11, 14, 15, 18, 19, 20, 21, 22, 23, 24},
        S + "coop_text_x.script": set(),           # a file's own load()
    }),
    ("l19_mod_names", "L19", {
        # 6: a stock copy of the tree, 12: tools/stock_scripts.txt; 14: a name through a local, coop_util.module,
        # a call without parentheses
        S + "coop_mods_heal.script": {5, 14, 15, 16},
    }),
    ("l20_twice", "L20", {
        S + "coop_mods_twice_a.script": {5},
        S + "coop_mods_twice_b.script": {6},
    }),
    ("l21_patch", "L21", {
        # 14: a wrap of a declared hook; 20: `main and main.intercepts()` is the call's result
        S + "coop_mods_patch.script": {8, 9, 10, 11, 14, 23},
        # a file-level local behind an inner one of the same name, a local in a function; a parameter (18, the name
        # of the file-level local) and a global set in another function are no module
        S + "coop_mods_scope.script": {11, 15},
    }),
    ("l22_host", "L22", {
        S + "coop_srv_roles_x.script": {2},
    }),
])
def test_catch_and_pass_examples(work, capsys, overlay, rule, expected):
    code, out = run(lua_tree(work, overlay), capsys)
    assert code == 1, out
    assert found(out, rule, set(expected)) == expected, out


def test_an_alias_line_is_reported_once(work, capsys):
    _, out = run(lua_tree(work, "lc14_lua_client"), capsys)
    assert out.count("gamedata/scripts/coop_client.script:2: [L2]") == 1, out


def test_l17_counts_each_use_on_a_line(work, capsys):
    root = lua_tree(work, "l17_machinery")
    path = root / S / "coop_mods_radio_x.script"
    text = path.read_text(encoding="utf-8")
    two = '\tcore.on("rf_freq", on_freq, "host") core.to_all("rf_freq", {})\n'
    path.write_text(text.replace('\tcore.on("rf_freq", on_freq, "host")\n', two), encoding="utf-8")
    _, out = run(root, capsys)
    assert out.count(f"{S}coop_mods_radio_x.script:11: [L17]") == 2, out


def test_l20_one_adapter_wrapping_once_passes(work, capsys):
    root = lua_tree(work, "l20_twice")
    (root / S / "coop_mods_twice_b.script").unlink()
    _, out = run(root, capsys)
    assert not [v for v in violations(out) if v[2] == "L20"], out


@pytest.mark.parametrize(("gone", "line"), [
    ("engine/gamedata/scripts/dialogs.script", 6),  # the stock copies of the tree
    ("tools/stock_scripts.txt", 12),                # the stock Anomaly scripts (tools/gen_mod_names.py)
])
def test_l19_takes_stock_names_from_the_tree(work, capsys, gone, line):
    root = lua_tree(work, "l19_mod_names")
    (root / gone).unlink()
    _, out = run(root, capsys)
    expected = {S + "coop_mods_heal.script": {5, 14, 15, 16, line}}
    assert found(out, "L19", {S + "coop_mods_heal.script"}) == expected, out


def test_l14_leaves_the_level_api_of_l1_to_l1(work, capsys):
    _, out = run(lua_tree(work, "l14_pairs"), capsys)
    assert (S + "coop_pairs.script", 36, "L1") in violations(out), out
    assert (S + "coop_pairs.script", 36, "L14") not in violations(out), out


def test_l15_reads_the_mod_list_of_the_tree(work, capsys):
    root = lua_tree(work, "l15_mod_names")
    (root / "tools/mod_names.txt").write_text("script grok_bo fixture\n", encoding="utf-8")
    _, out = run(root, capsys)
    assert found(out, "L15", {S + "coop_route_x.script"}) == {S + "coop_route_x.script": {5, 6}}, out


# --- the ceiling: one more hit fails, one fewer passes with a lower written ceiling -----------------------------------

def replace_line(path: Path, number: int, text: str) -> str:
    lines = path.read_text(encoding="utf-8").split("\n")
    old = lines[number - 1]
    lines[number - 1] = text
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return old


def ceiling_of(root: Path) -> int:
    first = (root / "tools/layers_allow.txt").read_text(encoding="utf-8").splitlines()[0]
    return int(first.split(":")[1])


@pytest.mark.parametrize(("overlay", "rel", "line", "rule", "fixed"), [
    ("lc14_lua_client", "coop_client.script", 9, "L2", "\tif api.is_live() then"),
    ("l13_bridges", "coop_bridges.script", 2, "L13", "local B = MAX_PEER"),
    ("l14_pairs", "coop_pairs.script", 3, "L14", "\tif coop_mode.leads_here() then"),
    ("l15_mod_names", "coop_route_x.script", 2, "L15", "local ROTATE = {}"),
    ("l17_machinery", "coop_mods_radio_x.script", 15, "L17", "\t-- the wrap is gone"),
    ("l18_rewrite", "coop_npc_x.script", 8, "L18", "\t-- setfenv is gone"),
    ("l19_mod_names", "coop_mods_heal.script", 5, "L19", "\tlocal w = core.mod(\"mod_x\")"),
    ("l21_patch", "coop_mods_patch.script", 10, "L21", "\t-- the assignment is gone"),
    ("l22_host", "coop_srv_roles_x.script", 2, "L22", "local function world_server() return decides() end"),
])
def test_ceiling_admits_today_and_only_goes_down(work, capsys, overlay, rel, line, rule, fixed):
    root = lua_tree(work, overlay)
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling", *landing(rule))
    assert code == 0, out
    written = ceiling_of(root)
    code, out = run(root, capsys)
    assert code == 0, out

    path = root / S / rel
    original = path.read_text(encoding="utf-8")
    same = original.split("\n")[line - 1]
    replace_line(path, line, same + "\n" + same)  # the same line once more: a count above its row
    code, out = run(root, capsys)
    assert code == 1, out
    assert (S + rel, line + 1, rule) in violations(out) and "2 found, 1 allowed" in out, out

    path.write_text(original, encoding="utf-8", newline="\n")
    replace_line(path, line, fixed)  # one fewer
    code, out = run(root, capsys)
    assert code == 0 and "stale" in out, out
    code, out = run(root, capsys, "--write-allow")
    assert code == 0, out
    assert ceiling_of(root) == written - 1


def test_l16_ceiling_admits_today_and_refuses_a_new_file(work, capsys):
    root = lua_tree(work, "l16_labels")
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 0, out
    written = ceiling_of(root)
    (root / S / "coop_label_new.script").write_text("function f() end\n", encoding="utf-8")
    code, out = run(root, capsys)
    assert code == 1 and (S + "coop_label_new.script", 1, "L16") in violations(out), out
    (root / S / "coop_label_new.script").unlink()
    replace_line(root / S / "coop_label_code.script", 1, lua_rules.CORE_LABEL)
    code, out = run(root, capsys, "--write-allow")
    assert code == 0, out
    assert ceiling_of(root) == written - 1


def rows_of(root: Path, rule: str) -> list[str]:
    text = (root / "tools/layers_allow.txt").read_text(encoding="utf-8")
    return [row for row in text.splitlines() if row.startswith(rule + "|")]


def test_l20_a_third_file_fails_and_a_dropped_wrap_passes(work, capsys):
    root = lua_tree(work, "l20_twice")
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling", *landing("L20"), *landing("L21"))
    assert code == 0, out
    assert len(rows_of(root, "L20")) == 2  # the two wraps of coop_items.pick are L21, not a pair
    assert len(rows_of(root, "L21")) == 2
    third = (root / S / "coop_mods_twice_a.script").read_text(encoding="utf-8")
    (root / S / "coop_mods_twice_c.script").write_text(third, encoding="utf-8")
    code, out = run(root, capsys)
    assert code == 1 and (S + "coop_mods_twice_c.script", 5, "L20") in violations(out), out
    (root / S / "coop_mods_twice_c.script").unlink()
    replace_line(root / S / "coop_mods_twice_a.script", 5, "\t-- the wrap is gone")
    code, out = run(root, capsys, "--write-allow")
    assert code == 0, out
    assert rows_of(root, "L20") == []


# --- refuse-new rules: only the landing run takes today's rows -------------------------------------------------------

def test_a_frozen_rule_takes_a_new_row_only_from_the_run_that_introduces_it(work, capsys):
    root = lua_tree(work, "l21_patch")
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 1 and "--introduce L21" in out and not rows_of(root, "L21"), out
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling", "--introduce", "L21")
    assert code == 0 and len(rows_of(root, "L21")) == 8, out
    (root / S / "coop_mods_new.script").write_text(lua_rules.CORE_LABEL + "\nfunction f() coop_main.on_event = f end\n",
                                                  encoding="utf-8")
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 1 and "coop_mods_new.script" in out, out
    assert not [row for row in rows_of(root, "L21") if "coop_mods_new" in row]


def test_l18_is_refused_in_a_new_file_outside_the_adapters(work, capsys):
    root = lua_tree(work, "l18_rewrite")
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 1 and "--introduce L18" in out, out
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling", "--introduce", "L18")
    assert code == 0, out
    npc = root / S / "coop_npc_x.script"
    npc.write_text(npc.read_text(encoding="utf-8") + "local extra = loadstring\n", encoding="utf-8")
    adapter = root / S / "coop_mods_rewrite_x.script"
    adapter.write_text(lua_rules.CORE_LABEL + "\nlocal ls = loadstring\n", encoding="utf-8")
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")  # a listed file and an adapter: a ceiling
    assert code == 0, out
    (root / S / "coop_new_x.script").write_text(lua_rules.CORE_LABEL + "\nlocal ls = loadstring\n", encoding="utf-8")
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 1 and "coop_new_x.script" in out, out


def test_write_allow_of_the_other_rules_is_unchanged(work, capsys):
    root = lua_tree(work, "l13_bridges")
    path = root / S / "coop_bridges.script"
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 0, out
    path.write_text(path.read_text(encoding="utf-8") + "local NEXT = 0x102\n", encoding="utf-8")
    code, out = run(root, capsys, "--write-allow")
    assert code == 1 and "new or grown: L13|" in out and "add --reset-ceiling" in out, out
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 0, out


# --- the registry and the script ------------------------------------------------------------------------------------

def test_the_new_rules_are_ceilings_with_a_reason():
    for rule in NEW_RULES:
        assert rule in check.ALLOWABLE and check.WHY.get(rule), rule
    assert lua_rules.FROZEN_RULES == {"L19", "L20", "L21"}
    assert lua_rules.FROZEN_RULES <= check.ALLOWABLE
    assert "is_client" in check.LIT_LUA_ROLE


def test_declared_hooks_name_existing_owners():
    for hook in lua_rules.DECLARED_HOOKS:
        module, name = hook.split(".")
        assert re.fullmatch(r"coop_\w+", module) and re.fullmatch(r"\w+", name), hook
    assert {"coop_mods_move_limits.add_rule", "coop_economy_mdata.register_world_key",
            "coop_economy_mdata.declare_item_key", "coop_mods_core.status_line"} <= lua_rules.DECLARED_HOOKS


def test_runs_isolated_as_a_script_with_the_lua_rules(work):
    root = lua_tree(work, "l13_bridges")
    done = subprocess.run([sys.executable, "-I", str(SCRIPT), "--root", str(root)], capture_output=True, text=True)
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"{S}coop_bridges.script:2: [L13] " in done.stdout, done.stdout
