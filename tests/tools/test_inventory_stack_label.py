"""Exercise the actual stack label and helper lookup without a UI device."""
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, definition


@pytest.mark.native
def test_stack_label(work: Path) -> None:
    source = ROOT / "engine/src/xrGame/ui/UICellCustomItems.cpp"
    text = source.read_text(encoding="latin1")
    predicate = text[text.index("namespace detail"):text.index("CUIInventoryCellItem::CUIInventoryCellItem")]
    body = "\n".join(definition(source, method) for method in (
        "bool CUIInventoryCellItem::IsHelperOrHasHelperChild",
        "void CUIInventoryCellItem::UpdateItemText",
        "void CUIInventoryCellItem::SetTextureColor",
        "void CUIInventoryCellItem::Update()",
    ))
    (work / "label.inl").write_text(predicate + body, encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /O2", [Path(__file__).with_suffix(".cpp")],
                work / "labels.exe", [work])
    subprocess.run([exe], cwd=work, check=True, timeout=30)
