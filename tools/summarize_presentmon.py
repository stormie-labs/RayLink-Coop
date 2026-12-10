"""Summarize a PresentMon CSV without changing the source capture."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import statistics
import sys
from pathlib import Path


FRAME_TIME_COLUMN = "MsBetweenPresents"


def read_frame_times(
    path: Path, process_id: int | None, swapchain: str | None, warmup_seconds: float,
) -> tuple[list[float], int, int, int | None, str | None, float, float]:
    frame_times: list[float] = []
    discarded = 0
    filtered = 0
    warmup_discarded_ms = 0.0
    total_interval_ms = 0.0
    seen_process_ids: set[int] = set()
    seen_swapchains: set[str] = set()
    with path.open("r", encoding="utf-8-sig", newline="") as capture:
        reader = csv.DictReader(capture)
        if not reader.fieldnames:
            raise ValueError(f"{path}: CSV has no header")
        normalized = {name.strip().casefold(): name for name in reader.fieldnames}
        frame_time_column = normalized.get(FRAME_TIME_COLUMN.casefold())
        if frame_time_column is None:
            raise ValueError(f"{path}: missing required CSV column {FRAME_TIME_COLUMN}")
        process_column = next((normalized[name] for name in ("processid", "pid") if name in normalized), None)
        if process_column is None:
            raise ValueError(f"{path}: missing required CSV column ProcessID or PID")
        swapchain_column = normalized.get("swapchainaddress")
        if swapchain is not None and swapchain_column is None:
            raise ValueError(f"{path}: --swapchain needs the SwapChainAddress CSV column")

        for line_number, row in enumerate(reader, start=2):
            if process_column is not None:
                raw_process_id = row.get(process_column)
                if raw_process_id is None or not raw_process_id.strip():
                    if process_id is not None:
                        filtered += 1
                        continue
                    raise ValueError(
                        f"{path}: missing process ID at line {line_number}; select a single-process capture"
                    )
                else:
                    try:
                        row_process_id = int(raw_process_id)
                    except ValueError as error:
                        raise ValueError(
                            f"{path}: invalid process ID at line {line_number}: {raw_process_id!r}"
                        ) from error
                    seen_process_ids.add(row_process_id)
                    if process_id is not None and row_process_id != process_id:
                        filtered += 1
                        continue
            if swapchain_column is not None:
                row_swapchain = (row.get(swapchain_column) or "").strip().casefold()
                if swapchain is not None and row_swapchain != swapchain:
                    filtered += 1
                    continue
                if not row_swapchain:
                    raise ValueError(f"{path}: missing swap chain at line {line_number}")
                seen_swapchains.add(row_swapchain)

            raw_value = row.get(frame_time_column)
            if raw_value is None or not raw_value.strip():
                discarded += 1
                continue
            try:
                frame_time = float(raw_value)
            except ValueError as error:
                raise ValueError(f"{path}: invalid {FRAME_TIME_COLUMN} at line {line_number}: {raw_value!r}") from error
            if not math.isfinite(frame_time) or frame_time <= 0:
                discarded += 1
                continue
            total_interval_ms += frame_time
            if warmup_discarded_ms < warmup_seconds * 1000.0:
                warmup_discarded_ms += frame_time
                continue
            frame_times.append(frame_time)

    if not frame_times:
        raise ValueError(f"{path}: no valid frame times")
    if process_id is None and len(seen_process_ids) > 1:
        raise ValueError(f"{path}: CSV contains multiple process IDs; select one with --process-id")
    if len(seen_swapchains) > 1:
        raise ValueError(f"{path}: CSV contains multiple swap chains; select one with --swapchain")
    selected_process_id = process_id if process_id is not None else next(iter(seen_process_ids), None)
    return (
        frame_times,
        discarded,
        filtered,
        selected_process_id,
        next(iter(seen_swapchains), None),
        warmup_discarded_ms / 1000.0,
        total_interval_ms / 1000.0,
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def nearest_rank(sorted_values: list[float], percentile: float) -> float:
    rank = max(1, math.ceil(percentile * len(sorted_values)))
    return sorted_values[rank - 1]


def summarize(frame_times: list[float]) -> dict[str, float | int]:
    ordered = sorted(frame_times)
    slow_count = max(1, math.ceil(len(ordered) * 0.01))
    slow_mean = statistics.fmean(ordered[-slow_count:])
    average = statistics.fmean(ordered)
    return {
        "avg_fps": 1000.0 / average,
        "p50_ms": nearest_rank(ordered, 0.50),
        "p95_ms": nearest_rank(ordered, 0.95),
        "p99_ms": nearest_rank(ordered, 0.99),
        "one_pct_low_fps": 1000.0 / slow_mean,
        "spikes_over_33_ms": sum(frame_time > 33.0 for frame_time in frame_times),
        "spikes_over_50_ms": sum(frame_time > 50.0 for frame_time in frame_times),
        "frames": len(frame_times),
    }


def full_sha(value: str, length: int, name: str) -> str:
    if not re.fullmatch(rf"[0-9a-fA-F]{{{length}}}", value):
        raise ValueError(f"{name} must be a full {length}-character hexadecimal hash")
    return value.lower()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="raw PresentMon CSV; it is read-only")
    parser.add_argument("--output", type=Path, help="summary JSON path (default: print JSON to stdout)")
    parser.add_argument("--force", action="store_true", help="allow replacing an existing summary file")
    parser.add_argument("--process-id", type=int, help="select one process when the capture contains multiple PIDs")
    parser.add_argument("--swapchain", help="select one SwapChainAddress from the selected process")
    parser.add_argument(
        "--warmup-seconds",
        type=float,
        default=0.0,
        help="discard this much selected-process time from the start before calculating metrics",
    )
    parser.add_argument("--engine-sha", required=True)
    parser.add_argument("--coop-sha", required=True)
    parser.add_argument("--modlist-hash", required=True)
    parser.add_argument("--config-hash", required=True)
    parser.add_argument("--cpu", required=True)
    parser.add_argument("--gpu", required=True)
    parser.add_argument("--driver", required=True)
    parser.add_argument("--resolution", required=True)
    parser.add_argument("--role", required=True, choices=("solo", "client", "host", "srv_world", "srv_map"))
    parser.add_argument("--players", required=True, type=int)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--view", required=True, choices=("main", "hip", "ads"))
    parser.add_argument("--run", required=True, type=int)
    parser.add_argument("--render-scale", required=True)
    parser.add_argument("--upscaler", required=True)
    parser.add_argument("--fps-cap", required=True)
    parser.add_argument("--vsync", required=True)
    parser.add_argument("--frame-generation", required=True)
    args = parser.parse_args(argv)
    try:
        args.engine_sha = full_sha(args.engine_sha, 40, "--engine-sha")
        args.coop_sha = full_sha(args.coop_sha, 40, "--coop-sha")
        args.modlist_hash = full_sha(args.modlist_hash, 64, "--modlist-hash")
        args.config_hash = full_sha(args.config_hash, 64, "--config-hash")
        if args.process_id is not None and args.process_id < 1:
            raise ValueError("--process-id must be a positive integer")
        if args.swapchain is not None:
            args.swapchain = args.swapchain.strip().casefold()
            if not args.swapchain:
                raise ValueError("--swapchain must not be empty")
        if not math.isfinite(args.warmup_seconds) or args.warmup_seconds < 0:
            raise ValueError("--warmup-seconds must be a finite non-negative number")
        if args.players < 1:
            raise ValueError("--players must be at least 1")
        if args.run < 1:
            raise ValueError("--run must be at least 1")
        for name in ("cpu", "gpu", "driver", "resolution", "scenario", "render_scale", "upscaler", "fps_cap",
                     "vsync", "frame_generation"):
            if not getattr(args, name).strip():
                raise ValueError(f"--{name.replace('_', '-')} must not be empty")
    except ValueError as error:
        parser.error(str(error))
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    capture = args.capture.resolve()
    try:
        (
            frame_times,
            discarded,
            filtered,
            selected_process_id,
            selected_swapchain,
            warmup_discarded_seconds,
            total_present_interval_seconds,
        ) = read_frame_times(
            capture, args.process_id, args.swapchain, args.warmup_seconds,
        )
        report = {
            "schema_version": 1,
            "metadata": {
                "engine_sha": args.engine_sha,
                "coop_sha": args.coop_sha,
                "modlist_hash": args.modlist_hash,
                "config_hash": args.config_hash,
                "cpu": args.cpu,
                "gpu": args.gpu,
                "driver": args.driver,
                "resolution": args.resolution,
                "role": args.role,
                "players": args.players,
                "scenario": args.scenario,
                "view": args.view,
                "run": args.run,
                "render_scale": args.render_scale,
                "upscaler": args.upscaler,
                "fps_cap": args.fps_cap,
                "vsync": args.vsync,
                "frame_generation": args.frame_generation,
            },
            "capture": {
                "path": str(capture),
                "sha256": sha256_file(capture),
                "frame_time_column": FRAME_TIME_COLUMN,
                "process_id": selected_process_id,
                "swapchain": selected_swapchain,
                "filtered_rows": filtered,
                "discarded_rows": discarded,
                "warmup_seconds_requested": args.warmup_seconds,
                "warmup_seconds_discarded": warmup_discarded_seconds,
                "raw_present_interval_seconds": total_present_interval_seconds,
                "present_interval_seconds": math.fsum(frame_times) / 1000.0,
            },
            "metrics": summarize(frame_times),
        }
        rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if args.output is None:
            sys.stdout.write(rendered)
            return 0

        output = args.output.resolve()
        if output == capture:
            raise ValueError("summary output must not overwrite the raw capture")
        if output.exists() and not args.force:
            raise ValueError(f"{output}: summary already exists; pass --force to replace it")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered, encoding="utf-8")
        print(f"wrote {output}")
        return 0
    except (OSError, UnicodeError, ValueError) as error:
        print(f"presentmon summary: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
