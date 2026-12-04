"""tools/check_static.py: the allow list, the kinds and the command line (TOOL-9). The rules' own catch / pass sets are
in tests/tools/test_static_<family>.py.

Probe rules S901-S905 (registered for a test, removed after) find calls `zz_probe_<kind>()` in our Lua, so these tests
do not depend on any real rule.
Run: python -m pytest tests\\tools\\test_static.py -q
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT
from static_rules import base
from static_support import make, run, violations, warned

SCRIPT = ROOT / "tools" / "check_static.py"
PROBE = re.compile(r"\bzz_probe_(\w+)\s*\(")
PROBES = {"S901": "refuse", "S902": "ceiling", "S903": "warn", "S904": "frozen"}


def probe_scan(rule_id: str, kind: str):
    def scan(tree: base.Tree):
        for src in tree.lua():
            for number, line in base.numbered(src.code):
                for m in PROBE.finditer(line):
                    if m.group(1) == kind:
                        yield base.hit(rule_id, src.path, number, line)
    return scan


def size_scan(tree: base.Tree):
    """S905: a metric, the number of lines of our scripts that call zz_probe_size()."""
    for src in tree.lua():
        n = src.code.count("zz_probe_size(")
        if n:
            yield base.metric("S905", src.path, "probe_calls", n)


@pytest.fixture(autouse=True)
def probes(monkeypatch: pytest.MonkeyPatch):
    """Only the probe rules are registered for the test: the real rules' findings in the probe script stay out."""
    for rule_id in list(base.RULES):
        monkeypatch.delitem(base.RULES, rule_id)
    for rule_id, kind in PROBES.items():
        monkeypatch.setitem(base.RULES, rule_id, base.Rule(rule_id, kind, f"probe {kind}", [probe_scan(rule_id, kind)]))
    monkeypatch.setitem(base.RULES, "S905", base.Rule("S905", "ceiling", "probe metric", [size_scan]))


def script(*calls: str) -> dict[str, str]:
    body = "".join(f"\t{c}\n" for c in calls)
    return {"gamedata/scripts/coop_probe.script": f"-- Ядро: без проверок режима (docs/MODES.md)\nfunction f()\n{body}end\n"}


def allow_rows(root: Path) -> list[str]:
    return [l for l in (root / "tools/static_allow.txt").read_text(encoding="utf-8").splitlines()
            if l and not l.startswith("#")]


def ceiling(root: Path) -> int:
    m = re.search(r"# ceiling: (\d+)", (root / "tools/static_allow.txt").read_text(encoding="utf-8"))
    assert m
    return int(m.group(1))


def only_probes(out: str) -> list[tuple[str, int, str]]:
    return [v for v in violations(out) if v[2] in PROBES or v[2] == "S905"]


def test_probe_free_tree_has_no_probe_findings(work, capsys):
    root = make(work)
    code, out = run(root, capsys, "--rules", ",".join([*PROBES, "S905"]))
    assert code == 0, out
    assert "check_static: OK" in out


def test_a_refuse_hit_fails(work, capsys):
    root = make(work, files=script("zz_probe_refuse()"))
    code, out = run(root, capsys, "--rules", "S901")
    assert code == 1, out
    assert only_probes(out) == [("gamedata/scripts/coop_probe.script", 3, "S901")]


def test_a_refuse_rule_never_enters_the_list(work, capsys):
    root = make(work, files=script("zz_probe_refuse()"))
    code, out = run(root, capsys, "--write-allow", "--reset-ceiling")
    assert code == 1, out
    assert "fix the lines first" in out
    assert allow_rows(root) == []


def test_a_row_of_a_refuse_rule_fails(work, capsys):
    root = make(work)
    (root / "tools/static_allow.txt").write_text("# ceiling: 1\nS901|gamedata/scripts/coop_probe.script|x|1\n",
                                                 encoding="utf-8")
    code, out = run(root, capsys)
    assert code == 1, out
    assert "S901 refuses every hit" in out


