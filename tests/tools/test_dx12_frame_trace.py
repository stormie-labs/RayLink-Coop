"""Exercise bounded frame recording, late GPU completion and parallel task ownership."""
import subprocess

from native_slice import ROOT, build, scratch


def test_frame_trace():
    with scratch("frame-trace") as work:
        unit = work / "trace.cpp"
        unit.write_text(PROBE, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit], work / "trace.exe",
                    [ROOT / "engine/src/Layers/xrRenderDX12"])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


PROBE = r"""
#include "FrameTrace.h"
#include <cassert>
#include <thread>
using namespace dx12::trace;
int main() {
    Capture<2, 1> c;
    assert(!c.Begin() && !c.Current());
    assert(c.Request() && !c.Request());
    auto* a = c.Begin();
    assert(a && a->ticket);
    const auto old = a->ticket;
    std::thread worker([&] { Span timer(c.Current(), Part::Bones); });
    { Span timer(a, Part::Render); }
    worker.join();
    assert(a->parts[int(Part::Bones)].thread != a->parts[int(Part::Render)].thread);
    assert(!c.End(10));
    auto* b = c.Begin();
    assert(b && b != a);
    dx12::native::PassTimings gpu;
    gpu.submission = 71;
    c.Receive(old, gpu);
    assert(a->gpu.submission == 71 && !b->gpu.submission);
    assert(!c.End(11));
    assert(!c.Begin() && !c.Current() && !c.Request());
    gpu.submission = 72;
    c.Receive(b->ticket, gpu);
    assert(c.End(12));
    assert(c.Rows()[0].frame == 10 && c.Rows()[1].frame == 11);
    assert(c.Rows()[1].gpu.submission == 72);
    c.Release();
    assert(c.Request());
    auto* next = c.Begin();
    c.Receive(old, gpu);
    assert(next->ticket != old && !next->gpu.submission);
}
"""
