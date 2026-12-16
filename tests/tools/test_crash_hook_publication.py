"""Exercise the actual core hook slot and co-op chain during concurrent detach."""
import re
import subprocess

from native_slice import ROOT, build, declaration, definition, scratch


def test_hook_snapshot_survives_detach():
    core = ROOT / "engine/src/xrCore"
    manager = ROOT / "engine/src/xrGame/coop"
    slot = declaration(core, "std::atomic<crashhandler*> handler")
    hooks = "\n".join([
        declaration(manager, "std::atomic<crashhandler*> g_next_crash_handler"),
        declaration(manager, "std::atomic<bool> g_crashed"),
        definition(manager, "struct WorldHold\n") + ";",
        declaration(manager, "WorldHold g_world_hold"),
        definition(manager, "void on_crash()\n"),
        declaration(manager, "bool g_crash_hook_linked"),
        definition(manager, "void install_crash_hook(bool on)\n"),
        definition(manager, "void set_crash_hook(bool on)\n"),
    ])
    # Observe the retire loop while the loader is deliberately holding a reader.
    hooks = hooks.replace("std::this_thread::yield()", "observe_wait()")
    session = ROOT / "engine/src/xrCoop"
    methods = "\n".join(definition(session, "void Session::" + name + "(")
                        for name in ("hold_connection", "seal_connection_hold", "hold_transport", "seal_transport_hold"))
    code = (PROBE.replace("@SLOT@", slot)
            .replace("@SESSION@", methods)
            .replace("@WORLD@", definition(manager, "Session& world_session()"))
            .replace("@BLOCK@", definition(manager, "void on_blocking_work()\n"))
            .replace("@GET@", definition(core, "crashhandler* get_crashhandler()"))
            .replace("@SET@", definition(core, "void set_crashhandler("))
            .replace("@HOOKS@", hooks))
    with scratch("crash_hook") as work:
        unit = work / "hook.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /O2", [unit], work / "hook.exe", [session])
        for mode in ("local", "bridge", "retire"):
            subprocess.run([exe, mode], cwd=work, check=True, timeout=20)


def test_crash_paths_never_reload_the_slot_between_check_and_call():
    core = ROOT / "engine/src/xrCore"
    for path in (core / "xrDebug.cpp", core / "xrDebugNew.cpp"):
        source = path.read_text(encoding="utf-8-sig", errors="replace")
        assert not re.search(r"if\s*\(\s*(handler|(?:Debug\.)?get_crashhandler\(\))\s*\)\s*\{?\s*\1\s*\(", source)


