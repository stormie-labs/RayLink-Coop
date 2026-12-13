"""Execute the device's sound pause through a client's session the way the engine calls it: our pause while the host is
silent, the end of a session, the main menu that opens and closes around a join, the window's focus and a change of sound
device.

CRenderDevice::Pause (xrEngine/device.cpp) keeps the sound's pause as a level: CSoundRender_Core::pause_emitters
(xrSound/SoundRender_Core.cpp) raises it and pauses every emitter not yet paused at the new level; lowering it frees only
the emitters paused at that level, and the device lowers it only while its last answer was above zero. A pause taken and
never given back keeps what was playing then paused for the life of its sound: a replay rewinds the paused emitter
(CSoundRender_Core::play), a change of device pauses and frees its own level only (switch_device), and only the end of the
world's sounds (CGamePersistent::Disconnect, stop_emitters) frees it. New emitters always start unpaused.

The engine's own functions are cut out and compiled with fixtures/sound_pause_pairs.cpp over stand-ins for the rest; the
order of the calls the fixture makes between them is checked here against the engine's text. Our pause and its end are
Core (coop_manager.cpp): the same code for a client of either mode; the host never takes it.

  COOP_SOUND_PAUSE_MANAGER_CPP=<file>  cut our functions out of this copy of coop_manager.cpp instead (mutation checks)
"""
import os
from pathlib import Path
import re
import subprocess

import pytest

from native_slice import ROOT, build, declaration, definition

ENGINE = ROOT / "engine/src"
MANAGER = Path(os.environ.get("COOP_SOUND_PAUSE_MANAGER_CPP") or ENGINE / "xrGame/coop/coop_manager.cpp")
SCENARIOS = [
    "server-client", "coop-client", "coop-host",
    "menu-before-silence", "menu-during-silence", "menu-across-answer", "menu-open-at-loss",
    "unfocused-at-loss", "host-answers", "silent-to-the-end", "leaves-in-silence",
]
# the definitions (coop_join_impl.h declares them too)
LOAD_WORLD = "void client_load_world(std::vector<u8>& data)\n{"
JOIN_COMPLETE = "void client_on_join_complete(PeerId from, Reader&)\n{"


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def between(source: str, first: str, last: str) -> str:
    start = source.index(first)
    return source[start:source.index(last, start + len(first))]


def in_order(source: str, *parts: str) -> None:
    at = [source.find(part) for part in parts]
    assert -1 not in at and at == sorted(at), dict(zip(parts, at))


def paused_unpause(source: str, reason: str) -> str:
    """The `if (Device.Paused())` statement whose Device.Pause names `reason`."""
    found = re.findall(r'if \(Device\.Paused\(\)\)[^\n]*\n\s*Device\.Pause\([^;]*"' + re.escape(reason) + r'"\);', source)
    assert len(found) == 1, f"{reason}: {len(found)} statement(s)"
    return found[0]


def engine_cuts() -> str:
    device = text(ENGINE / "xrEngine/device.cpp")
    pause = definition(device, "void CRenderDevice::Pause(BOOL bOn, BOOL bTimer, BOOL bSound, LPCSTR reason)")
    pause = pause.replace("void CRenderDevice::Pause(", "void CRenderDevice::stock_Pause(", 1)
    return "\n".join([
        definition(ENGINE / "xrCore/FTimer.cpp", "void pauseMngr::Pause(const bool b)"),
        definition(ENGINE / "xrSound", "void CSoundRender_Emitter::pause(BOOL bVal, int id)"),
        definition(ENGINE / "xrSound", "void CSoundRender_Emitter::i_stop()"),
        definition(ENGINE / "xrSound", "void CSoundRender_Emitter::stop(BOOL bDeffered)"),
        definition(ENGINE / "xrSound", "void CSoundRender_Core::stop_emitters()"),
        definition(ENGINE / "xrSound", "void CSoundRender_Core::restart_emitters()"),
        definition(ENGINE / "xrSound", "int CSoundRender_Core::pause_emitters(bool val)"),
        definition(ENGINE / "xrSound", "void CSoundRender_CoreA::switch_device(LPCSTR device_name)"),
        pause,
        definition(device, "bool CRenderDevice::Paused()"),
    ])


def game_cuts() -> str:
    menu = text(ENGINE / "xrGame/MainMenu.cpp")
    persistent = text(ENGINE / "xrGame/GamePersistent.cpp")
    return "\n".join([
        declaration(menu, "static bool g_coop_menu_world_running"),
        definition(menu, "void CMainMenu::Activate(bool bActivate)"),
        declaration(persistent, "static BOOL bRestorePause"),
        declaration(persistent, "static BOOL bEntryFlag"),
        definition(persistent, "void CGamePersistent::OnAppActivate()"),
        definition(persistent, "void CGamePersistent::OnAppDeactivate()"),
        definition(persistent, "bool CGamePersistent::CanBePaused()"),
        definition(persistent, "void CGamePersistent::Disconnect()"),
    ])


