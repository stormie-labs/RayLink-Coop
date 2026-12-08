"""Exercise bounded frame recording, late GPU completion and parallel task ownership."""
import csv
import subprocess
import sys

from dx12_trace_summary import select, summarize

from native_slice import ROOT, build, scratch


def test_frame_trace():
    with scratch("frame-trace") as work:
        unit = work / "trace.cpp"
        unit.write_text(PROBE, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit], work / "trace.exe",
                    [ROOT / "engine/src/Layers/xrRenderDX12"])
        subprocess.run([exe], cwd=work, check=True, timeout=15)
        files = list(work.glob("frame_probe_*.csv"))
        assert len(files) == 1
        with files[0].open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            assert reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames)
            rows = [{key: int(value) for key, value in row.items()} for row in reader]
        assert len(rows) == 3600
        assert rows[0]["opaque_pso_creates"] == 2 and rows[0]["opaque_pso_create_us"] == 1300
        assert rows[0]["opaque_pso_max_us"] == 900 and rows[0]["opaque_static_packets"] == 17
        assert rows[0]["opaque_dynamic_sort_us"] == 420 and rows[0]["opaque_sort_wait_us"] == 13
        assert rows[1]["opaque_pso_creates"] == 0
        assert rows[2]["opaque_pso_creates"] == -1
        assert rows[-1]["fence"] == 0 and rows[-1]["sun_gpu_us"] == -1
        for row in rows[:-1]:
            assert row["fence"] == row["frame"] + 100
            assert row["sun_gpu_us"] == row["frame"]
            assert row["marked_gpu_us"] == 4100
            assert (row["submit_us"], row["present_us"], row["fence_wait_total_us"]) == (
                11, 23, 7 * row["frame"])
            assert row["sun_end"] - row["sun_start"] == 2
        selected = select(rows)
        assert len(selected) == 40
        assert all(row["limit_us"] is not None and row["inactive_us"] is None for row in selected)
        assert all(row["game_tid"] == row["main_tid"] for row in selected)
        # Pin the exported distinction between measured zero and absent data,
        # independent of which frames happen to land near the median.
        details = [summarize(row, None) for row in rows[:3]]
        assert [row["opaque_pso_creates"] for row in details] == [2, 0, None]
        assert details[0]["opaque_pso_create_us"] == 1300
        assert details[0]["opaque_us"] > 0
        summary = work / "summary.csv"
        tool = ROOT / "tests/tools/dx12_trace_summary.py"
        subprocess.run([sys.executable, "-B", tool, files[0], summary], cwd=work, check=True, timeout=15)
        with summary.open(newline="", encoding="utf-8") as stream:
            exported = list(csv.DictReader(stream))
        assert len(exported) == 40
        for record, expected in zip(exported, selected):
            assert record == {key: "" if value is None else str(value) for key, value in expected.items()}
            assert record["submit_us"] == "11" and record["present_us"] == "23"
            matched = int(record["frame"]) < 3600
            assert record["marked_gpu_us"] == ("4100" if matched else "")
            assert record["sun_gpu_us"] == (record["frame"] if matched else "")
            assert float(record["sun_us"]) > 0
            if int(record["frame"]) > 1:
                assert record["fence_wait_delta_us"] == "7"


PROBE = r"""
#include "FrameTrace.h"
#include <cassert>
#include <thread>
#include <cstdio>
#include <cstring>
using string_path = char[512];
#define xr_sprintf sprintf_s
void Msg(const char*, ...) {}
struct {
    void update_path(string_path& path, const char*, const char* name) { strcpy_s(path, name); }
} FS;
#include "../../xrEngine/frame_trace_output.h"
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

    // Drive the real exporter to capacity with a one-frame delay and an
    // unmatched last submission. Feed its CSV straight to the Python reader.
    assert(capture.Request());
    UINT64 pending = 0;
    for (unsigned frame = 1; frame <= capacity; ++frame) {
        BeginFrame();
        auto* row = capture.Current();
        assert(row);
        if (pending) {
            gpu.markedUs = 4100;
            gpu.submission = frame - 1 + 100;
            gpu.us[unsigned(dx12::native::Pass::Sun)] = frame - 1;
            capture.Receive(pending, gpu);
        }
        pending = row->ticket;
        Queue(Part::Game);
        { Span game(Part::Game); }
        { Span limit(Part::Limit); }
        { Span join(Part::Join); }
        if (frame <= 2) {
            dx12::opaque::Begin();
            if (frame == 1) {
                auto& w = dx12::opaque::current;
                w.creates=2; w.createNs=1300000; w.maxCreateNs=900000;
                w.statics.packets=17; w.dynamics.sortNs=420000; w.waitNs=13000;
            }
            row->opaque = dx12::opaque::End();
        }
        row->submitUs = 11;
        row->presentUs = 23;
        row->totalWaitUs = 7 * frame;
        auto& opaque = row->passes[unsigned(dx12::native::Pass::Opaque)];
        opaque.start = row->start;
        opaque.end = row->start + 1;
        auto& sun = row->passes[unsigned(dx12::native::Pass::Sun)];
        sun.start = opaque.end;
        sun.end = sun.start + 2;
        while (Now() < sun.end) SwitchToThread();
        EndFrame(frame);
    }
    for (unsigned i = 1; i <= 8; ++i) {
        BeginFrame();
        assert(!capture.Current());
        EndFrame(capacity + i);
        assert(bool(capture.Rows()) == (i != 8));
    }
}
"""
