// Run the production collector task, script finalizers and the frame drain over observable engine sides of the objects.
// The lights and glows hold their engine side by the engine's own reference (resptr_base, resptr_core, resptrcode_light and
// resptrcode_glow are cut from xrCore and xrEngine). The case to run is the first argument; the exit code is 0 when it holds.
#include <atomic>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <future>
#include <memory>
#include <mutex>
#include <new>
#include <string>
#include <thread>
#include <utility>
#include <vector>

using u32 = uint32_t;
using xr_atomic_u32 = std::atomic<u32>;
#define ICF inline
#define ENGINE_API
#define PROF_EVENT(name)
#define RL_LUA_STEP(call) (call)
#define RL_FRAME_SPAN(part)
#define THROW3(expr, msg, file) do { if (!(expr)) (void)(file); } while (false)

template <class T>
void xr_delete(T*& p)
{
    delete p;
    p = nullptr;
}

// Every allocation of the process, counted per thread, and the bytes alive.
thread_local size_t allocations = 0;
std::atomic<long long> live_bytes{0};

void* operator new(size_t size)
{
    ++allocations;
    live_bytes += static_cast<long long>(size);
    auto* block = static_cast<size_t*>(std::malloc(size + 16));
    if (!block)
        throw std::bad_alloc();
    *block = size;
    return reinterpret_cast<char*>(block) + 16;
}

void operator delete(void* p) noexcept
{
    if (!p)
        return;
    auto* block = reinterpret_cast<size_t*>(static_cast<char*>(p) - 16);
    live_bytes -= static_cast<long long>(*block);
    std::free(block);
}

void operator delete(void* p, size_t) noexcept
{
    operator delete(p);
}

std::mutex lines_lock;
std::vector<std::string> lines;
int finished = 0;
std::vector<int> finished_at_message;

void Msg(const char* format, ...)
{
    char line[512];
    va_list args;
    va_start(args, format);
    std::vsnprintf(line, sizeof(line), format, args);
    va_end(args);
    std::lock_guard<std::mutex> guard(lines_lock);
    lines.push_back(line);
    finished_at_message.push_back(finished);
}

// The real book of Lua entries; enter and leave note the thread that came.
#include "coop/coop_vm_entry.h"

struct Entry
{
    coop::vm_entry::Kind kind;
    std::thread::id thread;
};
std::mutex entries_lock;
std::vector<Entry> entries;

namespace coop
{
namespace vm_entry
{
Book g_book;

Token enter(Kind kind)
{
    std::lock_guard<std::mutex> guard(entries_lock);
    entries.push_back({kind, std::this_thread::get_id()});
    const uint32_t thread = uint32_t(std::hash<std::thread::id>()(std::this_thread::get_id()));
    return g_book.enter(thread, kind, false).token;
}

void leave(Token token)
{
    std::lock_guard<std::mutex> guard(entries_lock);
    g_book.leave(token);
}
} // namespace vm_entry
} // namespace coop

struct Event
{
    std::string what;
    int id;
    std::thread::id thread;

    bool operator==(const Event& rhs) const { return what == rhs.what && id == rhs.id && thread == rhs.thread; }
};
std::mutex events_lock;
std::vector<Event> events;

void note(const char* what, int id)
{
    std::lock_guard<std::mutex> guard(events_lock);
    events.push_back({what, id, std::this_thread::get_id()});
}

// The sound core as script_sound_deferred.cpp sees it.
struct SoundData
{
    explicit SoundData(int id) : id(id) {}
    int id;
    ~SoundData() { note("sound released", id); }
};
struct ref_sound
{
    std::shared_ptr<SoundData> _p;
    SoundData* _handle() const { return _p.get(); }
    bool _feedback() const { return false; }
    void destroy()
    {
        note("sound destroyed", _p ? _p->id : -1);
        _p.reset();
    }
};

#if __has_include("script_sound_deferred.cpp")
#include "script_sound_deferred.cpp"
#endif

