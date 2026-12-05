"""Execute CUIWindow::DetachChild, DetachAll, SetKeyboardCapture and OnKeyboardAction (engine/src/xrGame/ui/UIWindow.cpp):
a window never keeps a detached child as its keyboard capturer.

An edit box with the keyboard is named by every window above it. A page that is built again detaches its rows, and an
AutoDelete row is freed at the next Update; a window that still named it sent the next key and the next "capture lost" to
freed memory. The options window crashed so: a field had the keyboard (the nickname, the port), a tab was clicked, then a key
or a click into a field. The functions are cut out and compiled with fixtures/ui_keyboard_capture.cpp over a stand-in of the
window class that marks freed windows instead of deleting them. Every game process with a menu runs them (Core: a stock file).

  COOP_UIWINDOW_CPP=<file>  cut the functions out of this copy instead (mutation checks)
"""
import os
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, definition

SOURCE = ROOT / "engine/src/xrGame/ui/UIWindow.cpp"
SIGNATURES = [
    "void CUIWindow::DetachChild(CUIWindow* pChild)",
    "void CUIWindow::DetachAll()",
    "bool CUIWindow::OnKeyboardAction(int dik, EUIMessages keyboard_action)",
    "void CUIWindow::SetKeyboardCapture(CUIWindow* pChildWindow, bool capture_status)",
]
SCENARIOS = ["key_after_rebuild", "focus_after_rebuild", "remove_focused_row", "remove_other_row"]


@pytest.fixture(scope="module")
def capture_runner(module_work):
    source = Path(os.environ.get("COOP_UIWINDOW_CPP") or SOURCE).read_text(encoding="utf-8-sig")
    cut = "\n\n".join(definition(source, s) for s in SIGNATURES)
    (module_work / "ui_keyboard_capture.inc").write_text(cut + "\n", encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/ui_keyboard_capture.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8 /W3", [fixture],
                 module_work / "ui_keyboard_capture.exe", includes=[module_work])


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_a_detached_window_keeps_no_keyboard_capture(capture_runner, scenario):
    run = subprocess.run([str(capture_runner), scenario], capture_output=True, text=True, timeout=10)
    assert run.returncode == 0, f"{scenario} exited {run.returncode:#x}\n{run.stdout}\n{run.stderr}"
