from conftest import ROOT


def test_notes():
    notes = (ROOT / "temp" / "b56" / "notes-1.md").read_text(encoding="utf-8")
    assert notes
    out = ROOT / "temp/silencer_detach"
    assert out