PROBE = r"""
#include <atomic>
#include <cassert>
#include <thread>
#include <future>
#include <cstring>
#include <cstdlib>
#include "coop_link_hold.h"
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
using namespace coop;
using u32=uint32_t;
std::atomic<unsigned> sealed{}, chained{}, routeReads{};
std::promise<void> entered,releaseArm;
std::atomic<bool> pauseArm{};
struct Transport {
    link_hold::HoldWord word;
    std::atomic<unsigned> arms{};
    void hold(uint32_t ms) {
        ++arms;
        if (pauseArm) {
            entered.set_value();
            releaseArm.get_future().wait();
        }
        word.arm(ms);
    }
    void seal_hold() { ++sealed; word.seal(); }
};
struct Session {
    struct Route {
        std::atomic<Session*> target{};
        operator Session*() const { ++routeReads; return target; }
    };
    struct Impl { Route m_carrier; Transport m_tp; } impl, *m=&impl;
    void hold_connection(uint32_t);
    void seal_connection_hold();
    void hold_transport(uint32_t);
    void seal_transport_hold();
};
@SESSION@
struct Manager {
    Session m_session,m_world;
    bool m_map_server{};
    static Manager& get() { static Manager m; return m; }
    @WORLD@
};
std::promise<bool> retirement;
bool observed = false; // Only the retiring thread accesses this flag.
void observe_wait() {
    if (!observed) {
        observed = true;
        retirement.set_value(true);
    }
    std::this_thread::yield();
}
namespace coop_hang_watchdog { void blocking_work() {} } // the watchdog's excuse: lock-free, outside the hold
// Observe the diagnostic boundary without taking a real crash in the test process.
std::atomic<unsigned> flushes{};
namespace coop::spawn_commit::spawn_diagnostics {
void flush_on_crash() {
    assert(sealed.load()>0);
    ++flushes;
}
}
@HOOKS@
@BLOCK@
static_assert(std::is_same_v<decltype(g_next_crash_handler), AtomicHook>);
void previous() {
    if (chained==0) assert(flushes==1);
    ++chained;
    on_blocking_work(); // A downstream crash handler can re-enter a load hook.
}
void replacement() {}
// A handler installed after ours that keeps ours as its next, as every chaining hook does: it holds our link in the middle.
crashhandler* later_next = nullptr;
std::atomic<unsigned> later_calls{};
void later() {
    if (++later_calls > 1) std::exit(3); // reached again within one crash: the chain loops
    if (later_next) later_next();
}
int main(int,char** argv) {
    auto& m=Manager::get();
    const bool bridge=!strcmp(argv[1],"bridge");
    m.m_map_server=bridge;
    if (bridge) m.m_session.impl.m_carrier.target=&m.m_world;
    auto& selected=m.world_session().impl.m_tp;
    auto& other=(bridge ? m.m_session : m.m_world).impl.m_tp;
    // Keep the original owner-thread routing for a carried level.
    m.m_session.hold_connection(3);
    assert(selected.word.held(0) && !other.word.held(0));
    selected.word.release();
    routeReads=0;
    Debug.set_crashhandler(previous);
    set_crash_hook(true);
    set_crash_hook(true);
    const auto saved = Debug.get_crashhandler();
    if (!strcmp(argv[1],"retire")) {
        pauseArm=true;
        std::thread loader(on_blocking_work);
        entered.get_future().wait();
        set_crash_hook(false);
        saved(); // The delayed arm must lose to this seal.
        assert(flushes==1);
        auto waiting=retirement.get_future();
        auto exit=std::async(std::launch::async,[]{
            g_world_hold.retire();
            if (!observed) retirement.set_value(false);
        });
        const bool waited=waiting.get() && !g_world_hold.last.load();
        releaseArm.set_value();
        loader.join();
        exit.get();
        if (!waited) return 2;
        assert(selected.word.sealed() && g_world_hold.readers==0);
        const auto count=sealed.load();
        saved();
        on_blocking_work();
        assert(sealed==count && routeReads==0);
        assert(flushes==2);
        return 0;
    }
    on_blocking_work();
    assert(selected.word.held(0) && !other.word.held(0));
    // Simulate hard_stop clearing the carrier before the old hook detaches.
    m.m_session.impl.m_carrier.target=nullptr;
    auto arms=selected.arms.load();
    std::thread crash(saved);
    crash.join();
    assert(selected.word.sealed() && !other.word.sealed() && selected.arms==arms);
    assert(routeReads==0);
    assert(chained == 1 && sealed == 1);
    assert(flushes==1);
    set_crash_hook(false);
    assert(Debug.get_crashhandler() == previous);
    saved();
    assert(sealed == 2);
    m.m_map_server=!bridge;
    set_crash_hook(true);
    assert(other.word.sealed()); // A role change cannot revive a crashed process.
    set_crash_hook(false);
    std::thread consumer([] {
        for (unsigned i=0; i<100000; ++i) {
            if (const auto hook = Debug.get_crashhandler()) hook();
        }
    });
    for (unsigned i=0; i<100000; ++i) {
        m.m_map_server=(i%2)!=0;
        m.m_session.impl.m_carrier.target=m.m_map_server ? &m.m_world : nullptr;
        set_crash_hook(true);
        set_crash_hook(false);
    }
    consumer.join();
    assert(routeReads==0);
    // The session's end cannot unlink our link from under a later handler; the next session must not link it a second time
    // (on_crash -> later -> on_crash ...), and one crash still runs every handler once.
    set_crash_hook(true);
    later_next = Debug.get_crashhandler();
    Debug.set_crashhandler(later);
    set_crash_hook(false);
    assert(Debug.get_crashhandler() == later);
    set_crash_hook(true);
    const auto chained_before = chained.load();
    const auto flushed_before = flushes.load();
    Debug.get_crashhandler()();
    if (later_calls != 1 || chained != chained_before + 1) return 4;
    assert(flushes==flushed_before+1);
    set_crash_hook(false);
    set_crash_hook(true);
    later_calls = 0;
    Debug.get_crashhandler()();
    if (later_calls != 1 || chained != chained_before + 2) return 4;
    assert(flushes==flushed_before+2);
    set_crash_hook(true);
    Debug.set_crashhandler(replacement);
    set_crash_hook(false);
    assert(Debug.get_crashhandler() == replacement);
}
"""
