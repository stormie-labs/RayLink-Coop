"""Execute the window switch of a game's window and the freeze watcher the way the engine runs them, and read where their
hooks sit in the engine's text.

In exclusive fullscreen a window switch blocks the main thread inside its window message: CRenderDevice::OnWM_Activate
(xrEngine/device.cpp) runs the switch sequences, and their first handler may be the render's (CHW::OnAppActivate /
OnAppDeactivate: the swap chain leaves or takes the display, ResizeBuffers, the minimize). A Server player's game stood about
20 s there and the world server dropped him at its 10 s timeout: nothing held his link. The hook before each sequence arms
the hold through the game layer (IGame_Persistent::OnWindowSwitchBegin -> coop::on_blocking_work, the main thread's next frame
lets it go), and the one after it gives a switch of a second or more a line on the steady clock. The freeze watcher
(mt_FreezeThread) tells a stretch without a pass of the main loop once at the stock limit, and the main loop's next pass tells
its end (on_idle); a long monitor enumeration says how long it took on its "enumerated" line (MonitorList.cpp). A server's
process has no window: OnWM_Activate returns before the hook. Every game with a window runs this code, in either mode (Core:
stock files).

The engine's functions are cut out and compiled with fixtures/window_switch_hooks.cpp over stand-ins for the rest.

  COOP_WINDOW_SWITCH_DEVICE_CPP=<file>  cut the device's functions out of this copy of device.cpp instead (mutation checks)
"""
import os
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, declaration, definition

ENGINE = ROOT / "engine/src"
DEVICE = Path(os.environ.get("COOP_WINDOW_SWITCH_DEVICE_CPP") or ENGINE / "xrEngine/device.cpp")
ACTIVATE = "void CRenderDevice::OnWM_Activate(WPARAM wParam, LPARAM lParam)"
IDLE = "void CRenderDevice::on_idle()"
SCENARIOS = [
    "player-deactivates", "player-activates", "long-deactivate", "long-activate", "minimized", "windowless-server",
    "always-active-window", "always-active-fullscreen", "no-session", "crashed", "no-game-layer", "same-state",
    "freeze-told", "freeze-under", "freeze-load",
]


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def stripped_lines(body: str) -> list[str]:
    return [line.strip() for line in body.splitlines()]


def idle_hook(device: str) -> str:
    """The line on_idle runs right after the stock FreezeTimer.Start()."""
    lines = stripped_lines(definition(device, IDLE))
    return lines[lines.index("FreezeTimer.Start();") + 1]


@pytest.fixture(scope="module")
def switch_runner(module_work):
    device = text(DEVICE)
    assert '#include "coop/coop_device_frames.h"' in device
    frames = text(ENGINE / "xrEngine/coop/coop_device_frames.h")
    manager = ENGINE / "xrGame/coop/coop_manager.cpp"
    files = {
        "window_switch_coop.inc": (definition(manager, "struct WorldHold") + ";\nWorldHold g_world_hold;\n" +
                                   definition(manager, "void on_blocking_work()\n{")),
        "window_switch_game.inc": definition(ENGINE / "xrGame/GamePersistent.cpp",
                                             "void CGamePersistent::OnWindowSwitchBegin()"),
        "window_switch_device.inc": "\n".join([
            declaration(frames, "static coop::device::FrameWatch g_coop_frames"),
            definition(frames, "static void coop_tell("),
            definition(device, "static u64 coop_window_switch_begins()"),
            definition(device, "static void coop_window_switch_ended("),
            definition(device, ACTIVATE),
            definition(device, "void mt_FreezeThread(void *ptr)"),
        ]),
        "window_switch_idle.inc": "void run_idle_hook()\n{\n" + idle_hook(device) + "\n}",
    }
    for name, body in files.items():
        (module_work / name).write_text(body + "\n", encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/window_switch_hooks.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8 /W3", [fixture],
                 module_work / "window_switch_hooks.exe", includes=[module_work, ENGINE / "xrCoop"])


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_window_switch_holds_the_link_and_long_stretches_get_a_line(switch_runner, scenario):
    run = subprocess.run([str(switch_runner), scenario], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, f"{scenario} exited {run.returncode:#x}\n{run.stdout}\n{run.stderr}"


def test_window_switch_hooks_sit_right_around_each_switch_sequence():
    body = definition(text(DEVICE), ACTIVATE)
    lines = stripped_lines(body)
    for sequence, what in (("Device.seqAppActivate.Process(rp_AppActivate);", "activating"),
                           ("Device.seqAppDeactivate.Process(rp_AppDeactivate);", "deactivating")):
        at = lines.index(sequence)
        before, after = lines[at - 1], lines[at + 1]
        # before the render's handler, which may be the first of the sequence; the stock order around it stays
        assert before.startswith("const u64 coop_switch_from = coop_window_switch_begins(); // coop: "), before
        assert after.startswith(f'coop_window_switch_ended("* device: {what} the window took", coop_switch_from); // coop: '), after
    # a server's process (no window) returns before any of it
    assert body.index("if (g_dedicated_server)") < body.index("coop_window_switch_begins()")
    assert body.count("coop_window_switch_begins()") == 2 and body.count("coop_window_switch_ended(") == 2


def test_freeze_watch_hooks_sit_at_the_main_loop_and_in_the_watcher():
    device = text(DEVICE)
    hook = idle_hook(device)
    assert hook.startswith("coop_tell(g_coop_frames.began(coop::device::steady_ms())); // coop: "), hook
    assert definition(device, IDLE).count("g_coop_frames") == 1
    watcher = stripped_lines(definition(device, "void mt_FreezeThread(void *ptr)"))
    look = [i for i, line in enumerate(watcher) if "g_coop_frames.stalled(" in line]
    assert len(look) == 1, watcher
    line = watcher[look[0]]
    # the stock limit of the watcher, and before the stock flush, which writes the line out
    assert line.startswith("coop_tell(g_coop_frames.stalled(coop::device::steady_ms(), u32(freezetime))); // coop: "), line
    assert watcher[look[0] + 1] == "if (FreezeTimer.GetElapsed_sec()*1000.f > freezetime)", watcher[look[0] + 1]


def test_monitor_enumeration_line_says_how_long_a_long_one_took():
    lines = stripped_lines(definition(ENGINE / "xrEngine/MonitorList.cpp", "void fill_vid_monitor_list()"))
    start = lines.index("return;") + 1  # after the stock early return of a list that is already there
    assert lines[start].startswith("const u64 coop_from = coop::device::steady_ms(); // coop: "), lines[start]
    told = [line for line in lines if line.startswith('Msg("* vid_monitor: enumerated')]
    assert len(told) == 1
    assert told[0].startswith('Msg("* vid_monitor: enumerated %u monitor(s)%s", N, coop::device::took(" in", coop_from, '
                              'coop::device::steady_ms()).text); // coop: '), told[0]
