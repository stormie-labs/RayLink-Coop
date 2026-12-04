"""Every input the tests read from tests/ is in Git. A generic ignore rule of .gitignore (`engine/`, `build/`, `*.exe`,
...) also matches inside tests/, so `git add` leaves such a fixture out without a word: the test passes in the checkout
that has the file and fails in every fresh checkout. A fixture under such a path is added with `git add -f`; a file
under tests/ that is meant to stay local is ignored by a rule that names its own tests/ path."""
import subprocess
from pathlib import Path

from conftest import ROOT
from gate_support import commit, init, write

GENERATED = ("__pycache__/", ".pytest_cache/")


def git(root: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-c", "safe.directory=*", "-C", str(root), *args], input=stdin,
                          capture_output=True, text=True, encoding="utf-8", timeout=120)


def hidden_test_inputs(root: Path) -> list[str]:
    """Untracked files under tests/ that a rule not naming tests/ ignores, as 'path (source:line pattern)'."""
    listed = git(root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", "tests")
    assert listed.returncode == 0, f"git ls-files failed: {listed.stderr}"
    paths = [path for path in listed.stdout.split("\0") if path and not any(part in path for part in GENERATED)]
    if not paths:
        return []
    why = git(root, "check-ignore", "-v", "-z", "--stdin", stdin="\0".join(paths) + "\0")
    assert why.returncode == 0, f"git check-ignore failed: {why.stderr}"
    fields = why.stdout.split("\0")
    hidden = []
    for source, line, pattern, path in zip(fields[0::4], fields[1::4], fields[2::4], fields[3::4]):
        if not pattern.lstrip("!/").startswith("tests/"):
            hidden.append(f"{path} ({source}:{line} {pattern})")
    return sorted(hidden)


def test_a_generic_ignore_rule_hides_a_fixture_until_it_is_force_added(work: Path):
    init(work)
    write(work, ".gitignore", "engine/\n/tests/local/\n")
    write(work, "tests/fixtures/case/engine/scripts/probe.script", "-- the fixture a test reads\n")
    write(work, "tests/fixtures/case/gamedata/scripts/coop_probe.script", "-- tracked\n")
    write(work, "tests/local/plan.json", "{}\n")
    write(work, "tests/tools/__pycache__/x.pyc", "")
    commit(work, "fixtures")
    assert hidden_test_inputs(work) == [
        "tests/fixtures/case/engine/scripts/probe.script (.gitignore:1 engine/)"]
    assert git(work, "add", "-f", "tests/fixtures/case/engine/scripts/probe.script").returncode == 0
    assert hidden_test_inputs(work) == []


def test_no_test_input_is_hidden_by_a_generic_ignore_rule():
    hidden = hidden_test_inputs(ROOT)
    assert not hidden, ("files under tests/ that Git ignores and does not track (add them with `git add -f`, or "
                        "ignore a local file by a rule naming its tests/ path):\n" + "\n".join(hidden))
