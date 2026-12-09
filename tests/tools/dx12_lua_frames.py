"""Read one paired engine log. The probe filename and frame IDs are the join keys.

Self time covers only the instrumented callbacks. Inclusive rows can nest and
must never be added to each other or to the engine's wall-clock partition.
"""
from bisect import bisect_left
import csv
from dataclasses import dataclass, field
import json
import math
from pathlib import Path, PureWindowsPath
import re
from statistics import median

BEGIN = re.compile(r"begin first=(\d+) last=(\d+)(?: profiler=([a-z][a-z0-9_]{0,63}))?")
# Both versions of the timer lookup shipped before the first tagged report.
# An unmarked log cannot be assigned to either generation from its dates or times.
KNOWN_PROFILERS = {"cached_methods_v1"}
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


@dataclass
class Capture:
    frames: dict[int, Frame]
    profiler: str

    def comparison_note(self) -> str:
        if self.profiler not in KNOWN_PROFILERS:
            return "Do not compare Lua times across runs. This capture has an unverified Lua profiler."
        return ("Compare Lua times only with the same known profiler. Probe overhead is included. "
                "Check workload and frame coverage separately.")

    def match_profiler(self, selected: Path) -> None:
        """Check only the measurement generation in a previous selected CSV."""
        if self.profiler not in KNOWN_PROFILERS:
            raise ValueError(f"unverified Lua profiler in this capture ({self.profiler})")
        with selected.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.reader(stream, strict=True)
            header = next(rows, [])
            if not {"frame", "lua_self_us", "lua_profiler"} <= set(header) or len(set(header)) != len(header):
                raise ValueError("Expected a selected CSV with one lua_profiler column")
            column = header.index("lua_profiler")
            found = False
            for row in rows:
                if len(row) != len(header) or row[column] != self.profiler:
                    raise ValueError(f"Expected a complete row with profiler {self.profiler} at line {rows.line_num}")
                found = True
            if not found:
                raise ValueError("No previous rows to check for a matching profiler")


def read_frames(log: Path, trace: Path) -> Capture:
    frames: dict[int, Frame] = {}
    profiler = "unknown"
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
                first, last = int(match[1]), int(match[2])
                profiler = match[3] or "unknown"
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
    return Capture(frames, profiler)


def attach(log: Path, trace: Path, numbers: list[int], selected: list[dict], *,
           require_pair: bool = False) -> Capture:
    capture = read_frames(log, trace)
    frames = capture.frames
    # read_frames already proved that Lua exported every ID in ascending order.
    if require_pair and (len(numbers) != 3600 or numbers != list(frames)):
        raise ValueError("Require the same 3600 frame IDs in order in the CSV and Lua report")
    if frames.keys().isdisjoint(numbers):
        raise ValueError("Lua report has no frame numbers in common with this probe")
    for row in selected:
        frame = frames.get(row["frame"])
        row["lua_profiler"] = capture.profiler
        row["lua_status"] = "unknown" if frame is None else "partial" if frame.dropped or frame.crossed else "measured"
        for name in FIELDS:
            row["lua_" + name] = getattr(frame, name) if frame else None
        row["lua_top"] = json.dumps(frame.top, ensure_ascii=False, separators=(",", ":")) if frame else None
    return capture


