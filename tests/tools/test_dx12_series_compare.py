import csv
import json
from pathlib import Path

import pytest

from dx12_series_compare import compare

EXE = r"bin\AnomalyCoopDX12AVX.exe"
ARGS = ("-fsltx fsgame_181.ltx -smap2048 -coop_nick MarshTester -silent_error_mode "
        "-coop_perf -coop_perf_series -start server(marsh181/single/alife/load) client(localhost)")


def archive(root: Path, label: str, index: int, period: int = 20) -> str:
    name = f"appdata_181{label.lower()}{index:08x}"
    path = root / name
    path.mkdir()
    pid = 100 + index
    tick = 1 + index * 200_000
    trace = f"frame_probe_{pid}_series_{tick}.csv"
    files = {EXE: ("a" if label == "A" else "b") * 64}
    for key in (r"appdata\user.ltx", r"appdata\savedgames\marsh181.scop", "fsgame_181.ltx"):
        files[key] = "c" * 64
    (path / "inputs.json").write_text(json.dumps(files))
    (path / "label.txt").write_text(label)
    (path / "arguments.txt").write_text(ARGS)
    (root / (name + ".log")).write_text(f"C:\\stand\\{name}\\{EXE} {ARGS}\n")
    (path / "pid.txt").write_text(str(pid))
    (path / "xray_probe.log").write_text(
        "Loading HOM: levels\\k00_marsh\\level.hom\n"
        f"marsh181 is successfully loaded from C:\\stand\\{name}\\appdata\\savedgames\\marsh181.scop\n"
        "device 1920x1080\n"
        "r4_framegen_active off\n"
        "r4_upscaler_active off\n"
        "rs_v_sync off\n"
        "r__framelimit 0\n"
        "r__background_framelimit 0\n"
        "r__graphics_api_active dx12\n"
        "[coop-perf] series armed\n"
        "[frame-series] complete\n"
        f"[frame-probe] saved C:\\stand\\{name}\\appdata\\logs\\{trace}\n"
    )
    count = (120_000 + period - 1) // period + 1
    with (path / trace).open("w", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["qpc_hz", 1000, count])
        writer.writerow(["frame", "start_qpc"])
        writer.writerows((i, tick + period * i) for i in range(count))
    return name


def test_independent_pairs(tmp_path: Path) -> None:
    a = [archive(tmp_path, "A", i, 20 + i % 2) for i in (0, 1, 2, 3, 4, 7)]
    b = [archive(tmp_path, "B", i, 16) for i in (5, 6)]
    report = compare(tmp_path, [(a[0], a[1]), (a[2], a[3])], [(a[4], b[0]), (b[1], a[5])])
    assert report["status"] == "insufficient_pairs"
    assert report["ab"]["pairs"][0]["delta"]["mean_fps"] == pytest.approx(12.5)
    assert report["ab"]["pairs"][1]["delta"]["mean_ms"] == pytest.approx(-5)
    assert report["ab"]["median_delta"]["p99_ms"] == pytest.approx(-4.5)
    assert report["aa"]["max_abs_delta"]["low_1_fps"] > 0


def test_insufficient_pairs(tmp_path: Path) -> None:
    a = archive(tmp_path, "A", 0)
    b = archive(tmp_path, "B", 1)
    report = compare(tmp_path, [], [(a, b)])
    assert report["status"] == "insufficient_pairs"
    assert report["aa"]["median_delta"] is None


def test_refuses_reuse(tmp_path: Path) -> None:
    a = archive(tmp_path, "A", 0)
    b = archive(tmp_path, "B", 1)
    with pytest.raises(ValueError, match="reused"):
        compare(tmp_path, [], [(a, b), (a, b)])


