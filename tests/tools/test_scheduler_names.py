"""Run the scheduler queue code with counted diagnostic names and a controlled clock."""
import subprocess

import pytest

from native_slice import ROOT, build, definition

pytestmark = pytest.mark.native


def test_scheduler_does_not_materialize_unused_names(work):
    folder = ROOT / "engine/src/xrEngine"
    header = folder / "xrSheduler.h"
    source = folder / "xrSheduler.cpp"
    methods = (
        "internal_Register", "PushImpl(Item&&", "Push(Item&&", "PopImpl", "ProcessStep", "UpdateRT",
    )
    bodies = "\n".join(definition(source, "void CSheduler::" + name) for name in methods)
    unit = work / "scheduler.cpp"
    unit.write_text(PROBE.replace("// ITEM", definition(header, "struct Item") + ";")
                    .replace("// METHODS", bodies), encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX /wd4018", [unit], work / "scheduler.exe")
    result = subprocess.run([exe], cwd=work, capture_output=True, text=True, timeout=15, check=True)
    print(result.stdout)
    assert result.stdout.rstrip().endswith("total_updates=8548 names=0 copies=0"), result.stdout


PROBE = r"""
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <vector>
using u32 = unsigned;
using BOOL = int;
#define TRUE 1
#define FALSE 0
#define IC inline
#define VERIFY assert
#define R_ASSERT assert
#define PROF_EVENT()
#define _max std::max
#define iFloor(x) int(x)
#define clampr (std::clamp<u32>)
#define clamp(x, lo, hi) x = std::clamp(x, lo, hi)
static unsigned names, copies, updates;
static std::vector<unsigned> order;
struct shared_str {
    const char* text = "name";
    shared_str() = default;
    shared_str(const shared_str& other) : text(other.text) { ++copies; }
    shared_str& operator=(const shared_str& other) { text = other.text; ++copies; return *this; }
};
struct ISheduled {
    struct { bool b_locked = false; BOOL b_RT = FALSE; u32 t_min = 30, t_max = 1000; } shedule;
    unsigned id = 0, calls = 0, last = 0;
    bool needed = true;
    shared_str shedule_Name() const { ++names; return {}; }
    bool shedule_Needed() const { return needed; }
    float shedule_Scale() const { return 0.f; }
    void shedule_Update(u32 elapsed) {
        ++updates;
        ++calls;
        last = elapsed;
        order.push_back(id);
    }
};
template<class T> struct xr_vector : std::vector<T> {
    u32 size() const { return u32(std::vector<T>::size()); }
};
struct xrSRWLockGuard { explicit xrSRWLockGuard(int) {} ~xrSRWLockGuard() {} };
struct { u32 dwTimeGlobal, dwPrecacheFrame; } Device;
struct Level { bool schedulerFlush; };
static Level* g_pGameLevel;
namespace CPU {
constexpr int qpc_freq = 1;
static unsigned stopAfter;
int QPC() { return stopAfter && order.size() >= stopAfter ? 2 : 0; }
}
static int SchedulerBatchSize = 256, SchedulerLog;
static float psShedulerTarget, psShedulerReaction;
template<class... Args> void Msg(Args...) {}
struct CSheduler {
    // ITEM
    xr_vector<Item> Items, ItemsRT;
    int ItemsLock = 0, cycles_limit = 1, cycles_start = 0;
    bool m_bTerminating = false, m_processing_nowRT = false;
    ISheduled* m_current_step_obj = nullptr;
    Item& Top() { return Items.front(); }
    void internal_Register(ISheduled*, BOOL);
    void PushImpl(Item&&);
    void Push(Item&&);
    void PopImpl();
    void ProcessStep();
    void UpdateRT();
};
// METHODS
static void exercise(unsigned count) {
    CSheduler scheduler;
    std::vector<ISheduled> objects(count);
    Device.dwTimeGlobal = 0;
    for (unsigned i = 0; i < count; ++i) {
        objects[i].id = i + 1;
        scheduler.internal_Register(&objects[i], FALSE);
    }
    ISheduled rt;
    scheduler.internal_Register(&rt, TRUE);
    assert(rt.shedule.b_RT);
    for (unsigned frame = 1; frame <= 32; ++frame) {
        Device.dwTimeGlobal = frame * 31;
        rt.needed = frame % 2 == 0;
        scheduler.UpdateRT();
        scheduler.ProcessStep();
        assert(rt.calls == frame / 2 && (!rt.needed || rt.last == 31));
        assert(scheduler.Items.size() == count);
        for (const auto& item : scheduler.Items) {
            assert(!item.Object->shedule.b_RT && item.Object->calls == frame && item.Object->last == 31);
            assert(item.dwTimeOfLastExecute == frame * 31 && item.dwTimeForExecute == frame * 31 + 30);
        }
    }
}
// Give every initial item a distinct deadline and register out of deadline order.
// Compare only this first pass. Rescheduled items can tie, so check their times individually.
static std::vector<unsigned> first_pass(bool interrupt) {
    CSheduler scheduler;
    constexpr unsigned count = 17;
    ISheduled objects[count];
    order.clear();
    for (unsigned i = 0; i < count; ++i) {
        const unsigned id = (7 * i) % count;
        Device.dwTimeGlobal = id;
        objects[id].id = id;
        scheduler.internal_Register(&objects[id], FALSE);
    }
    Device.dwTimeGlobal = 50;
    CPU::stopAfter = interrupt ? 8 : 0;
    scheduler.ProcessStep();
    if (interrupt) {
        assert(order.size() == 8 && scheduler.Items.size() == count);
        for (const auto& item : scheduler.Items) {
            const unsigned id = item.Object->id;
            const bool ran = id < 8;
            assert(item.Object->calls == (ran ? 1u : 0u));
            assert(item.dwTimeOfLastExecute == (ran ? 50u : id));
            assert(item.dwTimeForExecute == (ran ? 80u : id));
        }
        CPU::stopAfter = 0;
        Device.dwTimeGlobal = 55;
        scheduler.ProcessStep();
    }
    assert(order.size() == count && scheduler.Items.size() == count);
    for (unsigned id = 0; id < count; ++id) {
        const unsigned when = interrupt && id >= 8 ? 55u : 50u;
        assert(order[id] == id);
        assert(objects[id].calls == 1 && objects[id].last == when - id);
    }
    const auto first = order;
    Device.dwTimeGlobal = 80;
    scheduler.ProcessStep();
    assert(order.size() == count); // deadlines equal to now are not due yet
    Device.dwTimeGlobal = 81;
    scheduler.ProcessStep();
    assert(order.size() == count + (interrupt ? 8u : count));
    Device.dwTimeGlobal = 86;
    scheduler.ProcessStep();
    assert(order.size() == 2 * count && scheduler.Items.size() == count);
    for (const auto& object : objects)
        assert(object.calls == 2 && object.last == 31);
    return first;
}

int main() {
    exercise(8);   // push_heap
    exercise(256); // make_heap
    assert(updates == 8480);
    std::printf("steady updates=%u names=%u copies=%u\n", updates, names, copies);
    const auto control = first_pass(false);
    const auto resumed = first_pass(true);
    assert(control == resumed && updates == 8548);
    std::printf("bytes=%zu total_updates=%u names=%u copies=%u\n",
        sizeof(CSheduler::Item), updates, names, copies);
}
"""
