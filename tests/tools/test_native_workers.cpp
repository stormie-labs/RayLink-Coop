#define NOMINMAX
#include <windows.h>
#include <intrin.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <thread>
#include <vector>

#define CHECK(test) do { if (!(test)) { std::fprintf(stderr, "failed at %d: %s\n", __LINE__, #test); std::exit(1); } } while (0)

struct _processor_info;
using u32 = unsigned;
struct vertRender { LONG hits; unsigned result; };
struct vertBoned4W { unsigned value; };
struct CBoneInstance { unsigned offset; };
using xrSkin4W = void __stdcall(vertRender*, vertBoned4W*, u32, CBoneInstance*);

static int failEvent = -1;
static HANDLE startEvent(LPSECURITY_ATTRIBUTES security, BOOL manual, BOOL initial, LPCSTR name)
{
    if (failEvent >= 0 && failEvent-- == 0) return nullptr;
    return CreateEventA(security, manual, initial, name);
}

static int failThread = -1;
static HANDLE startThread(LPSECURITY_ATTRIBUTES security, SIZE_T stack, LPTHREAD_START_ROUTINE proc,
                          LPVOID arg, DWORD flags, LPDWORD id)
{
    if (failThread >= 0 && failThread-- == 0) return nullptr;
    return CreateThread(security, stack, proc, arg, flags, id);
}

#undef CreateEvent
#define CreateEvent startEvent
#define CreateThread startThread
#include "ttapi.cpp"
#undef CreateThread
#undef CreateEvent
#include "xrSkin2W_thread.cpp"

static void __stdcall transform(vertRender* dst, vertBoned4W* src, u32 count, CBoneInstance* bone)
{
    for (unsigned i = 0; i < count; ++i)
    {
        CHECK(InterlockedIncrement(&dst[i].hits) == 1);
        dst[i].result = src[i].value + bone->offset;
    }
}
xrSkin4W* skin4W_func = transform;

struct Task { DWORD thread; LONG hits; DWORD delay; };
static void run(void* arg)
{
    auto& task = *static_cast<Task*>(arg);
    CHECK(InterlockedIncrement(&task.hits) == 1);
    if (task.delay) Sleep(task.delay);
    task.thread = GetCurrentThreadId();
}

static void batch(unsigned count, DWORD delay = 0)
{
    std::vector<Task> tasks(count);
    tasks.front().delay = delay;
    for (Task& task : tasks) ttapi_AddWorker(run, &task);
    ttapi_RunAllWorkers();
    for (unsigned i = 0; i < count; ++i)
    {
        CHECK(tasks[i].hits == 1 && tasks[i].thread != 0);
        CHECK((tasks[i].thread == GetCurrentThreadId()) == (i == count - 1));
    }
}

static void batches(unsigned count)
{
    for (unsigned pass = 0; pass < 5000; ++pass)
    {
        batch(1 + pass % count);
        const unsigned size = 64 * count - 1 + pass % 13;
        std::vector<vertRender> dst(size);
        std::vector<vertBoned4W> src(size);
        for (unsigned i = 0; i < size; ++i) src[i].value = i;
        CBoneInstance bone{pass};
        xrSkin4W_thread(dst.data(), src.data(), size, &bone);
        for (unsigned i = 0; i < size; ++i)
            CHECK(dst[i].hits == 1 && dst[i].result == i + pass);
    }
}

static double cpuMs()
{
    FILETIME created, exited, kernel, user;
    CHECK(GetProcessTimes(GetCurrentProcess(), &created, &exited, &kernel, &user));
    auto ticks = [](FILETIME t) { return (ULONGLONG(t.dwHighDateTime) << 32) | t.dwLowDateTime; };
    return (ticks(kernel) + ticks(user)) / 10000.0;
}

static void waits(unsigned count)
{
    using Clock = std::chrono::steady_clock;
    auto elapsed = [](Clock::time_point start) {
        return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
    };
    std::vector<double> wake;
    batch(count);
    double cpu = cpuMs();
    for (int i = 0; i < 7; ++i)
    {
        Sleep(20);
        auto start = Clock::now();
        batch(count);
        wake.push_back(elapsed(start));
    }
    std::sort(wake.begin(), wake.end());
    std::printf("idle dispatch median %.3f ms, max %.3f ms, seven samples CPU %.3f ms\n",
                wake[3], wake.back(), cpuMs() - cpu);
    cpu = cpuMs();
    auto start = Clock::now();
    batch(count, 200);
    const double wall = elapsed(start), busy = cpuMs() - cpu;
    std::printf("delayed helper wall %.3f ms, process CPU %.3f ms\n", wall, busy);
    CHECK(wake[3] < 50);
    CHECK(busy < wall / 2);
}

static DWORD handles()
{
    DWORD count;
    CHECK(GetProcessHandleCount(GetCurrentProcess(), &count));
    return count;
}

static void lifetime(unsigned count)
{
    batch(count);
    ttapi_Done();
    const DWORD before = handles();
    // Fail the join event and each individual wake event, including after
    // helpers have begun waiting. No incomplete pool may become visible.
    for (unsigned i = 0; i < count; ++i)
    {
        failEvent = int(i);
        CHECK(ttapi_Init(nullptr) == 0 && ttapi_GetWorkersCount() == 0);
        CHECK(ttapi_Init(nullptr) == count);
        batch(count);
        ttapi_Done();
    }
    for (int i = 0; i < 25; ++i)
    {
        failThread = count > 2 ? 1 : 0;
        CHECK(ttapi_Init(nullptr) == 0);
        CHECK(ttapi_GetWorkersCount() == 0);
        CHECK(ttapi_Init(nullptr) == count);
        batch(count);
        ttapi_Done();
        ttapi_Done();
        CHECK(ttapi_GetWorkersCount() == 0);
    }
    CHECK(handles() == before);
}

int main(int argc, char** argv)
{
    CHECK(argc == 4);
    unsigned hardware = std::thread::hardware_concurrency();
    unsigned count = std::min(hardware ? hardware : 4u, unsigned(std::atoi(argv[3])));
    CHECK(ttapi_Init(nullptr) == count && ttapi_Init(nullptr) == count);
    if (!std::strcmp(argv[1], "batches")) batches(count);
    else if (!std::strcmp(argv[1], "wait")) { CHECK(count > 1); waits(count); }
    else if (!std::strcmp(argv[1], "lifetime")) { CHECK(count > 1); lifetime(count); }
    else return 2;
    ttapi_Done();
    CHECK(ttapi_GetWorkersCount() == 0);
}
