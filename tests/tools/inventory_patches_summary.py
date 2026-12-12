"""Summarize one complete inventory probe log per fixture."""
import argparse
import json
import re
from collections.abc import Iterable, Mapping
from decimal import Decimal
from pathlib import Path
from typing import TypedDict

TAG = "[inventory-patches]"
COUNTS = {"empty": (0, 0), "same": (300, 1), "mixed": (300, 4)}
WINDOW_NAMES = ("baseline_closed", "first_open", "first_close", "repeat_open", "repeat_close")
INTEGER = r"[0-9]{1,10}"
MILLISECONDS = r"[0-9]{1,10}\.[0-9]{3}"
COUNTS_RECORD = re.compile(rf"(ready|done) fixture=([a-z]+) items=({INTEGER}) sections=({INTEGER})")
EDGE = re.compile(rf"transition=([a-z_]+) input_ms=({MILLISECONDS}) detection_ms=({MILLISECONDS}) frame=({INTEGER})")
WINDOW = re.compile(
    rf"window=([a-z_]+) visible=([01]) duration_ms=({INTEGER}) samples=({INTEGER}) "
    rf"missing=({INTEGER}) coverage=(complete|partial) period_mean_ms=({MILLISECONDS}) period_max_ms=({INTEGER})"
)


class Transition(TypedDict):
    input_ms: float
    detection_ms: float
    frame: int


class Window(TypedDict):
    visible: bool
    duration_ms: int
    samples: int
    missing: int
    coverage: str
    period_mean_ms: float
    period_max_ms: int


def window_record(record: str, name: str, visible: bool) -> Window:
    match = WINDOW.fullmatch(record)
    if not match or match[1] != name or (match[2] == "1") != visible:
        raise ValueError(f"expected window {name}")
    duration, samples, missing = map(int, match.group(3, 4, 5))
    coverage, mean, maximum = match[6], Decimal(match[7]), int(match[8])
    if (duration < 5000 or not samples or (coverage == "complete") != (missing == 0)
            or not mean <= maximum <= duration):
        raise ValueError(f"inconsistent window {name}")
    observed = mean * samples
    rounding = Decimal("0.0005") * samples
    if coverage == "complete":
        # The window ends at the first sample crossing 5000 ms.
        if duration - maximum >= 5000 or abs(observed - duration) > rounding:
            raise ValueError(f"inconsistent complete window duration for {name}")
    elif observed + rounding < maximum or observed - rounding > duration:
        raise ValueError(f"inconsistent partial window duration for {name}")
    return Window(visible=visible, duration_ms=duration, samples=samples, missing=missing,
                  coverage=coverage, period_mean_ms=float(mean), period_max_ms=maximum)


def period_delta(first: Window, second: Window) -> dict[str, float | None]:
    usable = first["coverage"] == second["coverage"] == "complete"
    return {
        "period_mean": round(second["period_mean_ms"] - first["period_mean_ms"], 3) if usable else None,
        "period_max": second["period_max_ms"] - first["period_max_ms"] if usable else None,
    }


def evidence(lines: Iterable[str], fixture: str) -> dict:
    records = []
    for line in lines:
        if re.search(r"\b(?:FATAL ERROR|SCRIPT (?:RUNTIME )?ERROR)\b", line, re.I):
            raise ValueError("engine or script error")
        _, marker, record = line.partition(TAG)
        if marker:
            if record.lstrip().startswith("error="):
                raise ValueError("inventory probe reported an error")
            if not record.startswith(" "):
                raise ValueError("malformed inventory probe record")
            records.append(record.strip())
    if len(records) != 11:
        raise ValueError("expected exactly 11 inventory probe records")
    items, sections = COUNTS[fixture]
    for index, event in ((0, "ready"), (-1, "done")):
        match = COUNTS_RECORD.fullmatch(records[index])
        if not match or match.group(1, 2) != (event, fixture) or tuple(map(int, match.group(3, 4))) != (items, sections):
            raise ValueError(f"invalid {event} fixture or item counts")

    windows = {WINDOW_NAMES[0]: window_record(records[1], WINDOW_NAMES[0], False)}
    transitions = {}
    earliest_frame = 0
    for index, name in enumerate(WINDOW_NAMES[1:], 1):
        match = EDGE.fullmatch(records[2 * index])
        if not match or match[1] != name:
            raise ValueError(f"expected transition {name}")
        elapsed, detection, frame = float(match[2]), float(match[3]), int(match[4])
        if frame < earliest_frame or detection > 8000 or elapsed > detection:
            raise ValueError(f"inconsistent transition {name}")
        transitions[name] = Transition(input_ms=elapsed, detection_ms=detection, frame=frame)
        window = window_record(records[2 * index + 1], name, bool(index % 2))
        windows[name] = window
        # Sampling starts at least one frame after detection. Every gap
        # advances by one more frame than the missing-frame counter records.
        missing = window["missing"]
        earliest_frame = frame + 1 + window["samples"] + missing + int(missing > 0)

    comparisons = {}
    for first, second in (
        ("baseline_closed", "first_open"), ("first_close", "repeat_open"),
        ("first_open", "repeat_open"), ("first_close", "repeat_close"),
    ):
        delta = period_delta(windows[first], windows[second])
        if first in transitions and windows[first]["visible"] == windows[second]["visible"]:
            delta["input"] = round(transitions[second]["input_ms"] - transitions[first]["input_ms"], 3)
            delta["detection"] = round(transitions[second]["detection_ms"] - transitions[first]["detection_ms"], 3)
        comparisons[f"{second}_minus_{first}"] = delta
    return dict(items=items, sections=sections, transitions=transitions, windows=windows,
                comparisons_ms=comparisons)


def summarize(logs: Mapping[str, Iterable[str]]) -> dict:
    if logs.keys() != COUNTS.keys():
        raise ValueError("expected one log each for empty, same and mixed")
    fixtures = {}
    for fixture in COUNTS:
        try:
            fixtures[fixture] = evidence(logs[fixture], fixture)
        except ValueError as error:
            raise ValueError(f"{fixture}: {error}") from None
    return {
        "notes": [
            "Each fixture is a single run. Deltas describe the observed windows.",
            "Period deltas require complete coverage on both sides.",
            "Transition timings measure input calls and menu state polling. Display latency is unmeasured.",
        ],
        "fixtures": fixtures,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for fixture in COUNTS:
        parser.add_argument(f"--{fixture}", type=Path, required=True)
    args = parser.parse_args()
    logs = {}
    for fixture in COUNTS:
        try:
            logs[fixture] = getattr(args, fixture).read_text(encoding="cp1251", errors="replace").splitlines()
        except OSError:
            parser.exit(2, f"{fixture}: unable to read log\n")
    try:
        report = summarize(logs)
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
