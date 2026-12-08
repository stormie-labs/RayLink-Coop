// Run the production GC task, script destructor and frame drain with an observable sound core.
#include <cstdio>
#include <future>
#include <memory>
#include <thread>
#include <vector>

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
#define RL_FRAME_SPAN(part)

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
struct
{
    int LuaGCCount = 0;
    bool LuaGCDone = false;
    bool isRendering = true;

    int LuaGC()
    {
        { CScriptSound collected_sound(LuaGCCount); }
        if (LuaGCCount == 1)
        {
            collected.set_value();
            resume_gc.get_future().wait();
        }
        return LuaGCCount == 2;
    }
} Device;
int psLua_ParallelGC_CallAmount = 25;

void after_join()
{
    // AFTER_JOIN
}

int main()
{
    // GC_TASK
    std::thread worker([] {
        LuaGC();
        CScriptSound ordinary(4); // The pool thread has finished its collector task.
    });
    const auto worker_id = worker.get_id();
    const auto main_id = std::this_thread::get_id();
    collected.get_future().wait();
    // The GC worker is parked, so reading the event logs needs no lock.
    bool worker_left_core_alone = destroys.empty() && releases.empty() && feedback_reads.empty();
    { CScriptSound ordinary(3); }
    bool main_was_immediate = destroys == std::vector<Event>{{3, main_id}};
    resume_gc.set_value();
    worker.join();

    if (!worker_left_core_alone)
    {
        std::puts("parallel GC touched the sound core or released sound data before the join");
        return 1;
    }
    std::vector<Event> expected{{3, main_id}, {4, worker_id}};
    if (!main_was_immediate || destroys != expected || releases != expected)
    {
        std::puts("ordinary finalization must be immediate, including on the reused worker");
        return 1;
    }
    after_join();
    expected.push_back({1, main_id});
    expected.push_back({2, main_id});
    if (destroys != expected || releases != expected)
    {
        std::puts("the frame drain must destroy and release both GC sounds on main in collection order");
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
