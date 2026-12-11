"""tools/presentmon_summary.py: one stream of a PresentMon capture summarised with the definitions of the frame series and
the performance overlay, and two captures compared."""
import json

import pytest

import presentmon_summary as pm

V1_HEADER = "Application,ProcessID,SwapChainAddress,Runtime,SyncInterval,PresentFlags,Dropped,TimeInSeconds,MsBetweenPresents\n"
V2_HEADER = "Application,ProcessID,SwapChainAddress,PresentRuntime,FrameTime,CPUBusy,GPUBusy\n"


def v1_rows(app: str, chain: str, intervals: list[float]) -> str:
    return "".join(f"{app},1,{chain},DXGI,0,0,0,{i},{ms}\n" for i, ms in enumerate(intervals))


def test_one_percent_low_percentiles_and_spikes_follow_the_series_definitions():
    s = pm.summarize_ms([10.0] * 197 + [40.0, 30.0, 20.0])
    assert s["frames"] == 200
    assert s["low_1_fps"] == pytest.approx(1000 / 35)  # ceil(200/100) = 2 slowest: 40 and 30
    assert s["p50_ms"] == 10.0
    assert s["p99_ms"] == 20.0  # nearest rank: the 198th of 200
    assert s["max_ms"] == 40.0
    assert s["spikes"] == 3
    assert s["mean_fps"] == pytest.approx(200 * 1000 / (1970 + 90))


def test_no_intervals_is_an_error_not_a_zero_summary():
    with pytest.raises(pm.CaptureError):
        pm.summarize_ms([])


def test_v1_capture_takes_ms_between_presents_and_skips_na(work):
    path = work / "a.csv"
    path.write_text(V1_HEADER + v1_rows("xrEngine.exe", "0x1", [16.0, 17.0, 15.0]) + "xrEngine.exe,1,0x1,DXGI,0,0,1,9,NA\n",
                    encoding="utf-8")
    s = pm.read(path)
    assert s["interval_column"] == "MsBetweenPresents"
    assert s["frames"] == 3
    assert s["mean_ms"] == pytest.approx(16.0)
    assert "cpu_busy_ms" not in s


def test_v2_capture_takes_frame_time_and_the_busy_columns(work):
    path = work / "b.csv"
    path.write_text(V2_HEADER + "xrEngine.exe,1,0x1,DXGI,10,6,8\nxrEngine.exe,1,0x1,DXGI,20,8,9\n", encoding="utf-8")
    s = pm.read(path)
    assert s["interval_column"] == "FrameTime"
    assert s["mean_ms"] == pytest.approx(15.0)
    assert s["cpu_busy_ms"] == pytest.approx(7.0)
    assert s["gpu_busy_ms"] == pytest.approx(8.5)


def test_several_applications_need_app_and_app_matches_without_case(work):
    path = work / "c.csv"
    path.write_text(V1_HEADER + v1_rows("xrEngine.exe", "0x1", [10.0, 10.0]) + v1_rows("dwm.exe", "0x2", [5.0] * 5),
                    encoding="utf-8")
    with pytest.raises(pm.CaptureError, match="--app"):
        pm.read(path)
    s = pm.read(path, "XRENGINE.EXE")
    assert s["frames"] == 2
    with pytest.raises(pm.CaptureError, match="no rows of"):
        pm.read(path, "other.exe")


def test_the_swap_chain_with_the_most_rows_is_the_stream(work):
    path = work / "d.csv"
    path.write_text(V1_HEADER + v1_rows("xrEngine.exe", "0xA", [50.0]) + v1_rows("xrEngine.exe", "0xB", [10.0] * 4),
                    encoding="utf-8")
    s = pm.read(path)
    assert s["swap_chain"] == "0xB"
    assert s["frames"] == 4


def test_a_file_without_an_interval_column_is_refused(work):
    path = work / "e.csv"
    path.write_text("Application,Other\nxrEngine.exe,1\n", encoding="utf-8")
    with pytest.raises(pm.CaptureError, match="MsBetweenPresents"):
        pm.read(path)


def test_compare_gives_the_change_of_each_shared_metric(work, capsys):
    before, after = work / "before.csv", work / "after.csv"
    before.write_text(V1_HEADER + v1_rows("xrEngine.exe", "0x1", [20.0] * 100), encoding="utf-8")
    after.write_text(V1_HEADER + v1_rows("xrEngine.exe", "0x1", [10.0] * 100), encoding="utf-8")
    assert pm.main(["compare", str(before), str(after)]) == 0
    out = json.loads(capsys.readouterr().out)
    fps = out["metrics"]["mean_fps"]
    assert fps["before"] == pytest.approx(50.0)
    assert fps["after"] == pytest.approx(100.0)
    assert fps["change_pct"] == pytest.approx(100.0)
    assert "cpu_busy_ms" not in out["metrics"]


def test_a_bad_file_exits_2_with_one_line(work, capsys):
    path = work / "f.csv"
    path.write_text("", encoding="utf-8")
    assert pm.main(["summary", str(path)]) == 2
    assert "no rows" in capsys.readouterr().err
