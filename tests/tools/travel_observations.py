"""Join manually reviewed, locally timestamped capture evidence to travel attempts."""
import csv
from pathlib import Path


def attach(rows: list[dict], path: Path) -> None:
    attempts = {}
    for row in rows:
        row.update(observations={}, usable_ms=None)
        request = next((e["qpc"] for e in row["events"] if e["event"] == "request"), None)
        if request is None:
            continue
        key = (Path(row["source"]).resolve(), row["pid"], row["seq"], row["freq"], request)
        if key in attempts:
            raise ValueError(f"duplicate travel log for {key}")
        attempts[key] = row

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
                if event not in ("scene", "input", "quality", "ack") or event in points or tick < request:
                    raise ValueError(f"invalid or repeated observation {event}")
                evidence = (path.parent / record["evidence"]).resolve()
                if not evidence.is_file():
                    raise ValueError(f"missing evidence {evidence}")
                points[event] = dict(qpc=tick, evidence=str(evidence), position=record["position"],
                                     from_request_ms=(tick - request) * 1000 / key[3])
            except ValueError as error:
                raise ValueError(f"{path} line {reader.line_num}: {error}") from error

    for row in rows:
        points = row["observations"]
        if "scene" in points:
            for event in ("input", "quality"):
                if event in points and points[event]["qpc"] < points["scene"]["qpc"]:
                    raise ValueError(f"{row['source']} attempt {row['seq']}: {event} precedes visible scene")
        if row["outcome"] in ("live", "host_arrived") and {"scene", "input", "quality"} <= points.keys():
            row["usable_ms"] = max(points[name]["from_request_ms"] for name in ("input", "quality"))
