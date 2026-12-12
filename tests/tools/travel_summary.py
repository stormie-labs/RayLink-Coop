"""Report local transition intervals from RAYLINK_TRAVEL_TIMINGS logs.

One file is one clock namespace. Epoch can change within a trip and is only
a correlation hint. Live and unlock are engine events. Neither proves visible
input, presentation, or final image quality. Missing boundaries stay null.
Prepared marks local acceptance of a load screen. The latest such screen
in the attempt supplies the start for the intervals. Two end at
the screen's new-world readiness check and the local acceptance of host Enter,
in either order. Neither measures remote clocks or catch-up completion.
An optional collision timestamp is sampled by the worker after successful
publication and reported later by the new world's screen. It covers only the
level collision tree. The independent DX12 geometry timestamp follows the
close of level.geom and level.geomx. The visuals timestamp follows the CPU
loader's return and close of fsL_VISUALS. It covers the objects read up to
the first missing index. Details, sectors and deferred textures can follow.
The shader table span covers the synchronous DX12 chunk load and material
requests. Its gap to geometry file closure includes intervening work such as
title updates. No sample establishes GPU or full T4 readiness. Missing or zero
timestamps are unknown.
"""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Iterable

from travel_observations import attach
from travel_render_loads import render_loads


@dataclass(frozen=True)
class Mark:
    pid: int
    seq: int
    qpc: int
    freq: int
    mode: str
    role: str
    epoch: int
    event: str
    reason: str
    collision_ready_qpc: int = 0
    geometry_files_qpc: int = 0
    visuals_chunk_qpc: int = 0
    shader_table_begin_qpc: int = 0
    shader_table_end_qpc: int = 0


def parse(payload: str) -> Mark:
    fields: dict[str, str] = {}
    for pair in payload.split():
        name, sep, value = pair.partition("=")
        if not sep or not value or name in fields:
            raise ValueError(f"invalid travel field {name!r}")
        fields[name] = value
    mark = Mark(int(fields["pid"]), int(fields["seq"]), int(fields["qpc"]), int(fields["freq"]),
                fields["mode"], fields["role"], int(fields["epoch"]), fields["event"], fields["reason"],
                int(fields.get("collision_ready_qpc", "0")), int(fields.get("geometry_files_qpc", "0")),
                int(fields.get("visuals_chunk_qpc", "0")), int(fields.get("shader_table_begin_qpc", "0")),
                int(fields.get("shader_table_end_qpc", "0")))
    if mark.freq <= 0 or mark.pid <= 0 or min(
        mark.qpc, mark.seq, mark.epoch, mark.collision_ready_qpc, mark.geometry_files_qpc, mark.visuals_chunk_qpc,
        mark.shader_table_begin_qpc, mark.shader_table_end_qpc
    ) < 0:
        raise ValueError("invalid clock or identifier")
    return mark


def sample_ms(prepared: Mark, observed: Mark, tick: int) -> float | None:
    if prepared.qpc < tick <= observed.qpc:
        return (tick - prepared.qpc) * 1000 / observed.freq
    return None


def shader_span(prepared: Mark, observed: Mark) -> tuple[float | None, float | None, float | None]:
    begin, end = observed.shader_table_begin_qpc, observed.shader_table_end_qpc
    if not prepared.qpc < begin <= end <= observed.qpc:
        return None, None, None
    files = observed.geometry_files_qpc
    gap = (files - end) * 1000 / observed.freq if end <= files <= observed.qpc else None
    return sample_ms(prepared, observed, begin), (end - begin) * 1000 / observed.freq, gap


def screen_input_clear(marks: list[Mark], request: int | None) -> tuple[float | None, float | None]:
    """Time the global flag at the last screen release. This cannot prove usable or displayed input."""
    release_index = next((i for i in reversed(range(len(marks))) if marks[i].event == "hold_released"), None)
    if release_index is None:
        return None, None
    release = marks[release_index]
    if release.reason == "screen":
        # The flag was already clear when the screen emitted this event.
        clear = release.qpc
    elif release.reason == "script_locked":
        for mark in marks[release_index + 1:]:
            if mark.epoch != release.epoch or mark.event in ("prepared", "input_locked"):
                return None, None
            if mark.event == "input_unlocked":
                if mark.reason != "script":
                    return None, None
                clear = mark.qpc
                break
        else:
            return None, None
    else:
        return None, None
    elapsed = None if request is None or request > clear else (clear - request) * 1000 / release.freq
    return elapsed, (clear - release.qpc) * 1000 / release.freq


