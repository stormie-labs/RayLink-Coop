"""Run the inventory search over mutable cells without loading the game UI."""
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, definition


@pytest.mark.native
def test_inventory_grid(work: Path) -> None:
    source = ROOT / "engine/src/xrGame/ui/UIDragDropListEx.cpp"
    methods = ("Ivector2 CUICellContainer::FindFreeCell", "bool CUICellContainer::IsRoomFree",
               "CUICell& CUICellContainer::GetCellAt", "bool CUICellContainer::ValidCell",
               "bool CUICellContainer::HasFreeSpace")
    helper = source.parents[1] / "coop/coop_inventory_grid.h"
    body = "\n".join(definition(source, m) for m in methods)
    (work / "grid.inl").write_text(f'#include "{helper.as_posix()}"\n{body}', encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /O2", [Path(__file__).with_suffix(".cpp")],
                work / "grid.exe", [work])
    subprocess.run([exe], cwd=work, check=True, timeout=30)
