"""Execute the ALife registry's real packet and selection loops with a recording debug sink."""
import re
import subprocess
from pathlib import Path

from native_slice import ROOT, build, definition, scratch


def test_admission_requires_birth() -> None:
    """The same translation unit compiles with a name and fails without its birth."""
    include = ROOT / "engine/src/xrCoop"
    with scratch("story_admission") as work:
        cpp = work / "admit.cpp"
        code = """#include "srv/coop_levels_accept.h"
void apply(coop::lifetime::Book& book, coop::levels::accept::Facts f) {
    using namespace coop;
    levels::accept::accepts(f, book, {42, 17}, lifetime::absent, lifetime::absent, 0);
}
int main() { return 0; }
"""
        cpp.write_text(code, encoding="utf-8")
        build(work, "cl /nologo /std:c++17 /EHsc /utf-8", [cpp, include / "coop_wire.cpp"], work / "ok.exe", includes=[include])
        cpp.write_text(code.replace("{42, 17}", "{42}"), encoding="utf-8")
        try:
            build(work, "cl /nologo /std:c++17 /EHsc /utf-8", [cpp, include / "coop_wire.cpp"], work / "bad.exe", includes=[include])
        except AssertionError as error:
            assert "admit.cpp(" in str(error) and "error C" in str(error) and "Name" in str(error), str(error)
        else:
            raise AssertionError("world admission compiled without a birth")


def test_session_operations_end_with_the_world() -> None:
    game = ROOT / "engine/src/xrGame/coop"
    reset = definition(game, "void reset()\n{\n\tspawn_commit::reset();")
    assert "reset_operations()" in reset
    for sig in ("const Step kReset[] =", "const Step kSessionStart[] ="):
        assert "&entities::reset" in definition(game, sig)
    assert "sync::reset();" in definition(game, "void Manager::stop(const char* reason)")
    callbacks = definition(game, "void Manager::install_world_callbacks(Session& session)")
    assert "sync::reset();" in callbacks[callbacks.index("session.on_disconnected ="):]
    session = ROOT / "engine/src/xrCoop"
    lost = definition(session, "void fail_client(std::string reason, const char* code = kEndLost)")
    assert lost.index("hard_stop(true)") < lost.index("m_self.on_disconnected(reason)")
    shutdown = definition(session, "void Session::shutdown(")
    assert "s.hard_stop(false)" in shutdown


def test_registry_hook_order() -> None:
    game = ROOT / "engine/src/xrGame"

    def ordered(signature: str, *calls: str) -> None:
        source = definition(game, signature)
        code = re.sub(r"//[^\n]*|/\*.*?\*/", "", source, flags=re.S)
        pos = -1
        for call in calls:
            assert code.count(call) == 1, (signature, call)
            assert code.index(call) > pos, (signature, call)
            pos = code.index(call)

    ordered("void CALifeStorageManager::save(LPCSTR", "spawns().save(stream);",
            "coop::join::save_alife_objects(objects(), stream);", "registry().save(stream);")
    ordered("void CALifeStorageManager::load(void* buffer,", "objects().load(source);",
            "coop::join::on_alife_objects_loaded(objects());", "can_register_objects(false);",
            "register_object((*I).second, false);")
    ordered("CALifeSimulator::CALifeSimulator(xrServer*", "functor();", "load(p.m_game_or_spawn,",
            "coop::join::on_world_created();")


def test_release_wiring() -> None:
    game = ROOT / "engine/src/xrGame/coop"
    for sig in ("bool write_spawn(Writer&", "bool write_entity(Writer& w, CSE_ALifeDynamicObject* e)\n{"):
        assert "lifetime::book().get(e->ID)" in definition(game, sig)
    receive = definition(game, "void client_on_spawn(PeerId, Reader& r)\n{")
    assert receive.index("lifetime::book().adopt(") < receive.index("register_object(e, true)")
    release = definition(game, "void host_on_entity_released(u16 id)\n{")
    assert release.index("EntityUp::Released") < release.index("lifetime::book().erase(id)")
    server = game / "srv"
    assert "save_births(out);" in definition(server, "void xfer_save(IWriter& out)\n{")
    assert "lifetime::book().save(" in definition(server, "void save_births(IWriter& out)\n{")
    assert "load_births(in, reads);" in definition(server, "void xfer_load(IReader& in)\n{")
    assert "lifetime::book().load(" in definition(server, "void load_births(IReader& in, bool reads)\n{")
    assert "lifetime::book().get(" in definition(server, "void xfer_on_released(u16 local_id)\n{")
    result = definition(server, "ApplyVerdict host_apply_fact(PeerId author, const journal::Entry& e, uint8_t& why, uint32_t epoch)\n{")
    assert result.index("apply_entry(") < result.index("lifetime::book().decide(")
    assert "journal::why_name" in result and "order=" in result
    assert result.index("book().note(") < result.index("if (line.emit)") < result.index("skipped=%u")
    held = definition(server, "void host_gone(u16 id, const std::vector<u8>& identity, u32 bridge, u32 gen)\n{")
    assert held.index("matches(id, birth, order)") < held.index("if (same)") < held.index("alife_rw().release(")
    assert "order=%u bridge=%u gen=%u decision=%s" in held


def test_story_registry() -> None:
    game = ROOT / "engine/src/xrGame"
    signatures = (
        "void CALifeObjectRegistry::save(IWriter& memory_stream,",
        "void CALifeObjectRegistry::save(IWriter& memory_stream)",
        "CSE_ALifeDynamicObject* CALifeObjectRegistry::get_object(IReader& file_stream)",
        "void CALifeObjectRegistry::load(IReader& file_stream)",
    )
    functions = [definition(game, sig) for sig in signatures]
    coop = game / "coop"

    def body(signature: str) -> str:
        return definition(coop, signature + "\n{")

    functions.extend((
        "namespace coop::debug {",
        definition(coop, "static bool story_written("),
        "bool written(CMemoryWriter& w, u16 id) { return story_written(w, id); }",
        body("void story_registry(CALifeObjectRegistry& objects, CMemoryWriter* stream, bool advance_host_epoch)"),
        "} namespace coop::join {",
        body("void save_alife_objects(CALifeObjectRegistry& objects, CMemoryWriter& stream)"),
        body("void on_alife_objects_loaded(CALifeObjectRegistry& objects)"),
        body("void on_world_created()"),
        "}",
    ))
    fixture = Path(__file__).with_suffix(".inc").read_text(encoding="utf-8")
    with scratch("story_registry") as work:
        cpp = work / "story_registry.cpp"
        cpp.write_text(fixture + "\n" + "\n".join(functions), encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /utf-8", [cpp], work / "registry.exe",
                    includes=[ROOT / "tests", ROOT / "engine/src/xrCoop"])
        subprocess.run([exe], cwd=work, timeout=30, check=True)