// An intrusive pointer as xrCore's: a move takes the reference over, a copy adds one, the last release deletes.
template <class T>
class intrusive_ptr
{
public:
    intrusive_ptr() = default;
    intrusive_ptr(T* p) : m_p(p) { add(); }
    intrusive_ptr(const intrusive_ptr& rhs) : m_p(rhs.m_p) { add(); }
    intrusive_ptr(intrusive_ptr&& rhs) noexcept : m_p(rhs.m_p) { rhs.m_p = nullptr; }
    ~intrusive_ptr() { release(); }
    intrusive_ptr& operator=(T* p)
    {
        intrusive_ptr(p).swap(*this);
        return *this;
    }
    intrusive_ptr& operator=(const intrusive_ptr& rhs)
    {
        intrusive_ptr(rhs).swap(*this);
        return *this;
    }
    intrusive_ptr& operator=(intrusive_ptr&& rhs) noexcept
    {
        intrusive_ptr(std::move(rhs)).swap(*this);
        return *this;
    }
    T* operator->() const { return m_p; }
    explicit operator bool() const { return m_p != nullptr; }
    void swap(intrusive_ptr& rhs) noexcept { std::swap(m_p, rhs.m_p); }

private:
    void add()
    {
        if (m_p)
            ++m_p->refs;
    }
    void release()
    {
        if (m_p && --m_p->refs == 0)
            delete m_p;
        m_p = nullptr;
    }
    T* m_p = nullptr;
};

// A particle instance: its spatial entry goes at PSI_destroy, its render data at the last release.
struct CParticlesObject
{
    explicit CParticlesObject(int id) : id(id) {}
    virtual ~CParticlesObject() { note("particles deleted", id); }
    void PSI_destroy() { note("PSI_destroy", id); }
    int id;
    std::atomic<int> refs{0};
};

struct CScriptParticlesCustom : CParticlesObject
{
    using CParticlesObject::CParticlesObject;
    void remove_owner() { note("remove_owner", id); }
};

struct CScriptParticles
{
    explicit CScriptParticles(int id) : m_particles(new CScriptParticlesCustom(id)) {}
    virtual ~CScriptParticles();
    intrusive_ptr<CScriptParticlesCustom> m_particles;
};

// SCRIPT_PARTICLES_DESTRUCTOR

struct CScriptParticleAction
{
    explicit CScriptParticleAction(int id) : m_tpParticleSystem(new CParticlesObject(id)) {}
    virtual ~CScriptParticleAction();
    intrusive_ptr<CParticlesObject> m_tpParticleSystem;
};

// PARTICLE_ACTION_DESTRUCTOR

// The engine's references of lights and glows, as xrCore and xrEngine define them.
// RESPTR_BASE
// RESPTR_CORE

// A render light as light::destroy(true) treats it: it goes into the renderer's queue of lights to delete, which owns its last
// reference; a glow is deleted with its last reference.
struct IRender_Light
{
    explicit IRender_Light(int id) : id(id) {}
    virtual ~IRender_Light() { note("light deleted", id); }
    virtual void destroy(bool deffered = true)
    {
        note(deffered ? "light queued for the renderer" : "light deleted at once", id);
    }
    int id;
    xr_atomic_u32 dwReference{0};
};
struct IRender_Glow
{
    explicit IRender_Glow(int id) : id(id) {}
    virtual ~IRender_Glow() { note("glow deleted", id); }
    int id;
    xr_atomic_u32 dwReference{0};
};

// RESPTRCODE_LIGHT
// RESPTRCODE_GLOW

std::vector<IRender_Light*> lights; // every light made, for its count after the finalizer

struct ScriptLight
{
    explicit ScriptLight(int id)
    {
        lights.push_back(new IRender_Light(id));
        m_light = lights.back();
    }
    virtual ~ScriptLight();
    ref_light m_light;
};

// SCRIPT_LIGHT_DESTRUCTOR

struct ScriptGlow
{
    explicit ScriptGlow(int id) { m_glow = new IRender_Glow(id); }
    virtual ~ScriptGlow();
    ref_glow m_glow;
};

// SCRIPT_GLOW_DESTRUCTOR

struct TestDevice
{
    std::atomic<bool> isRendering{false};
    int LuaGCCount = 0;
    bool LuaGCDone = false;
    std::function<void()> collect; // what this step of the collector finalizes

    int LuaGC()
    {
        collect();
        return 1;
    }
} Device;
int psLua_ParallelGC_CallAmount = 25;

// The collector's task on its own worker, as GameThread queues it; returns the worker's id once it has finished.
std::thread::id run_collector(size_t* worker_allocations = nullptr)
{
    // GC_TASK
    Device.LuaGCCount = 0;
    Device.LuaGCDone = false;
    std::thread::id worker_id;
    std::thread worker([&worker_id, worker_allocations] {
        worker_id = std::this_thread::get_id();
        const size_t before = allocations;
        LuaGC();
        if (worker_allocations)
            *worker_allocations = allocations - before;
    });
    worker.join();
    return worker_id;
}