def test_a_row_of_an_unknown_rule_fails(work, capsys):
    root = make(work)
    (root / "tools/static_allow.txt").write_text("# ceiling: 1\nS999|a|x|1\n", encoding="utf-8")
    code, out = run(root, capsys)
    assert code == 1, out
    assert "row of an unknown rule" in out


def write_allow(root: Path, capsys, *extra: str) -> tuple[int, str]:
    return run(root, capsys, "--write-allow", *extra)


def test_first_write_freezes_today_and_one_more_fails(work, capsys):
    root = make(work, files=script("zz_probe_ceiling()", "zz_probe_ceiling()"))
    (root / "tools/static_allow.txt").unlink()
    code, out = write_allow(root, capsys)
    assert code == 0, out
    assert allow_rows(root) == ["S902|gamedata/scripts/coop_probe.script|zz_probe_ceiling()|2"]
    assert ceiling(root) == 2
    code, out = run(root, capsys)
    assert code == 0, out
    assert "used 2" in out
    make_more = script("zz_probe_ceiling()", "zz_probe_ceiling()", "zz_probe_ceiling()")
    for rel, text in make_more.items():
        (root / rel).write_text(text, encoding="utf-8")
    code, out = run(root, capsys)
    assert code == 1, out
    assert len(only_probes(out)) == 3
    assert "[3 found, 2 allowed]" in out


def test_one_fewer_is_stale_and_write_allow_lowers_the_ceiling(work, capsys):
    root = make(work, files=script("zz_probe_ceiling()", "zz_probe_ceiling()"))
    (root / "tools/static_allow.txt").unlink()
    assert write_allow(root, capsys)[0] == 0
    for rel, text in script("zz_probe_ceiling()").items():
        (root / rel).write_text(text, encoding="utf-8")
    code, out = run(root, capsys)
    assert code == 0, out
    assert "warning: stale allow entry (allowed 2, found 1)" in out
    code, out = write_allow(root, capsys)
    assert code == 0, out
    assert ceiling(root) == 1


def test_write_allow_refuses_a_new_row_without_reset(work, capsys):
    root = make(work, files=script("zz_probe_ceiling()"))
    code, out = write_allow(root, capsys)
    assert code == 1, out
    assert "new or grown: S902|" in out
    assert allow_rows(root) == []
    code, out = write_allow(root, capsys, "--reset-ceiling")
    assert code == 0, out
    assert ceiling(root) == 1


def test_write_allow_does_not_trade_a_dropped_line_for_a_new_one(work, capsys):
    root = make(work, files=script("zz_probe_ceiling()", "zz_probe_warn()"))
    (root / "tools/static_allow.txt").unlink()
    assert write_allow(root, capsys)[0] == 0
    for rel, text in script("zz_probe_warn()", "zz_probe_ceiling(1)").items():
        (root / rel).write_text(text, encoding="utf-8")
    code, out = write_allow(root, capsys)
    assert code == 1, out
    assert "zz_probe_ceiling(1)" in out


def test_frozen_rule_admits_no_new_row_even_with_reset(work, capsys):
    root = make(work, files=script("zz_probe_frozen()"))
    code, out = write_allow(root, capsys, "--reset-ceiling")
    assert code == 1, out
    assert "only the run that lands S904 freezes its debt" in out
    code, out = write_allow(root, capsys, "--reset-ceiling", "--introduce", "S904")
    assert code == 0, out
    assert allow_rows(root) == ["S904|gamedata/scripts/coop_probe.script|zz_probe_frozen()|1"]


