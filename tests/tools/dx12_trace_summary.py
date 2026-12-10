"""Select 20 typical and 20 longest sampled engine iterations from r4_frame_probe.

Intervals overlap. A worker ending during the join is an observed tail, not proof
of a scheduler dependency. Fence wait deltas span successive successful Presents.
marked_gpu_us covers entire command lists with markers, including unmarked work.
Worker overlaps are wall-clock intervals and can overlap one another. A task
can run on the window thread during the join. Only other threads can overlap
rendering. join_after_last_us includes uninstrumented work and wake-up time.
"""
import argparse
import csv
import io
import json
from itertools import groupby
from operator import itemgetter
from pathlib import Path
from statistics import median

OPAQUE_DETAILS = (
    "opaque_static_packets", "opaque_static_sort_us", "opaque_static_record_us",
    "opaque_dynamic_packets", "opaque_dynamic_sort_us", "opaque_dynamic_record_us",
    "opaque_sort_waits", "opaque_sort_wait_us", "opaque_pso_creates",
    "opaque_pso_create_us", "opaque_pso_max_us",
    "opaque_draw_commands", "opaque_target_prepares", "opaque_target_binds", "opaque_pso_selects", "opaque_pso_binds",
)

# Cascade costs are nested CPU times. Multiple sun passes can contribute to
# these totals, so they cannot be added to the single frame partition.
SUN_DETAILS = ("sun_passes", "sun_rays_us", *(
    f"sun_{cascade}_{metric}" for cascade in ("near", "middle", "far")
    for metric in ("calls", "prepare_us", "traverse_us", "capture_us", "map_us", "accum_us")
), "sun_far_restores", "sun_blend_calls", "sun_blend_us")

SUN_ACCUM = ("sun_far_accum_direct_us", "sun_far_accum_pso_creates", "sun_far_accum_pso_create_us")

SUN_PACKETS = tuple(f"sun_{cascade}_{kind}_packets" for cascade in ("near", "middle", "far")
                    for kind in ("static", "dynamic"))

MOVE_BASE = ("move_client_receive_us", "move_game_events_us", "move_spawn_events_us", "move_level_inherited_us")
MOVE_SORT = ("move_spawn_sort_wait_us", "move_spawn_sort_us")
MOVE_WORK = ("move_objects_us", "move_scheduler_us")
MOVE_SCHEDULER = ("move_scheduler_actor_rest_us", "move_scheduler_actor_binder_dispatch_us", "move_scheduler_other_us")
MOVE_DETAILS = MOVE_BASE + MOVE_SORT + MOVE_WORK + MOVE_SCHEDULER

GC_DETAILS = ("lua_gc_steps", "lua_gc_steps_us", "lua_gc_step_max_us")

WORKERS = ("pre_render", "transforms", "bones", "game", "lua_gc")
STAGES = ("move", "render", "output", "join", "sound", "portal", "static", "dynamic", "sun", "combine")


def gpu_time(row: dict[str, int], key: str) -> int | None:
    value = row.get(key, -1)
    return value if row["fence"] > 0 and value >= 0 else None


GC_TIMING = ("lua_gc_peak_start", "lua_gc_peak_end", "lua_gc_peak_step",
             "lua_gc_cycle_start", "lua_gc_cycle_end", "lua_gc_cycle_bytes")


def peak_join_ticks(row: dict[str, int]) -> int:
    return max(0, min(row["lua_gc_peak_end"], row["join_end"])
               - max(row["lua_gc_peak_start"], row["join_start"]))


def gc_timing(row: dict[str, int]) -> dict:
    if not any(key in row for key in GC_TIMING):
        return {}
    error = f"Invalid GC timing at {row['frame']}"
    if not all(key in row for key in (*GC_TIMING, *GC_DETAILS)):
        raise ValueError(error)
    a, b, step, c, d, memory = (row[key] for key in GC_TIMING)
    count = row["lua_gc_steps"]
    result: dict[str, int | float | None] = dict.fromkeys((*GC_TIMING, "lua_gc_peak_join_us"))
    if not count:
        if (a, b, step, c, d, memory) != (0, 0, 0, 0, 0, -1):
            raise ValueError(error)
        return result
    if not (1 <= step <= count and 0 < row["lua_gc_start"] <= a <= b <= row["lua_gc_end"]):
        raise ValueError(error)
    # The exporter rounds the duration to whole microseconds.
    if abs((b-a)*1_000_000 - row["lua_gc_step_max_us"]*row["hz"]) * 2 > row["hz"]:
        raise ValueError(error)
    overlap = peak_join_ticks(row)
    result.update(lua_gc_peak_start=a, lua_gc_peak_end=b, lua_gc_peak_step=step,
                  lua_gc_peak_join_us=round(overlap * 1_000_000 / row["hz"], 3))
    if (c, d, memory) != (0, 0, -1):
        # A completed cycle ends the worker loop. Its last call either holds
        # the peak or follows it and cannot be longer.
        ordered = (c, d) == (a, b) if step == count else b <= c <= d and d-c <= b-a
        if not ordered or d > row["lua_gc_end"] or memory < 0:
            raise ValueError(error)
        result.update(lua_gc_cycle_start=c, lua_gc_cycle_end=d, lua_gc_cycle_bytes=memory)
    return result