def pause_level_at_start() -> int:
    core = definition(ENGINE / "xrSound", "CSoundRender_Core::CSoundRender_Core()")
    found = re.findall(r"m_iPauseCounter = (\d+);", core)
    assert len(found) == 1, found
    return int(found[0])


@pytest.fixture(scope="module")
def pause_runner(module_work):
    manager = text(MANAGER)
    join = definition(ENGINE / "xrGame/coop", LOAD_WORLD)
    joined = definition(ENGINE / "xrGame/coop", JOIN_COMPLETE)
    files = {
        "sound_pause_engine.inc": engine_cuts(),
        "sound_pause_game.inc": game_cuts(),
        "sound_pause_start.inc": f"constexpr int kStockPauseLevelAtStart = {pause_level_at_start()};",
        "sound_pause_coop_decls.inc": "\n".join([
            declaration(manager, "enum class SilenceEnd"),
            declaration(manager, "constexpr u32 kHostSilenceFreezeMs"),
            declaration(manager, "constexpr u32 kHostSilenceLeaveMs"),
        ]),
        "sound_pause_phase.inc": definition(
            MANAGER if os.environ.get("COOP_SOUND_PAUSE_MANAGER_CPP") else ENGINE / "xrGame/coop",
            "void Manager::set_phase(Phase p)",
        ),
        "sound_pause_session.inc": definition(ENGINE / "xrCoop", "void Session::begin_world_join()"),
        "sound_pause_silence.inc": "\n".join([
            declaration(manager, "SilencePause g_silence"),
            declaration(manager, "u32 g_silence_shown"),
            # the definitions, not the forward declaration at the top of the file
            definition(manager, "void host_silence_off(SilenceEnd reason)\n{"),
            definition(manager, "void host_silence_step()\n{"),
        ]),
        "sound_pause_join.inc": "\n".join([
            "void join_load_unpause()\n{\n" + paused_unpause(join, "coop_join_load") + "\n}",
            "void join_complete_unpause()\n{\n" + paused_unpause(joined, "coop_live") + "\n}",
        ]),
    }
    for name, body in files.items():
        (module_work / name).write_text(body + "\n", encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/sound_pause_pairs.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8 /W3 /D_CRT_SECURE_NO_WARNINGS", [fixture],
                 module_work / "sound_pause_pairs.exe", includes=[module_work, ENGINE / "xrCoop"])


def test_the_fixture_calls_the_engine_in_the_engine_s_order():
    """The fixture strings the cut functions together by hand; these are the orders it copies."""
    app = text(ENGINE / "xrEngine/x_ray.cpp")
    # a level that goes: its sounds with it, the menu closed and opened again, then every emitter stopped
    in_order(between(app, "else if (E == eDisconnect)", "else if (E == eConsole)"),
             "DEL_INSTANCE(g_pGameLevel)", 'Console->Execute("main_menu off")', 'Console->Execute("main_menu on")',
             "g_pGamePersistent->Disconnect()")
    # a start closes the menu before the game type of the new world is read
    in_order(between(app, "else if (E == eStart)", "else if (E == eDisconnect)"),
             'Console->Execute("main_menu off")', "g_pGamePersistent->PreStart(op_server)")
    join = definition(ENGINE / "xrGame/coop", LOAD_WORLD)
    in_order(join, "mgr().set_phase(Phase::LoadingWorld)", '"coop_join_load"', "Console->Execute(cmd)",
             'Console->Execute("main_menu off")')
    manager = text(MANAGER)
    # the link's end: the world is left (a deferred disconnect) before the phase goes Off
    in_order(between(manager, "session.on_disconnected = ", "session.on_chat = "),
             "join::on_session_lost(", "set_phase(Phase::Off)")
    # a frame stops at Off; the session's update (where the link ends) runs before the silence step
    in_order(between(manager, "void Manager::frame()", "void Manager::print_status()"),
             "if (m_phase == Phase::Off)", "m_session.update(now_ms());", "host_silence_step();")
    sound = definition(ENGINE / "xrSound", "void CSoundRender_Core::play(ref_sound& S, CObject* O, u32 flags, float delay)")
    assert "if (S._feedback()) ((CSoundRender_Emitter*)S._feedback())->rewind();" in sound  # a replay keeps its emitter
    assert "iPaused = 0;" in definition(ENGINE / "xrSound", "CSoundRender_Emitter::CSoundRender_Emitter(void)")
    destroy = definition(ENGINE / "xrSound", "void CSoundRender_Core::destroy(ref_sound& S)")
    assert "E->stop(FALSE);" in destroy  # a sound that goes stops its emitter


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_every_sound_pause_of_a_session_is_given_back_once(pause_runner, scenario):
    run = subprocess.run([str(pause_runner), scenario], capture_output=True, text=True, timeout=10)
    assert run.returncode == 0, f"{scenario} exited {run.returncode:#x}\n{run.stdout}\n{run.stderr}"
