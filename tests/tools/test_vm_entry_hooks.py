"""Where the counter of simultaneous entries into the Lua state (coop_vm_entry) is booked and reset. luabind's call and
coroutine resume book an entry each. The book is reset in one function, which the console command, the end of a session
(coop_sync's reset steps, run in either mode), a new Lua state and a world the host replaces on the same Lua state
(-keep_lua) call: conflicts of a past session, state or world do not outlive it, and the first conflict after a reset
writes its stack again (the book's own rules: tests/test_vm_entry_rules.cpp). The end of a session also resets the
diagnostics of the finalizer queue (its behaviour: test_gc_finalizers.py)."""
import re

from native_slice import ROOT, definition

SRC = ROOT / "engine/src"


def code(path):
    return re.sub(r"\s+", " ", re.sub(r"//[^\n]*|/\*.*?\*/", "", path.read_text(encoding="utf-8-sig"), flags=re.S))


def test_luabind_books_its_call_and_its_resume():
    pcall = SRC / "3rd party/luabind/luabind/src/pcall.cpp"
    call = definition(pcall, "int pcall(lua_State *L, int nargs, int nresults)")
    resume = definition(pcall, "int resume_impl(lua_State *L, int nargs, int)")
    assert "coop::vm_entry::invoke(coop::vm_entry::Kind::LuaCall," in call
    assert "coop::vm_entry::invoke(coop::vm_entry::Kind::LuaResume," in resume
    assert resume.index("Kind::LuaResume") < resume.index("lua_resume(")


def test_the_book_is_reset_in_one_place():
    module = code(SRC / "xrGame/coop/coop_vm_entry.cpp")
    assert module.count("g_book.reset()") == 1
    reset = re.sub(r"\s+", " ", definition(SRC / "xrGame/coop/coop_vm_entry.cpp", "void reset()\n{"))
    assert reset == "void reset() { xrCriticalSectionGuard guard(g_lock); g_book.reset(); }"
    console = definition(SRC / "xrGame/coop/coop_vm_entry.cpp", "void Execute(LPCSTR args) override")
    for word in ('"on"', '"clear"'):
        branch = console[console.index(word):]
        assert branch.index("reset();") < branch.index("return;"), word


def test_a_session_end_resets_the_book_and_the_finalizers_diagnostics():
    sync = SRC / "xrGame/coop/coop_sync.cpp"
    steps = re.sub(r"//[^\n]*", "", definition(sync, "const Step kReset[] = {"))
    assert re.findall(r"&vm_entry::reset\b", steps) == ["&vm_entry::reset"]
    resets = re.findall(r"&script_sound_deferred::reset_diagnostics\b", steps)
    assert resets == ["&script_sound_deferred::reset_diagnostics"]
    queue = definition(SRC / "xrGame/script_sound_deferred.cpp", "void reset_diagnostics()")
    assert re.sub(r"\s+", " ", queue) == "void reset_diagnostics() { peak = 0; logged = 0; }"
    assert re.search(r"void reset\(\) \{ run\(kReset\); \}", code(sync))
    assert '#include "coop_vm_entry.h"' in sync.read_text(encoding="utf-8-sig")


def test_a_world_kept_on_the_same_lua_state_resets_the_book():
    # With -keep_lua a world's start keeps the Lua state (restart_all returns early), so no reinit resets the book;
    # the host's replaced world does.
    restart = definition(SRC / "xrGame/alife_simulator.cpp", "void restart_all()")
    assert restart.index("keep_lua") < restart.index("return;") < restart.index("script_engine().init()")
    replaced = definition(SRC / "xrGame/coop/coop_sync.cpp", "void on_world_replaced()")
    assert re.findall(r"\bvm_entry::reset\(\);", replaced) == ["vm_entry::reset();"]


def calls(pattern):
    """Every file of the game and of the script engine that calls `pattern`, with its count of calls."""
    found = {}
    for folder in ("xrGame", "xrServerEntities"):
        for path in (SRC / folder).rglob("*.[ch]*"):
            if path.suffix in (".cpp", ".h", ".inl"):
                count = len(re.findall(pattern, code(path)))
                if count:
                    found[path.relative_to(SRC).as_posix()] = count
    return found


def test_a_new_lua_state_resets_the_book():
    # CScriptEngine::init closes the old state and opens a new one (CScriptStorage::reinit), then exports the engine's
    # classes into it; the coop registrar is one of them and resets the book before anything is booked on the new state.
    storage = SRC / "xrServerEntities/script_storage.cpp"
    reinit = definition(storage, "void CScriptStorage::reinit()")
    assert reinit.index("lua_close(m_virtual_machine);") < reinit.index("m_virtual_machine = lua")
    assert "vm_entry" not in storage.read_text(encoding="utf-8-sig")
    init = code(SRC / "xrServerEntities/script_engine.cpp").split("void CScriptEngine::init() {", 1)[1]
    init = init[:init.index("void CScriptEngine::remove_script_process(")]
    assert init.count("CScriptStorage::reinit();") == 1 and init.count("export_classes(lua());") == 1
    between = init[init.index("CScriptStorage::reinit();"):init.index("export_classes(lua());")]
    assert not re.search(r"luabind::call|call_function|process_file|load_common_scripts|resume", between)
    assert calls(r"CScriptStorage::reinit\(\);|script_engine\(\)\s*\.\s*reinit\(") == {
        "xrServerEntities/script_engine.cpp": 1}
    for path in (SRC / "xrServerEntities").glob("script_*.cpp"):  # the engine's own members call it unqualified
        assert not re.search(r"(?<![\w:.>])reinit\(\);", code(path)), path.name
    assert calls(r"(?<!void )\bexport_classes\(") == {"xrServerEntities/script_engine.cpp": 1}
    exports = code(SRC / "xrServerEntities/script_engine_export.cpp")
    assert exports.count("coop_script_registrator::script_register(L);") == 1
    assert calls(r"coop_script_registrator::script_register\(L\);") == {
        "xrServerEntities/script_engine_export.cpp": 1}
    register = definition(SRC / "xrGame/coop/coop_script.cpp", "void coop_script_registrator::script_register(lua_State* L)")
    assert re.search(r"\{\s*coop::vm_entry::reset\(\);\s*//", register)
    assert register.count("vm_entry::reset()") == 1
