"""Compare matched, independent runs from summarize_presentmon.py."""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from pathlib import Path


BUILD_FIELDS = ("engine_sha", "coop_sha", "config_hash")
FRAME_METRICS = ("avg_fps", "p50_ms", "p95_ms", "p99_ms", "one_pct_low_fps")
SPIKE_METRICS = ("spikes_over_33_ms", "spikes_over_50_ms")
REQUIRED_WARMUP_SECONDS = 20.0
SCENARIO_FIELDS = (
    "modlist_hash", "cpu", "gpu", "driver", "resolution", "role", "players",
    "scenario", "view", "render_scale", "upscaler", "fps_cap", "vsync", "frame_generation",
)


def load_runs(paths: list[Path], seen_captures: set[str]) -> dict[int, dict]:
    runs: dict[int, dict] = {}
    for path in paths:
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            if report["schema_version"] != 1:
                raise ValueError("unsupported summary schema")
            metadata = report["metadata"]
            for field in (*BUILD_FIELDS, *SCENARIO_FIELDS):
                if metadata[field] in ("", None):
                    raise ValueError(f"empty metadata field {field}")
            if str(metadata["frame_generation"]).casefold() != "off":
                raise ValueError("frame_generation must be off")
            run = metadata["run"]
            if type(run) is not int or run < 1 or run in runs:
                raise ValueError(f"invalid or duplicate run {run!r}")
            digest = report["capture"]["sha256"]
            if not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                raise ValueError("invalid capture hash")
            digest = digest.lower()
            if digest in seen_captures:
                raise ValueError("raw capture reused across runs")
            warmup_seconds = report["capture"]["warmup_seconds_requested"]
            if (type(warmup_seconds) not in (int, float) or not math.isfinite(warmup_seconds)
                    or warmup_seconds != REQUIRED_WARMUP_SECONDS):
                raise ValueError(f"expected exactly {REQUIRED_WARMUP_SECONDS:.0f} seconds of discarded warmup")
            warmup_discarded = report["capture"]["warmup_seconds_discarded"]
            if (type(warmup_discarded) not in (int, float) or not math.isfinite(warmup_discarded)
                    or warmup_discarded < REQUIRED_WARMUP_SECONDS):
                raise ValueError("capture does not contain the required warmup interval")
            seconds = report["capture"]["present_interval_seconds"]
            if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 150.0:
                raise ValueError(f"expected at least 150 seconds of present intervals, got {seconds!r}")
            for field in (*FRAME_METRICS, *SPIKE_METRICS):
                metric = report["metrics"][field]
                if type(metric) not in (int, float) or not math.isfinite(metric) or metric < 0:
                    raise ValueError(f"invalid metric {field}")
            seen_captures.add(digest)
            runs[run] = report
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{path}: {error}") from error
    return runs


def distribution(values: list[float]) -> dict[str, float]:
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def compare(baseline_paths: list[Path], candidate_paths: list[Path], config_change: str | None) -> dict:
    seen_captures: set[str] = set()
    baseline = load_runs(baseline_paths, seen_captures)
    candidate = load_runs(candidate_paths, seen_captures)
    if baseline.keys() != candidate.keys() or not 3 <= len(baseline) <= 5:
        raise ValueError("provide 3–5 runs per variant with matching run IDs")

    run_ids = sorted(baseline)
    base_metadata = baseline[run_ids[0]]["metadata"]
    next_metadata = candidate[run_ids[0]]["metadata"]
    for collection, reference in ((baseline, base_metadata), (candidate, next_metadata)):
        for run, report in collection.items():
            for field in (*SCENARIO_FIELDS, *BUILD_FIELDS):
                if report["metadata"][field] != reference[field]:
                    raise ValueError(f"run {run}: {field} changed within a variant")
    for field in SCENARIO_FIELDS:
        if base_metadata[field] != next_metadata[field]:
            raise ValueError(f"{field} differs across variants")
    if base_metadata["config_hash"] != next_metadata["config_hash"] and not config_change:
        raise ValueError("config_hash differs across variants; describe the ablation with --config-change")

    result = {}
    for metric in FRAME_METRICS:
        base = [baseline[run]["metrics"][metric] for run in run_ids]
        new = [candidate[run]["metrics"][metric] for run in run_ids]
        result[metric] = {
            "baseline": distribution(base),
            "candidate": distribution(new),
            "paired_delta": distribution([after - before for before, after in zip(base, new)]),
        }
    for metric in SPIKE_METRICS:
        base = [baseline[run]["metrics"][metric] * 60 / baseline[run]["capture"]["present_interval_seconds"]
                for run in run_ids]
        new = [candidate[run]["metrics"][metric] * 60 / candidate[run]["capture"]["present_interval_seconds"]
               for run in run_ids]
        result[f"{metric}_per_minute"] = {
            "baseline": distribution(base),
            "candidate": distribution(new),
            "paired_delta": distribution([after - before for before, after in zip(base, new)]),
        }
    return {
        "schema_version": 1,
        "scenario": {field: base_metadata[field] for field in SCENARIO_FIELDS},
        "baseline": {field: base_metadata[field] for field in BUILD_FIELDS},
        "candidate": {field: next_metadata[field] for field in BUILD_FIELDS},
        "runs": [
            {
                "id": run,
                "baseline": baseline[run]["capture"]["sha256"],
                "candidate": candidate[run]["capture"]["sha256"],
            }
            for run in run_ids
        ],
        "config_change": config_change,
        "metrics": result,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", nargs="+", type=Path, required=True)
    parser.add_argument("--candidate", nargs="+", type=Path, required=True)
    parser.add_argument("--config-change", help="describe an intentional config difference")
    args = parser.parse_args()
    try:
        report = compare(args.baseline, args.candidate, (args.config_change or "").strip() or None)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"presentmon comparison: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
