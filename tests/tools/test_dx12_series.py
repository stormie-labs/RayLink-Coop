import pytest


@pytest.mark.parametrize("header", ["", "qpc_hz,1000\n", "qpc_hz,1000,2,extra\n"])
def test_invalid_header(tmp_path, header):
    from dx12_series import read
    path = tmp_path / "frame_probe_1_series_1.csv"
    path.write_text(header, encoding="ascii")
    with pytest.raises(ValueError, match="invalid series header"):
        read(path)


def test_periods():
    from dx12_series import summarize
    rows = [(i, 90000000000000000 + i * 1200) for i in range(101)]
    result = summarize(1000, rows)
    assert result["periods"] == 100
    assert result["elapsed_s"] == 120
    assert result["p99_ms"] == 1200
    assert result["low_1_fps"] == pytest.approx(1 / 1.2)
    for bad in (rows[:-1], rows[:50] + rows[51:], rows + rows[-1:], []):
        with pytest.raises(ValueError):
            summarize(1000, bad)


def test_tail_and_thresholds():
    from dx12_series import summarize
    rows = [(0, 1)]
    for i, duration in enumerate([10] * 199 + [2000, 116010], 1):
        rows.append((i, rows[-1][1] + duration))
    report = summarize(1000, rows)
    assert report["p99_ms"] == 10
    assert report["over_ms"]["100"] == 2
    assert report["low_1_fps"] == pytest.approx(3000 / 118020)


@pytest.mark.native
def test_series_writer(tmp_path):
    import subprocess
    from native_slice import ROOT, build
    from dx12_series import read

    source = tmp_path / "series.cpp"
    source.write_text(r'''
#include "FrameTrace.h"
#include <cassert>
#include <cstdio>
using string_path = char[512];
#define xr_sprintf sprintf_s
void Msg(const char*, ...) {}
namespace xrLogger { void FlushLog() {} }
struct { DWORD dwFrame{}; } Device;
struct {
    void update_path(string_path& path, const char*, const char* name) { strcpy_s(path, name); }
} FS;
UINT64 clockTick = 1;
#define Now() clockTick
#include "../../xrEngine/frame_trace_series.h"
#undef Now
int main() {
    using namespace dx12::trace;
    LARGE_INTEGER freq;
    QueryPerformanceFrequency(&freq);
    auto ready = [] { return true; };
    assert(capture.Request(true) && !capture.Request() && !capture.Begin());
    series.Begin(ready);
    Device.dwFrame += 2;
    ++clockTick;
    series.Begin(ready);
    assert(!capture.Busy());
    assert(capture.Request(true));
    series.Begin(ready);
    series.Abort();
    assert(!capture.Busy());
    assert(capture.Request(true));
    series.Begin(ready);
    ++Device.dwFrame;
    clockTick += 120 * freq.QuadPart - 1;
    series.Begin(ready);
    assert(capture.Busy());
    ++Device.dwFrame;
    ++clockTick;
    series.Begin(ready);
    assert(!capture.Busy());
    assert(capture.Request(true));
    ++Device.dwFrame;
    ++clockTick;
    series.Begin(ready);
    ++Device.dwFrame;
    clockTick += 120 * freq.QuadPart;
    series.Begin(ready);
    assert(!capture.Busy());
}
''', encoding="ascii")
    exe = build(tmp_path, "cl /nologo /EHsc /std:c++17 /W4 /WX /DRAYLINK_DX12",
                [source], tmp_path / "series.exe", [ROOT / "engine/src/Layers/xrRenderDX12"])
    subprocess.run([exe], cwd=tmp_path, check=True, timeout=15)
    files = list(tmp_path.glob("frame_probe_*_series_*.csv"))
    assert len(files) == 2
    path, = tmp_path.glob("frame_probe_*_series_2.csv")
    assert read(next(other for other in files if other != path))["periods"] == 1
    assert read(path)["periods"] == 2
    assert read(path)["worst_start_frame"] == 3
    path.write_bytes(path.read_bytes().splitlines(keepends=True)[0])
    with pytest.raises(ValueError):
        read(path)
