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

REGISTRATION_SCRIPT = r"[A-Za-z_][A-Za-z0-9_]{0,63}"
REGISTRATION_V1 = rf"registrations_v1:{REGISTRATION_SCRIPT}:256:[01]"
REGISTRATION_V2 = rf"registrations_v2:{REGISTRATION_SCRIPT}:256:[01]:(?:0|[1-9][0-9]{{0,15}})"
REGISTRATION_PROFILER = rf"(?:{REGISTRATION_V1}|{REGISTRATION_V2})"
BEGIN = re.compile(rf"begin first=(\d+) last=(\d+)(?: profiler=({REGISTRATION_PROFILER}|[a-z][a-z0-9_]{{0,63}}))?")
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

    def annotate(self, rows: list[dict], *, encode_top: bool) -> None:
        for row in rows:
            frame = self.frames.get(row["frame"])
            row["lua_profiler"] = self.profiler
            row["lua_status"] = "unknown" if frame is None else "partial" if frame.dropped or frame.crossed else "measured"
            for name in FIELDS:
                row["lua_" + name] = getattr(frame, name) if frame else None
            row["lua_top"] = frame.top if frame else None
            if encode_top and frame:
                row["lua_top"] = json.dumps(frame.top, ensure_ascii=False, separators=(",", ":"))

    def comparison_note(self) -> str:
        if re.fullmatch(REGISTRATION_PROFILER, self.profiler):
            _, script, limit, overflow, *calls = self.profiler.split(":")
            bucket = "overflow bucket used" if overflow == "1" else "overflow bucket unused"
            observed = f"{calls[0]} calls started in the window" if calls else "in-window call count unavailable"
            return (f"Registration timing for {script}, limit {limit}, {bucket}, {observed}. "
                    "Use this capture for attribution within the run.")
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
    if require_pair and re.fullmatch(REGISTRATION_V1, capture.profiler):
        raise ValueError("Registration capture has no in-window call count")
    if require_pair and re.fullmatch(REGISTRATION_V2, capture.profiler) and capture.profiler.endswith(":0"):
        raise ValueError("No calls from the selected Lua registration script in the capture window")
    if frames.keys().isdisjoint(numbers):
        raise ValueError("Lua report has no frame numbers in common with this probe")
    capture.annotate(selected, encode_top=True)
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


SPIKE_NS = 1_000_000


@dataclass
class WindowSpikes:
    frames: set[int] = field(default_factory=set)
    rows: int = 0
    cut: int = 0
    shown_ns: int = 0
    hidden_peak_ns: int = 0
    possible_frames: int = 0
    possible_ns: int = 0

    def add_limit(self, limit: int) -> None:
        self.hidden_peak_ns = max(self.hidden_peak_ns, limit)
        if limit > SPIKE_NS:
            self.possible_frames += 1
            self.possible_ns += limit

    def add_row(self, number: int, own: int, cut: bool) -> None:
        if own > SPIKE_NS:
            self.frames.add(number)
            self.rows += 1
            self.shown_ns += own
            self.cut += cut

    def report(self, known: bool, bounded: bool) -> dict:
        # A hidden spike implies all five shown keys also exceeded the threshold.
        # It can change a key's frame count, never the union of spike frames.
        return dict(
            threshold_us_exclusive=SPIKE_NS / 1000,
            shown_frames=len(self.frames) if known else None,
            frame_numbers=sorted(self.frames) if known else None,
            shown_rows=self.rows if known else None,
            cut_rows=self.cut if known else None,
            shown_self_us=self.shown_ns / 1000 if known else None,
            frame_count_upper=len(self.frames) if bounded else None,
            hidden_peak_upper_us=self.hidden_peak_ns / 1000 if bounded else None,
            possible_hidden_frames=self.possible_frames if bounded else None,
            unseen_key_self_upper_us=self.possible_ns / 1000 if bounded else None,
            rule="A spike uses the printed self time summed for one key in one frame, strictly above the threshold. "
                 "Calls can share that time. Inclusive time can nest and is shown only for context. "
                 "Window counts include cut rows and count each frame once. Key lists exclude cut rows. "
                 "The hidden peak bounds any omitted row. The unseen key bound sums only possible spikes "
                 "of one never-shown key. Never add key upper bounds or overlapping windows.",
        )


@dataclass
class KeyTotals:
    shown_frames: int = 0
    shown_calls: int = 0
    observed_ns: int = 0
    peak_ns: int = -1
    peak_frame: int = 0
    visible_cap_ns: int = 0
    spikes: list[dict[str, int | float]] = field(default_factory=list)
    spike_ns: int = 0
    visible_spike_limits: int = 0
    visible_spike_cap_ns: int = 0

    def add(self, number: int, row: dict[str, str | int | float], own: int, limit: int, partial: bool) -> None:
        self.shown_frames += 1
        self.shown_calls += int(row["calls"])
        self.observed_ns += own
        self.visible_cap_ns += limit
        if own > self.peak_ns:
            self.peak_ns, self.peak_frame = own, number
        if limit > SPIKE_NS:
            self.visible_spike_limits += 1
            self.visible_spike_cap_ns += limit
        if own > SPIKE_NS:
            self.spike_ns += own
            self.spikes.append(dict(frame=number, calls=int(row["calls"]), self_us=own / 1000,
                                    inclusive_us=float(row["inclusive_us"]), partial=partial))

    def spike_report(self, window: WindowSpikes, bounded: bool) -> dict:
        count = len(self.spikes)
        extra_frames = window.possible_frames - self.visible_spike_limits
        extra_ns = window.possible_ns - self.visible_spike_cap_ns
        return dict(shown_frames=count, shown_calls=sum(int(row["calls"]) for row in self.spikes),
                    shown_self_us=self.spike_ns / 1000,
                    frame_count_upper=count + extra_frames if bounded else None,
                    self_upper_us=(self.spike_ns + extra_ns) / 1000 if bounded else None,
                    rows=sorted(self.spikes, key=lambda row: row["frame"]))

    def upper_ns(self, cap: int) -> int:
        # A key appears at most once per frame. Only frames where it was
        # absent from the top can add to its observed sum.
        return self.observed_ns + cap - self.visible_cap_ns


def window_report(numbers: list[int], frames: dict[int, Frame], gc_tail: dict[int, float]) -> dict:
    """Aggregate one trace population. Missing Lua frames never contribute zero samples."""
    known = [(n, frames[n]) for n in numbers if n in frames]
    partial = sum(bool(frame.dropped or frame.crossed) for _, frame in known)
    totals: dict[tuple[str, str], KeyTotals] = {}
    spikes = WindowSpikes()
    cap = shown = covered = cut = cut_rows = 0
    for number, frame in known:
        limit = hidden_cap(number, frame)
        spikes.add_limit(limit)
        cap += limit
        frame_shown = 0
        for row in frame.top:
            own = nanoseconds(float(row["self_us"]))
            frame_shown += own
            spikes.add_row(number, own, bool(row["key_cut"]))
            if row["key_cut"]:
                cut += own
                cut_rows += 1
                continue
            # Decode only for display. Different bytes can map to the same text.
            identity = str(row["group"]), str(row["key_hex"])
            item = totals.setdefault(identity, KeyTotals())
            item.add(number, row, own, limit, bool(frame.dropped or frame.crossed))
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
                         spikes=item.spike_report(spikes, bounded),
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
                spikes=spikes.report(bool(known), bounded),
                rank_rule="confirmed_rank is a one-based place by summed printed self time within this window. "
                          "It is null unless the bounds strictly separate this key from every other key, "
                          "including any never shown. Display order uses observed time.",
                keys=keys)
