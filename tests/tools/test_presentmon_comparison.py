"""Regression tests for matching independent performance captures."""
import json
import math
import subprocess
import sys

from conftest import ROOT
from test_presentmon_summary import run_tool


def run_comparison(root, baseline, candidate, *options):
    return subprocess.run(
        [sys.executable, "-I", str(root / "tools" / "compare_presentmon.py"),
         "--baseline", *map(str, baseline), "--candidate", *map(str, candidate), *options],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def capture_variant(work, name, intervals, *metadata, duration_ms=171000):
    paths = []
    for run, interval in enumerate(intervals, 1):
        capture = work / f"{name}-{run}.csv"
        frame_count = math.ceil(duration_ms / interval)
        capture.write_text(
            "Application,ProcessID,MsBetweenPresents\n"
            + f"{name}.exe,{run},{interval}\n" * frame_count,
            encoding="utf-8",
        )
        output = capture.with_suffix(".json")
        result = run_tool(capture, "--warmup-seconds", "20", "--run", str(run), "--output", str(output), *metadata)
        assert result.returncode == 0, result.stderr
        paths.append(output)
    return paths


def test_comparison_reports_paired_deltas_and_spread(work):
    baseline = capture_variant(work, "baseline", [19, 20, 21])
    candidate = capture_variant(work, "candidate", [18, 17, 16], "--engine-sha", "3" * 40)

    result = run_comparison(ROOT, baseline[::-1], candidate)

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["metrics"]["p99_ms"] == {
        "baseline": {"median": 20, "min": 19, "max": 21},
        "candidate": {"median": 17, "min": 16, "max": 18},
        "paired_delta": {"median": -3, "min": -5, "max": -1},
    }
    assert [pair["id"] for pair in report["runs"]] == [1, 2, 3]


def test_comparison_requires_independent_captures_and_same_setup(work):
    baseline = capture_variant(work, "baseline", [20, 20, 20])
    candidate = capture_variant(work, "candidate", [16, 16, 16], "--driver", "different")

    result = run_comparison(ROOT, baseline, baseline)
    assert result.returncode == 2
    assert "raw capture reused" in result.stderr

    result = run_comparison(ROOT, baseline, candidate)
    assert result.returncode == 2
    assert "driver differs" in result.stderr


def test_comparison_labels_intentionally_changed_config(work):
    baseline = capture_variant(work, "baseline", [20, 20, 20])
    candidate = capture_variant(work, "candidate", [17, 17, 17], "--config-hash", "b" * 64)
    result = run_comparison(ROOT, baseline, candidate)
    assert result.returncode == 2
    assert "config_hash differs" in result.stderr

    result = run_comparison(ROOT, baseline, candidate, "--config-change", "SVP scale only")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["config_change"] == "SVP scale only"


def test_comparison_rejects_short_capture_and_generated_frames(work):
    baseline = capture_variant(work, "baseline", [20, 20, 20])
    short = capture_variant(work, "short", [10, 10, 10], duration_ms=95000)
    result = run_comparison(ROOT, baseline, short)
    assert result.returncode == 2
    assert "expected at least 150 seconds" in result.stderr

    generated = capture_variant(work, "fg", [16, 16, 16], "--frame-generation", "on")
    result = run_comparison(ROOT, baseline, generated)
    assert result.returncode == 2
    assert "frame_generation must be off" in result.stderr


def test_comparison_requires_explicit_protocol_warmup(work):
    baseline = capture_variant(work, "baseline", [20, 20, 20])
    candidate = capture_variant(work, "candidate", [20, 20, 20])
    for path in candidate:
        report = json.loads(path.read_text(encoding="utf-8"))
        report["capture"]["warmup_seconds_requested"] = 0
        path.write_text(json.dumps(report), encoding="utf-8")

    result = run_comparison(ROOT, baseline, candidate)

    assert result.returncode == 2
    assert "expected exactly 20 seconds of discarded warmup" in result.stderr


def test_comparison_rejects_non_finite_measurement_duration(work):
    baseline = capture_variant(work, "baseline", [20, 20, 20])
    candidate = capture_variant(work, "candidate", [20, 20, 20])
    report = json.loads(candidate[0].read_text(encoding="utf-8"))
    report["capture"]["present_interval_seconds"] = float("nan")
    candidate[0].write_text(json.dumps(report), encoding="utf-8")

    result = run_comparison(ROOT, baseline, candidate)

    assert result.returncode == 2
    assert "expected at least 150 seconds of present intervals" in result.stderr
