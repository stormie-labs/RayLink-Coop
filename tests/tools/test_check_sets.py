"""The script sets: tools/check_sets.py proves the folders of the sets do not lie (rules S1-S5 in its header).

The fixture tree (tests/tools/fixtures/sets) is clean: a common set, an anomaly set declared before its folder exists, and
two builds, alpha and beta. Shared Mod is in both builds and its adapter lies in the common set; Alpha Mod and Beta Mod
have their adapters in their builds' sets; alpha replaces the stock script xr_stock. Each rule test adds one file."""
import shutil
from pathlib import Path

import pytest

from conftest import ROOT

import check_sets

FIXTURE = ROOT / "tests/tools/fixtures/sets"


@pytest.fixture
def tree(work: Path) -> Path:
    shutil.copytree(FIXTURE, work, dirs_exist_ok=True)
    return work


def write(root: Path, path: str, text: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")


def check(root: Path, capsys: pytest.CaptureFixture[str], *extra: str) -> tuple[int, str]:
    code = check_sets.main(["--root", str(root), *extra])
    return code, capsys.readouterr().out


KNOWN = {"mod_a", "mod_b", "mod_c", "mod_d", "mod_e", "mod_f", "mod_g", "mod_h", "mod_i", "mod_j", "stock_x"}


def test_the_clean_fixture_passes_and_a_declared_folder_may_be_absent(tree: Path, capsys):
    code, out = check(tree, capsys)
    assert code == 0, out
    assert "4 sets (3 on disk)" in out and out.rstrip().endswith("check_sets: OK")


def test_lua_names_take_wraps_lookups_patches_aliases_globals_and_strings():
    source = """
local core = coop_mods_core
local m = core.mod("mod_a")
local n = rawget(_G, "mod_b") or mod_b
core.wrap(m, "f", "label", function(o) return o end, "mod_c")
core.wrap(n, "g", "label", function(o) return o end)
function mod_d.on_x() end
local x = mod_e.value
local tbl = { "mod_f.callback" }
local g = _G["mod_g"]
core.wrap(stock_x, "h", "stock", function(o) return o end)
"""
    names = check_sets.lua_names(source, KNOWN)
    assert names == {"mod_a": "wrap", "mod_b": "wrap", "mod_c": "wrap", "mod_d": "patch", "mod_e": "global",
                     "mod_f": "string", "mod_g": "lookup", "stock_x": "wrap"}


def test_lua_names_skip_comments_fields_keys_locals_and_prose():
    source = """
-- mod_a is named in a comment
--[[ mod_b in a long comment ]]
local t = obj.mod_c
local u = { mod_d = 1 }
local mod_e = 5
print(mod_e)
local function f(mod_f) return mod_f end
local s = "a sentence about mod_g"
"""
    assert check_sets.lua_names(source, KNOWN) == {}


def test_ltx_names_read_the_script_of_a_key_without_case():
    text = "; mod_a in a comment\n[route_pairs]\ntime_event@Mod_B = owner\n[route_scripts]\nmod_c = owner\n" \
           "[binder_host]\nmod_d.bind = update\n[mod_e]\nkey = mod_f\n"
    assert check_sets.ltx_names(text, KNOWN) == {"mod_b": "ltx", "mod_c": "ltx", "mod_d": "ltx"}


def test_s1_a_build_set_file_serving_a_mod_of_another_build_fails(tree: Path, capsys):
    write(tree, "gamedata_beta/scripts/coop_mods_beta_more.script", 'local m = coop_mods_core.mod("alpha_only")\n')
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata_beta/scripts/coop_mods_beta_more.script: [S1] alpha: Alpha Mod (new" in out


def test_s1_a_build_set_file_naming_a_mod_its_own_build_also_has_passes(tree: Path, capsys):
    write(tree, "gamedata_beta/scripts/coop_mods_beta_more.script", 'local m = coop_mods_core.mod("both_mod")\n')
    code, out = check(tree, capsys)
    assert "[S1]" not in out


def test_s1_a_file_of_the_anomaly_set_serves_no_mod(tree: Path, capsys):
    write(tree, "gamedata_anomaly/scripts/coop_mods_joint.script", 'local m = coop_mods_core.mod("both_mod")\n')
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata_anomaly/scripts/coop_mods_joint.script: [S1] alpha: Shared Mod" in out


def test_s2_a_common_adapter_of_a_mod_of_one_build_belongs_to_that_builds_set(tree: Path, capsys):
    write(tree, "gamedata/configs/coop_compat_beta.ltx", "[route_scripts]\nbeta_only = owner\n")
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata/configs/coop_compat_beta.ltx: [S2] beta: Beta Mod (belongs to set beta) (new" in out
    # the fixture's common adapter of Shared Mod (in both builds) is not a debt
    assert "coop_mods_shared" not in out


def test_s2_a_common_core_script_wrapping_a_mod_of_one_build_belongs_to_that_builds_set(tree: Path, capsys):
    write(tree, "gamedata/scripts/coop_x.script",
          'coop_mods_core.wrap(beta_only, "f", "label", function(o) return o end, "beta_only")\n')
    table = tree / "MODS.md"
    code, out = check(tree, capsys, "--table", str(table))
    assert code == 1
    assert "gamedata/scripts/coop_x.script: [S2] beta: Beta Mod (belongs to set beta) (new" in out
    assert "`coop_x.script`" in table.read_text(encoding="utf-8")


@pytest.mark.parametrize("source", [
    "function beta_only.f() end\n",                      # a patch
    'local m = coop_mods_core.mod("beta_only")\n',       # a lookup
])
def test_s2_a_common_core_script_patching_or_looking_up_a_mod_of_one_build_fails(tree: Path, capsys, source: str):
    write(tree, "gamedata/scripts/coop_y.script", source)
    code, out = check(tree, capsys)
    assert code == 1 and "gamedata/scripts/coop_y.script: [S2] beta: Beta Mod" in out


def test_s2_a_core_script_only_calling_or_quoting_a_mod_is_not_counted(tree: Path, capsys):
    # a plain call or a string in a core script is not an attachment; adapters count those, core scripts do not
    write(tree, "gamedata/scripts/coop_z.script", 'function go() return beta_only.go(), "beta_only" end\n')
    code, out = check(tree, capsys)
    assert code == 0, out


def test_s3_a_mod_served_by_two_adapters_fails(tree: Path, capsys):
    write(tree, "gamedata_alpha/scripts/coop_mods_alpha_two.script", "function go() return alpha_extra.go() end\n")
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata_alpha/scripts/coop_mods_alpha.script: [S3] shared alpha: Alpha Mod" in out
    assert "gamedata_alpha/scripts/coop_mods_alpha_two.script: [S3] shared alpha: Alpha Mod" in out
    # a compat declaration of the same mod is not a second adapter
    assert "coop_compat_alpha" not in out


def test_s3_an_adapter_serving_two_mods_fails(tree: Path, capsys):
    write(tree, "gamedata_alpha/scripts/coop_mods_pair.script",
          'local a = coop_mods_core.mod("second_only")\nlocal b = coop_mods_core.mod("third_only")\n')
    code, out = check(tree, capsys)
    assert code == 1
    assert "coop_mods_pair.script: [S3] several alpha: Second Mod" in out
    assert "coop_mods_pair.script: [S3] several alpha: Third Mod" in out


def test_s4_a_stock_joint_is_listed_per_build_and_fails_only_in_the_anomaly_set(tree: Path, capsys):
    joint = "function xr_stock.value() return 1 end\n"
    write(tree, "gamedata/scripts/coop_stock_joint.script", joint)
    table = tree / "MODS.md"
    code, out = check(tree, capsys, "--table", str(table))
    assert code == 0, out
    assert "stock joints alpha 1, beta 0" in out
    assert "| `xr_stock` | Alpha Fix | `gamedata/scripts/coop_stock_joint.script` | patch | common |" in \
        table.read_text(encoding="utf-8")
    (tree / "gamedata/scripts/coop_stock_joint.script").unlink()
    write(tree, "gamedata_anomaly/scripts/coop_stock_joint.script", joint)
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata_anomaly/scripts/coop_stock_joint.script: [S4] alpha replaces xr_stock with Alpha Fix (patch)" in out


def test_s4_our_file_named_like_a_replaced_stock_script_is_a_joint(tree: Path, capsys):
    write(tree, "gamedata_anomaly/scripts/xr_stock.script", "function value() return 2 end\n")
    code, out = check(tree, capsys)
    assert code == 1 and "[S4] alpha replaces xr_stock with Alpha Fix (file)" in out


def test_s5_an_adapter_outside_every_declared_set_fails(tree: Path, capsys):
    write(tree, "gamedata_other/scripts/coop_mods_stray.script", "-- nothing\n")
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata_other/scripts/coop_mods_stray.script: [S5] outside every declared set" in out


def test_s5_a_content_declaration_outside_every_declared_set_fails(tree: Path, capsys):
    write(tree, "gamedata_other/configs/coop_content_stray.ltx", "[local]\nshaders\\\n")
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata_other/configs/coop_content_stray.ltx: [S5] outside every declared set" in out


def test_s5_a_content_declaration_in_a_set_passes_and_two_of_one_name_fail(tree: Path, capsys):
    write(tree, "gamedata_alpha/configs/coop_content_shaders.ltx", "[local]\nshaders\\\nscripts\\mod_a_fx_*.script\n")
    code, out = check(tree, capsys)
    assert code == 0, out
    write(tree, "gamedata_beta/configs/coop_content_shaders.ltx", "[local]\nshaders\\\n")
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata_beta/configs/coop_content_shaders.ltx: [S5] the same name in several places" in out


def test_s5_two_sets_carrying_a_file_of_the_same_name_fail(tree: Path, capsys):
    write(tree, "gamedata_beta/scripts/coop_mods_alpha.script", "-- nothing\n")
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata_beta/scripts/coop_mods_alpha.script: [S5] the same name in several places" in out


def test_s2_an_adapter_moved_into_its_builds_set_serves_it_there(tree: Path, capsys):
    # the move of a build's adapter out of the common set: its S2 goes, and the file serves the mod from the build's set
    write(tree, "gamedata/scripts/coop_mods_second.script", 'local m = coop_mods_core.mod("second_only")\n')
    code, out = check(tree, capsys)
    assert code == 1 and "gamedata/scripts/coop_mods_second.script: [S2] alpha: Second Mod (belongs to set alpha)" in out
    shutil.move(str(tree / "gamedata/scripts/coop_mods_second.script"),
                str(tree / "gamedata_alpha/scripts/coop_mods_second.script"))
    table = tree / "MODS.md"
    code, out = check(tree, capsys, "--table", str(table))
    assert code == 0, out
    assert "| Second Mod | alpha | `coop_mods_second.script` | alpha (`gamedata_alpha/`) |  |" in \
        table.read_text(encoding="utf-8")


def test_s5_an_adapter_in_the_common_set_and_in_a_builds_set_fails(tree: Path, capsys):
    # the launcher installs the common set and the build's set into one folder: one would overwrite the other
    write(tree, "gamedata/scripts/coop_mods_alpha.script", "-- nothing\n")
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata/scripts/coop_mods_alpha.script: [S5] the same name in several places" in out
    assert "gamedata_alpha/scripts/coop_mods_alpha.script: [S5] the same name in several places" in out


def add_library(tree: Path, listed: bool) -> None:
    with (tree / "tools/builds/alpha.txt").open("a", encoding="utf-8", newline="\n") as f:
        f.write("script lib_x | Lib Mod | new | Second Mod\n")
    if listed:
        write(tree, "tools/builds/libraries.txt", "# a library: many mods call it, it is no mod of its own\n"
                                                  "lib_x  the settings menu other mods register with\n")


def test_a_library_script_serves_no_mod_for_s2_and_s3(tree: Path, capsys):
    # S-1: a common bridge to a library and a feature adapter that also calls it are no debts
    write(tree, "gamedata/scripts/coop_x.script",
          'coop_mods_core.wrap(lib_x, "f", "label", function(o) return o end, "lib_x")\n')
    write(tree, "gamedata_alpha/scripts/coop_mods_second.script",
          'local m = coop_mods_core.mod("second_only")\nlocal l = coop_mods_core.mod("lib_x")\n')
    add_library(tree, listed=False)
    code, out = check(tree, capsys)
    assert code == 1
    assert "gamedata/scripts/coop_x.script: [S2] alpha: Lib Mod" in out
    assert "coop_mods_second.script: [S3] several alpha: Lib Mod" in out
    write(tree, "tools/builds/libraries.txt", "lib_x  the settings menu other mods register with\n")
    table = tree / "MODS.md"
    code, out = check(tree, capsys, "--table", str(table))
    assert code == 0, out
    assert "1 library" in out
    assert "| `lib_x` | Lib Mod | the settings menu other mods register with |" in table.read_text(encoding="utf-8")


def test_a_library_still_counts_for_s1(tree: Path, capsys):
    # S1 and S4 are unchanged: a file of beta's set naming a library only alpha has serves alpha
    add_library(tree, listed=True)
    write(tree, "gamedata_beta/scripts/coop_mods_beta_lib.script", 'local l = coop_mods_core.mod("lib_x")\n')
    code, out = check(tree, capsys)
    assert code == 1 and "gamedata_beta/scripts/coop_mods_beta_lib.script: [S1] alpha: Lib Mod" in out


@pytest.mark.parametrize("row", [
    "lib_y  a script no build map has",                  # an unknown script
    "lib_x",                                             # no reason
])
def test_libraries_txt_refuses_a_bad_row(tree: Path, capsys, row: str):
    add_library(tree, listed=False)
    write(tree, "tools/builds/libraries.txt", row + "\n")
    code, out = check(tree, capsys)
    assert code == 1 and "libraries.txt line 1" in out


def test_the_baseline_takes_todays_debts_and_refuses_a_new_one(tree: Path, capsys):
    write(tree, "gamedata/configs/coop_compat_beta.ltx", "[route_scripts]\nbeta_only = owner\n")
    code, out = check(tree, capsys, "--write-baseline", "--reset-ceiling")
    assert code == 0, out
    allow = (tree / "tools/sets_allow.txt").read_text(encoding="utf-8")
    assert allow.startswith("# ceiling: 1\n")
    assert "S2|gamedata/configs/coop_compat_beta.ltx|beta: Beta Mod (belongs to set beta)|1\n" in allow
    assert check(tree, capsys)[0] == 0
    write(tree, "gamedata/scripts/coop_mods_more.script", 'local m = coop_mods_core.mod("beta_only")\n')
    code, out = check(tree, capsys)
    assert code == 1 and "coop_mods_more.script: [S2] beta: Beta Mod (belongs to set beta) (new" in out
    code, out = check(tree, capsys, "--write-baseline")
    assert code == 1 and "refusing --write-baseline" in out
    assert (tree / "tools/sets_allow.txt").read_text(encoding="utf-8") == allow


def test_a_stale_baseline_row_fails_and_writing_the_baseline_shrinks_it(tree: Path, capsys):
    write(tree, "gamedata/configs/coop_compat_beta.ltx", "[route_scripts]\nbeta_only = owner\n")
    assert check(tree, capsys, "--write-baseline", "--reset-ceiling")[0] == 0
    shutil.move(str(tree / "gamedata/configs/coop_compat_beta.ltx"), str(tree / "gamedata_beta/coop_compat_beta.ltx"))
    code, out = check(tree, capsys)
    assert code == 1 and "stale baseline row" in out
    assert check(tree, capsys, "--write-baseline")[0] == 0
    assert (tree / "tools/sets_allow.txt").read_text(encoding="utf-8").startswith("# ceiling: 0\n")
    assert check(tree, capsys)[0] == 0


def test_the_table_lists_mods_unserving_files_joints_and_counts(tree: Path, capsys):
    write(tree, "gamedata/configs/coop_compat_beta.ltx", "[route_scripts]\nbeta_only = owner\n")
    table = tree / "docs/MODS.md"
    check(tree, capsys, "--table", str(table))
    text = table.read_text(encoding="utf-8")
    assert text.splitlines()[0].startswith("> Сгенерировано командой `python -I tools\\check_sets.py --table docs\\MODS.md`")
    assert "| Shared Mod | alpha, beta | `coop_mods_shared.script` | common (`gamedata/`) |  |" in text
    assert "| Beta Mod | beta | `coop_compat_beta.ltx`, `coop_mods_beta.script` |" in text
    assert "S2: лежит в общем наборе, а мод есть только в сборке beta" in text
    assert "| `gamedata/scripts/coop_mods_core.script` | common (`gamedata/`) | — |" in text
    assert "| alpha | 5 | 5 | 6 | 1 | 2 |" in text
    assert "\r" not in table.read_bytes().decode("utf-8")


def test_check_table_fails_when_the_committed_table_is_stale(tree: Path, capsys):
    table = tree / "docs/MODS.md"
    assert check(tree, capsys, "--table", str(table))[0] == 0
    assert check(tree, capsys, "--check-table", str(table))[0] == 0
    write(tree, "gamedata_alpha/scripts/coop_mods_second.script", 'local m = coop_mods_core.mod("second_only")\n')
    code, out = check(tree, capsys, "--check-table", str(table))
    assert code == 1 and "differs from a fresh table" in out


def test_check_table_accepts_a_committed_table_checked_out_with_crlf(tree: Path, capsys):
    # git with core.autocrlf turns LF into CRLF on checkout; the content is the same table
    table = tree / "docs/MODS.md"
    assert check(tree, capsys, "--table", str(table))[0] == 0
    table.write_bytes(table.read_bytes().replace(b"\n", b"\r\n"))
    code, out = check(tree, capsys, "--check-table", str(table))
    assert code == 0, out


@pytest.mark.parametrize("row", [
    "common gamedata",                                   # no kind
    "gamma build gamedata_gamma",                        # a build without its map
    "common common gamedata tools/builds/x.txt",         # a map on a set that is not a build
    "other common gamedata_other",                       # a second common set
    "nested build gamedata/sub tools/builds/alpha.txt",  # a folder inside another set
])
def test_sets_txt_refuses_a_malformed_declaration(tree: Path, capsys, row: str):
    with (tree / "tools/sets.txt").open("a", encoding="utf-8", newline="\n") as f:
        f.write(row + "\n")
    code, out = check(tree, capsys)
    assert code == 1 and "sets.txt line" in out


def test_the_real_tree_passes_with_the_committed_baseline_and_table(capsys):
    code, out = check(ROOT, capsys, "--check-table", str(ROOT / "docs/MODS.md"))
    assert code == 0, out
