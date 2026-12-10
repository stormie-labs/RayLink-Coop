import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools/stand/inventory_patches.ps1"


def run_plan(stand: Path) -> subprocess.CompletedProcess[str]:
    shell = shutil.which("powershell.exe")
    if shell is None:
        pytest.skip("Windows PowerShell required")
    return subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-Stand", str(stand), "-PlanOnly"],
        cwd=ROOT, capture_output=True, text=True, timeout=30, check=False,
    )


def test_dry_run_uses_fresh_profiles_without_writing(work: Path) -> None:
    stand = work / "stand"
    assert not stand.exists()
    result = run_plan(stand)
    assert result.returncode == 0, result.stderr
    for fixture in ("empty", "same", "mixed"):
        assert f"fsgame_inventory_{fixture}.ltx" in result.stdout
        assert f"-zz_inventory_patches {fixture}" in result.stdout
    assert not stand.exists()


def test_rejects_stand_outside_project_temp() -> None:
    result = run_plan(ROOT / "gamedata")
    assert result.returncode != 0
    assert "under the repository temp folder" in result.stderr
