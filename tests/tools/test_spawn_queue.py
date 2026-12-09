"""Compile the level's actual locked queue sort with counted packet reads."""
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, definition


@pytest.mark.native
def test_spawn_queue(work: Path) -> None:
    src = ROOT / "engine/src"
    level = src / "xrGame/Level.cpp"
    body = definition(level, "void CLevel::SortSpawnEventsQueue()")
    (work / "sort.inl").write_text(body, encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /O2 /W4 /WX",
                [Path(__file__).with_suffix(".cpp")], work / "sort.exe", [src, work])
    subprocess.run([exe], cwd=work, check=True, timeout=30)