def distribution(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    total = math.fsum(ordered)
    return dict(sum=round(total, 3), mean=round(total / len(ordered), 4),
                median=median(ordered), p95=ordered[math.ceil(.95 * len(ordered)) - 1],
                p99=ordered[math.ceil(.99 * len(ordered)) - 1], maximum=ordered[-1])


def nanoseconds(value: float) -> int:
    # The producer prints three decimals in microseconds. Bounds apply to
    # sums at this precision, including the hypothetical printed hidden rows.
    if math.ulp(value) >= .001 or round(value, 3) != value:
        raise ValueError("Invalid Lua top duration for the frame report")
    return round(value * 1000)


def hidden_cap(number: int, frame: Frame) -> int:
    """Maximum printed self time for one omitted key in this frame, in ns."""
    times = [nanoseconds(float(row["self_us"])) for row in frame.top]
    keys = [(row["group"], row["key_hex"]) for row in frame.top if not row["key_cut"]]
    if times != sorted(times, reverse=True) or len(keys) != len(set(keys)):
        raise ValueError(f"Invalid Lua top order or duplicate key at frame {number}")
    # Reconcile the printed total with rounded components. Each printed
    # value can differ from its source by half a nanosecond.
    residual = nanoseconds(frame.self_us) - sum(times)
    rounding = len(times) + 1
    if 2 * residual < -rounding:
        raise ValueError(f"Invalid Lua top total at frame {number}")
    if not frame.omitted:
        if 2 * residual > rounding:
            raise ValueError(f"Invalid Lua top total at frame {number}")
        return 0
    if 2 * (residual - frame.omitted * times[-1]) > rounding + frame.omitted:
        raise ValueError(f"Invalid Lua top omitted total at frame {number}")
    # The actual hidden sum cannot exceed residual + rounding/2. Allow
    # another half ns when expressing a single hidden value in the log.
    return min(times[-1], max(0, residual + (rounding + 1) // 2))


@dataclass
class KeyTotals:
    shown_frames: int = 0
    shown_calls: int = 0
    observed_ns: int = 0
    peak_ns: int = -1
    peak_frame: int = 0
    visible_cap_ns: int = 0

    def upper_ns(self, cap: int) -> int:
        # A key appears at most once per frame. Only frames where it was
        # absent from the top can add to its observed sum.
        return self.observed_ns + cap - self.visible_cap_ns


def window_report(numbers: list[int], frames: dict[int, Frame], gc_tail: dict[int, float]) -> dict:
    """Aggregate one trace population. Missing Lua frames never contribute zero samples."""
    known = [(n, frames[n]) for n in numbers if n in frames]
    partial = sum(bool(frame.dropped or frame.crossed) for _, frame in known)
    totals: dict[tuple[str, str], KeyTotals] = {}
    cap = shown = covered = cut = cut_rows = 0
    for number, frame in known:
        limit = hidden_cap(number, frame)
        cap += limit
        frame_shown = 0
        for row in frame.top:
            own = nanoseconds(float(row["self_us"]))
            frame_shown += own
            if row["key_cut"]:
                cut += own
                cut_rows += 1
                continue
            # Decode only for display. Different bytes can map to the same text.
            identity = str(row["group"]), str(row["key_hex"])
            item = totals.setdefault(identity, KeyTotals())
            item.shown_frames += 1
            item.shown_calls += int(row["calls"])
            item.observed_ns += own
            item.visible_cap_ns += limit
            if own > item.peak_ns:
                item.peak_ns, item.peak_frame = own, number
        # The logger rounds the total and individual rows separately. Use
        # the full total when nothing was omitted. A rounding surplus in one
        # frame must never compensate for hidden work in another.
        frame_total = nanoseconds(frame.self_us)
        shown += frame_shown
        covered += min(frame_shown, frame_total) if frame.omitted else frame_total

    unknown = len(numbers) - len(known)
    bounded = not (partial or unknown or cut_rows)
    omitted = sum(frame.omitted for _, frame in known)
    uppers = sorted(item.upper_ns(cap) for item in totals.values()) if bounded else []
    previous_low = None
    keys = []
    ordered = sorted(totals.items(), key=lambda pair: (-pair[1].observed_ns, pair[0]))
    for position, ((group, raw), item) in enumerate(ordered, 1):
        low, upper = item.observed_ns, item.upper_ns(cap)
        rank = None
        if bounded and (not omitted or cap < low):
            # Every previous lower bound must beat this upper bound. Only
            # previous keys and this key may reach this lower bound. Count
            # those intervals by binary search to avoid comparing all pairs.
            reaching = len(uppers) - bisect_left(uppers, low)
            if (previous_low is None or previous_low > upper) and reaching == position:
                rank = position
        previous_low = low
        keys.append(dict(group=group, key_hex=raw, key=decode(bytes.fromhex(raw)),
                         shown_frames=item.shown_frames, shown_calls=item.shown_calls,
                         observed_self_us=item.observed_ns / 1000,
                         upper_us=upper / 1000 if bounded else None,
                         confirmed_rank=rank,
                         peak_shown_us=item.peak_ns / 1000, peak_frame=item.peak_frame))

    observed = [frame.self_us for _, frame in known]
    total = sum(nanoseconds(value) for value in observed)
    tails = [gc_tail[n] for n in numbers]
    return dict(frames=len(numbers), measured_frames=len(known) - partial, partial_frames=partial,
                unknown_frames=unknown, observed_calls=sum(frame.calls for _, frame in known) if known else None,
                dropped=sum(frame.dropped for _, frame in known) if known else None,
                crossed=sum(frame.crossed for _, frame in known) if known else None,
                omitted_keys=omitted if known else None,
                cut_rows=cut_rows if known else None, cut_self_us=cut / 1000 if known else None,
                observed_self_us=distribution(observed), shown_self_us=shown / 1000 if known else None,
                shown_fraction=covered / total if total else None,
                gc_exclusive_tail_us=distribution(tails), gc_last_frames=sum(t > 0 for t in tails),
                unseen_key_upper_us=cap / 1000 if bounded else None,
                rank_rule="confirmed_rank is a one-based place by summed printed self time within this window. "
                          "It is null unless the bounds strictly separate this key from every other key, "
                          "including any never shown. Display order uses observed time.",
                keys=keys)