def summarize(row: dict[str, int], previous_wait: int | None) -> dict:
    hz = row["hz"]
    start, end = row["start"], row["end"]
    if hz <= 0 or not start < end or not start <= row["join_start"] <= row["join_end"] <= end:
        raise ValueError(f"Invalid frame bounds at {row['frame']}")

    def us(ticks: int) -> float:
        return round(ticks * 1_000_000 / hz, 3)

    total = row["fence_wait_total_us"]
    result: dict[str, str | float | None] = dict(
        frame=row["frame"], main_tid=row["tid"], start_qpc=start, frame_us=us(end - start),
        fence=row["fence"], marked_gpu_us=gpu_time(row, "marked_gpu_us"),
        fence_wait_delta_us=total - previous_wait if previous_wait is not None and total >= previous_wait >= 0 else None)
    last, owner = row["join_start"], "main"
    waits = ("limit", "inactive", "server_wait")
    extra = ("opaque",) if "opaque_start" in row or "opaque_end" in row else ()
    for name in STAGES + WORKERS + waits + extra:
        # Early probes did not distinguish pacing or sleep from frame work.
        if name in waits and name + "_start" not in row and name + "_end" not in row:
            result[name + "_us"] = None
            continue
        a, b = row[name + "_start"], row[name + "_end"]
        if (a or b) and not start <= a <= b <= end:
            raise ValueError(f"Invalid {name} interval at {row['frame']}")
        result[name + "_us"] = us(b - a) if a else None
        if name in WORKERS:
            if b > row["join_end"]:
                raise ValueError(f"Worker outlived join at {row['frame']}")
            queued, tid = row[name + "_queue"], row[name + "_tid"]
            if bool(a) != bool(tid) or (queued and not start <= queued <= a):
                raise ValueError(f"Invalid {name} dispatch at {row['frame']}")
            result[name + "_tid"] = tid or None
            result[name + "_queue_delay_us"] = us(a - queued) if queued else None
            render_overlap = min(b, row["render_end"]) - max(a, row["render_start"])
            result[name + "_render_overlap_us"] = (
                us(max(0, render_overlap)) if tid != row["tid"] else 0
            ) if a and row["render_start"] else None
            result[name + "_join_overlap_us"] = us(max(0, b - max(a, row["join_start"]))) if a else None
            if b > last:
                last, owner = b, name
            elif b == last and b > row["join_start"]:
                owner += "+" + name
    result.update(last_at_join=owner, worker_tail_us=us(last - row["join_start"]),
                  join_after_last_us=us(row["join_end"] - last))
    # Pipeline creation is inside recording. These details must stay out of the
    # additive frame partition. Older captures have none of these columns.
    if any(key in row for key in GC_DETAILS):
        count, total_us, peak_us = (row.get(key, -1) for key in GC_DETAILS)
        if (count < 0 or not 0 <= peak_us <= total_us or (count == 0 and total_us)
                or (count == 1 and total_us != peak_us)):
            raise ValueError(f"Invalid GC steps at {row['frame']}")
    result.update(gc_timing(row))
    for key in MOVE_DETAILS:
        if row.get(key, -1) < -1:
            raise ValueError(f"Invalid {key} at {row['frame']}")
    for key in (*OPAQUE_DETAILS, *SUN_DETAILS, *SUN_PACKETS, *SUN_ACCUM, *GC_DETAILS, *MOVE_DETAILS):
        if key in row:
            result[key] = row[key] if row[key] >= 0 else None
    for key in ("submit_us", "present_us"):
        value = row.get(key, -1)
        result[key] = value if value >= 0 else None
    for key in ("opaque_gpu_us", "sun_gpu_us", "combine_gpu_us"):
        result[key] = gpu_time(row, key)
    return result


def select(rows: list[dict[str, int]]) -> list[dict]:
    if len(rows) < 40 or len({r["frame"] for r in rows}) != len(rows):
        raise ValueError("Need at least 40 distinct frames")
    if any(a["end"] > b["start"] or a["hz"] != b["hz"] for a, b in zip(rows, rows[1:])):
        raise ValueError("Expected one ordered trace")
    frames = []
    previous_wait = None
    for row in rows:
        frames.append(summarize(row, previous_wait))
        if row["fence_wait_total_us"] >= 0:
            previous_wait = row["fence_wait_total_us"]
    frames.sort(key=lambda r: r["frame_us"])
    center = median(r["frame_us"] for r in frames)
    typical = sorted(frames[:-20], key=lambda r: abs(r["frame_us"] - center))[:20]
    return [dict(group=label, **row) for label, group in (("median", typical), ("long", frames[-20:]))
            for row in group]


def partition_ticks(row: dict[str, int]) -> dict[str, int]:
    """Partition one iteration in QPC ticks. Parallel work only labels overlap at join."""
    summarize(row, None)  # Validate the same interval and worker contracts as the CSV.
    return _partition_ticks(row)


