"""Run player and bridge joins through the host queue and deliver its recorded DebugState packets."""
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, declaration, definition

ENGINE = ROOT / "engine/src"
CORE = ENGINE / "xrGame/coop"


@pytest.fixture(scope="module")
def join_runner(module_work: Path) -> Path:
    def emit(name: str, *parts: str) -> None:
        (module_work / f"{name}.inc").write_text("\n".join(parts), encoding="utf-8")

    def functions(source: Path, *signatures: str) -> str:
        return "\n".join(definition(source, sig) for sig in signatures)

    sync = CORE / "coop_sync.cpp"
    emit("joining", declaration(sync, "xr_set<PeerId> g_joining"),
         functions(sync, "void host_begin_join(", "bool host_peer_joining("))
    emit("end_join", definition(sync, "void host_end_join("))

    net = (CORE / "coop_net.cpp").read_text(encoding="utf-8-sig")
    emit("net", declaration(CORE / "coop_net.h", "bool host_queue_overflow("),
         declaration(CORE / "coop_net.h", "void host_send("),
         net[net.index("struct Queued"):net.index("} // namespace", net.index("void queue("))],
         *(definition(net, sig) for sig in ("void to_peer(", "void host_send(", "void host_flush(",
                                           "void host_drop(", "bool host_queue_overflow(")))

    debug = (CORE / "coop_debug.cpp").read_text(encoding="utf-8-sig")
    emit("debug", declaration(debug, "constexpr u64 kLogBurst"),
         debug[debug.index("struct Stats"):debug.index("Stats g_stats;") + len("Stats g_stats;")],
         *(definition(debug, sig) for sig in (
             "bool keeps_debug_flags()", "const StateMsg& seen_or_empty()", "void write_server_state(",
             "void client_on_state(", "void install_client(", "void host_on_peer_in_world(",
             "void write_with_world(", "void client_on_world_state(", "bool on()", "bool diagnostics_on()",
             "uint8_t flags(PeerId peer)")))

    join = CORE / "coop_join.cpp"
    emit("world", definition(CORE / "coop_join.h", "enum BlobKind") + ";",
         definition(CORE / "coop_join.h", "struct HeldSave") + ";",
         definition(join, "std::vector<u8> world_blob("))
    # Keep both queue boundaries inside the sender's statements. The game supplies the character and save files.
    save = definition(join, "bool host_send_save(")
    emit("send_player", save[save.index("std::vector<u8> blob ="):save.index('::Msg("[coop] world for')])
    loaded = definition(join, "void player_world_loaded(")
    emit("finish_player", loaded[loaded.index("bring_online("):loaded.index("if (from != kHostPeer &&")])
    emit("bridge", functions(CORE / "srv/coop_srv_join.cpp", "void serve_bridge(", "void world_on_world_loaded("))

    fixture = Path(__file__).with_name("fixtures") / "join_queue.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /utf-8 /O2", [fixture, ENGINE / "xrCoop/coop_wire.cpp"],
                 module_work / "join_queue.exe", includes=[module_work, ENGINE, ENGINE / "xrCoop", ROOT / "tests"])


@pytest.mark.parametrize("sender,receiver,route", [
    ("coop_host", "coop_host", "player"),
    ("coop_host", "coop_client", "player"),
    ("world_server", "server_client", "player"),
    ("world_server", "map_server", "fresh"),
    ("world_server", "map_server", "held"),
])
@pytest.mark.parametrize("final", ["same", "newer"])
def test_join_queue(join_runner: Path, sender: str, receiver: str, route: str, final: str) -> None:
    result = subprocess.run([join_runner, sender, receiver, route, final], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
