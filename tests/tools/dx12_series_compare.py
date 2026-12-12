"""Compare complete 120-second engine captures in a bench181 archive."""

import argparse
import csv
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from dx12_series import read

EXE = r"bin\anomalycoopdx12avx.exe"
PROFILE = re.compile(r"appdata_181([ab])[0-9a-f]{8}\Z")
METRICS = ("mean_fps", "mean_ms", "p99_ms", "low_1_fps")


@dataclass(frozen=True)
class Scenario:
    save: str = "marsh181"
    level: str = "k00_marsh"
    resolution: str = "1920x1080"

    def __post_init__(self) -> None:
        if not (re.fullmatch(r"[a-z0-9_]+", self.save)
                and re.fullmatch(r"[a-z0-9_]+", self.level)
                and re.fullmatch(r"[1-9][0-9]*x[1-9][0-9]*", self.resolution)):
            raise ValueError("invalid scenario parameters")


@dataclass(frozen=True)
class Capture:
    profile: str
    label: str
    exe: str
    inputs: dict[str, str]
    arguments: str
    trace_hash: str
    hz: int
    start: int
    end: int
    metrics: dict[str, float]


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig").strip()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def input_manifest(path: Path, save: str, fs: str) -> dict[str, str]:
    def entries(pairs: list[tuple[str, object]]) -> dict[str, str]:
        result = {}
        for key, value in pairs:
            key = key.replace("/", "\\").casefold()
            require(key not in result, "duplicate manifest key")
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError("invalid manifest hash")
            result[key] = value
        return result

    manifest = json.loads(text(path), object_pairs_hook=entries)
    pinned = {EXE, r"appdata\user.ltx", rf"appdata\savedgames\{save}.scop", fs.casefold()}
    if not isinstance(manifest, dict) or not pinned <= manifest.keys():
        raise ValueError("incomplete input manifest")
    return manifest


def load(root: Path, profile: str, scenario: Scenario) -> Capture:
    match = PROFILE.fullmatch(profile)
    if match is None:
        raise ValueError("invalid archive profile name")
    path = root / profile
    require(path.resolve() == path, f"foreign archive profile {profile}")
    try:
        error_record = path / "errors.txt"
        require(not (error_record.exists() or error_record.is_symlink()), "archive has a capture error record")
        label = text(path / "label.txt")
        require(label == match[1].upper(), "label does not match profile")
        pid = text(path / "pid.txt")
        require(bool(re.fullmatch(r"[1-9][0-9]*", pid)), "invalid PID")
        traces = list(path.glob("frame_probe_*.csv"))
        logs = list(path.glob("xray_*.log"))
        require(len(traces) == len(logs) == 1, "expected exactly one trace and one game log")
        trace, log = traces[0], logs[0]
        require(bool(re.fullmatch(rf"frame_probe_{pid}_series_[1-9][0-9]*\.csv", trace.name)),
                "trace does not match PID and series capture mode")

        arguments = text(path / "arguments.txt")
        args = arguments.split()
        fs = re.search(r"(?:^| )-fsltx ([a-z0-9_]+\.ltx)(?: |$)", arguments)
        if fs is None or args.count("-fsltx") != 1:
            raise ValueError("missing or ambiguous setup flag")
        required = ("-coop_perf", "-coop_perf_series", "-start", "client(localhost)",
                    f"server({scenario.save}/single/alife/load)")
        require(all(args.count(flag) == 1 for flag in required) and
                not any(flag.startswith(("-coop_perf_frames", "-coop_perf_registrations")) for flag in args),
                "arguments are not a single-player continuous series")
        inputs = input_manifest(path / "inputs.json", scenario.save, fs[1])

        # Logs can contain local paths and player data. Validate the command without echoing it.
        game = log.read_text(encoding="utf-8-sig", errors="replace")
        launcher = root / (profile + ".log")
        require(launcher.is_file(), "missing launcher log")
        exe_path = (f"/{profile}/" + EXE).replace("\\", "/")
        expected = arguments.replace("\\", "/").casefold()
        launch_lines = launcher.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        commands = [line.strip().replace("\\", "/").casefold().partition(exe_path + " ")[2]
                    for line in launch_lines]
        require([command for command in commands if command] == [expected],
                "launcher log does not confirm one matching command")
        sep = r"[/\\]"
        profile_root = rf"{sep}{profile}{sep}"
        save_path = rf"{profile_root}appdata{sep}savedgames{sep}{scenario.save}\.scop"
        trace_path = rf"{profile_root}appdata{sep}logs{sep}{re.escape(trace.name)}"
        markers = (
            (rf"\b{scenario.save} is successfully loaded[^\r\n]*{save_path}\b", "save and profile"),
            (rf"Loading HOM: .*[/\\]{re.escape(scenario.level)}[/\\]level\.hom\b", "level"),
            (rf"\bdevice {re.escape(scenario.resolution)}\b", "resolution"),
            (r"\brs_v_sync[ \t]+off\b", "VSync"),
            (r"\br__framelimit[ \t]+0\b", "foreground frame cap"),
            (r"\br__background_framelimit[ \t]+0\b", "background frame cap"),
            (r"\br__graphics_api_active\s+dx12\b", "renderer"),
            (r"\[coop-perf\] series armed\b", "arming"),
            (r"\[frame-series\] complete\b", "completion"),
            (rf"\[frame-probe\] saved [^\r\n]*{trace_path}\b", "trace write and profile"),
        )
        for marker, description in markers:
            require(bool(re.search(marker, game, re.I)), f"missing runtime confirmation of {description}")
        require(not re.search(r"FATAL ERROR|\[frame-series\] incomplete|\[coop-perf\] !", game, re.I),
                "game log contains a failed capture")
        for flag, description in (("r4_framegen_active", "frame generation"),
                                  ("r4_upscaler_active", "upscaler")):
            values = re.findall(rf"^[ \t]*{flag}[ \t]+([^\r\n]*)", game, re.I | re.M)
            require({value.strip().casefold() for value in values} == {"off"},
                    f"missing or conflicting runtime confirmation of {description} off")
        require(not re.search(r"\brs_v_sync\s+on\b", game, re.I)
                and not re.search(r"\br__graphics_api_active[ \t]+dx(?!12\b)[0-9]+", game, re.I)
                and not re.search(r"\br__(?:background_)?framelimit[ \t]+[1-9][0-9]*\b", game, re.I),
                "game log contains conflicting runtime settings")
        try:
            stats = read(trace)
        except (ValueError, UnicodeError, csv.Error) as error:
            raise ValueError("invalid or incomplete 120-second trace") from error
        with trace.open("rb") as stream:
            hz = int(stream.readline().split(b",")[1])
            stream.seek(0)
            trace_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        start = int(trace.stem.rsplit("_", 1)[1])
        return Capture(profile, label, inputs.pop(EXE), inputs, arguments, trace_hash, hz, start,
                       start + round(stats["elapsed_s"] * hz), {key: stats[key] for key in METRICS})
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{profile}: incomplete or unreadable archive") from error
    except ValueError as error:
        raise ValueError(f"{profile}: {error}") from error


