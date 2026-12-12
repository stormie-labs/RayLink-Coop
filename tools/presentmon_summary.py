"""PresentMon captures of the game: the frame-time summary of one CSV and the comparison of two.

  python -I tools/presentmon_summary.py summary CAPTURE.csv [--app NAME.exe]
  python -I tools/presentmon_summary.py compare BEFORE.csv AFTER.csv [--app NAME.exe]

The frame interval is the column MsBetweenPresents (PresentMon 1.x and the console application), else FrameTime (2.x and
the capture application). When a capture has CPU busy (MsCPUBusy / CPUBusy) and GPU busy (MsGPUBusy / GPUBusy) columns,
their means are added. A value PresentMon could not measure ("NA", empty) is skipped. Column names are matched without
regard to case.

One stream is summarised: the rows of one application (--app, or the only one in the file) and of its swap chain with the
most rows; the summary names both. Rows of several applications without --app are refused instead of mixed.

The definitions are those of the engine's frame series (tests/tools/dx12_series.py) and of the performance overlay
(engine/src/xrCoop/coop_frame_stats_rules.h): mean = total / frames, "1% low" = the reciprocal mean of the slowest
ceil(N/100) intervals, percentiles by nearest rank, a spike = twice the median or more.

Output: JSON on stdout. Exit 0, or 2 with one line on stderr when a file cannot be summarised.
"""
import argparse
import csv
import json
import math
import sys
from pathlib import Path

INTERVAL = ("msbetweenpresents", "frametime")
CPU_BUSY = ("mscpubusy", "cpubusy")
GPU_BUSY = ("msgpubusy", "gpubusy")
APP = "application"
SWAP_CHAIN = "swapchainaddress"
PERCENTILES = (50, 90, 95, 99)
SPIKE_FACTOR = 2
COMPARED = ("mean_ms", "mean_fps", "low_1_fps", "p50_ms", "p99_ms", "max_ms", "spikes", "cpu_busy_ms", "gpu_busy_ms")


class CaptureError(ValueError):
    pass


def nearest_rank(ordered: list[float], p: int) -> float:
    return ordered[math.ceil(p * len(ordered) / 100) - 1]


def summarize_ms(intervals: list[float]) -> dict:
    """The summary of frame intervals in ms, in the order they came."""
    if not intervals:
        raise CaptureError("no frame intervals")
    ordered = sorted(intervals)
    n = len(ordered)
    total = sum(ordered)
    tail = math.ceil(n / 100)
    median = nearest_rank(ordered, 50)
    out = {
        "frames": n,
        "elapsed_s": total / 1000,
        "mean_ms": total / n,
        "mean_fps": n * 1000 / total if total else 0.0,
        "low_1_fps": tail * 1000 / sum(ordered[-tail:]) if ordered[-1] else 0.0,
        "max_ms": ordered[-1],
        "spikes": sum(v >= median * SPIKE_FACTOR for v in ordered) if median else 0,
    }
    out.update({f"p{p}_ms": nearest_rank(ordered, p) for p in PERCENTILES})
    return out


def number(text: str | None) -> float | None:
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def column(header: dict[str, str], names: tuple[str, ...]) -> str | None:
    return next((header[n] for n in names if n in header), None)


def read(path: Path, app: str | None = None) -> dict:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise CaptureError(f"{path}: no rows")
    header = {name.strip().lower(): name for name in rows[0]}
    interval = column(header, INTERVAL)
    if not interval:
        raise CaptureError(f"{path}: no MsBetweenPresents or FrameTime column")
    app_col, chain_col = header.get(APP), header.get(SWAP_CHAIN)
    if app_col:
        apps = sorted({r[app_col] for r in rows})
        if app:
            rows = [r for r in rows if r[app_col].lower() == app.lower()]
            if not rows:
                raise CaptureError(f"{path}: no rows of {app} (applications: {', '.join(apps)})")
        elif len(apps) > 1:
            raise CaptureError(f"{path}: several applications ({', '.join(apps)}), choose one with --app")
    chain = None
    if chain_col:
        counts: dict[str, int] = {}
        for r in rows:
            counts[r[chain_col]] = counts.get(r[chain_col], 0) + 1
        chain = max(sorted(counts), key=lambda c: counts[c])
        rows = [r for r in rows if r[chain_col] == chain]
    values = [v for v in (number(r[interval]) for r in rows) if v is not None]
    out = {"file": path.name, "application": rows[0][app_col] if app_col else None, "swap_chain": chain,
           "interval_column": interval, **summarize_ms(values)}
    for key, names in (("cpu_busy_ms", CPU_BUSY), ("gpu_busy_ms", GPU_BUSY)):
        name = column(header, names)
        busy = [v for v in (number(r[name]) for r in rows) if v is not None] if name else []
        if busy:
            out[key] = sum(busy) / len(busy)
    return out


def compare(before: dict, after: dict) -> dict:
    """Each metric both summaries have: before, after, the change and the change in percent of before."""
    rows = {}
    for key in COMPARED:
        if key in before and key in after:
            a, b = before[key], after[key]
            rows[key] = {"before": a, "after": b, "change": b - a,
                         "change_pct": (b - a) * 100 / a if a else None}
    return {"before": before["file"], "after": after["file"], "metrics": rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("summary")
    one.add_argument("capture", type=Path)
    two = sub.add_parser("compare")
    two.add_argument("before", type=Path)
    two.add_argument("after", type=Path)
    for p in (one, two):
        p.add_argument("--app")
    args = parser.parse_args(argv)
    try:
        if args.command == "summary":
            result = read(args.capture, args.app)
        else:
            result = compare(read(args.before, args.app), read(args.after, args.app))
    except (OSError, CaptureError, csv.Error) as error:
        print(f"presentmon_summary: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
