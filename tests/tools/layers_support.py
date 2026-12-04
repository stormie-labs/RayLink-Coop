"""The fixture trees of tools/check_layers.py and how its tests run it (one helper for test_layers.py and
test_layers_lua.py).

tests/tools/fixtures/layers/clean is a tiny tree with one file of every layer; every other folder there is an overlay
copied on top of it.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

import check_layers as check
from conftest import ROOT

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "layers"
SCRIPT = ROOT / "tools" / "check_layers.py"
LINE = re.compile(r"^(?P<path>[^\s:][^:]*):(?P<line>\d+): \[(?P<rule>L\d+C?)\] ")
MOD_NAMES = (
    "script drx_da_main fixture\n"
    "script z_3dss_silencer_condition fixture\n"
    "script arm fixture\n"
    "script larp fixture\n"
    "ignore larp\n"
    "name DAO\n"
)


def make(work: Path, *overlays: str) -> Path:
    root = work / "tree"
    shutil.copytree(FIXTURES / "clean", root)
    (root / "tools/mod_names.txt").write_text(MOD_NAMES, encoding="utf-8")
    for name in overlays:
        shutil.copytree(FIXTURES / name, root, dirs_exist_ok=True)
    return root


def run(root: Path, capsys: pytest.CaptureFixture[str], *extra: str) -> tuple[int, str]:
    code = check.main(["--root", str(root), *extra])
    return code, capsys.readouterr().out


def violations(out: str) -> list[tuple[str, int, str]]:
    found = []
    for line in out.splitlines():
        m = LINE.match(line)
        if m:
            found.append((m.group("path"), int(m.group("line")), m.group("rule")))
    return found