def paired(first: Capture, second: Capture, *, normalize: bool) -> dict:
    a, b = (second, first) if normalize and first.label == "B" else (first, second)
    return {
        "profiles": [first.profile, second.profile], "order": first.label + second.label,
        "reference": a.metrics, "comparison": b.metrics,
        "delta": {key: b.metrics[key] - a.metrics[key] for key in METRICS},
    }


def summary(pairs: list[dict]) -> dict:
    return {
        "pairs": pairs,
        "median_delta": {key: median(p["delta"][key] for p in pairs) for key in METRICS} if pairs else None,
        "max_abs_delta": {key: max(abs(p["delta"][key]) for p in pairs) for key in METRICS} if pairs else None,
    }


def compare(root: Path, aa: list[tuple[str, str]], ab: list[tuple[str, str]],
            *, scenario: Scenario = Scenario(), min_aa: int = 1, min_ab: int = 5) -> dict:
    require(min_aa >= 1 and min_ab >= 5, "need at least one A/A pair and five A/B pairs for full evidence")
    root = root.resolve()
    names = [name for pair in aa + ab for name in pair]
    require(len(names) == len(set(names)), "archive profile reused")
    captures = {name: load(root, name, scenario) for name in names}
    runs = sorted(captures.values(), key=lambda run: run.start)
    require(len({run.trace_hash for run in runs}) == len(runs), "trace reused")
    require(len({run.hz for run in runs}) <= 1, "inconsistent QPC frequency")
    require(all(a.end < b.start for a, b in zip(runs, runs[1:])), "overlapping or reused capture interval")
    require(all(run.inputs == runs[0].inputs and run.arguments == runs[0].arguments for run in runs),
            "inputs or launch arguments differ outside the EXE")
    variants = {label: {run.exe for run in runs if run.label == label} for label in ("A", "B")}
    require(all(len(hashes) <= 1 for hashes in variants.values()), "EXE changed within a variant")
    require(not variants["A"].intersection(variants["B"]), "A and B use identical executables")

    controls, comparisons = [], []
    for first, second in aa:
        a, b = captures[first], captures[second]
        require(a.label == b.label == "A" and a.start < b.start, "A/A pair must be two chronological controls")
        controls.append(paired(a, b, normalize=False))
    previous_order, previous_end = "", 0
    for first, second in ab:
        a, b = captures[first], captures[second]
        order = a.label + b.label
        require(a.label != b.label and previous_end < a.start < b.start,
                "A/B pairs must contain both variants in chronological order")
        require(order != previous_order, "A/B pair order must alternate A/B and B/A")
        previous_order, previous_end = order, b.end
        comparisons.append(paired(a, b, normalize=True))
    sufficient = len(aa) >= min_aa and len(ab) >= min_ab
    return {
        "status": "pair_count_met" if sufficient else "insufficient_pairs",
        "observed_pairs": {"aa": len(aa), "ab": len(ab)},
        "metric": "engine start to start",
        "evidence_scope": (
            "Equality covers recorded input hashes. Shared resources reached through junctions "
            "or symlinks are outside the manifest and are not independently verified."
        ),
        "required_pairs": {"aa": min_aa, "ab": min_ab},
        "delta_definition": {"aa": "second A minus first A", "ab": "B minus A"},
        "aa": summary(controls), "ab": summary(comparisons),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--aa", nargs=2, action="append", default=[], metavar=("A1", "A2"))
    parser.add_argument("--ab", nargs=2, action="append", default=[], metavar=("FIRST", "SECOND"))
    parser.add_argument("--min-aa", type=int, default=1)
    parser.add_argument("--save", default="marsh181")
    parser.add_argument("--level", default="k00_marsh")
    parser.add_argument("--resolution", default="1920x1080")
    args = parser.parse_args()
    try:
        report = compare(args.archive, [tuple(pair) for pair in args.aa], [tuple(pair) for pair in args.ab],
                         scenario=Scenario(args.save, args.level, args.resolution), min_aa=args.min_aa)
    except ValueError as error:
        parser.exit(2, f"Capture rejected: {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
