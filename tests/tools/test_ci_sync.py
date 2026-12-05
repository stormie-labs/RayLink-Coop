"""CI sync exercises real Git worktrees in a fixture-owned repository."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from native_slice import ROOT
import ci_sync


HEADER = "src/xrCore/raylink_build.h"
PROJECT = "src/xrGame/xrGame.vcxproj"


def git(root, *args):
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def write(root, rel, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def commit(root, title):
    git(root, "add", "-A")
    git(root, "commit", "-qm", title)
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def trees(tmp_path, monkeypatch):
    engine, ci = (tmp_path / name for name in ("engine", "engine-ci"))
    engine.mkdir()
    git(engine, "init", "-q")
    for name, value in (("user.name", "CI Fixture"), ("user.email", "ci@example.test"),
                        ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(engine, "config", name, value)
    for path, data in {
        ".gitignore": b"/_build/\n",
        HEADER: b"#pragma once\n#define RAYLINK_BUILD 0\n",
        PROJECT: b"<Project/>\n",
        PROJECT + ".filters": b"<Filters/>\n",
        "src/Common.props": b"before\n",
        "src/xrSound/rename.cpp": b"sound\n",
        "src/xrSound/delete.h": b"obsolete\n",
        "sdk/include/Stable.h": b"stable\n",
    }.items():
        write(engine, path, data)
    old = commit(engine, "initial inputs")
    git(engine, "worktree", "add", "--detach", str(ci), old)
    monkeypatch.setattr(ci_sync, "MAIN", engine)
    monkeypatch.setattr(ci_sync, "CI", ci)
    return engine, ci, old


@pytest.mark.parametrize("option, code", [("--help", 0), ("--unknown-option", 2), ("--build=0", 2)])
def test_options_exit_before_inspecting_git(monkeypatch, tmp_path, option, code):
    monkeypatch.setattr(ci_sync, "MAIN", tmp_path / "missing")
    monkeypatch.setattr(ci_sync, "CI", tmp_path / "also-missing")
    monkeypatch.setattr(ci_sync.sys, "argv", ["ci_sync.py", option])
    with pytest.raises(SystemExit) as result:
        ci_sync.main()
    assert result.value.code == code


def run_sync(monkeypatch, *args):
    monkeypatch.setattr(ci_sync.sys, "argv", ["ci_sync.py", *args])
    result = ci_sync.main()
    assert result in (0, None)


@pytest.mark.parametrize("flags", [(), ("--committed",)], ids=["default", "release-cli"])
def test_advances_exact_checkout_preserves_build_and_noop_mtime(trees, monkeypatch, capsys, flags):
    engine, ci, old = trees
    run_sync(monkeypatch, *flags, "--build", "28")
    assert b"RAYLINK_BUILD 28" in (ci / HEADER).read_bytes()
    save = write(ci, "_build/output.exe", b"build output")
    write(engine, "src/Common.props", b"committed props\n")
    write(engine, PROJECT, b"<Project>new input</Project>\n")
    write(engine, PROJECT + ".filters", b"<Filters>new input</Filters>\n")
    (engine / "src/xrSound/delete.h").unlink()
    (engine / "src/xrSound/rename.cpp").rename(engine / "src/xrSound/renamed.cpp")
    new = commit(engine, "update the layout")
    write(engine, "src/Common.props", b"dirty main props\n")
    write(engine, "sdk/include/Local.h", b"untracked main\n")

    capsys.readouterr()
    run_sync(monkeypatch, *flags, "--build", "29", "--dry")
    output = capsys.readouterr().out
    assert new in output
    for label in ("DIFFERS: src/Common.props", "MISSING: src/xrSound/renamed.cpp",
                  "EXTRA: src/xrSound/delete.h", "EXTRA: src/xrSound/rename.cpp"):
        assert label in output
    assert git(ci, "rev-parse", "HEAD") == old
    assert b"RAYLINK_BUILD 28" in (ci / HEADER).read_bytes()

    run_sync(monkeypatch, *flags, "--build", "29")
    assert git(ci, "rev-parse", "HEAD") == new
    assert not git(ci, "branch", "--show-current")
    assert git(ci, "status", "--porcelain", "-uall") == f"M {HEADER}"
    assert (ci / "src/Common.props").read_bytes() == b"committed props\n"
    assert (ci / PROJECT).read_bytes() == b"<Project>new input</Project>\n"
    assert (ci / (PROJECT + ".filters")).read_bytes() == b"<Filters>new input</Filters>\n"
    assert (ci / "src/xrSound/renamed.cpp").read_bytes() == b"sound\n"
    assert not (ci / "src/xrSound/delete.h").exists()
    assert not (ci / "src/xrSound/rename.cpp").exists()
    assert save.read_bytes() == b"build output"
    timestamp = (ci / HEADER).stat().st_mtime_ns
    run_sync(monkeypatch, *flags, "--build", "29")
    assert (ci / HEADER).stat().st_mtime_ns == timestamp
    run_sync(monkeypatch, *flags)
    assert b"RAYLINK_BUILD 0" in (ci / HEADER).read_bytes()


def test_gap_checks_the_same_inventory_and_number_exception(trees, monkeypatch, capsys):
    engine, ci, _ = trees
    run_sync(monkeypatch, "--build", "42")
    write(engine, "src/Common.props", b"new props\n")
    (engine / "src/xrSound/delete.h").unlink()
    write(engine, "src/3rd party/other/new.h", b"new source outside old allow list\n")
    commit(engine, "update build inputs")
    (ci / PROJECT).unlink()
    write(ci, "sdk/include/Extra.h", b"local extra\n")
    capsys.readouterr()
    tools = engine.parent / "tools"
    tools.mkdir()
    for name in ("ci_sync.py", "ci_gap.py"):
        shutil.copyfile(ROOT / "tools" / name, tools / name)
    done = subprocess.run([sys.executable, "-B", "-I", str(tools / "ci_gap.py")],
                          capture_output=True, text=True, check=True)
    assert done.stdout.splitlines() == [
        "MISSING: src/3rd party/other/new.h",
        f"MISSING: {PROJECT}",
        "DIFFERS: src/Common.props",
        "EXTRA: sdk/include/Extra.h",
        "EXTRA: src/xrSound/delete.h",
        "total 5",
    ]


@pytest.mark.parametrize("kind", ["unrelated", "branch", "tracked", "header", "staged_header", "unknown", "ignored_collision"])
def test_refuses_ci_conflicts_without_replacing_files(trees, monkeypatch, capsys, kind):
    engine, ci, old = trees
    if kind == "unrelated":
        ci = engine.parent / "unrelated"
        ci.mkdir()
        git(ci, "init", "-q")
        monkeypatch.setattr(ci_sync, "CI", ci)
    elif kind == "branch":
        git(ci, "switch", "-qc", "not-a-build-checkout")
    paths = {
        "tracked": ("src/Common.props", b"local edit\n"),
        "header": (HEADER, b"#pragma once\n#define RAYLINK_BUILD 28\nlocal edit\n"),
        "staged_header": (HEADER, b"#pragma once\n#define RAYLINK_BUILD 28\n"),
        "ignored_collision": ("src/ignored.props", b"local ignored\n"),
    }
    rel, data = paths.get(kind, ("src/unknown.props", b"local unknown\n"))
    if kind in paths or kind in {"unknown", "unrelated"}:
        witness = write(ci, rel, data)
    if kind == "staged_header":
        git(ci, "add", rel)
    if kind == "ignored_collision":
        exclude = Path(git(ci, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
        with exclude.open("ab") as target:
            target.write(b"\nsrc/ignored.props\n")
        write(engine, rel, b"new tracked\n")
        git(engine, "add", "-f", rel)
    write(engine, "src/xrSound/rename.cpp", b"committed change\n")
    commit(engine, "incoming")
    monkeypatch.setattr(ci_sync.sys, "argv", ["ci_sync.py", "--build", "29"])
    assert ci_sync.main() != 0
    error = capsys.readouterr().err
    assert (rel if kind not in {"unrelated", "branch"} else "worktree") in error
    if kind != "unrelated":
        assert git(ci, "rev-parse", "HEAD") == old
        assert (ci / "src/xrSound/rename.cpp").read_bytes() == b"sound\n"
    if kind != "branch":
        assert witness.read_bytes() == data


def test_removes_only_matching_obsolete_files_from_previous_ci_revision(trees, monkeypatch):
    engine, ci, _ = trees
    rel = "src/xrSound/delete.h"
    header = ci / HEADER
    os.utime(header, (1000000000, 1000000000))
    before = header.stat().st_mtime_ns
    (engine / rel).unlink()
    commit(engine, "delete source")
    run_sync(monkeypatch, "--committed")
    assert header.stat().st_mtime_ns > before
    stale = write(ci, rel, b"obsolete\r\n")
    os.utime(header, (1000000000, 1000000000))
    before = header.stat().st_mtime_ns
    run_sync(monkeypatch, "--committed", "--dry")
    assert stale.exists()
    assert header.stat().st_mtime_ns == before
    run_sync(monkeypatch, "--committed")
    assert not stale.exists()
    assert header.stat().st_mtime_ns > before


def test_obsolete_file_with_changed_bytes_is_preserved(trees, monkeypatch, capsys):
    engine, ci, _ = trees
    rel = "src/xrSound/delete.h"
    (engine / rel).unlink()
    commit(engine, "delete source")
    run_sync(monkeypatch, "--committed")
    stale = write(ci, rel, b"operator's local change\n")
    monkeypatch.setattr(ci_sync.sys, "argv", ["ci_sync.py", "--committed"])
    assert ci_sync.main() != 0
    assert rel in capsys.readouterr().err
    assert stale.read_bytes() == b"operator's local change\n"


def test_delta_times_every_head_input_the_gate_holds_against_the_exe(trees, monkeypatch):
    # check_gates.exe_source compares these times with the exe's: the project, its filters and the props included
    engine, ci, old = trees
    run_sync(monkeypatch, "--build", "5")
    delta = ci_sync.source_delta(engine, ci, old)
    assert delta.missing == delta.differs == delta.extra == ()
    inputs = {name for name in git(engine, "ls-tree", "-r", "--name-only", old).splitlines()
              if name.split("/")[0] in ci_sync.SOURCE_ROOTS}
    assert set(delta.mtimes) == inputs and {PROJECT, PROJECT + ".filters", "src/Common.props"} <= inputs
    assert all(delta.mtimes[name] == (ci / name).stat().st_mtime_ns for name in inputs)


def test_gap_reads_source_hidden_from_git_diff_files(trees):
    engine, ci, old = trees
    rel = "src/Common.props"
    git(ci, "update-index", "--assume-unchanged", rel)
    write(ci, rel, b"hidden worktree change\n")
    assert ci_sync.source_delta(engine, ci, old).differs == (rel,)


def test_sync_refuses_another_sync_lock(trees, monkeypatch, capsys):
    engine, ci, old = trees
    metadata = Path(git(ci, "rev-parse", "--absolute-git-dir"))
    lock = write(metadata, "ci_sync.lock", b"other writer")
    write(engine, "src/Common.props", b"next commit\n")
    commit(engine, "incoming")
    monkeypatch.setattr(ci_sync.sys, "argv", ["ci_sync.py", "--build", "99"])
    assert ci_sync.main() != 0
    assert "ci_sync.lock" in capsys.readouterr().err
    assert git(ci, "rev-parse", "HEAD") == old
    assert lock.read_bytes() == b"other writer"
