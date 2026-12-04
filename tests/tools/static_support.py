"""The fixture trees of tools/check_static.py and how its tests run it (one helper for every test_static_*.py).

tests/tools/fixtures/static/base is a tiny clean tree (one file of every layer, an empty allow list `# ceiling: 0`);
a case is an overlay folder next to it, copied on top, or files a test writes into the copy. The catch / pass sets of
a rule are overlays named after it (`s7_catch`, `s7_pass`).
"""
from __future__ import annotations

import re
import shutil
from collections import Counter
from pathlib import Path
from typing import Optional

import pytest

import check_layers
import check_static
from layers import allow
from static_rules import Hit, Tree

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "static"
LINE = re.compile(r"^(?P<path>[^\s:][^:]*):(?P<line>\d+): \[(?P<rule>S\d+)\] ")
WARN = re.compile(r"^warning: \[(?P<rule>S\d+)\] (?P<n>\d+) finding")


def make(work: Path, *overlays: str, files: Optional[dict[str, str]] = None) -> Path:
    """A copy of the base tree with the overlays on top, then the given files (path relative to the root -> text)."""
    root = work / "tree"
    shutil.copytree(FIXTURES / "base", root)
    for name in overlays:
        shutil.copytree(FIXTURES / name, root, dirs_exist_ok=True)
    for rel, text in (files or {}).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return root


def run(root: Path, capsys: pytest.CaptureFixture[str], *extra: str) -> tuple[int, str]:
    code = check_static.main(["--root", str(root), *extra])
    return code, capsys.readouterr().out


def violations(out: str) -> list[tuple[str, int, str]]:
    """(path, line, rule) of every failure line."""
    found = []
    for line in out.splitlines():
        m = LINE.match(line)
        if m:
            found.append((m.group("path"), int(m.group("line")), m.group("rule")))
    return found


def warned(out: str) -> dict[str, int]:
    """rule -> the number of findings its warn summary line prints."""
    return {m.group("rule"): int(m.group("n")) for m in map(WARN.match, out.splitlines()) if m}


def scan_hits(root: Path, rule_id: str, fork_base: Optional[str] = None) -> list[Hit]:
    """The hits one rule finds in a tree (with their kind and weight), read without the allow list; fork_base is the
    engine commit our stock additions are measured from (a test's own repository; the tree's default when None)."""
    layers = check_layers.parse_layers((root / "tools" / "layers.txt").read_text(encoding="utf-8"), root)
    sources = check_layers.collect(root, layers)
    tree = Tree(root, layers, sources) if fork_base is None else Tree(root, layers, sources, fork_base)
    return check_static.scan_static(tree, {rule_id})


def hits_of(root: Path, rule_id: str) -> list[tuple[str, int, str]]:
    """(path, line, code) of the hits one rule finds in a tree, read without the allow list (for ceiling cases)."""
    return [(h.path, h.line, h.code) for h in scan_hits(root, rule_id)]


def freeze(root: Path, rule_id: str, fork_base: Optional[str] = None) -> int:
    """Write today's hits of one rule as the allow list, as the run that lands the rule does (refused hits get no
    row); the number of rows."""
    rows: Counter[allow.Key] = Counter()
    for h in scan_hits(root, rule_id, fork_base):
        if check_static.kind_of(h) != "refuse":
            rows[(h.rule, h.path, h.code)] += h.weight
    (root / "tools" / "static_allow.txt").write_text(allow.render(rows, ()), encoding="utf-8", newline="\n")
    return len(rows)
