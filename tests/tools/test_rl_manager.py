"""Run the manager and invite dispatch against a recording transport and process environment."""
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, declaration, definition

GAME = ROOT / "engine/src/xrGame/coop"
HOST = GAME / "hostplay"
SERVER = GAME / "srv"
CORE = ROOT / "engine/src/xrCoop"


@pytest.fixture(scope="module")
def manager(module_work):
    def emit(name, *definitions):
        (module_work / (name + ".inc")).write_text("\n".join(definitions), encoding="utf-8")

    emit("auto", definition(GAME, "struct AutoStart : game_link::Launch") + " g_auto;")
    emit("pipe", definition(CORE, "Bindings& bindings()\n{"),
         definition(CORE, "struct Link::Worker") + ";",
         definition(CORE, "bool Link::join_request("),
         definition(CORE, "uint64_t Link::replaced() const"),
         definition(CORE, "uint64_t Link::overflow() const"),
         definition(CORE, "Losses Link::losses() const"))
    emit("poll", declaration(HOST, "constexpr u32 kSteamJoinPollMs"),
         definition(HOST, "bool poll(u64 now, std::string& address)\n{"))
    emit("invite", definition(HOST, "bool join_request(std::string&"))
    emit("boot", definition(definition(SERVER, "class ServerLayer final"), "bool boot_frame()"))
    for layer in ("srv", "hostplay"):
        emit(layer, definition(CORE / layer, "inline bool player_activity("))
    callbacks = definition(GAME, "void Manager::install_world_callbacks(")
    emit("callbacks", *(definition(callbacks, f"session.on_{event} =") + ";"
                        for event in ("rejected", "disconnected")))
    emit("manager", *(definition(GAME, signature) for signature in (
        "const Layers& layers()", "bool boot_layers()", "bool layer_player_activity(", "bool layer_join_request(std::string&",
        "void Manager::set_phase(", "void Manager::stop(", "void Manager::autostart()",
        "bool Manager::start_client(", "bool Manager::start_host(", "void Manager::app_end()")))
    return build(module_work, "cl /nologo /std:c++17 /EHsc /utf-8 /O2",
                 [Path(__file__).parent / "fixtures/rl_manager.cpp"], module_work / "manager.exe",
                 includes=[module_work, CORE])


@pytest.mark.parametrize("role", ["coop", "server", "world", "map", "steam", "host"])
def test_launch_lifecycle(manager, role):
    result = subprocess.run([manager, role], capture_output=True, timeout=10, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("role", ["coop", "server"])
@pytest.mark.parametrize("event", [
    "queued", "refused", "manual", "new_link", "new_address", "timeout", "loading",
    "cancel_retry", "superseded", "replace_retry", "two_stops", "source",
    "cancel_batch", "active_batch", "cancel_split", "active_split", "same_id",
    "late64", "late65", "late4096", "gap", "maximum", "replace_batch", "older",
])
def test_numbered_invite(manager, role, event):
    result = subprocess.run([manager, role, event], capture_output=True, timeout=10, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_late_invite_keeps_manual_coop_host(manager):
    result = subprocess.run([manager, "coop", "late_host"], capture_output=True, timeout=10, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_engine_connections():
    # Only dependencies that cannot be observed by the transport fixture belong here.
    for signature in ("void Manager::autostart()", "struct AutoStart : game_link::Launch"):
        assert "steam" not in definition(GAME, signature).lower()
    assert "steam_invite" not in definition(GAME, "void register_raw(lua_State* L)\n{")
    publish = definition(GAME, "void publish_activity(Manager&")
    assert "Peek(" not in publish
    assert "publish_frame" in publish and "layer_player_activity" in publish
    assert "level_exit.on_loss" in definition(GAME, "void on_session_lost(const char*)")
    assert "channel().stop" not in definition(GAME, "void Manager::stop(")
    status = definition(GAME, "void Manager::print_status()")
    assert "world_session().peer_traffic" in status and "fragmented" in status
    assert "world_session().peer_traffic" in definition(SERVER, "class CCC_SrvNetStats final")
    assert "srv::player_activity" in definition(SERVER, "class ServerLayer final")
    assert "hostplay::player_activity" in definition(HOST, "class CoopLayer final")


def test_steam_dependencies_and_exports():
    poll = definition(HOST, "bool invite_waits(")
    assert "RAYLINK_STEAM_JOIN" in poll and "steam_join::parse_tunnel" in poll
    assert "SteamAPI_ISteamFriends_ActivateGameOverlayInviteDialog" in definition(HOST, "bool invite_window()\n")
    exports = definition(HOST, "void register_lua(lua_State* L)\n{")
    assert '"steam_invite_ready"' in exports and '"steam_invite"' in exports
    assert "steam::register_lua" in definition(HOST, "class CoopLayer final")
