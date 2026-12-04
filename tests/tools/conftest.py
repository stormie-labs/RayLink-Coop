import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

# ROOT is the repository root for every test here; native_slice also puts tools\ on sys.path
from native_slice import ROOT, scratch  # noqa: F401  (one temp folder helper for the fixtures and the slice scripts)
from gate_support import prepare_repos, prepare_scenario_repo

import check_gates as gates

# Checker fixtures include Python source that pytest must treat as input data.
collect_ignore = ["fixtures"]


@pytest.fixture
def work():
    """A fresh folder under the project's temp\\ (same volume as the repo: hard links work), one per test."""
    with scratch("work") as path:
        yield path


@pytest.fixture(scope="module")
def module_work(request):
    """A fresh folder for everything a module builds once (an engine slice's exe, shared by its parameters)."""
    with scratch(request.module.__name__) as path:
        yield path


@pytest.fixture(scope="session")
def gate_repo_template() -> Iterator[Path]:
    with scratch("gate_repos") as path:
        prepare_repos(path)
        yield path


@pytest.fixture(scope="session")
def scenario_repo_template() -> Iterator[Path]:
    with scratch("gate_scenario") as path:
        prepare_scenario_repo(path)
        yield path


@pytest.fixture
def repos(work: Path, gate_repo_template: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    shutil.copytree(gate_repo_template, work, dirs_exist_ok=True)
    monkeypatch.delenv("LUA51_LIB", raising=False)
    root = work / "mod"
    return root, root / "engine", gates.stand_exe(work / "stand")


@pytest.fixture
def scenario_repo(work: Path, scenario_repo_template: Path) -> tuple[Path, Path]:
    shutil.copytree(scenario_repo_template, work, dirs_exist_ok=True)
    return work / "mod", work / "stand"
