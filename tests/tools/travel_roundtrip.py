"""Validate S05 round trips using local markers and travel telemetry."""
import argparse
import json
import re
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from travel_summary import Mark, parse, summarize

TAG = r"[A-Za-z0-9_-]+"
STEP = r"[1-9][0-9]{0,8}"
LEVEL = r"[a-z0-9_]+"
EDGE = re.compile(rf"run=({TAG}) step=({STEP}) from=({LEVEL}) to=({LEVEL}) edge=(begin|arrived)")
MAP = re.compile(rf"run=({TAG}) step=({STEP}) map=({LEVEL}) pid=({STEP})")
LOG_ERROR = re.compile(r"\b(?:FATAL ERROR|SCRIPT (?:RUNTIME )?ERROR)\b", re.I)
TERMINAL = {"live", "host_arrived", "refused", "cancelled"}
ROUTE = ("l01_escape", "l02_garbage")


def player(lines: Iterable[str], map_log: dict[tuple[str, int], list[tuple[str, int]]], rounds: int) -> dict:
    numbered = list(enumerate(lines))
    marks: dict[int, Mark] = {}
    edges: dict[tuple[str, int], list[tuple[int, str, str, str]]] = defaultdict(list)
    for position, line in numbered:
        if LOG_ERROR.search(line):
            raise ValueError("engine or script error")
        _, tag, payload = line.partition("[travel] ")
        if tag:
            marks[position] = parse(payload)
            continue
        _, tag, payload = line.partition("[travel-step] ")
        if tag:
            match = EDGE.fullmatch(payload.strip())
            if not match:
                raise ValueError("invalid step marker")
            run, step, origin, target, edge = match.groups()
            edges[run, int(step)].append((position, origin, target, edge))
            continue
    identities = {(m.pid, m.freq, m.mode, m.role) for m in marks.values()}
    if len(identities) != 1:
        raise ValueError("missing or mixed process telemetry")
    pid, _, mode, role = identities.pop()
    if mode not in {"coop", "server"} or role not in {"host", "client"} or (mode == "server" and role != "client"):
        raise ValueError("invalid moving player mode or role")
    ticks = [mark.qpc for mark in marks.values()]
    if ticks != sorted(ticks):
        raise ValueError("local clock moved backwards")
    if len({run for run, _ in edges}) != 1:
        raise ValueError("missing, mixed or unmatched run markers")

    summaries = {row["seq"]: row for row in summarize(line for _, line in numbered)}
    attempts: dict[int, list[tuple[int, Mark]]] = defaultdict(list)
    for position, mark in marks.items():
        attempts[mark.seq].append((position, mark))

    expected = "host_arrived" if role == "host" else "live"
    if mode == "server" and map_log.keys() - edges.keys():
        raise ValueError("unmatched map process confirmation")
    last_end = -1
    visited: set[str] = set()
    rows = []
    for (run, step), events in sorted(edges.items()):
        row: dict = {"run": run, "step": step, "status": "incomplete"}
        rows.append(row)
        origin, target = ROUTE if step % 2 else ROUTE[::-1]
        if (len(events) != 2 or events[0][1:] != (origin, target, "begin")
                or events[1][1:] != (origin, target, "arrived")):
            row["issue"] = "missing, duplicate or invalid step markers"
            continue
        begin, end = events[0][0], events[1][0]
        if begin <= last_end:
            raise ValueError("local steps overlap or are out of order")
        last_end = end
        confirmations = map_log.get((run, step), [])
        if mode == "server" and (len(confirmations) != 1 or confirmations[0][0] != target
                                 or confirmations[0][1] == pid):
            row["issue"] = "missing, duplicate or inconsistent map process confirmation"
            continue
        if mode == "server":
            row["map_pid"] = confirmations[0][1]
        candidates = []
        for events_in_attempt in attempts.values():
            terminals = [(pos, mark) for pos, mark in events_in_attempt if mark.event in TERMINAL]
            start, first = events_in_attempt[0]
            stop = terminals[0][0] if terminals else float("inf")
            if start < end and stop > begin:
                candidates.append((start, first.event, terminals))
        if len(candidates) != 1:
            row["status"] = "ambiguous" if candidates else "incomplete"
            row["issue"] = "expected exactly one attempt within the step"
            continue
        start, initial_event, terminals = candidates[0]
        if not (begin < start and initial_event == "request" and len(terminals) == 1
                and terminals[0][0] < end and terminals[0][1].event == expected):
            row["issue"] = "expected a request and unique successful outcome within the step"
            continue
        attempt = summaries[terminals[0][1].seq]
        row.update(status="complete", actual_map=target, outcome=expected,
                   entry="repeat" if target in visited else "first_observed",
                   request_to_outcome_ms=attempt["request_to_outcome_ms"],
                   prepared_to_local_ready_ms=attempt["prepared_to_local_ready_ms"])
        visited.add(target)

    steps = [row["step"] for row in rows]
    if len(steps) != rounds * 2 or any(step != index for index, step in enumerate(steps, 1)):
        return dict(pid=pid, mode=mode, role=role, steps=rows, issue="step count or order differs from the requested rounds")
    return dict(pid=pid, mode=mode, role=role, steps=rows)


