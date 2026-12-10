"""Tests for the read-only PresentMon frame-time summary tool."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from conftest import ROOT


SCRIPT = ROOT / "tools" / "summarize_presentmon.py"
ENGINE_SHA = "1" * 40
COOP_SHA = "2" * 40
CONTENT_HASH = "a" * 64

METADATA = [
    "--engine-sha", ENGINE_SHA,
    "--coop-sha", COOP_SHA,
    "--modlist-hash", CONTENT_HASH,
    "--config-hash", CONTENT_HASH,
    "--cpu", "Reference CPU",
    "--gpu", "Reference GPU",
    "--driver", "driver-version",
    "--resolution", "2560x1440",
    "--role", "host",
    "--players", "3",
    "--scenario", "fixed-route",
    "--view", "ads",
    "--run", "1",
    "--render-scale", "1.0",
    "--upscaler", "off",
    "--fps-cap", "off",
    "--vsync", "off",
    "--frame-generation", "off",
]


def run_tool(capture: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(capture), *METADATA, *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_summary_uses_nearest_rank_and_preserves_capture_hash(work):
    capture = work / "run.csv"
    capture.write_text(
        "\ufeffApplication,MsBetweenPresents,ProcessID\n"
        + "".join(f"AnomalyCoopDX11AVX.exe,{value},42\n" for value in [10] * 98 + [40, 60]),
        encoding="utf-8",
    )

    done = run_tool(capture)

    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["capture"]["sha256"] == hashlib.sha256(capture.read_bytes()).hexdigest().upper()
    assert report["capture"]["process_id"] == 42
    assert report["capture"]["filtered_rows"] == 0
    assert report["capture"]["present_interval_seconds"] == 1.08
    assert report["metadata"]["engine_sha"] == ENGINE_SHA
    assert report["metadata"]["view"] == "ads"
    assert report["metrics"] == {
        "avg_fps": 1000 / 10.8,
        "frames": 100,
        "one_pct_low_fps": 1000 / 60,
        "p50_ms": 10,
        "p95_ms": 10,
        "p99_ms": 40,
        "spikes_over_33_ms": 2,
        "spikes_over_50_ms": 1,
    }


def test_summary_discards_warmup_before_calculating_frame_metrics(work):
    capture = work / "run.csv"
    capture.write_text("ProcessID,MsBetweenPresents\n42,100\n42,100\n42,10\n42,10\n", encoding="utf-8")

    done = run_tool(capture, "--warmup-seconds", "0.2")

    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["capture"]["warmup_seconds_requested"] == 0.2
    assert report["capture"]["warmup_seconds_discarded"] == 0.2
    assert report["capture"]["raw_present_interval_seconds"] == 0.22
    assert report["capture"]["present_interval_seconds"] == 0.02
    assert report["metrics"]["frames"] == 2
    assert report["metrics"]["avg_fps"] == 100


def test_invalid_and_empty_frames_are_counted_explicitly(work):
    capture = work / "run.csv"
    capture.write_text('ProcessID,MsBetweenPresents\n42,10\n42,""\n42,NaN\n42,0\n', encoding="utf-8")

    done = run_tool(capture)

    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["metrics"]["frames"] == 1
    assert report["capture"]["discarded_rows"] == 3


def test_missing_frame_time_column_fails_without_a_report(work):
    capture = work / "run.csv"
    output = work / "summary.json"
    capture.write_text("Application,CPUTime\nAnomalyCoopDX11AVX.exe,1.0\n", encoding="utf-8")

    done = run_tool(capture, "--output", str(output))

    assert done.returncode == 2
    assert "missing required CSV column MsBetweenPresents" in done.stderr
    assert not output.exists()


def test_summary_file_is_written_without_changing_the_capture(work):
    capture = work / "run.csv"
    output = work / "summary.json"
    raw = "ProcessID,MsBetweenPresents\n42,10\n42,20\n"
    capture.write_text(raw, encoding="utf-8")

    done = run_tool(capture, "--output", str(output))

    assert done.returncode == 0, done.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["metrics"]["frames"] == 2
    assert capture.read_text(encoding="utf-8") == raw


def test_existing_summary_is_not_overwritten_without_force(work):
    capture = work / "run.csv"
    output = work / "summary.json"
    capture.write_text("ProcessID,MsBetweenPresents\n42,10\n", encoding="utf-8")
    output.write_text("keep\n", encoding="utf-8")

    done = run_tool(capture, "--output", str(output))

    assert done.returncode == 2
    assert "pass --force" in done.stderr
    assert output.read_text(encoding="utf-8") == "keep\n"


def test_invalid_frame_value_fails_with_line_number(work):
    capture = work / "run.csv"
    capture.write_text("ProcessID,MsBetweenPresents\n42,10\n42,bad\n", encoding="utf-8")

    done = run_tool(capture)

    assert done.returncode == 2
    assert "line 3" in done.stderr


def test_missing_process_id_column_is_not_accepted_as_baseline(work):
    capture = work / "run.csv"
    capture.write_text("MsBetweenPresents\n10\n", encoding="utf-8")

    done = run_tool(capture)

    assert done.returncode == 2
    assert "missing required CSV column ProcessID or PID" in done.stderr


def test_multiple_processes_are_not_combined_without_selection(work):
    capture = work / "run.csv"
    capture.write_text("ProcessID,MsBetweenPresents\n42,10\n84,20\n", encoding="utf-8")

    done = run_tool(capture)

    assert done.returncode == 2
    assert "multiple process IDs; select one with --process-id" in done.stderr


def test_process_selection_counts_rows_from_other_processes(work):
    capture = work / "run.csv"
    capture.write_text("ProcessID,MsBetweenPresents\n42,10\n84,20\n42,12\n", encoding="utf-8")

    done = run_tool(capture, "--process-id", "42")

    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["capture"]["process_id"] == 42
    assert report["capture"]["filtered_rows"] == 1
    assert report["metrics"]["frames"] == 2


def test_multiple_swapchains_in_one_process_require_explicit_selection(work):
    capture = work / "run.csv"
    capture.write_text(
        "ProcessID,SwapChainAddress,MsBetweenPresents\n42,0xA,10\n42,0xB,55\n42,0xA,12\n",
        encoding="utf-8",
    )

    done = run_tool(capture)
    assert done.returncode == 2
    assert "multiple swap chains" in done.stderr

    done = run_tool(capture, "--swapchain", "0xA")
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["capture"]["swapchain"] == "0xa"
    assert report["capture"]["filtered_rows"] == 1
    assert report["metrics"]["p99_ms"] == 12