def _partition_ticks(row: dict[str, int]) -> dict[str, int]:
    spans = {}
    parallel = []
    cuts = {row["start"], row["end"]}
    # Each renderer pass has CPU boundaries even when the GPU result is absent.
    passes = {key[:-7] for key in row if key.endswith("_gpu_us") and key != "marked_gpu_us"}
    for name in set(STAGES + ("limit", "inactive", "server_wait") + WORKERS) | passes:
        a, b = row.get(name + "_start", 0), row.get(name + "_end", 0)
        if (a or b) and not row["start"] <= a <= b <= row["end"]:
            raise ValueError(f"Invalid {name} interval at {row['frame']}")
        if name == "join" or a == b:
            continue
        cuts.update((a, b))
        if row.get(name + "_tid", row["tid"]) != row["tid"]:
            if name in WORKERS:
                parallel.append((a, b))
        else:
            spans[name] = (a, b)
    join = row["join_start"], row["join_end"]
    cuts.update(join)
    ticks: dict[str, int] = {}
    edges = sorted(cuts)
    for left, right in zip(edges, edges[1:]):
        active = {name: span for name, span in spans.items() if span[0] <= left and right <= span[1]}
        if active:
            # Charge a nested interval only to its innermost scope. Equal or
            # crossing scopes have no unique owner.
            inner = [name for name, (a, b) in active.items()
                     if all(x <= a and b <= y for x, y in active.values())]
            owner = inner[0] if len(inner) == 1 else "overlap"
        elif join[0] <= left and right <= join[1]:
            busy = any(a <= left and right <= b for a, b in parallel)
            owner = "join_with_worker" if busy else "join_other"
        else:
            owner = "unmarked"
        ticks[owner] = ticks.get(owner, 0) + right - left
    return ticks


def breakdown(row: dict[str, int]) -> dict[str, float]:
    return {name: value * 1_000_000 / row["hz"] for name, value in partition_ticks(row).items()}


def episodes(indices: list[int]) -> int:
    return sum(i == 0 or index != indices[i - 1] + 1 for i, index in enumerate(indices))


def gc_tail_us(row: dict[str, int]) -> float:
    """Observed GC time inside the join after every other tracked worker ended."""
    start = max(row["join_start"], row["lua_gc_start"],
                *(row[name + "_end"] for name in WORKERS if name != "lua_gc"))
    return max(0, row["lua_gc_end"] - start) * 1_000_000 / row["hz"]


def duration_order(rows: list[dict[str, int]]) -> tuple[list[int], int]:
    # Keep trace order for ties. Both reports take the final ceil(N/100) entries.
    order = sorted(range(len(rows)), key=lambda i: rows[i]["end"] - rows[i]["start"])
    return order, (len(rows) + 99) // 100