def map_confirmations(lines: Iterable[str]) -> dict[tuple[str, int], list[tuple[str, int]]]:
    result: dict[tuple[str, int], list[tuple[str, int]]] = defaultdict(list)
    for line in lines:
        _, tag, payload = line.partition("[travel-map] ")
        if tag:
            match = MAP.fullmatch(payload.strip())
            if not match:
                raise ValueError("invalid map process confirmation")
            run, step, level, pid = match.groups()
            result[run, int(step)].append((level, int(pid)))
    return result


def analyze(logs: Iterable[Iterable[str]], map_lines: Iterable[str] = (), *, rounds: int) -> dict:
    if rounds < 2:
        raise ValueError("rounds must be at least two")
    players = []
    try:
        maps = map_confirmations(map_lines)
    except ValueError:
        return dict(status="incomplete", issue="invalid map observer log", players=[], matched_steps=[])
    for lines in logs:
        try:
            players.append(player(lines, maps, rounds))
        except (ValueError, KeyError):
            players.append({"issue": "invalid or inconsistent local log", "steps": []})
    complete = bool(players) and all("issue" not in p and all(s["status"] == "complete" for s in p["steps"])
                                    for p in players)
    matched = []
    all_hosts = [p for p in players if p.get("role") == "host"]
    if len(players) > 1:
        valid_group = (len(all_hosts) == 1 and all(p.get("mode") == "coop" for p in players)
                       and len({p["pid"] for p in players}) == len(players))
        if valid_group:
            keys = [{(s["run"], s["step"], s["actual_map"]) for s in p["steps"] if s["status"] == "complete"}
                    for p in players]
            matched = [dict(run=run, step=step, actual_map=level)
                       for run, step, level in sorted(set.intersection(*keys))]
            complete = complete and all(k == keys[0] for k in keys)
        else:
            complete = False
    elif players and players[0].get("mode") == "coop":
        complete = False
    return dict(status="complete" if complete else "incomplete", players=players, matched_steps=matched,
                notes=["First observed entry is scoped to successful destination markers in this process.",
                       "Participant clocks are independent. Elapsed times describe local telemetry.",
                       "This report does not measure storage or cache state."])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--map-log", type=Path, help="separate dedicated map observer log")
    parser.add_argument("--rounds", required=True, type=int)
    args = parser.parse_args()
    if args.rounds < 2:
        parser.error("--rounds must be at least two")
    logs = []
    for index, path in enumerate(args.logs, 1):
        try:
            logs.append(path.read_text(encoding="cp1251", errors="replace").splitlines())
        except OSError:
            parser.exit(2, f"unable to read local log {index}\n")
    try:
        map_lines = args.map_log.read_text(encoding="cp1251", errors="replace").splitlines() if args.map_log else []
    except OSError:
        parser.exit(2, "unable to read map observer log\n")
    report = analyze(logs, map_lines, rounds=args.rounds)
    print(json.dumps(report, indent=2))
    if report["status"] != "complete":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
