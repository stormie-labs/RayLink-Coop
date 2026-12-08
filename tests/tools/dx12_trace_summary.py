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
import json
from pathlib import Path
from statistics import median

WORKERS = ("pre_render", "transforms", "bones", "game", "lua_gc")
STAGES = ("move", "render", "output", "join", "sound", "portal", "static", "dynamic", "sun", "combine")


def summarize(row: dict[str, int], previous_wait: int | None) -> dict:
    hz = row["hz"]
    start, end = row["start"], row["end"]
    if hz <= 0 or not start < end or not start <= row["join_start"] <= row["join_end"] <= end:
        raise ValueError(f"Invalid frame bounds at {row['frame']}")

    def us(ticks: int) -> float:
        return round(ticks * 1_000_000 / hz, 3)

    total = row["fence_wait_total_us"]
    result = dict(frame=row["frame"], main_tid=row["tid"], start_qpc=start, frame_us=us(end - start),
                  fence=row["fence"], marked_gpu_us=row["marked_gpu_us"] if row["fence"] else None,
                  fence_wait_delta_us=total - previous_wait if previous_wait is not None and
                  total >= previous_wait >= 0 else None)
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
    for key in ("opaque_static_packets", "opaque_static_sort_us", "opaque_static_record_us",
                "opaque_dynamic_packets", "opaque_dynamic_sort_us", "opaque_dynamic_record_us",
                "opaque_sort_waits", "opaque_sort_wait_us", "opaque_pso_creates",
                "opaque_pso_create_us", "opaque_pso_max_us"):
        if key in row:
            result[key] = row[key] if row[key] >= 0 else None
    for key in ("submit_us", "present_us", "opaque_gpu_us", "sun_gpu_us", "combine_gpu_us"):
        value = row.get(key, -1)
        result[key] = value if value >= 0 else None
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


def rank_windows(rows: list[dict[str, int]]) -> dict:
    """Rank observed wall time and extra time in the longest 1% of recorded iterations."""
    if len(rows) < 40 or any(a["end"] > b["start"] or a["hz"] != b["hz"]
                             for a, b in zip(rows, rows[1:])):
        raise ValueError("Need at least 40 ordered iterations on one clock")
    costs = [partition_ticks(row) for row in rows]
    scale = 1_000_000 / rows[0]["hz"]
    durations = [row["end"] - row["start"] for row in rows]
    order = sorted(range(len(rows)), key=durations.__getitem__)
    count = (len(rows) + 99) // 100
    tail = sorted(order[-count:])
    center = median(durations)
    typical = sorted(order[:-count], key=lambda i: abs(durations[i] - center))[:20]
    names = sorted(set().union(*(row.keys() for row in costs)))
    baseline = {name: median(costs[i].get(name, 0) for i in typical) for name in names}
    leaders: dict[str, list[int]] = {name: [] for name in names}
    extras = {name: [] for name in names}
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
    return dict(tail_frames=len(tail), tail_episodes=episodes(tail),
                typical=sorted(normal, key=lambda x: -x["median_us"])[:3],
                tail_excess=sorted(excess, key=lambda x: -x["median_delta_us"])[:3])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rank", action="store_true", help="rank observed CPU intervals and longest one percent excess")
    parser.add_argument("--lua-log", type=Path, help="single paired log with the matching saved CSV name, "
                        "then one Lua report. Adds observed self time and up to five nested rows as JSON. "
                        "Every frame in the Lua window is required. Outside it, measurements are blank. "
                        "Partial frames lost calls or crossed a frame boundary.")
    parser.add_argument("--require-pair", action="store_true",
                        help="require --lua-log and the same 3600 consecutive frame IDs in both inputs")
    args = parser.parse_args()
    if args.require_pair and not args.lua_log:
        parser.error("--require-pair requires --lua-log")
    with args.trace.open(encoding="utf-8-sig", newline="") as stream:
        rows = [{key: int(value) for key, value in row.items()} for row in csv.DictReader(stream)]
    selected = select(rows)
    if args.lua_log:
        from dx12_lua_frames import attach

        try:
            attach(args.lua_log, args.trace, [row["frame"] for row in rows], selected, require_pair=args.require_pair)
        except (OSError, ValueError) as error:
            parser.error(f"--lua-log: {error}")
    if args.rank:
        print(json.dumps(rank_windows(rows), indent=2))
    with args.output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(selected[0]))
        writer.writeheader()
        writer.writerows(selected)
    print(f"{len(rows)} CPU rows, {sum(bool(r['fence']) for r in rows)} matched GPU results")


if __name__ == "__main__":
    main()