def test_a_frozen_line_may_move_to_another_file_but_not_multiply(work, capsys):
    root = make(work, files=script("zz_probe_frozen()"))
    assert write_allow(root, capsys, "--reset-ceiling", "--introduce", "S904")[0] == 0
    (root / "gamedata/scripts/coop_probe.script").unlink()
    moved = {"gamedata/scripts/coop_probe_part.script": "-- Ядро: без проверок режима (docs/MODES.md)\nfunction g()\n"
                                                         "\tzz_probe_frozen()\nend\n"}
    for rel, text in moved.items():
        (root / rel).write_text(text, encoding="utf-8")
    code, out = write_allow(root, capsys, "--reset-ceiling")
    assert code == 0, out
    assert allow_rows(root) == ["S904|gamedata/scripts/coop_probe_part.script|zz_probe_frozen()|1"]
    for rel, text in script("zz_probe_frozen()").items():
        (root / rel).write_text(text, encoding="utf-8")
    code, out = write_allow(root, capsys, "--reset-ceiling")
    assert code == 1, out
    assert "only the run that lands S904 freezes its debt" in out


def test_warn_rule_prints_its_count_and_still_has_a_ceiling(work, capsys):
    root = make(work, files=script("zz_probe_warn()"))
    (root / "tools/static_allow.txt").unlink()
    assert write_allow(root, capsys)[0] == 0
    code, out = run(root, capsys)
    assert code == 0, out
    assert warned(out) == {"S903": 1}
    code, out = run(root, capsys, "--warnings")
    assert "warning: gamedata/scripts/coop_probe.script:3: [S903]" in out
    for rel, text in script("zz_probe_warn()", "zz_probe_warn()").items():
        (root / rel).write_text(text, encoding="utf-8")
    code, out = run(root, capsys)
    assert code == 1, out


def test_a_metric_row_holds_its_quantity(work, capsys):
    root = make(work, files=script("zz_probe_size()", "zz_probe_size()"))
    (root / "tools/static_allow.txt").unlink()
    assert write_allow(root, capsys)[0] == 0
    assert allow_rows(root) == ["S905|gamedata/scripts/coop_probe.script|@probe_calls|2"]
    for rel, text in script("zz_probe_size()", "zz_probe_size()", "zz_probe_size()").items():
        (root / rel).write_text(text, encoding="utf-8")
    code, out = run(root, capsys)
    assert code == 1, out
    assert "@probe_calls 3" in out


def test_entries_above_the_ceiling_fail(work, capsys):
    root = make(work, files=script("zz_probe_ceiling()", "zz_probe_ceiling()"))
    (root / "tools/static_allow.txt").write_text(
        "# ceiling: 1\nS902|gamedata/scripts/coop_probe.script|zz_probe_ceiling()|2\n", encoding="utf-8")
    code, out = run(root, capsys)
    assert code == 1, out
    assert "above its ceiling 1" in out


def test_write_allow_is_deterministic(work, capsys):
    root = make(work, files=script("zz_probe_ceiling()", "zz_probe_warn()", "zz_probe_size()"))
    (root / "tools/static_allow.txt").unlink()
    assert write_allow(root, capsys)[0] == 0
    first = (root / "tools/static_allow.txt").read_bytes()
    assert write_allow(root, capsys)[0] == 0
    assert (root / "tools/static_allow.txt").read_bytes() == first


@pytest.mark.parametrize("name", ["layers.txt", "static_allow.txt"])
def test_missing_input_is_exit_2(work, capsys, name):
    root = make(work)
    (root / "tools" / name).unlink()
    code, out = run(root, capsys)
    assert code == 2, out


def test_list_without_a_ceiling_is_exit_2(work, capsys):
    root = make(work)
    (root / "tools/static_allow.txt").write_text("# no ceiling\n", encoding="utf-8")
    assert run(root, capsys)[0] == 2


def test_unknown_rule_id_on_the_command_line_is_exit_2(work, capsys):
    root = make(work)
    assert run(root, capsys, "--rules", "S9999")[0] == 2


def test_partial_run_never_writes(work, capsys):
    root = make(work)
    assert run(root, capsys, "--rules", "S902", "--write-allow")[0] == 2


def test_runs_isolated_as_a_script(work):
    root = make(work)
    proc = subprocess.run([sys.executable, "-I", str(SCRIPT), "--root", str(root)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "check_static: OK" in proc.stdout
