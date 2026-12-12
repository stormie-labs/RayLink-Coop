"""Check the client deadline and keep the map server on its own tick budget."""
import subprocess

from native_slice import ROOT, build, definition


ENGINE = ROOT / "engine/src/xrEngine"


def test_client_wait_releases_cpu_and_rebases_on_actual_finish(work):
    source = work / "limit.cpp"
    source.write_text(r"""
#include <windows.h>
#include "frame_limiter.h"
#include <cassert>
#include <limits>
using namespace std::chrono;
struct Clock {
    using duration = nanoseconds;
    using time_point = std::chrono::time_point<Clock>;
    static inline time_point time{};
    static time_point now() { time += 1us; return time; }
};
int main() {
    using frame_limiter::effective_cap;
    float cached = 0;
    int calls = 0;
    auto display = [&] { ++calls; return 1.f / 60; };
    assert(frame_limiter::target_period(120, false, cached, display) == 1.f / 120 && !calls);
    assert(frame_limiter::target_period(0, true, cached, display) == 1.f / 60 && calls == 1);
    assert(frame_limiter::target_period(30, true, cached, display) == 1.f / 30 && calls == 1);
    static_assert(effective_cap(true, 0, 60) == 0);
    static_assert(effective_cap(true, 144, 60) == 144);
    static_assert(effective_cap(false, 144, 60) == 60);
    static_assert(effective_cap(false, 30, 60) == 30);
    static_assert(effective_cap(false, 0, 60) == 60);
    static_assert(effective_cap(false, 144, 0) == 144);
    static_assert(effective_cap(false, 0, 0) == 0);
    Clock::time_point last{};
    int sleeps = 0;
    auto sleep = [&](nanoseconds delay) {
        ++sleeps;
        assert(delay > 10ms && delay < 17ms);
        Clock::time += delay;
    };
    frame_limiter::wait<Clock>(last, 1.f / 60, sleep);
    assert(sleeps == 1 && last >= Clock::time_point{} + 16666667ns);
    Clock::time += 4s; // resumed after a long frame or uncapped play
    frame_limiter::wait<Clock>(last, 1.f / 60, sleep);
    assert(sleeps == 1 && last == Clock::time);
    auto resumed = last;
    frame_limiter::wait<Clock>(last, 1.f / 120, [](nanoseconds) {}); // timer unavailable
    assert(last >= resumed + 8333334ns);
    auto late = [](nanoseconds delay) { Clock::time += delay + 5ms; };
    frame_limiter::wait<Clock>(last, 1.f / 60, late);
    assert(last == Clock::time);
    Clock::time += 1990us;
    frame_limiter::wait<Clock>(last, 1.f / 500, sleep);
    assert(sleeps == 1);
    frame_limiter::wait<Clock>(last, std::numeric_limits<float>::infinity(), sleep);
    assert(sleeps == 2);

    frame_limiter::Timer timer;
    auto start = steady_clock::now(), end = start;
    frame_limiter::wait<steady_clock>(end, 1.f / 60, timer);
    assert(end >= start + 16666667ns);
}
""", encoding="ascii")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /O2 /W4", [source], work / "limit.exe", [ENGINE])
    subprocess.run([exe], check=True, timeout=10)


def test_client_paces_between_dispatch_and_render_only_when_limited():
    idle = definition(ENGINE / "device.cpp", "void CRenderDevice::on_idle()")
    gate = idle.index("if (!g_dedicated_server && (menuLimit || cap))")
    # The window can start behind another app without ever receiving WA_INACTIVE.
    assert "GetForegroundWindow() == m_hWnd" in idle[:gate]
    assert "!IsIconic(m_hWnd)" in idle[:gate]
    assert "effective_cap(focused, ps_framelimiter, ps_background_framelimiter)" in idle[:gate]
    assert "last_limited_frame, rr, timer, focused)" in idle[gate:]
    wait = idle.index("frame_limiter::wait")
    assert idle.index("FrameMove();") < idle.index("secondary_tasks.run(&XRay::Engine::GameThread)") < gate
    assert gate < idle.index("#ifdef RAYLINK_DX12", gate) < wait < idle.index("seqRender.Process")
    assert "rr = frame_limiter::target_period(cap, !ps_framelimiter && menuLimit, refresh_rate, GetMonitorRefresh)" in idle[gate:wait]
    assert idle.index("seqRender.Process") < idle.index("secondary_tasks.wait();")


def test_map_server_uses_elapsed_work_including_join_before_sleep():
    idle = definition(ENGINE / "device.cpp", "void CRenderDevice::on_idle()")
    join = idle.index("secondary_tasks.wait();")
    elapsed = idle.index("const u32 FrameTime = timeGetTime() - FrameStartTime;")
    server = idle.index("if (g_dedicated_server)", elapsed)
    assert join < elapsed < idle.index("frame_work.add(FrameTime);") < server
    assert "1000 / g_svDedicateServerUpdateReate" in idle[server:]
    assert "Sleep(DSUpdateDelta - FrameTime);" in idle[server:]
