"""Run the engine's main-view snapshot, pacing branch and PSO report bridge."""
import os
import subprocess

import pytest

from native_slice import ROOT, build, definition, scratch

pytestmark = pytest.mark.native
SRC = ROOT / "engine/src"
DX12 = SRC / "Layers/xrRenderDX12"


def run_probe(name, code):
    with scratch(name) as work:
        unit = work / "probe.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX /DRAYLINK_DX12", [unit],
                    work / "probe.exe", [DX12, SRC / "xrEngine"])
        subprocess.run([exe], cwd=work, check=True, timeout=15,
                       env=dict(os.environ, RAYLINK_DX12_SHADER_TIMINGS="1"))


def test_pso_follows_device_through_skipped_presents():
    bridge = definition(DX12 / "PipelineLog.h", "void ReportFrame(")
    present = definition(DX12 / "Device.cpp", "HRESULT Present(")
    report = next(line for line in present.splitlines() if "pipeline_time::ReportFrame(" in line)
    run_probe("pso-frame", PSO.replace("// BRIDGE", bridge).replace("// REPORT", report))


PSO = r"""
#include "PipelineTimings.h"
#include <cassert>
#include <cstdio>
#include <cstdarg>
#include <cstring>
#include <dxgi.h>
struct { unsigned dwFrame; } Device;
char line[2048];
void Msg(const char* fmt, ...) {
    va_list args;
    va_start(args, fmt);
    vsprintf_s(line, fmt, args);
    va_end(args);
}
namespace dx12 {
namespace pipeline_time {
// BRIDGE
}
void present(unsigned frame, UINT flags = 0) {
    Device.dwFrame = frame;
    // REPORT
}
}
int main() {
    using namespace dx12::pipeline_time;
    stats.invalid = 1;
    dx12::present(100);
    assert(strstr(line, "frame=100 span=1 gap_ms=0.000"));
    *line = 0;
    dx12::present(103);
    stats.invalid = 1;
    dx12::present(104, DXGI_PRESENT_TEST);
    assert(!*line && stats.invalid);
    dx12::present(211);
    assert(strstr(line, "frame=211 span=2 ") && !stats.invalid);
    *line = 0;
    stats.draws = 1;
    for (unsigned i = 0; i < 119; ++i) dx12::present(300 + i);
    assert(!*line);
    dx12::present(999);
    assert(strstr(line, "frame=999 span=120 ") && !stats.draws);
}
"""


def test_device_keeps_scoped_measurements_and_marks_the_limiter_hook():
    idle = definition(SRC / "xrEngine/device.cpp", "void CRenderDevice::on_idle()")
    for part in ("Move", "Render", "Output"):
        assert f"RL_FRAME_SPAN({part});\n" in idle
    hook = idle[idle.rindex("#ifdef RAYLINK_DX12", 0, idle.index("#endif // ECO_RENDER END")):
                idle.index("#endif // ECO_RENDER END")]
    assert "// coop:" in hook


def test_main_camera_and_actual_wait_period():
    idle = definition(SRC / "xrEngine/device.cpp", "void CRenderDevice::on_idle()")
    saved = "mProject_saved = mProject;"
    start = idle.index(saved) + len(saved)
    camera = idle[start:idle.index("STOP_PROFILE;", start)]
    limit = idle[idle.index("#ifdef ECO_RENDER // ECO_RENDER START"):idle.index("#endif // ECO_RENDER END")]
    angles = definition(SRC / "xrCore/_vector3d.h", "ICF void getHP(")
    run_probe("probe-context", CONTEXT.replace("// CAMERA", camera).replace("// LIMIT", limit + "#endif")
              .replace("// ANGLES", angles))


CONTEXT = r"""
#define ECO_RENDER
#include "frame_trace_scope.h"
#include "frame_limiter.h"
#include <cassert>
#include <cmath>
#define PROF_EVENT(name) ((void)0)
constexpr float PI = 3.14159265359f, PI_DIV_2 = PI / 2;
float rad2deg(float v) { return v * 180 / PI; }
bool fis_zero(float v) { return fabsf(v) < 1.e-6f; }
float _sqrt(float v) { return sqrtf(v); }
#define ICF inline
struct Direction {
    using T = float;
    float x, y, z;
    // ANGLES
};
namespace dx12::compare { struct Run { void RecordPacing(bool, int) {} } *run; }
bool g_dedicated_server, pausedState, menuState, g_bLoaded = true;
int pauses, menus, foreground, refreshes, ps_framelimiter, ps_background_framelimiter = 60;
float refresh_rate;
HWND m_hWnd = HWND(UINT_PTR(1)), front = m_hWnd;
#define GetForegroundWindow() (++foreground, front)
#define IsIconic(hwnd) false
bool IsMainMenuActive() { ++menus; return menuState; }
float GetMonitorRefresh() { ++refreshes; return 1.f / 30; }
struct { bool Paused() { ++pauses; return pausedState; } } Device;

void sample(Direction vCameraDirection, float fFOV) {
    std::chrono::steady_clock::time_point last_limited_frame{};
    // CAMERA
    vCameraDirection = {0, 0, 1};
    // LIMIT
}
int main() {
    using namespace dx12::trace;
    sample({1,0,0}, 60);
    assert(foreground == 1 && pauses == 1 && menus == 1 && !refreshes);
    assert(capture.Request());
    auto* a = capture.Begin();
    sample({1,1,0}, 75);
    assert(a->camera.valid && a->camera.yaw == 270000 && a->camera.pitch == 45000 && a->camera.fov == 75000);
    assert(a->cap.focused && !a->cap.targetUs && !a->cap.reason);
    capture.End(1);
    front = nullptr;
    menuState = true;
    auto* b = capture.Begin();
    sample({0,0,0}, 75);
    assert(!b->camera.valid && b->camera.yaw == -1);
    assert(!b->cap.focused && b->cap.menu == 1 && b->cap.effective == 30 && b->cap.targetUs == 33333);
    assert(b->cap.reason == 6 && refreshes == 1);
    capture.End(2);
    pausedState = true;
    auto* c = capture.Begin();
    sample({0,0,1}, 75);
    assert(c->cap.paused && c->cap.menu == -1 && c->cap.reason == 10 && c->cap.effective == 30);
    assert(menus == 3 && refreshes == 1 && foreground == 4 && pauses == 4);
    capture.End(3);
    pausedState = menuState = false;
    ps_framelimiter = 24;
    auto* d = capture.Begin();
    sample({0,0,1}, 75);
    assert(d->cap.reason == 1 && d->cap.effective == 24 && d->cap.targetUs == 41667);
    capture.End(4);
    g_dedicated_server = true;
    auto* e = capture.Begin();
    sample({0,0,1}, 75);
    assert(!e->camera.valid && e->cap.menu == -1 && e->cap.paused == -1);
    assert(foreground == 5 && pauses == 5 && menus == 4 && refreshes == 1);
    capture.End(5);
    capture.Release();
}
"""