@pytest.mark.parametrize("kind", ["inputs", "exe", "runtime", "profile", "arguments"])
def test_refuses_incomparable_evidence(tmp_path: Path, kind: str) -> None:
    a = archive(tmp_path, "A", 0)
    b = archive(tmp_path, "B", 1)
    path = tmp_path / b
    if kind in ("inputs", "exe"):
        manifest = path / "inputs.json"
        files = json.loads(manifest.read_text())
        files[r"appdata\user.ltx" if kind == "inputs" else EXE] = "a" * 64
        manifest.write_text(json.dumps(files))
    elif kind == "arguments":
        (path / "arguments.txt").write_text(ARGS + " -secret DO_NOT_PRINT")
        (tmp_path / (b + ".log")).write_text(f"C:\\stand\\{b}\\{EXE} {ARGS}\n")
    else:
        log = path / "xray_probe.log"
        old = log.read_text()
        log.write_text(old.replace("r4_framegen_active off", "r4_framegen_active on") if kind == "runtime"
                       else old.replace(b, a))
    with pytest.raises(ValueError) as error:
        compare(tmp_path, [], [(a, b)])
    assert "DO_NOT_PRINT" not in str(error.value)


def test_five_alternating_pairs_meet_plan(tmp_path: Path) -> None:
    aa = [(archive(tmp_path, "A", 0), archive(tmp_path, "A", 1))]
    ab = []
    for i, labels in enumerate(("AB", "BA", "AB", "BA", "AB")):
        ab.append(tuple(archive(tmp_path, label, 2 * i + j + 2) for j, label in enumerate(labels)))
    assert compare(tmp_path, aa, ab)["status"] == "pair_count_met"
    assert compare(tmp_path, aa, ab, min_aa=2)["status"] == "insufficient_pairs"


def test_rejects_repeated_pair_order(tmp_path: Path) -> None:
    a0, b0, a1, b1 = (archive(tmp_path, label, i) for i, label in enumerate("ABAB"))
    with pytest.raises(ValueError, match="alternate"):
        compare(tmp_path, [], [(a0, b0), (a1, b1)])


def test_rejects_overlapping_qpc_intervals(tmp_path: Path) -> None:
    a = archive(tmp_path, "A", 0)
    b = archive(tmp_path, "B", 1)
    directory = tmp_path / b
    trace = next(directory.glob("frame_probe_*.csv"))
    shifted_trace = trace.with_name(trace.name.replace("200001", "100001"))
    rows = trace.read_text().splitlines()
    shifted_trace.write_text("\n".join(rows[:2] + [
        f"{frame},{int(tick) - 100000}" for frame, tick in (line.split(",") for line in rows[2:])
    ]) + "\n")
    trace.unlink()
    log = directory / "xray_probe.log"
    log.write_text(log.read_text().replace(trace.name, shifted_trace.name))
    with pytest.raises(ValueError, match="overlapping"):
        compare(tmp_path, [], [(a, b)])


@pytest.mark.parametrize("kind", ["errors", "no_launcher", "upscaler_missing", "upscaler_conflict", "fg_conflict"])
def test_rejects_missing_or_conflicting_proof(tmp_path: Path, kind: str) -> None:
    a = archive(tmp_path, "A", 0)
    b = archive(tmp_path, "B", 1)
    directory = tmp_path / b
    if kind == "errors":
        (directory / "errors.txt").write_text("Sensitive details DO_NOT_PRINT")
    elif kind == "no_launcher":
        (tmp_path / (b + ".log")).unlink()
    else:
        log = directory / "xray_probe.log"
        contents = log.read_text()
        if kind == "upscaler_missing":
            contents = contents.replace("r4_upscaler_active off\n", "")
        elif kind == "upscaler_conflict":
            contents += "r4_upscaler_active fsr3\n"
        else:
            contents += "r4_framegen_active nvdlssg\n"
        log.write_text(contents)
    with pytest.raises(ValueError) as error:
        compare(tmp_path, [], [(a, b)])
    assert "DO_NOT_PRINT" not in str(error.value)
