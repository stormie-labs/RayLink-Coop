// Run the production GC task, script destructor and frame drain with an observable sound core.
#include <cassert>
#include <cstdio>
#include <future>
#include <memory>
#include <thread>
#include <type_traits>
#include <vector>

// DEVICE_INCLUDES

struct Event
{
    int sound;
    std::thread::id thread;

    bool operator==(const Event& rhs) const { return sound == rhs.sound && thread == rhs.thread; }
};

std::vector<Event> destroys, releases, feedback_reads;
struct SoundData
{
    explicit SoundData(int id) : id(id) {}
    int id;
    const char* file_name() const { return "test sound"; }
    ~SoundData() { releases.push_back({id, std::this_thread::get_id()}); }
};

struct ref_sound
{
    std::shared_ptr<SoundData> _p;
    SoundData* _handle() const { return _p.get(); }
    bool _feedback() const
    {
        feedback_reads.push_back({_p->id, std::this_thread::get_id()});
        return true;
    }
    void destroy()
    {
        destroys.push_back({_p ? _p->id : -1, std::this_thread::get_id()});
        _p.reset();
    }
};

#define THROW3(expr, msg, file) do { if (!(expr)) (void)(file); } while (false)
#define PROF_EVENT(name)
#define RL_LUA_STEP(call) (call)
#define RL_FRAME_SPAN(part)

using u32 = unsigned int;
void Msg(const char*, ...) {}

// The counter of Lua entries stays off here: the collector's steps book nothing.
#include "coop/coop_vm_entry.h"
namespace coop
{
namespace vm_entry
{
Book g_book;
Token enter(Kind) { return kUntracked; }
void leave(Token) {}
} // namespace vm_entry
} // namespace coop

#if __has_include("script_sound_deferred.cpp")
#include "script_sound_deferred.cpp"
#endif

struct CScriptSound
{
    ref_sound m_sound;
    explicit CScriptSound(int id) { m_sound._p = std::make_shared<SoundData>(id); }
    ~CScriptSound();
};

// SCRIPT_DESTRUCTOR

std::promise<void> collected, resume_gc;
struct TestDevice
{
    // DEVICE_FIELDS
    int LuaGCCount = 0;
    bool LuaGCDone = false;
    int finishAt = 0;

    int LuaGC()
    {
        { CScriptSound collected_sound(LuaGCCount); }
        if (LuaGCCount == 1)
        {
            collected.set_value();
            resume_gc.get_future().wait();
        }
        return LuaGCCount == finishAt ? 1 : 0;
    }
} Device;
using StopFlag = decltype(Device.isRendering);
static_assert(std::is_same_v<StopFlag, std::atomic<bool>>, "the render and GC threads share this flag");
static_assert(sizeof(StopFlag) == sizeof(bool) && alignof(StopFlag) == alignof(bool));
static_assert(std::atomic<bool>::is_always_lock_free);
// GC_LIMIT

void begin_frame()
{
    // BEGIN_FRAME
}

void end_frame()
{
    // END_FRAME
}

void after_join()
{
    // AFTER_JOIN
}

enum class Stop { BeforeTask, DuringFirstStep, AfterTask };

int exercise(Stop stop, int limit, int finishAt, int steps, bool done)
{
    // GC_TASK
    destroys.clear();
    releases.clear();
    feedback_reads.clear();
    collected = {};
    resume_gc = {};
    psLua_ParallelGC_CallAmount = limit;
    Device.finishAt = finishAt;
    begin_frame();
    assert(Device.isRendering && !Device.LuaGCDone && Device.LuaGCCount == 0);
    if (stop == Stop::BeforeTask) end_frame();
    std::promise<void> finished;
    std::thread worker([&finished] {
        LuaGC();
        finished.set_value();
        CScriptSound ordinary(-4); // The pool thread has finished its collector task.
    });
    const auto worker_id = worker.get_id();
    const auto main_id = std::this_thread::get_id();
    collected.get_future().wait();
    // The GC worker is parked, so reading the event logs needs no lock.
    bool worker_left_core_alone = destroys.empty() && releases.empty() && feedback_reads.empty();
    { CScriptSound ordinary(-3); }
    bool main_was_immediate = destroys == std::vector<Event>{{-3, main_id}};
    if (stop == Stop::DuringFirstStep) end_frame();
    resume_gc.set_value();
    if (stop == Stop::AfterTask)
    {
        finished.get_future().wait();
        end_frame();
    }
    worker.join();
    assert(!Device.isRendering && Device.LuaGCCount == steps && Device.LuaGCDone == done);

    if (!worker_left_core_alone)
    {
        std::puts("parallel GC touched the sound core or released sound data before the join");
        return 1;
    }
    std::vector<Event> expected{{-3, main_id}, {-4, worker_id}};
    if (!main_was_immediate || destroys != expected || releases != expected)
    {
        std::puts("ordinary finalization must be immediate, including on the reused worker");
        return 1;
    }
    after_join();
    for (int step = 1; step <= steps; ++step) expected.push_back({step, main_id});
    if (destroys != expected || releases != expected)
    {
        std::puts("the frame drain must destroy and release all GC sounds on main in collection order");
        return 1;
    }
    after_join();
#ifdef DEBUG
    if (feedback_reads != expected)
    {
        std::puts("check playing sounds on the destroying thread");
        return 1;
    }
#endif
    return destroys == expected && releases == expected ? 0 : 1;
}

int main()
{
    // Default initialization must also work outside zero-filled static storage.
    constexpr TestDevice initial;
    assert(!initial.isRendering && !Device.isRendering);
    TestDevice fresh;
    fresh.frame_work.add(7);
    fresh.frame_work.add(3);
    const TestDevice::FrameWork saved = fresh.frame_work;
    fresh.frame_work = TestDevice::FrameWork();
    assert(saved.frames == 2 && saved.total_ms == 10 && saved.worst_ms == 7);
    assert(!fresh.frame_work.frames && !fresh.frame_work.total_ms && !fresh.frame_work.worst_ms);
    assert(psLua_ParallelGC_CallAmount == 25);
    if (exercise(Stop::BeforeTask, 25, 0, 1, false)) return 1;
    if (exercise(Stop::DuringFirstStep, 25, 0, 1, false)) return 2;
    if (exercise(Stop::DuringFirstStep, 25, 1, 1, true)) return 3;
    if (exercise(Stop::AfterTask, 25, 2, 2, true)) return 4;
    if (exercise(Stop::AfterTask, 25, 0, 25, false)) return 5;
    if (exercise(Stop::AfterTask, 3, 0, 3, false)) return 6;
    if (exercise(Stop::AfterTask, 3, 3, 3, true)) return 7;
    return exercise(Stop::AfterTask, 0, 0, 1, false);
}
