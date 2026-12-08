"""Join the paired route log only to the engine probe that saved this CSV."""
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

from dx12_trace_fixture import sample

TOOL = Path(__file__).with_name("dx12_trace_summary.py")
SAVED = r"* [frame-probe] saved Game Logs\frame_probe_17_700.csv"
TAG = "[coop-lua-frame] "
BEGIN = TAG + "begin first=37 last=37"
SINGLE = TAG + "begin first=39 last=39"
WINDOW = TAG + "begin first=37 last=39"
EMPTY = TAG + "frame frame=37 calls=0 self_us=0.000 omitted=0 dropped=0 crossed=0"
FRAME = TAG + "frame frame=39 calls=3 self_us=25.000 omitted=0 dropped=1 crossed=2"
CHILD = TAG + "row frame=39 group=mode key_hex=6368696c64 key_cut=0 calls=2 inclusive_us=20.000 self_us=20.000"
PARENT = TAG + "row frame=39 group=route key_hex=f2e5f1f2 key_cut=0 calls=1 inclusive_us=25.000 self_us=5.000"
END = TAG + "end"


def run(work, *args):
    trace = work / "frame_probe_17_700.csv"
    with trace.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(sample(0)))
        writer.writeheader()
        writer.writerows(sample(i) for i in range(40))
    return subprocess.run([sys.executable, "-B", TOOL, trace, work / "out.csv", *args],
                          capture_output=True, text=True, timeout=15)


def export(work, lines):
    log = work / "game.log"
    log.write_bytes(b"\xff unrelated\n" + "".join(f"[21:00:00] {s}\n" for s in lines).encode())
    return run(work, "--lua-log", log, "--rank")


def test_rank_cli_without_lua_keeps_old_columns(tmp_path):
    result = run(tmp_path, "--rank")
    assert result.returncode == 0, result.stderr
    assert '"tail_frames": 1' in result.stdout
    with (tmp_path / "out.csv").open(encoding="utf-8") as stream:
        assert "lua_status" not in next(csv.DictReader(stream))
    help_text = run(tmp_path, "--help")
    assert help_text.returncode == 0 and "longest one percent" in " ".join(help_text.stdout.split())


def test_join_keeps_frame_selection_and_exclusive_total(tmp_path):
    result = export(tmp_path, [SAVED, WINDOW, EMPTY, "unrelated", EMPTY.replace("37", "38"), FRAME, CHILD, PARENT, END])
    assert result.returncode == 0, result.stderr
    assert '"tail_frames": 1' in result.stdout
    with (tmp_path / "out.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [r["group"] for r in rows] == ["median"] * 20 + ["long"] * 20
    frames = {int(r["frame"]): r for r in rows}
    for i in (0, 36):
        assert frames[i]["lua_status"] == "unknown"
        assert frames[i]["lua_calls"] == frames[i]["lua_self_us"] == frames[i]["lua_top"] == ""
    assert frames[37]["lua_status"] == "measured" and frames[37]["lua_calls"] == "0"
    assert json.loads(frames[37]["lua_top"]) == []
    row = frames[39]
    assert row["lua_status"] == "partial"
    assert (row["lua_calls"], row["lua_dropped"], row["lua_crossed"]) == ("3", "1", "2")
    assert float(row["lua_self_us"]) == 25
    child, parent = json.loads(row["lua_top"])
    assert child["key"] == "child" and child["inclusive_us"] == 20
    assert parent == dict(group="route", key="\u0442\u0435\u0441\u0442", key_hex="f2e5f1f2",
                          key_cut=0, calls=1, inclusive_us=25, self_us=5)


def test_top_five_preserves_truncated_keys_and_omitted_time(tmp_path):
    frame = TAG + "frame frame=39 calls=7 self_us=7.000 omitted=2 dropped=0 crossed=0"
    top = [TAG + f"row frame=39 group=mods key_hex={'61' * 159}{i:02x} key_cut=1 "
           "calls=1 inclusive_us=3.000 self_us=1.000" for i in range(5)]
    result = export(tmp_path, [SAVED, SINGLE, frame, *top, END])
    assert result.returncode == 0, result.stderr
    with (tmp_path / "out.csv").open(encoding="utf-8") as stream:
        row = list(csv.DictReader(stream))[-1]
    assert row["lua_omitted"] == "2" and float(row["lua_self_us"]) == 7
    assert [item["key_cut"] for item in json.loads(row["lua_top"])] == [1] * 5


@pytest.mark.parametrize("missing", [37, 38, 39])
def test_rejects_missing_zero_frame_even_with_end_marker(tmp_path, missing):
    frames = [EMPTY.replace("37", str(i)) for i in range(37, 40) if i != missing]
    result = export(tmp_path, [SAVED, WINDOW, *frames, END])
    assert result.returncode and "Incomplete Lua window" in result.stderr
    assert not (tmp_path / "out.csv").exists()


def test_unknown_on_both_sides_of_complete_window(tmp_path):
    result = export(tmp_path, [SAVED, BEGIN, EMPTY, END])
    assert result.returncode == 0, result.stderr
    with (tmp_path / "out.csv").open(encoding="utf-8") as stream:
        frames = {int(row["frame"]): row for row in csv.DictReader(stream)}
    assert frames[37]["lua_status"] == "measured"
    for i in (36, 38):
        assert frames[i]["lua_status"] == "unknown" and frames[i]["lua_calls"] == ""


@pytest.mark.parametrize("lines", [
    [BEGIN, EMPTY, END], [SAVED + ".bak", BEGIN, EMPTY, END],
    [SAVED, SAVED, BEGIN, EMPTY, END], [SAVED, BEGIN, EMPTY, END, BEGIN, EMPTY, END],
    [BEGIN, EMPTY, END, SAVED], [SAVED, "Starting engine...", BEGIN, EMPTY, END],
    [SAVED, "[frame-probe] requested 3600 frames", BEGIN, EMPTY, END],
    [SAVED, BEGIN, EMPTY], [SAVED, BEGIN, EMPTY, EMPTY, END], [SAVED, BEGIN, CHILD, END],
    [SAVED, SINGLE, FRAME, CHILD, END], [SAVED, SINGLE, FRAME, CHILD, PARENT.replace("39", "38"), END],
    [SAVED, SINGLE, FRAME, CHILD, PARENT.replace("f2e5f1f2", "abc"), END],
    [SAVED, SINGLE, FRAME, CHILD, PARENT.replace("25.000", "nan"), END],
    [SAVED, SINGLE, FRAME, *([CHILD] * 6), END],
    [SAVED, BEGIN.replace("37", "40"), EMPTY.replace("37", "40"), END],
])
def test_bad_pair_does_not_create_summary(tmp_path, lines):
    result = export(tmp_path, lines)
    assert result.returncode and "--lua-log" in result.stderr
    assert not (tmp_path / "out.csv").exists()
