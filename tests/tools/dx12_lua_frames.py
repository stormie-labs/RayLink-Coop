"""Read one paired engine log. The probe filename and frame IDs are the join keys.

Self time covers only the instrumented callbacks. Inclusive rows can nest and
must never be added to each other or to the engine's wall-clock partition.
"""
from dataclasses import dataclass, field
import json
import math
from pathlib import Path, PureWindowsPath
import re

BEGIN = re.compile(r"begin first=(\d+) last=(\d+)")
FRAME = re.compile(r"frame frame=(\d+) calls=(\d+) self_us=([\d.]+) omitted=(\d+) dropped=(\d+) crossed=(\d+)")
ROW = re.compile(r"row frame=(\d+) group=(route|mods|mode) key_hex=((?:[0-9a-f]{2}){0,160}) "
                 r"key_cut=([01]) calls=([1-9]\d*) inclusive_us=([\d.]+) self_us=([\d.]+)")
FIELDS = ("calls", "self_us", "omitted", "dropped", "crossed")


def decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1251", errors="replace")


def duration(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("Non-finite Lua duration")
    return value


@dataclass
class Frame:
    calls: int
    self_us: float
    omitted: int
    dropped: int
    crossed: int
    top: list[dict[str, str | int | float]] = field(default_factory=list)

    def validate(self, number: int) -> None:
        shown = sum(int(row["calls"]) for row in self.top)
        if self.omitted:
            valid = len(self.top) == 5 and shown + self.omitted <= self.calls
        else:
            valid = shown == self.calls
        if not valid:
            raise ValueError(f"Incomplete Lua rows for frame {number}")


def read_frames(log: Path, trace: Path) -> dict[int, Frame]:
    frames: dict[int, Frame] = {}
    requested = saved = ended = False
    first = last = current = -1
    with log.open("rb") as stream:
        for line_no, raw in enumerate(stream, 1):
            if saved and any(marker in raw for marker in
                             (b"Starting engine...", b"Initializing File System...", b"command line ",
                              b"[xrLogger] InternalCloseLog")) and not ended:
                raise ValueError(f"Run boundary before Lua report at line {line_no}")
            if b"[frame-probe]" in raw:
                probe = decode(raw.split(b"[frame-probe]", 1)[1].strip())
                if probe.startswith("requested ") and not requested and not saved:
                    requested = True
                elif probe.startswith("saved ") and not saved:
                    name = PureWindowsPath(probe.removeprefix("saved ").strip().strip('"')).name
                    if name.casefold() != trace.name.casefold():
                        raise ValueError(f"Saved probe does not match {trace.name}")
                    saved = True
                else:
                    raise ValueError(f"Ambiguous or failed frame probe at line {line_no}")
            if b"[coop-lua-frame]" not in raw:
                continue
            text = raw.split(b"[coop-lua-frame]", 1)[1].strip().decode("ascii")
            if not saved or ended:
                raise ValueError(f"Expected one Lua report after the saved probe at line {line_no}")
            if first < 0 and (match := BEGIN.fullmatch(text)):
                first, last = map(int, match.groups())
                if not 1 <= last - first + 1 <= 3600:
                    raise ValueError(f"Invalid Lua window at line {line_no}")
            elif first >= 0 and (match := FRAME.fullmatch(text)):
                number, calls, own, omitted, dropped, crossed = match.groups()
                if not first <= int(number) <= last or int(number) <= current:
                    raise ValueError(f"Duplicate or out-of-order Lua frame at line {line_no}")
                current = int(number)
                frames[current] = Frame(int(calls), duration(own), int(omitted), int(dropped), int(crossed))
            elif match := ROW.fullmatch(text):
                number, group, key, cut, calls, inclusive, own = match.groups()
                if int(number) != current or len(frames[current].top) >= 5:
                    raise ValueError(f"Unexpected Lua row at line {line_no}")
                frames[current].top.append(dict(group=group, key=decode(bytes.fromhex(key)), key_hex=key,
                                                key_cut=int(cut), calls=int(calls), inclusive_us=duration(inclusive),
                                                self_us=duration(own)))
            elif text == "end" and frames:
                ended = True
            else:
                raise ValueError(f"Malformed Lua record at line {line_no}")
    if not ended:
        raise ValueError("Need one saved probe followed by a complete Lua report")
    # IDs are already unique and in range. The exporter writes even zero-call frames.
    expected = last - first + 1
    if len(frames) != expected:
        raise ValueError(f"Incomplete Lua window {first}..{last}, received {len(frames)} of {expected} frames")
    for number, frame in frames.items():
        frame.validate(number)
    return frames


def attach(log: Path, trace: Path, numbers: list[int], selected: list[dict], *, require_pair: bool = False) -> None:
    frames = read_frames(log, trace)
    # read_frames already proved that Lua exported every ID in ascending order.
    if require_pair and (len(numbers) != 3600 or numbers != list(frames)):
        raise ValueError("Require the same 3600 frame IDs in order in the CSV and Lua report")
    if frames.keys().isdisjoint(numbers):
        raise ValueError("Lua report has no frame numbers in common with this probe")
    for row in selected:
        frame = frames.get(row["frame"])
        row["lua_status"] = "unknown" if frame is None else "partial" if frame.dropped or frame.crossed else "measured"
        for name in FIELDS:
            row["lua_" + name] = getattr(frame, name) if frame else None
        row["lua_top"] = json.dumps(frame.top, ensure_ascii=False, separators=(",", ":")) if frame else None
