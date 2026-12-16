"""Run the actual event handlers with delayed delivery and a lost window-close notification."""
from functools import cache
from pathlib import Path
import re
import subprocess

import pytest

from native_slice import ROOT, build, declaration, definition


@cache
def sources(folder: Path) -> tuple[tuple[str, str], ...]:
    return tuple((p.suffix, p.read_text(encoding="utf-8-sig"))
                 for p in folder.rglob("*") if p.suffix in (".cpp", ".h"))


def scoped_definition(folder: Path, namespace: str, signature: str) -> str:
    """Resolve common names (reset, on_peer_left) by their enclosing namespace."""
    bodies = []
    for suffix, source in sources(folder):
        if signature.startswith("void ") and suffix != ".cpp":
            continue
        if signature not in source:
            continue
        for match in re.finditer(r"\bnamespace\s+" + namespace + r"\s*\{", source):
            block = definition(source[match.start():], match.group())
            if signature in block:
                bodies.append(definition(block, signature))
    assert len(bodies) == 1, (namespace, signature, len(bodies))
    return bodies[0]


@pytest.fixture(scope="module")
def interaction_runner(module_work):
    game = ROOT / "engine/src/xrGame"
    coop = game / "coop"
    handlers = [
        "namespace coop {\n" + scoped_definition(coop, "coop", "void detach_event(") + "\n}",
        definition(game, "void CRocketLauncher::DetachRocket("),
        scoped_definition(coop, "trade", "void reset()\n{"),
        "namespace requests {\n" + scoped_definition(coop, "requests", "void reset()\n{") + "\n}",
        scoped_definition(coop, "requests", "void on_peer_left(PeerId id)\n{"),
        definition(coop, "void reply(const Req& q, Reason why, u16 subject)\n{"),
        definition(coop, "bool host_drops_requests_of(PeerId from) {"),
        definition(coop, "bool host_begin(PeerId from, Reader& r, Msg type, Req& q)\n{"),
        definition(coop, "Reason apply_move(u16 item, u16 src, u16 dst, const Fvector* drop_pos)\n{"),
        definition(coop, "Reason host_move(const Req& q, u16 item, u16 src, u16 dst, u8 flags, const Fvector& pos, const std::string& carried)\n{"),
        definition(coop, "void host_on_move(PeerId from, Reader& r, Msg type)\n{"),
    ]
    source = "\n".join(handlers)
    counts = "\n".join(scoped_definition(coop, "requests", f"struct {name}\n{{") + ";"
                       for name in ("HostCounters", "ScriptMoveCounters"))
    view = "\n".join(scoped_definition(coop, "trade", f"struct {name}\n{{") + ";"
                     for name in ("PendingMove", "ViewState"))
    (module_work / "view.inc").write_text(view, encoding="utf-8")
    (module_work / "counts.inc").write_text(counts, encoding="utf-8")
    receipts = definition(coop, "struct MoveReceipt") + ";"
    history = definition(coop, "struct MoveHistory\n{") + ";"
    store = declaration(coop, "\nstd::array<MoveHistory, kMaxPeerSlots> g_move_receipts;")
    (module_work / "receipts.inc").write_text(receipts + "\nnamespace production {\n" + history + "\n}",
                                               encoding="utf-8")
    (module_work / "store.inc").write_text(store, encoding="utf-8")
    (module_work / "handlers.inc").write_text(source, encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/interaction_events.cpp"
    # Keep the CRT allocation hook but exclude debug-only iterator proxies on empty strings.
    return build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8 /W4 /MDd /D_ITERATOR_DEBUG_LEVEL=0", [fixture],
                 module_work / "interactions.exe", includes=[module_work, game, game.parent, game.parent / "xrCoop", ROOT / "tests"])


ROLES = ("coop_host", "coop_client", "world_server", "map_server", "server_client", "none")


def test_stock_event_hook():
    game = ROOT / "engine/src/xrGame"
    handler = definition(game, "void CRocketLauncher::DetachRocket(")
    # Placement is a separate CPP-14 requirement. The native slice above follows moves.
    assert handler in (game / "RocketLauncher.cpp").read_text(encoding="utf-8-sig")
    body = re.sub(r"//[^\n]*", "", handler.partition("{")[2].rpartition("}")[0])
    assert re.fullmatch(r"\s*coop::detach_event\([^;]+\);\s*", body)


def test_process_matrix(interaction_runner):
    output = subprocess.check_output([interaction_runner, "roles"], text=True, timeout=10)
    assert output.split() == list(ROLES)


@pytest.mark.parametrize("scenario", [
    "delayed", "repeat", "gone", "both", "disconnect", "ownership",
])
@pytest.mark.parametrize("role", ROLES)
def test_process(interaction_runner, scenario, role):
    subprocess.run([interaction_runner, scenario, role], check=True, timeout=10)


@pytest.mark.parametrize("scenario", [
    "allocation", "half_range", "overflow", "race", "refused", "replay", "timer", "transition",
    "rollback", "reconnect", "wrap", "fresh", "lost", "reverse", "evicted", "joining",
])
@pytest.mark.parametrize("role", ["coop_host", "map_server"])
def test_interaction(interaction_runner, scenario, role):
    result = subprocess.run([str(interaction_runner), scenario, role], capture_output=True, timeout=10)
    assert result.returncode == 0, (scenario, result.stdout, result.stderr)
