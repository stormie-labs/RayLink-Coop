"""Exercise the actual core hook slot and co-op chain during concurrent detach."""
import re
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_hook_snapshot_survives_detach():
    core = ROOT / "engine/src/xrCore"
    header = core / "xrDebug.h"
    text = header.read_text(encoding="utf-8-sig")
    slot = text.split("class XRCORE_API xrDebug", 1)[1].split("private:", 1)[1].split("on_dialog*", 1)[0]
    manager = ROOT / "engine/src/xrGame/coop/coop_manager.cpp"
    source = manager.read_text(encoding="utf-8-sig")
    start = source.rindex("\n", 0, source.index("g_next_crash_handler")) + 1
    hooks = source[start:source.index("// At exit with a session", start)]
    code = (PROBE.replace("@SLOT@", slot)
            .replace("@GET@", definition(header, "crashhandler* get_crashhandler()"))
            .replace("@SET@", definition(header, "void set_crashhandler("))
            .replace("@HOOKS@", hooks))
    with scratch("crash_hook") as work:
        unit = work / "hook.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /O2", [unit], work / "hook.exe", [])
        subprocess.run([exe], cwd=work, check=True, timeout=20)


def test_crash_paths_never_reload_the_slot_between_check_and_call():
    core = ROOT / "engine/src/xrCore"
    for path in (core / "xrDebug.cpp", core / "xrDebugNew.cpp"):
        source = path.read_text(encoding="utf-8-sig", errors="replace")
        assert not re.search(r"if\s*\(\s*(handler|(?:Debug\.)?get_crashhandler\(\))\s*\)\s*\{?\s*\1\s*\(", source)


PROBE = r"""
#include <atomic>
#include <cassert>
#include <thread>
#include <type_traits>
using crashhandler = void();
struct Slot {
    @SLOT@
    @GET@
    @SET@
} Debug;
using AtomicHook = std::atomic<crashhandler*>;
static_assert(std::is_same_v<decltype(Debug.handler), AtomicHook>);
static_assert(sizeof(Slot) == sizeof(crashhandler*) && AtomicHook::is_always_lock_free);
std::atomic<unsigned> sealed{}, chained{};
struct Manager {
    static Manager& get() { static Manager m; return m; }
    Manager& world_session() { return *this; }
    void seal_connection_hold() { ++sealed; }
};
@HOOKS@
static_assert(std::is_same_v<decltype(g_next_crash_handler), AtomicHook>);
void previous() { ++chained; }
void replacement() {}
int main() {
    Debug.set_crashhandler(previous);
    set_crash_hook(true);
    set_crash_hook(true);
    const auto saved = Debug.get_crashhandler();
    saved();
    assert(chained == 1 && sealed == 1);
    set_crash_hook(false);
    assert(Debug.get_crashhandler() == previous);
    saved();
    assert(sealed == 2);
    std::thread consumer([] {
        for (unsigned i=0; i<100000; ++i) {
            if (const auto hook = Debug.get_crashhandler()) hook();
        }
    });
    for (unsigned i=0; i<100000; ++i) {
        set_crash_hook(true);
        set_crash_hook(false);
    }
    consumer.join();
    set_crash_hook(true);
    Debug.set_crashhandler(replacement);
    set_crash_hook(false);
    assert(Debug.get_crashhandler() == replacement);
}
"""
