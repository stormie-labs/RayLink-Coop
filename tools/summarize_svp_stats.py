"""Summarize an SVP stats CSV without changing the source capture."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path


TIMING_COLUMNS = (
    "frame_ms",
    "main_gbuffer_cpu_ms",
    "main_gbuffer_gpu_ms",
    "main_lights_cpu_ms",
    "main_lights_gpu_ms",
    "main_emissive_cpu_ms",
    "main_emissive_gpu_ms",
    "main_combine_cpu_ms",
    "main_combine_gpu_ms",
    "svp_gbuffer_cpu_ms",
    "svp_gbuffer_gpu_ms",
    "svp_lights_cpu_ms",
    "svp_lights_gpu_ms",
    "svp_emissive_cpu_ms",
    "svp_emissive_gpu_ms",
    "svp_combine_cpu_ms",
    "svp_combine_gpu_ms",
    "svp_misc_cpu_ms",
    "svp_lens_cpu_ms",
    "join_ms",
    "present_ms",
)
REQUIRED_COLUMNS = {
    "frame_id",
    "process_id",
    "qpc",
    "qpc_frequency",
    "game_time_ms",
    "svp_active",
    "svp_width",
    "svp_height",
    "overflow",
    *TIMING_COLUMNS,
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def nearest_rank(sorted_values: list[float], percentile: float) -> float:
    rank = max(1, math.ceil(percentile * len(sorted_values)))
    return sorted_values[rank - 1]


def summarize(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {
        "avg": statistics.fmean(ordered),
        "p50": nearest_rank(ordered, 0.50),
        "p95": nearest_rank(ordered, 0.95),
        "p99": nearest_rank(ordered, 0.99),
        "max": ordered[-1],
    }


def read_capture(path: Path, process_id: int | None) -> tuple[dict, list[dict]]:
    rows: list[dict] = []
    seen_process_ids: set[int] = set()
    filtered_rows = 0
    overflow_rows = 0
    qpc_frequencies: set[int] = set()
    frame_ids: list[int] = []
    game_times: list[int] = []

    with path.open("r", encoding="utf-8-sig", newline="") as capture:
        reader = csv.DictReader(capture)
        if not reader.fieldnames:
            raise ValueError(f"{path}: CSV has no header")
        normalized: dict[str, str] = {}
        for column in reader.fieldnames:
            key = column.strip().casefold()
            if key in normalized:
                raise ValueError(f"{path}: duplicate CSV column {column!r}")
            normalized[key] = column
        missing = sorted(REQUIRED_COLUMNS - normalized.keys())
        if missing:
            raise ValueError(f"{path}: missing required CSV columns: {', '.join(missing)}")

        columns = {name: normalized[name] for name in REQUIRED_COLUMNS}
        for line_number, raw_row in enumerate(reader, start=2):
            if None in raw_row:
                raise ValueError(f"{path}: too many values at line {line_number}")
            raw_pid = raw_row.get(columns["process_id"])
            try:
                row_pid = int(raw_pid or "")
            except ValueError as error:
                raise ValueError(f"{path}: invalid process_id at line {line_number}: {raw_pid!r}") from error
            if row_pid < 1:
                raise ValueError(f"{path}: invalid process_id at line {line_number}: {row_pid}")
            seen_process_ids.add(row_pid)
            if process_id is not None and row_pid != process_id:
                filtered_rows += 1
                continue

            row: dict[str, int | float] = {"process_id": row_pid}
            integer_columns = ("frame_id", "qpc", "qpc_frequency", "game_time_ms", "svp_active",
                               "svp_width", "svp_height", "overflow")
            for name in integer_columns:
                raw_value = raw_row.get(columns[name])
                try:
                    value = int(raw_value or "")
                except ValueError as error:
                    raise ValueError(
                        f"{path}: invalid {name} at line {line_number}: {raw_value!r}"
                    ) from error
                row[name] = value
            for name in TIMING_COLUMNS:
                raw_value = raw_row.get(columns[name])
                try:
                    value = float(raw_value or "")
                except ValueError as error:
                    raise ValueError(
                        f"{path}: invalid {name} at line {line_number}: {raw_value!r}"
                    ) from error
                if not math.isfinite(value) or value < 0:
                    raise ValueError(f"{path}: invalid {name} at line {line_number}: {raw_value!r}")
                row[name] = value

            if row["qpc_frequency"] < 1:
                raise ValueError(f"{path}: invalid qpc_frequency at line {line_number}")
            if row["frame_ms"] <= 0:
                raise ValueError(f"{path}: frame_ms must be positive at line {line_number}")
            if row["svp_active"] not in (0, 1) or row["overflow"] not in (0, 1):
                raise ValueError(f"{path}: svp_active and overflow must be 0 or 1 at line {line_number}")
            if row["svp_width"] < 0 or row["svp_height"] < 0:
                raise ValueError(f"{path}: negative SVP dimensions at line {line_number}")

            qpc_frequencies.add(row["qpc_frequency"])
            if row["overflow"]:
                overflow_rows += 1
                continue
            frame_ids.append(row["frame_id"])
            game_times.append(row["game_time_ms"])
            rows.append(row)

    if process_id is None and len(seen_process_ids) > 1:
        raise ValueError(f"{path}: CSV contains multiple process IDs; select one with --process-id")
    if process_id is not None and process_id not in seen_process_ids:
        raise ValueError(f"{path}: selected process ID {process_id} was not found")
    if len(qpc_frequencies) > 1:
        raise ValueError(f"{path}: QPC frequency changes within capture")
    if not rows:
        raise ValueError(f"{path}: no valid non-overflow frames")

    selected_pid = process_id if process_id is not None else next(iter(seen_process_ids))
    capture_info = {
        "process_id": selected_pid,
        "qpc_frequency": next(iter(qpc_frequencies)),
        "source_rows": len(frame_ids) + overflow_rows + filtered_rows,
        "accepted_frames": len(rows),
        "overflow_rows": overflow_rows,
        "filtered_rows": filtered_rows,
        "first_frame_id": min(frame_ids),
        "last_frame_id": max(frame_ids),
        "first_game_time_ms": min(game_times),
        "last_game_time_ms": max(game_times),
    }
    return capture_info, rows


def summarize_group(rows: list[dict]) -> dict:
    if not rows:
        return {"frames": 0, "timings_ms": {}}
    return {
        "frames": len(rows),
        "timings_ms": {
            column: summarize([row[column] for row in rows])
            for column in TIMING_COLUMNS
        },
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="raw SVP stats CSV; it is read-only")
    parser.add_argument("--output", type=Path, help="summary JSON path (default: print JSON to stdout)")
    parser.add_argument("--force", action="store_true", help="allow replacing an existing summary file")
    parser.add_argument("--process-id", type=int, help="select one process when the capture contains multiple PIDs")
    args = parser.parse_args(argv)
    if args.process_id is not None and args.process_id < 1:
        parser.error("--process-id must be a positive integer")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    capture = args.capture.resolve()
    try:
        capture_info, rows = read_capture(capture, args.process_id)
        groups = {
            "svp_inactive": summarize_group([row for row in rows if row["svp_active"] == 0]),
            "svp_active": summarize_group([row for row in rows if row["svp_active"] == 1]),
        }
        report = {
            "schema_version": 1,
            "capture": {
                "path": str(capture),
                "sha256": sha256_file(capture),
                **capture_info,
            },
            "groups": groups,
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
        print(f"SVP stats summary: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
