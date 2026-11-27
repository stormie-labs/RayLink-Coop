"""The provider map of a build: tools/build_scan.py on a tiny Mod Organizer 2 instance (tests/tools/fixtures/build_scan).

The fixture's modlist.txt lists, from the top: Beta Mod (enabled), Gamma Off (disabled), a separator, a DLC row, a mod with
textures only, Alpha, Delta and an enabled mod without a folder. The overwrite folder is above all of them."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT

SCRIPT = ROOT / "tools/build_scan.py"
FIXTURE = ROOT / "tests/tools/fixtures/build_scan"


def run(instance: Path, out: Path, *extra: str, overwrite: bool = True) -> subprocess.CompletedProcess[str]:
    args = [sys.executable, "-I", str(SCRIPT), "--mods", str(instance / "mo2/mods"),
            "--modlist", str(instance / "mo2/profiles/Default/modlist.txt"), "--stock", str(instance / "stock"),
            "--out", str(out), *extra]
    if overwrite:
        args += ["--overwrite", str(instance / "mo2/overwrite")]
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=60)


def rows(text: str) -> dict[str, list[str]]:
    return {line.split(" | ")[0][len("script "):]: line.split(" | ")[1:]
            for line in text.split("\n") if line.startswith("script ")}


@pytest.fixture
def instance(work: Path) -> Path:
    shutil.copytree(FIXTURE, work, dirs_exist_ok=True)
    return work


def test_scan_writes_the_expected_map_byte_for_byte(instance: Path):
    out = instance / "out/fixture.txt"
    result = run(instance, out)
    assert result.returncode == 0, result.stdout + result.stderr
    assert out.read_bytes() == (FIXTURE / "expected.txt").read_bytes().replace(b"\r\n", b"\n")


def test_the_first_enabled_mod_of_the_list_provides_and_the_rest_carry_in_priority_order(instance: Path):
    out = instance / "map.txt"
    assert run(instance, out).returncode == 0
    shared = rows(out.read_text(encoding="utf-8"))["shared"]
    # Beta Mod is above Alpha and Delta; its file is spelled Shared.script inside Gamedata/Scripts
    assert shared == ["Beta Mod", "new", "Alpha; Delta"]


def test_disabled_unlisted_and_nested_scripts_provide_nothing(instance: Path):
    out = instance / "map.txt"
    assert run(instance, out).returncode == 0
    text = out.read_text(encoding="utf-8")
    table = rows(text)
    for absent in ("disabled_only", "unlisted", "nested"):
        assert absent not in table
    assert "Gamma Off" not in text
    # a disabled mod also never counts as another carrier
    assert table["alpha_new"] == ["Alpha", "new", ""]


def test_overwrite_is_above_every_mod(instance: Path):
    out = instance / "map.txt"
    assert run(instance, out).returncode == 0
    table = rows(out.read_text(encoding="utf-8"))
    assert table["beta_upper"] == ["Overwrite", "new", "Beta Mod"]
    assert table["over_only"] == ["Overwrite", "new", ""]
    assert run(instance, out, overwrite=False).returncode == 0
    without = rows(out.read_text(encoding="utf-8"))
    assert without["beta_upper"] == ["Beta Mod", "new", ""]
    assert "over_only" not in without


def test_a_mod_script_named_like_a_stock_script_is_marked_stock(instance: Path):
    out = instance / "map.txt"
    assert run(instance, out).returncode == 0
    table = rows(out.read_text(encoding="utf-8"))
    assert table["actor_menu"] == ["Beta Mod", "stock", "Delta"]
    (instance / "stock/actor_menu.script").unlink()
    assert run(instance, out).returncode == 0
    assert rows(out.read_text(encoding="utf-8"))["actor_menu"][1] == "new"


def test_the_map_is_deterministic_and_carries_no_machine_path(instance: Path):
    first, second = instance / "a.txt", instance / "b.txt"
    assert run(instance, first).returncode == 0
    # the same instance listed in a different directory order on disk gives the same bytes
    alpha = instance / "mo2/mods/Alpha/gamedata/scripts"
    for name in sorted(os.listdir(alpha), reverse=True):
        if name.endswith(".script"):
            shutil.move(str(alpha / name), str(alpha / (name + ".tmp")))
            shutil.move(str(alpha / (name + ".tmp")), str(alpha / name))
    assert run(instance, second).returncode == 0
    data = first.read_bytes()
    assert data == second.read_bytes()
    assert b"\r" not in data
    assert str(instance).encode() not in data and b":\\" not in data
    assert not re.search(rb"\d{4}-\d{2}-\d{2}", data)
    names = list(rows(data.decode("utf-8")))
    assert names == sorted(names)


def test_check_reports_a_committed_map_that_differs(instance: Path):
    out = instance / "map.txt"
    assert run(instance, out).returncode == 0
    assert run(instance, out, "--check").returncode == 0
    out.write_text(out.read_text(encoding="utf-8").replace("| Delta", "| Alpha"), encoding="utf-8", newline="\n")
    result = run(instance, out, "--check")
    assert result.returncode == 1 and "differs" in result.stdout


def test_missing_inputs_fail_with_their_name(instance: Path):
    shutil.rmtree(instance / "stock")
    result = run(instance, instance / "map.txt")
    assert result.returncode == 1 and "stock" in result.stdout


def test_check_accepts_a_committed_map_checked_out_with_crlf(instance: Path):
    # git with core.autocrlf turns LF into CRLF on checkout; the content is the same map
    out = instance / "map.txt"
    assert run(instance, out).returncode == 0
    out.write_bytes(out.read_bytes().replace(b"\n", b"\r\n"))
    result = run(instance, out, "--check")
    assert result.returncode == 0, result.stdout
