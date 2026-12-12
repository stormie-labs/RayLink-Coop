"""Exercise the actual grouping entry points with mutable inventory and stack state."""
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, definition


@pytest.mark.native
def test_inventory_stacks(work: Path) -> None:
    game = ROOT / "engine/src/xrGame"
    source = game / "ui/UIDragDropListEx.cpp"
    methods = ("bool CUICellContainer::AddSimilar(", "CUICellItem* CUICellContainer::FindSimilar(")
    body = "\n".join(definition(source, method) for method in methods)
    (work / "stacks.inl").write_text(body, encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /O2", [Path(__file__).with_suffix(".cpp")],
                work / "stacks.exe", [work, game / "coop"])
    subprocess.run([exe], cwd=work, check=True, timeout=30)
