"""Tests for the read-only SVP CSV summary tool."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from conftest import ROOT


SCRIPT = ROOT / "tools" / "summarize_svp_stats.py"
TIMING_COLUMNS = (
    "frame_ms",
    "main_gbuffer_cpu_ms", "main_gbuffer_gpu_ms",
    "main_lights_cpu_ms", "main_lights_gpu_ms",
    "main_emissive_cpu_ms", "main_emissive_gpu_ms",
    "main_combine_cpu_ms", "main_combine_gpu_ms",
    "svp_gbuffer_cpu_ms", "svp_gbuffer_gpu_ms",
    "svp_lights_cpu_ms", "svp_lights_gpu_ms",
    "svp_emissive_cpu_ms", "svp_emissive_gpu_ms",
    "svp_combine_cpu_ms", "svp_combine_gpu_ms",
    "svp_misc_cpu_ms", "svp_lens_cpu_ms", "join_ms", "present_ms",
)
INTEGER_COLUMNS = (
    "frame_id", "process_id", "qpc", "qpc_frequency", "game_time_ms",
    "svp_active", "svp_width", "svp_height", "overflow",
)
HEADER = ",".join(INTEGER_COLUMNS[:5] + ("frame_ms",) + INTEGER_COLUMNS[5:8]
                  + TIMING_COLUMNS[1:] + INTEGER_COLUMNS[8:])


def row(frame_id: int, *, pid: int = 42, active: int = 1, overflow: int = 0, frame_ms: float = 10) -> str:
    values = {
        "frame_id": frame_id,
        "process_id": pid,
        "qpc": frame_id * 1000,
        "qpc_frequency": 1000000,
        "game_time_ms": frame_id * 16,
        "svp_active": active,
        "svp_width": 512 if active else 0,
        "svp_height": 512 if active else 0,
        "overflow": overflow,
        **{column: 0.0 for column in TIMING_COLUMNS},
    }
    values["frame_ms"] = frame_ms
    values["main_gbuffer_gpu_ms"] = float(frame_id)
    values["svp_gbuffer_gpu_ms"] = float(frame_id) / 2 if active else 0.0
    return ",".join(str(values[column]) for column in HEADER.split(","))


def run_tool(capture: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(capture), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_summary_hashes_capture_and_separates_active_views(work):
    capture = work / "svp.csv"
    capture.write_text(HEADER + "\n" + row(1) + "\n" + row(2, active=0, frame_ms=20) + "\n", encoding="utf-8")

    done = run_tool(capture)

    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["capture"]["sha256"] == hashlib.sha256(capture.read_bytes()).hexdigest().upper()
    assert report["capture"]["accepted_frames"] == 2
    assert report["groups"]["svp_active"]["frames"] == 1
    assert report["groups"]["svp_active"]["timings_ms"]["svp_gbuffer_gpu_ms"]["avg"] == 0.5
    assert report["groups"]["svp_inactive"]["timings_ms"]["frame_ms"]["p99"] == 20


def test_overflow_rows_are_excluded_and_counted(work):
    capture = work / "svp.csv"
    capture.write_text(HEADER + "\n" + row(1) + "\n" + row(2, overflow=1) + "\n", encoding="utf-8")

    done = run_tool(capture)

    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["capture"]["source_rows"] == 2
    assert report["capture"]["overflow_rows"] == 1
    assert report["capture"]["accepted_frames"] == 1


def test_missing_activity_group_is_reported_as_empty(work):
    capture = work / "svp.csv"
    capture.write_text(HEADER + "\n" + row(1, active=0) + "\n", encoding="utf-8")

    done = run_tool(capture)

    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["groups"]["svp_active"] == {"frames": 0, "timings_ms": {}}
    assert report["groups"]["svp_inactive"]["frames"] == 1


def test_multiple_processes_require_explicit_selection(work):
    capture = work / "svp.csv"
    capture.write_text(HEADER + "\n" + row(1, pid=42) + "\n" + row(2, pid=84) + "\n", encoding="utf-8")

    done = run_tool(capture)

    assert done.returncode == 2
    assert "multiple process IDs; select one with --process-id" in done.stderr


def test_selected_process_filters_other_rows(work):
    capture = work / "svp.csv"
    capture.write_text(HEADER + "\n" + row(1, pid=42) + "\n" + row(2, pid=84) + "\n", encoding="utf-8")

    done = run_tool(capture, "--process-id", "42")

    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["capture"]["process_id"] == 42
    assert report["capture"]["filtered_rows"] == 1
    assert report["capture"]["accepted_frames"] == 1


def test_invalid_timing_fails_with_line_number(work):
    capture = work / "svp.csv"
    bad_row = row(1).replace(",0.0,", ",NaN,", 1)
    capture.write_text(HEADER + "\n" + bad_row + "\n", encoding="utf-8")

    done = run_tool(capture)

    assert done.returncode == 2
    assert "line 2" in done.stderr