def sample_metric(samples: list[tuple[int, float]]) -> dict:
    if not samples:
        return dict(measured_frames=0, positive_frames=None, median=None, p95=None, maximum=None, peak_frame=None)
    values = sorted(value for _, value in samples)
    frame, peak = max(samples, key=itemgetter(1))
    return dict(measured_frames=len(values), positive_frames=sum(value > 0 for value in values),
                median=median(values), p95=values[(95 * len(values) - 1) // 100], maximum=peak, peak_frame=frame)


def opaque_window(rows: list[dict[str, int]], indices: list[int]) -> dict:
    samples: dict[str, list[tuple[int, float]]] = {
        name: [] for name in ("opaque_us", "opaque_gpu_us", *OPAQUE_DETAILS)
    }
    for i in sorted(indices):
        row = rows[i]
        frame = row["frame"]
        if row.get("opaque_start", 0):
            ticks = row["opaque_end"] - row["opaque_start"]
            samples["opaque_us"].append((frame, ticks * 1_000_000 / row["hz"]))
        gpu = gpu_time(row, "opaque_gpu_us")
        if gpu is not None:
            samples["opaque_gpu_us"].append((frame, gpu))
        for key in OPAQUE_DETAILS:
            if row.get(key, -1) >= 0:
                samples[key].append((frame, row[key]))
    return dict(frames=len(indices), metrics={name: sample_metric(values) for name, values in samples.items()})


def join_ticks(row: dict[str, int]) -> dict[str, int]:
    """Intersect validated task spans with the join. Keep overlaps separate from the disjoint split."""
    start, end = row["join_start"], row["join_end"]
    ticks = {"join": end - start}
    measured = [name for name in WORKERS if row[name + "_start"]]
    if not measured:
        return ticks
    spans = {}
    cuts = {start, end}
    for name in measured:
        left = max(start, row[name + "_start"])
        right = min(end, row[name + "_end"])
        overlap = max(0, right - left)
        main = row[name + "_tid"] == row["tid"]
        ticks[name + "_overlap"] = overlap
        ticks[name + "_background"] = 0 if main else overlap
        ticks[name + "_solo_background"] = 0
        if overlap:
            spans[name] = (left, right, main)
            cuts.update((left, right))
    ticks.update(main_task=0, shared_background=0, uncovered=0)
    edges = sorted(cuts)
    for left, right in zip(edges, edges[1:]):
        active = {name: main for name, (a, b, main) in spans.items() if a <= left and right <= b}
        if not active:
            owner = "uncovered"
        elif any(active.values()):
            owner = "main_task"
        elif len(active) > 1:
            owner = "shared_background"
        else:
            owner = next(iter(active)) + "_solo_background"
        ticks[owner] += right - left
    ticks["tracked_union"] = end - start - ticks["uncovered"]
    return ticks


def join_metric(samples: list[tuple[int, int]], hz: int) -> dict:
    metric = sample_metric([(frame, ticks * 1_000_000 / hz) for frame, ticks in samples])
    metric["sum"] = sum(ticks for _, ticks in samples) * 1_000_000 / hz if samples else None
    metric["over_5ms_frames"] = [frame for frame, ticks in samples if ticks * 1000 > 5 * hz] if samples else None
    return metric


def longest_before_last(row: dict[str, int], ticks: dict[str, int]) -> dict | None:
    overlaps = {name: ticks.get(name + "_overlap", 0) for name in WORKERS}
    peak = max(overlaps.values())
    if not peak or list(overlaps.values()).count(peak) != 1:
        return None
    longest = next(name for name, duration in overlaps.items() if duration == peak)
    latest = max(row[name + "_end"] for name in WORKERS if overlaps[name])
    if row[longest + "_end"] == latest:
        return None
    return dict(frame=row["frame"], longest=longest, overlap_us=peak * 1_000_000 / row["hz"],
                last=[name for name in WORKERS if overlaps[name] and row[name + "_end"] == latest])


def join_window(rows: list[dict[str, int]], indices: list[int]) -> dict:
    names = ["join_us", "tracked_union_us", "main_task_us", "shared_background_us", "uncovered_us"]
    names.extend(f"{worker}_{kind}_us" for worker in WORKERS for kind in ("overlap", "background", "solo_background"))
    samples: dict[str, list[tuple[int, int]]] = {name: [] for name in names}
    complete = 0
    mismatches = []
    for i in sorted(indices):
        row = rows[i]
        complete += all(row[name + "_start"] for name in WORKERS)
        ticks = join_ticks(row)
        if mismatch := longest_before_last(row, ticks):
            mismatches.append(mismatch)
        for name, value in ticks.items():
            samples[name + "_us"].append((row["frame"], value))
    return dict(frames=len(indices), all_workers_measured_frames=complete,
                longest_before_last=mismatches if samples["tracked_union_us"] else None,
                metrics={name: join_metric(values, rows[0]["hz"]) for name, values in samples.items()})


def detail_window(rows: list[dict[str, int]], indices: list[int], keys: tuple[str, ...]) -> dict:
    metrics = {}
    for key in keys:
        samples: list[tuple[int, float]] = [
            (rows[i]["frame"], rows[i][key]) for i in indices if rows[i].get(key, -1) >= 0
        ]
        metrics[key] = sample_metric(samples)
    return dict(frames=len(indices), metrics=metrics)


def far_history(rows: list[dict[str, int]], packets: tuple[str, ...]) -> dict:
    groups: dict[int, list[int]] = {0: [], 1: []}
    for i, row in enumerate(rows):
        restored = row.get("sun_far_restores", -1)
        if row.get("sun_passes") == row.get("sun_far_calls") == 1 and restored in groups:
            groups[restored].append(i)

    keys = ("sun_far_capture_us", "sun_far_map_us", *(key for key in packets if key.startswith("sun_far_")))

    def window(indices: list[int]) -> dict:
        result = detail_window(rows, indices, keys)
        paired: list[tuple[int, float]] = []
        gpu: list[tuple[int, float]] = []
        for i in indices:
            capture = rows[i].get("sun_far_capture_us", -1)
            draw = rows[i].get("sun_far_map_us", -1)
            if capture >= 0 and draw >= 0:
                paired.append((rows[i]["frame"], capture + draw))
            value = gpu_time(rows[i], "sun_gpu_us")
            if value is not None:
                gpu.append((rows[i]["frame"], value))
        result["metrics"]["sun_far_capture_plus_map_us"] = sample_metric(paired)
        result["metrics"]["sun_gpu_us"] = sample_metric(gpu)
        return result

    return dict(notes=["All frames with one sun pass, one far cascade and a known restore count of zero or one.",
                       "Capture and map run sequentially. Their sum uses only frames with both CPU measurements "
                       "and excludes traversal, preparation and accumulation.",
                       "GPU time covers the whole sun pass. Scene differences can affect both groups."],
                excluded_frames=len(rows) - len(groups[0]) - len(groups[1]),
                without_restore=window(groups[0]), restored=window(groups[1]))


def markers(row: dict[str, int]) -> tuple[bool | None, bool | None]:
    return (bool(row["limit_start"]) if "limit_start" in row else None,
            bool(row["opaque_start"]) if "opaque_start" in row else None)


def period_tails(rows: list[dict[str, int]], costs: list[dict[str, int]]) -> list[dict]:
    """Pool complete periods with matching markers, even when they occur in separate segments."""
    scale = 1_000_000 / rows[0]["hz"]
    periods = [b["start"] - a["start"] for a, b in zip(rows, rows[1:])]
    groups: dict[tuple[bool | None, bool | None], list[int]] = {}
    for i in range(len(periods)):
        groups.setdefault(markers(rows[i]), []).append(i)

    def event(i: int) -> dict:
        row = rows[i]
        between = rows[i + 1]["start"] - row["end"]
        result: dict = dict(
            frame=row["frame"], interval_us=periods[i] * scale, between_us=between * scale,
            partition_us={key: ticks * scale for key, ticks in costs[i].items()},
            marked_gpu_us=gpu_time(row, "marked_gpu_us"), sun_gpu_us=gpu_time(row, "sun_gpu_us"))
        if any(key in row for key in MOVE_DETAILS):
            result["move_us"] = (row["move_end"] - row["move_start"]) * scale if row["move_start"] else None
        for key in ("sun_far_accum_us", *SUN_ACCUM, *MOVE_DETAILS):
            if key in row:
                result[key] = row[key] if row[key] >= 0 else None
        return result

    result = []
    for (limit, opaque), indices in groups.items():
        count = (len(indices) + 99) // 100
        slow = sorted(indices, key=periods.__getitem__, reverse=True)[:count]
        result.append(dict(limit_span=limit, opaque_span=opaque, intervals=len(indices),
                           slowest=[event(i) for i in slow]))
    return result


def cadence_segments(rows: list[dict[str, int]]) -> list[dict]:
    """Group validated periods by markers in their starting iteration."""

    hz = rows[0]["hz"]
    segments = []
    first = 0
    for (limit, opaque), indices in groupby(range(len(rows) - 1), lambda i: markers(rows[i])):
        count = sum(1 for _ in indices)
        stop = first + count
        ticks = rows[stop]["start"] - rows[first]["start"]
        segments.append(dict(first_frame=rows[first]["frame"], next_start_frame=rows[stop]["frame"],
                             intervals=count, seconds=ticks / hz, mean_ms=ticks * 1000 / (hz * count),
                             avg_fps=count * hz / ticks, limit_span=limit, opaque_span=opaque))
        first = stop
    return segments


def engine_cadence(rows: list[dict[str, int]]) -> dict:
    """Use complete start-to-start periods on the already validated common QPC clock."""
    modulus = 1 << 32
    if any(not 0 <= row["frame"] < modulus for row in rows):
        raise ValueError("Expected unsigned 32-bit engine frame IDs")
    breaks = sum(b["frame"] != (a["frame"] + 1) % modulus for a, b in zip(rows, rows[1:]))
    if breaks:
        return dict(discontinuities=breaks, avg_fps=None, low_1pct_fps=None,
                    notes=["Frame IDs are discontinuous. No continuous engine rate can be inferred."])

    hz = rows[0]["hz"]
    periods = [b["start"] - a["start"] for a, b in zip(rows, rows[1:])]
    ordered = sorted(periods)
    n = len(ordered)
    slow = (n + 99) // 100
    total = sum(ordered)
    peak = periods.index(ordered[-1])
    row = rows[peak]
    recorded = row["end"] - row["start"]

    def ms(ticks: int) -> float:
        return ticks * 1000 / hz

    return dict(
        notes=["Engine iteration starts include gaps between recorded spans. The last start has no following period.",
               "Segments end at the exclusive next_start_frame. Flags describe recorded spans on each starting "
               "iteration, including zero duration. False means no span and null means unavailable columns. "
               "These markers cannot establish a frame cap, focus, menu state or identical scene.",
               "Percentiles use nearest rank. Low 1% FPS is the reciprocal of the mean duration of the slowest "
               "ceil(intervals / 100) periods in seconds. Peak ties use the first frame.",
               "The other rankings use recorded spans. These timestamps cannot measure generated or displayed FPS."],
        segments=cadence_segments(rows), discontinuities=0, intervals=n, seconds=total / hz, mean_ms=ms(total) / n, avg_fps=n * hz / total,
        slowest_intervals=slow, low_1pct_fps=slow * hz / sum(ordered[-slow:]),
        percentiles_ms={name: ms(ordered[(n * rank - 1) // 1000])
                        for name, rank in (("p50", 500), ("p95", 950), ("p99", 990), ("p999", 999))},
        above_ms={label: sum(ticks * 10_000 > tenths * hz for ticks in periods)
                  for label, tenths in (("16.7", 167), ("25", 250), ("33.3", 333), ("50", 500), ("100", 1000))},
        worst=dict(frame=row["frame"], interval_ms=ms(periods[peak]), recorded_ms=ms(recorded),
                   between_ms=ms(periods[peak] - recorded)),
        displayed_fps=None, generated_fps=None,
    )


def wall_time_rank(costs: list[dict[str, int]], indices: list[int], hz: int) -> dict:
    """Rank the mean partition of measured iteration wall time."""
    waiting = ("inactive", "limit", "server_wait", "join_with_worker", "join_other")
    unknown = ("unmarked", "overlap")
    totals: dict[str, int] = {}
    for index in indices:
        for name, ticks in costs[index].items():
            totals[name] = totals.get(name, 0) + ticks
    scale = 1_000_000 / (len(indices) * hz)
    marked = sorted(((name, ticks) for name, ticks in totals.items() if name not in waiting + unknown),
                    key=lambda part: (-part[1], part[0]))
    return dict(
        frames=len(indices),
        mean_frame_us=sum(totals.values()) * scale,
        top=[dict(part=name, mean_us=ticks * scale) for name, ticks in marked[:3]],
        remaining_marked_us=sum(ticks for _, ticks in marked[3:]) * scale,
        waiting_us={name: totals.get(name, 0) * scale for name in waiting},
        unknown_us={name: totals.get(name, 0) * scale for name in unknown},
    )


def rank_windows(rows: list[dict[str, int]]) -> dict:
    """Rank observed wall time and extra time in the longest 1% of recorded iterations."""
    if len(rows) < 40 or any(a["end"] > b["start"] or a["hz"] != b["hz"]
                             for a, b in zip(rows, rows[1:])):
        raise ValueError("Need at least 40 ordered iterations on one clock")
    costs = []
    cycles = []
    gc_frames = overlapping = overlap_ticks = 0
    has_gc_timing = False
    for row in rows:
        timing = summarize(row, None)
        costs.append(_partition_ticks(row))
        if "lua_gc_peak_join_us" not in timing:
            continue
        has_gc_timing = True
        if timing["lua_gc_peak_step"] is None:
            continue
        gc_frames += 1
        overlap = peak_join_ticks(row)
        overlapping += int(overlap > 0)
        overlap_ticks += overlap
        if timing["lua_gc_cycle_end"] is not None:
            cycles.append(dict(frame=row["frame"], completing_step=row["lua_gc_steps"],
                               start_qpc=timing["lua_gc_cycle_start"], end_qpc=timing["lua_gc_cycle_end"],
                               heap_bytes=timing["lua_gc_cycle_bytes"]))
    scale = 1_000_000 / rows[0]["hz"]
    durations = [row["end"] - row["start"] for row in rows]
    order, count = duration_order(rows)
    tail = sorted(order[-count:])
    center = median(durations)
    typical = sorted(order[:-count], key=lambda i: abs(durations[i] - center))[:20]
    names = sorted(set().union(*(row.keys() for row in costs)))
    baseline = {name: median(costs[i].get(name, 0) for i in typical) for name in names}
    leaders: dict[str, list[int]] = {name: [] for name in names}
    extras: dict[str, list[float]] = {name: [] for name in names}
    for i in tail:
        delta = {name: costs[i].get(name, 0) - baseline[name] for name in names}
        peak = max(delta.values())
        unique = list(delta.values()).count(peak) == 1
        for name, value in delta.items():
            extras[name].append(value)
            if value == peak and peak > 0 and unique:
                leaders[name].append(i)
    normal = [dict(part=name, median_us=value * scale) for name, value in baseline.items() if value > 0]
    excess = [dict(part=name, median_delta_us=median(values) * scale, dominant_frames=len(leaders[name]),
                   dominant_episodes=episodes(leaders[name]))
              for name, values in extras.items() if median(values) > 0]
    opaque = dict(
        notes=[
            "Typical uses the same 20 iterations nearest the median outside the tail. The longest 1% "
            "uses iteration time, rounded up in frame count, with later frames winning ties.",
            "opaque_us spans the whole CPU pass. Recording can include PSO creation. Sort and wait measure "
            "main-thread intervals. Sorting on a worker can overlap recording. Do not add these observations.",
            "Scene counts include recorded draw commands, even empty draws. Target preparation and PSO "
            "selection can reuse bound state. Binds count actual graphics commands, including initial binds.",
            "GPU time requires a matched submission. Differences between groups do not establish a cause.",
            "Each metric uses its own measured frames, including zeros. Positive counts use reported values "
            "after timer rounding. P95 uses nearest rank. The first peak in trace order supplies peak_frame.",
        ],
        typical=opaque_window(rows, typical),
        longest_1pct=opaque_window(rows, tail),
    )
    join = dict(
        notes=[
            "The same typical 20 and full longest 1% are used here. Times are wall-clock intersections with join. "
            "They do not prove blocking, CPU use or potential savings.",
            "Each task's overlap includes execution on the main thread. Background counts only other threads. "
            "Tasks may overlap. Never sum their raw overlaps or add them to the frame partition.",
            "For frames with any task measured, the tracked union splits into main_task (takes precedence), "
            "shared_background and each solo_background. Uncovered is the rest of join. Only recorded tasks "
            "participate, so solo and uncovered can include untracked work.",
            "longest_before_last lists frames where a unique longest observed overlap ended before another "
            "overlapping task. Tied longest durations have no unique winner.",
            "Missing task spans are excluded. A measured span outside join contributes zero. If all spans are "
            "missing only join_us is known. Each sum uses its measured frames. P95 uses nearest rank. "
            "Peak ties use the first frame in trace order. over_5ms_frames uses strictly more than 5 ms.",
        ],
        typical=join_window(rows, typical),
        longest_1pct=join_window(rows, tail),
    )
    cadence = engine_cadence(rows)
    if not cadence["discontinuities"]:
        cadence["period_tails"] = period_tails(rows, costs)
        cadence["notes"].append(
            "Period tails pool matching markers across segments. Each group lists its slowest ceil(1%) "
            "start-to-start intervals, breaking ties in trace order. Only partition_us plus between_us "
            "sum to interval_us. GPU and nested sun measurements are separate.")
    report = dict(engine_cadence=cadence, tail_frames=len(tail), tail_episodes=episodes(tail),
                  typical=sorted(normal, key=itemgetter("median_us"), reverse=True)[:3],
                  tail_excess=sorted(excess, key=itemgetter("median_delta_us"), reverse=True)[:3],
                  opaque=opaque, join=join)
    report["wall_time_rank"] = dict(
        notes=[
            "Uses the same typical 20 and longest ceil(1%) iterations as the existing rankings.",
            "Means are absolute wall time per iteration. Top three, remaining marked, waiting and unknown add up.",
            "Only exclusive recorded main-thread scopes rank. A scope may still contain unmarked waits.",
            "GPU, concurrent worker work and between-iteration gaps do not count toward this partition.",
        ],
        typical=wall_time_rank(costs, typical, rows[0]["hz"]),
        longest_1pct=wall_time_rank(costs, tail, rows[0]["hz"]),
    )
    # Counts and nested wall times are diagnostics only. A capture predating
    # a group has no such section, while a measured zero remains a sample.
    move = MOVE_BASE + tuple(key for key in MOVE_SORT + MOVE_WORK + MOVE_SCHEDULER if any(key in row for row in rows))
    packets = tuple(key for key in SUN_PACKETS if any(key in row for row in rows))
    accum = tuple(key for key in SUN_ACCUM if any(key in row for row in rows))
    for name, keys, note in (
        ("move", move, "Inclusive level calls inside FrameMove. Repeated calls accumulate within a frame. "
         "A missing measurement can mean the call was skipped. These durations are already inside the frame partition."),
        ("gc_steps", GC_DETAILS, "Parallel Lua GC calls inside the worker. Step times include profiling overhead."),
        ("sun", (*SUN_DETAILS, *packets, *accum), "Nested CPU work across sun passes and cascades. These times overlap."),
    ):
        if any(key in row for row in rows for key in keys):
            notes = [note]
            section: dict[str, object] = dict(notes=notes, typical=detail_window(rows, sorted(typical), keys),
                                               longest_1pct=detail_window(rows, tail, keys))
            if name == "move" and any(key in move for key in MOVE_WORK):
                notes.append("Objects.Update and scheduler times charge nested calls to the innermost of the two. "
                             "Only work on the FrameMove thread is measured. Worker scheduler phases are excluded. "
                             "Level calls may include these times. Do not add them to the frame partition.")
            if name == "move" and any(key in move for key in MOVE_SCHEDULER):
                notes.append("Scheduler time splits into CActor updates outside their own binder dispatch, "
                             "that dispatch (including route checks), and other scheduler work. "
                             "These are parts of move_scheduler_us. A skipped scope has no sample. "
                             "CSV durations round independently to microseconds.")
            if name == "move" and any(key in move for key in MOVE_SORT):
                notes.append("Spawn sort wait measures lock acquisition after the empty check. "
                             "Spawn sort measures work under that lock. Both are included in Move.")
            if name == "sun":
                if packets:
                    notes.append("Packets count queued static and dynamic entries across views, priorities and "
                                 "shader passes before depth reuse. They exclude separate sorted lists and grass. "
                                 "Actual draw counts can differ.")
                if accum:
                    notes.append("Far accumulation includes direct lighting and graphics pipeline creation on "
                                 "the recording thread. These times can overlap. Creation counts include attempts.")
                section["far_history"] = far_history(rows, packets)
            report[name] = section
    if has_gc_timing:
        report["gc_timing"] = dict(
            notes=["Peak is the first longest parallel call in each frame, numbered from one.",
                   "Overlap with Join includes concurrent work and is not additive.",
                   "Only parallel calls reporting completion appear here. Bounds cover that call. "
                   "Heap bytes are Lua-reported usage immediately afterwards."],
            measured_frames=gc_frames, overlapping_frames=overlapping,
            peak_join_total_us=round(overlap_ticks * scale, 3), observed_cycle_completions=cycles)
    return report


def write_outputs(outputs: list[tuple[Path, bytes]]) -> None:
    # Exclusive creation protects existing reports even if a path becomes
    # occupied after validation. Leave both names reusable on an I/O failure.
    created: list[Path] = []
    try:
        for path, data in outputs:
            with path.open("xb") as stream:
                created.append(path)
                stream.write(data)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rank", action="store_true", help="report start-to-start engine cadence by contiguous limiter and opaque spans, observed CPU intervals and longest one percent excess, "
                        "with join, opaque, sun and parallel Lua GC details when recorded")
    parser.add_argument("--lua-log", type=Path, help="single paired log with the matching saved CSV name, "
                        "then one Lua report. Adds observed self time and up to five nested rows as JSON. "
                        "Every frame in the Lua window is required. Outside it, measurements are blank. "
                        "Partial frames lost calls or crossed a frame boundary.")
    parser.add_argument("--require-pair", action="store_true",
                        help="require --lua-log and the same 3600 consecutive frame IDs in both inputs")
    parser.add_argument("--match-lua-profiler", type=Path, metavar="PREVIOUS_CSV",
                        help="require the same known Lua profiler as every row of a previous selected CSV. "
                        "Checks measurement generation only. Untagged captures remain readable without this option.")
    parser.add_argument("--lua-report", type=Path, help="write a separate new JSON file for all trace frames "
                        "and the longest 1%% by wall time. Requires --lua-log. Does not change the selected CSV.")
    args = parser.parse_args()
    if args.require_pair and not args.lua_log:
        parser.error("--require-pair requires --lua-log")
    if args.match_lua_profiler and not args.lua_log:
        parser.error("--match-lua-profiler requires --lua-log")
    if args.lua_report and not args.lua_log:
        parser.error("--lua-report requires --lua-log")
    if args.lua_report and args.output.resolve() == args.lua_report.resolve():
        parser.error("Use separate new paths for the selected CSV and Lua report")
    for path in (args.output, args.lua_report):
        if path and (path.exists() or not path.parent.is_dir()):
            parser.error(f"Expected a new file in an existing directory: {path}")
    with args.trace.open(encoding="utf-8-sig", newline="") as stream:
        rows = [{key: int(value) for key, value in row.items()} for row in csv.DictReader(stream)]
    selected = select(rows)
    outputs: list[tuple[Path, bytes]] = []
    lua_metadata: dict[str, str] = {}
    capture = None
    if args.lua_log:
        from dx12_lua_frames import attach, window_report

        try:
            numbers = [row["frame"] for row in rows]
            capture = attach(args.lua_log, args.trace, numbers, selected, require_pair=args.require_pair)
            if args.match_lua_profiler:
                try:
                    capture.match_profiler(args.match_lua_profiler)
                except (OSError, ValueError, csv.Error) as error:
                    parser.error(f"--match-lua-profiler: {error}")
            lua_metadata = dict(lua_profiler=capture.profiler, lua_comparison=capture.comparison_note())
            if args.lua_report:
                frames = capture.frames
                order, count = duration_order(rows)
                tail = [numbers[i] for i in sorted(order[-count:])]
                gc = {row["frame"]: gc_tail_us(row) for row in rows}
                report = dict(
                    **lua_metadata,
                    notes=[
                        "Longest 1% uses trace wall time, rounded up, with later frames winning ties.",
                        "Observed self includes uninstrumented calls and probe cost. Do not add it to frame stages.",
                        "Lua statistics include partial observations and exclude unknown frames. Percentiles use nearest rank.",
                        "Keys are displayed by shown self time. confirmed_rank requires strict separation of bounds. "
                        "Cut rows count toward coverage but have no reliable identity.",
                        "Shown self sums printed rows. For coverage, a frame with no omissions contributes its full "
                        "total. Otherwise the printed row sum is capped at that frame's total to allow for rounding.",
                        "Bounds apply to sums of per-frame times rounded to 0.001 us under the exporter's unique-key "
                        "top-five contract. A missing key cannot exceed the fifth time or the omitted total with rounding.",
                        "Bounds are null for populations with missing frames, lost or crossing calls, or cut keys.",
                        "GC tail covers all trace frames after join start and other tracked workers, while GC runs. "
                        "It is not a predicted saving.",
                    ],
                    all=window_report(numbers, frames, gc),
                    longest_1pct=window_report(tail, frames, gc),
                )
                text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
                outputs.append((args.lua_report, text.encode("utf-8")))
        except (OSError, ValueError) as error:
            parser.error(f"--lua-log: {error}")
    try:
        ranking = None
        if args.rank:
            ranked = rank_windows(rows)
            cadence = ranked["engine_cadence"]
            if capture is not None and "period_tails" in cadence:
                for group in cadence["period_tails"]:
                    capture.annotate(group["slowest"], encode_top=False)
                cadence["notes"].append(
                    "Lua observations belong to the starting frame. They can span several stages and include "
                    "uninstrumented work inside callbacks. Do not add them to the partition or attribute them "
                    "to a specific stage. Partial observations lost calls or crossed a frame boundary.")
            ranking = json.dumps({**ranked, **lua_metadata}, indent=2)
        status = f"{len(rows)} CPU rows, {sum(r['fence'] > 0 for r in rows)} matched GPU results"
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=list(selected[0]))
        writer.writeheader()
        writer.writerows(selected)
        outputs.append((args.output, buffer.getvalue().encode("utf-8")))
        write_outputs(outputs)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if ranking:
        print(ranking)
    elif lua_metadata:
        print(f"Lua profiler {lua_metadata['lua_profiler']}. {lua_metadata['lua_comparison']}")
    print(status)


if __name__ == "__main__":
    main()