def report(marks: list[Mark]) -> dict:
    first = marks[0]
    request = next((m.qpc for m in marks if m.event == "request"), None)
    ended = end_epoch = movement = None
    locked = None
    held = 0
    paired = False
    missing_edge = False
    outcome = "incomplete"
    prepared = None
    local_ready_ms = host_enter_ms = collision_ms = geometry_ms = visuals_ms = None
    shader_start_ms = shader_ms = shader_gap_ms = None
    events = []
    for m in marks:
        if m.event == "input_locked":
            if locked is not None:
                missing_edge = True
            locked = m.qpc
        elif m.event == "input_unlocked":
            if locked is None:
                missing_edge = True
            else:
                held += m.qpc - locked
                locked = None
                paired = True
        if ended is None:
            if m.event == "prepared":
                prepared = m
                local_ready_ms = host_enter_ms = collision_ms = geometry_ms = visuals_ms = None
                shader_start_ms = shader_ms = shader_gap_ms = None
            elif prepared is not None and m.epoch != prepared.epoch:
                prepared = None
            elif prepared is not None:
                # Generic join/arrival and the local timeout bypass have different predicates.
                if m.event == "world_up" and m.reason in ("screen", "enter") and local_ready_ms is None:
                    local_ready_ms = (m.qpc - prepared.qpc) * 1000 / m.freq
                    collision_ms = sample_ms(prepared, m, m.collision_ready_qpc)
                    geometry_ms = sample_ms(prepared, m, m.geometry_files_qpc)
                    visuals_ms = sample_ms(prepared, m, m.visuals_chunk_qpc)
                    shader_start_ms, shader_ms, shader_gap_ms = shader_span(prepared, m)
                if m.event == "enter" and m.reason == "host" and host_enter_ms is None:
                    host_enter_ms = (m.qpc - prepared.qpc) * 1000 / m.freq
        if m.event in ("live", "host_arrived", "refused", "cancelled") and ended is None:
            outcome = m.event
            ended = m.qpc
            end_epoch = m.epoch
        if (m.event == "movement_edge" and m.reason == "actor_state" and movement is None
                and outcome in ("live", "host_arrived") and m.epoch == end_epoch):
            movement = m.qpc
        events.append(dict(event=m.event, reason=m.reason, epoch=m.epoch, qpc=m.qpc,
                           from_request_ms=None if request is None else (m.qpc - request) * 1000 / m.freq))
        if m.collision_ready_qpc:
            events[-1]["collision_ready_qpc"] = m.collision_ready_qpc
        if m.geometry_files_qpc:
            events[-1]["geometry_files_qpc"] = m.geometry_files_qpc
        if m.visuals_chunk_qpc:
            events[-1]["visuals_chunk_qpc"] = m.visuals_chunk_qpc
        if m.shader_table_begin_qpc:
            events[-1]["shader_table_begin_qpc"] = m.shader_table_begin_qpc
        if m.shader_table_end_qpc:
            events[-1]["shader_table_end_qpc"] = m.shader_table_end_qpc
    screen_clear_ms, script_tail_ms = screen_input_clear(marks, request)
    complete_holds = paired and not missing_edge and locked is None
    elapsed = None
    if request is not None and ended is not None and ended >= request:
        elapsed = (ended - request) * 1000 / first.freq
    request_motion_ms = outcome_motion_ms = None
    if movement is not None and ended is not None:
        outcome_motion_ms = (movement - ended) * 1000 / first.freq
        if request is not None and request <= ended:
            request_motion_ms = (movement - request) * 1000 / first.freq
    return dict(pid=first.pid, seq=first.seq, mode=first.mode, role=first.role, freq=first.freq,
                outcome=outcome, request_to_outcome_ms=elapsed,
                request_to_live_ms=elapsed if outcome == "live" else None,
                prepared_to_collision_ready_ms=collision_ms, prepared_to_geometry_files_ms=geometry_ms,
                prepared_to_visuals_chunk_ms=visuals_ms,
                prepared_to_shader_table_begin_ms=shader_start_ms, shader_table_ms=shader_ms,
                shader_table_end_to_geometry_files_ms=shader_gap_ms,
                prepared_to_local_ready_ms=local_ready_ms, prepared_to_host_enter_ms=host_enter_ms,
                request_to_movement_edge_ms=request_motion_ms, outcome_to_movement_edge_ms=outcome_motion_ms,
                request_to_screen_input_clear_ms=screen_clear_ms, screen_script_tail_ms=script_tail_ms,
                observed_locked_ms=held * 1000 / first.freq if complete_holds else None, events=events)


def summarize(lines: Iterable[str]) -> list[dict]:
    trips: dict[tuple[int, int], list[Mark]] = {}
    requests: set[tuple[int, int]] = set()
    for number, line in enumerate(lines, 1):
        _, marker, payload = line.partition("[travel] ")
        if not marker:
            continue
        try:
            m = parse(payload)
            key = (m.pid, m.seq)
            trip = trips.setdefault(key, [])
            if trip:
                last = trip[-1]
                if (m.freq, m.mode, m.role) != (last.freq, last.mode, last.role) or m.qpc < last.qpc:
                    raise ValueError("inconsistent transition clock or participant")
            if m.event == "request":
                if key in requests:
                    raise ValueError("duplicate request for the same process and sequence")
                requests.add(key)
            trip.append(m)
        except (KeyError, ValueError) as error:
            raise ValueError(f"line {number}: {error}") from error
    return [report(trip) for trip in trips.values()]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--render-loads", action="store_true", help=(
        "report each [DX12-load] line independently, even without travel timing. "
        "Use one log per process. Matching load IDs attach inclusive shader diagnostics. "
        "Legacy unkeyed details are ignored. No travel attempt is inferred."
    ))
    mode.add_argument("--observations", type=Path, help=(
        "reviewed evidence CSV with scene, input, quality, ack and optional movement_start / movement_end "
        "for one continuous movement and turn recording (30 s in a completed attempt before the next local "
        "attempt, even if its request is missing, telemetry reviewed separately)"
    ))
    args = parser.parse_args(argv)
    rows: list[dict] = []
    for path in args.logs:
        try:
            with path.open(encoding="utf-8-sig", errors="replace") as stream:
                records = render_loads(stream) if args.render_loads else summarize(stream)
            if not records:
                raise ValueError("no travel events")
            rows.extend(dict(source=str(path), **record) for record in records)
        except (OSError, ValueError) as error:
            parser.error(f"{path}: {error}")
    if args.observations:
        try:
            attach(rows, args.observations)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
