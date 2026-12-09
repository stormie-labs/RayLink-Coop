"""Join manually reviewed, locally timestamped capture evidence to travel attempts.

Keep all observations, but credit usability only when both the input response
and required image quality precede the next observed attempt on this clock.
Optional movement_start and movement_end mark one continuous reviewed movement
and turn recording. duration_ms preserves the raw span. at_least_30s credits
only a successful attempt whose recording ends before the next observed attempt.
Check frame stalls, traffic, RAM and VRAM separately in the capture.
"""
import csv
from collections import defaultdict
from pathlib import Path

OBSERVATIONS = ("scene", "input", "quality", "ack", "movement_start", "movement_end")


def attach(rows: list[dict], path: Path) -> None:
    attempts = {}
    timelines = defaultdict(list)
    for row in rows:
        row.update(observations={}, usable_ms=None, movement_window=None)
        if not row["events"]:
            continue
        source = Path(row["source"]).resolve()
        request = next((e["qpc"] for e in row["events"] if e["event"] == "request"), None)
        timelines[source, row["pid"], row["freq"]].append((row["events"][0]["qpc"], row["seq"], request))
        if request is None:
            continue
        key = (source, row["pid"], row["seq"], row["freq"], request)
        if key in attempts:
            raise ValueError(f"duplicate travel log for {key}")
        attempts[key] = row

    # A board can first appear as accepted or fade_signal. Keep that boundary
    # distinct from the next actual request. Sequence breaks same-tick ties.
    boundaries = {}
    for (source, pid, freq), times in timelines.items():
        next_attempt = next_request = None
        for first, seq, request in sorted(times, reverse=True):
            if request is not None:
                boundaries[source, pid, seq, freq, request] = next_attempt, next_request
                next_request = request
            next_attempt = first

    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = "source pid seq freq request_qpc event qpc evidence position".split()
        if sorted(reader.fieldnames or []) != sorted(columns):
            raise ValueError(f"{path}: expected columns {', '.join(columns)}")
        for record in reader:
            try:
                if None in record or not all(v and v.strip() for v in record.values()):
                    raise ValueError("empty or extra field")
                source = (path.parent / record["source"]).resolve()
                request = int(record["request_qpc"])
                key = (source, int(record["pid"]), int(record["seq"]), int(record["freq"]), request)
                if key not in attempts:
                    raise ValueError("no matching local request and clock")
                points = attempts[key]["observations"]
                event, tick = record["event"], int(record["qpc"])
                if event not in OBSERVATIONS or event in points or tick < request:
                    raise ValueError(f"invalid or repeated observation {event}")
                evidence = (path.parent / record["evidence"]).resolve()
                if not evidence.is_file():
                    raise ValueError(f"missing evidence {evidence}")
                points[event] = dict(qpc=tick, evidence=str(evidence), position=record["position"],
                                     from_request_ms=(tick - request) * 1000 / key[3])
            except ValueError as error:
                raise ValueError(f"{path} line {reader.line_num}: {error}") from error

    for key, row in attempts.items():
        points = row["observations"]
        next_attempt, next_request = boundaries[key]
        completed = row["outcome"] in ("live", "host_arrived")
        if "scene" in points:
            for event in ("input", "quality", "movement_start", "movement_end"):
                if event in points and points[event]["qpc"] < points["scene"]["qpc"]:
                    raise ValueError(f"{row['source']} attempt {row['seq']}: {event} precedes visible scene")
        if {"movement_start", "movement_end"} <= points.keys():
            end = points["movement_end"]["qpc"]
            ticks = end - points["movement_start"]["qpc"]
            if ticks < 0:
                raise ValueError(f"{row['source']} attempt {row['seq']}: movement_end precedes movement_start")
            crosses = next_attempt is not None and end >= next_attempt
            row["movement_window"] = dict(
                duration_ms=ticks * 1000 / row["freq"],
                next_request_qpc=next_request, crosses_next_request=next_request is not None and end >= next_request,
                next_attempt_qpc=next_attempt, crosses_next_attempt=crosses,
                at_least_30s=completed and not crosses and ticks >= 30 * row["freq"],
            )
        if completed and {"scene", "input", "quality"} <= points.keys():
            latest = max(points["input"], points["quality"], key=lambda point: point["qpc"])
            if next_attempt is None or latest["qpc"] < next_attempt:
                row["usable_ms"] = latest["from_request_ms"]