int fail(const char* why)
{
    std::puts(why);
    std::lock_guard<std::mutex> guard(events_lock);
    for (const Event& e : events)
        std::printf("  %s %d on %s\n", e.what.c_str(), e.id, e.thread == std::this_thread::get_id() ? "main" : "worker");
    return 1;
}

std::vector<Event> on_main(std::initializer_list<std::pair<const char*, int>> list)
{
    std::vector<Event> out;
    for (const auto& item : list)
        out.push_back({item.first, item.second, std::this_thread::get_id()});
    return out;
}

// The collector's step finalizes `collected`; the worker may do only what `on_worker` says, the main thread's own finalizer
// runs at once, and the drain does the rest on the main thread in the order of collection, once.
int exercise(std::function<void()> collected, std::vector<std::pair<const char*, int>> on_worker,
    std::function<void()> ordinary, std::initializer_list<std::pair<const char*, int>> at_once,
    std::initializer_list<std::pair<const char*, int>> drained)
{
    events.clear();
    entries.clear();
    Device.collect = std::move(collected);
    const std::thread::id worker = run_collector();
    std::vector<Event> expected;
    for (const auto& item : on_worker)
        expected.push_back({item.first, item.second, worker});
    if (events != expected)
        return fail("the collector's worker touched the engine side of a finalized object");
    ordinary();
    for (const Event& e : on_main(at_once))
        expected.push_back(e);
    if (events != expected)
        return fail("a finalizer outside the collector must release the engine side at once");
    script_sound_deferred::drain();
    for (const Event& e : on_main(drained))
        expected.push_back(e);
    if (events != expected)
        return fail("the drain must release what the collector left, on the main thread, in the order of collection");
    script_sound_deferred::drain();
    if (events != expected)
        return fail("a second drain must find the list empty");
    return 0;
}

// The lights' counts after their finalizers: each keeps the one reference the renderer's queue deletes it by, as in stock.
int lights_left_to_the_renderer()
{
    for (IRender_Light* light : lights)
        if (light->dwReference.load() != 1)
        {
            std::printf("light %d keeps %u references, not the renderer's one\n", light->id, light->dwReference.load());
            return 1;
        }
    return 0;
}

// One collector step finalizes `count` particles; returns how many the drain destroyed, -1 if out of their order.
int frame_of(int count)
{
    events.clear();
    Device.collect = [count] {
        for (int id = 0; id < count; ++id)
        {
            CScriptParticles p(id);
        }
    };
    run_collector();
    script_sound_deferred::drain();
    int destroyed = 0;
    bool in_order = true;
    for (const Event& e : events)
        if (e.what == "PSI_destroy")
            in_order = in_order && e.id == destroyed++;
    std::vector<Event>().swap(events); // the fixture's own notes keep no room past the frame
    return in_order ? destroyed : -1;
}

// Steps finalizing `count` particles made beforehand; returns the allocations of the collector's worker in them.
size_t loaded_frames(int count, int frames)
{
    size_t on_worker = 0;
    for (int frame = 0; frame < frames; ++frame)
    {
        std::vector<CScriptParticles*> made;
        for (int id = 0; id < count; ++id)
            made.push_back(new CScriptParticles(id));
        events.clear();
        Device.collect = [&made] {
            for (CScriptParticles* p : made)
                delete p;
        };
        size_t step = 0;
        run_collector(&step);
        on_worker += step;
        script_sound_deferred::drain();
    }
    return on_worker;
}

int main(int argc, char** argv)
{
    const char* c = argc > 1 ? argv[1] : "";
    coop::vm_entry::g_book.set_on(true);
    if (!std::strcmp(c, "particles"))
        return exercise([] { for (int id = 1; id <= 3; ++id) { CScriptParticles p(id); } },
            {{"remove_owner", 1}, {"remove_owner", 2}, {"remove_owner", 3}},
            [] { CScriptParticles p(-1); },
            {{"remove_owner", -1}, {"PSI_destroy", -1}, {"particles deleted", -1}},
            {{"PSI_destroy", 1}, {"particles deleted", 1}, {"PSI_destroy", 2}, {"particles deleted", 2},
                {"PSI_destroy", 3}, {"particles deleted", 3}});
    if (!std::strcmp(c, "particle_action"))
        return exercise([] { for (int id = 4; id <= 5; ++id) { CScriptParticleAction a(id); } }, {},
            [] { CScriptParticleAction a(-4); },
            {{"particles deleted", -4}},
            {{"particles deleted", 4}, {"particles deleted", 5}});
    if (!std::strcmp(c, "light"))
    {
        const int result = exercise([] { for (int id = 6; id <= 7; ++id) { ScriptLight l(id); } }, {},
            [] { ScriptLight l(-6); },
            {{"light queued for the renderer", -6}},
            {{"light queued for the renderer", 6}, {"light queued for the renderer", 7}});
        return result ? result : lights_left_to_the_renderer();
    }
    if (!std::strcmp(c, "glow"))
        return exercise([] { ScriptGlow g(8); }, {},
            [] { ScriptGlow g(-8); },
            {{"glow deleted", -8}},
            {{"glow deleted", 8}});
    if (!std::strcmp(c, "one_queue_in_order"))
    {
        const int result = exercise(
            [] {
                { ScriptLight l(10); }
                { CScriptParticles p(11); }
                {
                    ref_sound s;
                    s._p = std::make_shared<SoundData>(12);
                    script_sound_deferred::destroy(s);
                }
                { CScriptParticleAction a(13); }
                { ScriptGlow g(14); }
            },
            {{"remove_owner", 11}},
            [] {},
            {},
            {{"light queued for the renderer", 10}, {"PSI_destroy", 11}, {"particles deleted", 11},
                {"sound destroyed", 12}, {"sound released", 12}, {"particles deleted", 13}, {"glow deleted", 14}});
        return result ? result : lights_left_to_the_renderer();
    }
    if (!std::strcmp(c, "collector_enters_the_state"))
    {
        entries.clear();
        Device.collect = [] {};
        const std::thread::id worker = run_collector();
        if (entries.size() != 1 || entries[0].kind != coop::vm_entry::Kind::ParallelGc || entries[0].thread != worker)
        {
            std::puts("the collector's task must enter the Lua state once, as a step of the parallel collector");
            return 1;
        }
        if (coop::vm_entry::g_book.holders() != 0)
        {
            std::puts("the collector's task must leave the Lua state when it ends");
            return 1;
        }
        return 0;
    }
    if (!std::strcmp(c, "host_drain") || !std::strcmp(c, "map_drain_after_reset"))
    {
        const int count = int(script_sound_deferred::kSoftBound) + 1;
        if (!std::strcmp(c, "map_drain_after_reset"))
        {
            if (frame_of(2 * count) != 2 * count)
                return fail("map drain lost an action");
            script_sound_deferred::reset_diagnostics();
            finished_at_message.clear();
        }
        Device.collect = [count] {
            for (int i = 0; i < count; ++i)
                script_sound_deferred::defer([] { ++finished; });
        };
        run_collector();
        script_sound_deferred::drain();
        if (finished != count || finished_at_message != std::vector<int>{count})
            return fail("the drain confirmed completion before the last action ran");
        return 0;
    }
    if (!std::strcmp(c, "past_the_bound_all_are_kept_and_named"))
    {
        const int bound = int(script_sound_deferred::kSoftBound);
        if (frame_of(bound) != bound || !lines.empty())
            return std::puts("a frame at the bound runs all and says nothing"), 1;
        if (frame_of(bound + 1) != bound + 1 || lines.size() != 1 || !std::strstr(lines[0].c_str(), "1025 finalizers"))
            return std::puts("a frame past the bound runs all and says so once"), 1;
        if (frame_of(bound + 1) != bound + 1 || frame_of(2 * bound + 2) != 2 * bound + 2 || lines.size() != 1)
            return std::puts("the same count again, or up to double it, adds no line"), 1;
        if (frame_of(2 * bound + 3) != 2 * bound + 3 || lines.size() != 2 || !std::strstr(lines[1].c_str(), "peak 2051"))
            return std::puts("a frame past double the count named last says so with the peak"), 1;
        if (frame_of(20000) != 20000 || lines.size() != 3)
            return std::puts("a crowded frame keeps every finalizer and runs them in the order they came"), 1;
        return 0;
    }
    if (!std::strcmp(c, "a_session_reset_names_crowded_frames_anew"))
    {
        const int bound = int(script_sound_deferred::kSoftBound);
        if (frame_of(4 * bound) != 4 * bound || lines.size() != 1)
            return std::puts("a crowded frame is named"), 1;
        if (frame_of(bound + 1) != bound + 1 || lines.size() != 1)
            return std::puts("a smaller crowded frame of the same session is not named again"), 1;
        script_sound_deferred::reset_diagnostics();
        if (frame_of(bound + 1) != bound + 1 || lines.size() != 2 || !std::strstr(lines[1].c_str(), "peak 1025"))
            return std::puts("after the session's reset a crowded frame is named again, with this session's peak"), 1;
        return 0;
    }
    if (!std::strcmp(c, "a_crowded_frame_gives_its_room_back"))
    {
        coop::vm_entry::g_book.set_on(false);
        frame_of(4); // the lists' room and the drain's own
        frame_of(4);
        const long long before = live_bytes.load();
        frame_of(20000);
        frame_of(4);
        frame_of(4);
        const long long kept = live_bytes.load() - before;
        if (kept > 4096)
        {
            std::printf("%lld bytes stay after a frame of 20000 finalizers\n", kept);
            return 1;
        }
        return 0;
    }
    if (!std::strcmp(c, "repeated_crowded_frames_on_the_collector"))
    {
        coop::vm_entry::g_book.set_on(false);
        const int bound = int(script_sound_deferred::kSoftBound);
        events.reserve(16 * bound);
        loaded_frames(4, 2);
        for (int count : {bound + 1, 2 * bound})
        {
            loaded_frames(count, 2);
            const size_t growth = loaded_frames(count, 10);
            const size_t after = loaded_frames(bound, 10);
            std::printf("%d actions: %zu worker allocations in 10 frames, %zu in the next 10 at the bound\n",
                count, growth, after);
            // The soft bound is a retention policy. Limit repeated growth, and require a clean return to the bound.
            const size_t budget = count == bound + 1 ? 10 : 20;
            if (growth > budget || after)
                return 1;
        }
        return 0;
    }
    if (!std::strcmp(c, "loaded_frames_within_the_bound_allocate_nothing_on_the_collector"))
    {
        coop::vm_entry::g_book.set_on(false);
        events.reserve(4096); // the fixture's own notes take no room on the worker
        loaded_frames(4, 2); // the lists take their room
        const size_t at_300 = loaded_frames(300, 5);
        const size_t at_900 = loaded_frames(900, 5);
        if (at_300 || at_900)
        {
            std::printf("the collector's worker allocated %zu times in 5 frames of 300 and %zu in 5 of 900\n", at_300,
                at_900);
            return 1;
        }
        return 0;
    }
    if (!std::strcmp(c, "a_finalizer_on_the_collector_allocates_nothing"))
    {
        coop::vm_entry::g_book.set_on(false);
        events.reserve(1000); // the fixture's own notes take no room on the worker
        // Each object is made before the step, so the step itself only finalizes.
        auto step = [](size_t* worker_allocations) {
            auto* particles = new CScriptParticles(1);
            auto* action = new CScriptParticleAction(2);
            auto* light = new ScriptLight(3);
            auto* glow = new ScriptGlow(4);
            auto* sound = new ref_sound;
            sound->_p = std::make_shared<SoundData>(5);
            Device.collect = [&] {
                delete particles;
                delete action;
                delete light;
                delete glow;
                script_sound_deferred::destroy(*sound);
            };
            run_collector(worker_allocations);
            script_sound_deferred::drain();
            delete sound;
        };
        step(nullptr); // the lists take their room
        step(nullptr);
        size_t on_worker = 0;
        step(&on_worker);
        if (on_worker != 0)
        {
            std::printf("the collector's worker allocated %zu times to defer five finalizers\n", on_worker);
            return 1;
        }
        return 0;
    }
    if (!std::strcmp(c, "an_empty_drain_takes_no_lock"))
    {
        std::promise<void> held, done;
        std::thread holder([&] {
            std::lock_guard<std::mutex> lock(script_sound_deferred::pending_mutex);
            held.set_value();
            done.get_future().wait();
        });
        held.get_future().wait();
        script_sound_deferred::drain(); // waits for the holder for ever if it takes the lock
        done.set_value();
        holder.join();
        return 0;
    }
    std::printf("unknown case %s\n", c);
    return 2;
}
