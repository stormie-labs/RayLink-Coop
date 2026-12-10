"""Join the paired route log only to the engine probe that saved this CSV."""
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

import dx12_lua_frames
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
CURRENT = "cached_methods_v1"


def run(work, *args, count=40, output=None, sample_row=sample):
    trace = work / "frame_probe_17_700.csv"
    with trace.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(sample_row(0)))
        writer.writeheader()
        writer.writerows(sample_row(i) for i in range(count))
    return subprocess.run([sys.executable, "-B", TOOL, trace, output or work / "out.csv", *args],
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


@pytest.mark.parametrize(("version", "suffix", "note"), [
    ("v1", "", "in-window call count unavailable"),
    ("v2", ":2", "2 calls started in the window"),
    ("v2", ":0", "0 calls started in the window"),
])
def test_registration_profiler_reports_script_limit_and_overflow(work, version, suffix, note):
    profiler = f"registrations_{version}:drx_da_main:256:1{suffix}"
    result = export(work, [SAVED, SINGLE + " profiler=" + profiler, FRAME, CHILD, PARENT, END])
    assert result.returncode == 0, result.stderr
    with (work / "out.csv").open(encoding="utf-8") as stream:
        columns = list(csv.DictReader(stream))
    assert columns[0]["lua_profiler"] == profiler
    assert "overflow bucket used" in result.stdout
    assert note in result.stdout


@pytest.mark.parametrize(("profiler", "message"), [
    ("registrations_v1:drx_da_main:256:0", "no in-window call count"),
    ("registrations_v2:drx_da_main:256:0:0", "No calls from the selected Lua registration script"),
])
def test_required_pair_rejects_missing_registration_activity(monkeypatch, work, profiler, message):
    numbers = list(range(1, 3601))
    capture = dx12_lua_frames.Capture(dict.fromkeys(numbers), profiler)
    monkeypatch.setattr(dx12_lua_frames, "read_frames", lambda *args: capture)
    with pytest.raises(ValueError, match=message):
        dx12_lua_frames.attach(work / "game.log", work / "trace.csv", numbers, [], require_pair=True)


@pytest.mark.parametrize("suffix, expected", [
    ("", "unknown"), (" profiler=" + CURRENT, CURRENT), (" profiler=future_v2", "future_v2"),
])
def test_profiler_survives_selected_csv_rank_and_whole_report(tmp_path, suffix, expected):
    log = tmp_path / "game.log"
    log.write_text("\n".join([SAVED, SINGLE + suffix, FRAME, CHILD, PARENT, END]), encoding="ascii")
    target = tmp_path / "lua.json"
    result = run(tmp_path, "--lua-log", log, "--lua-report", target, "--rank")
    assert result.returncode == 0, result.stderr
    with (tmp_path / "out.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert {row["lua_profiler"] for row in rows} == {expected}
    times = {int(row["frame"]): row["lua_self_us"] for row in rows}
    assert times[39] == "25.0" and times[0] == ""
    report = json.loads(target.read_text(encoding="utf-8"))
    assert report["lua_profiler"] == expected
    assert f'"lua_profiler": "{expected}"' in result.stdout
    warning = "Do not compare Lua times" if expected != CURRENT else "same known profiler"
    assert warning in result.stdout and warning in report["lua_comparison"]


def test_rank_matches_lua_to_period_start_and_retains_partial_coverage(tmp_path):
    log = tmp_path / "game.log"
    log.write_text("\n".join([SAVED, SINGLE, FRAME, CHILD, PARENT, END]), encoding="ascii")

    def with_limit(i):
        row = sample(i)
        marker = row["end"] if i == 39 else 0
        return dict(row, limit_start=marker, limit_end=marker)

    result = run(tmp_path, "--lua-log", log, "--rank", count=41, sample_row=with_limit)
    assert result.returncode == 0, result.stderr
    report, _ = json.JSONDecoder().raw_decode(result.stdout)
    other, limited = report["engine_cadence"]["period_tails"]
    missing = other["slowest"][0]
    assert missing["lua_status"] == "unknown" and missing["lua_top"] is None
    event, = limited["slowest"]
    assert event["frame"] == 39 and event["lua_status"] == "partial"
    assert event["lua_self_us"] == 25 and event["lua_dropped"] == 1 and event["lua_crossed"] == 2
    assert event["lua_top"][0]["self_us"] == 20
    assert "lua_self_us" not in event["partition_us"]


def test_match_uses_generated_selected_csv_before_creating_either_output(tmp_path):
    log = tmp_path / "game.log"
    log.write_text("\n".join([SAVED, BEGIN + " profiler=" + CURRENT, EMPTY, END]), encoding="ascii")
    baseline = tmp_path / "previous.csv"
    assert run(tmp_path, "--lua-log", log, output=baseline).returncode == 0
    previous = baseline.read_text(encoding="utf-8")
    target = tmp_path / "lua.json"
    args = ("--lua-log", log, "--match-lua-profiler", baseline, "--lua-report", target)
    header = previous.splitlines()[0]
    for bad in ("", "lua_self_us\n0", header + "\n", previous.replace("lua_self_us", "lua_profiler", 1),
                previous.replace(CURRENT, "unknown"), previous.replace(CURRENT, "future_v2"),
                previous.replace(CURRENT, "future_v2", 1), previous.rstrip() + ",other\n",
                previous[:previous.index(CURRENT) + len(CURRENT)] + "\n"):
        baseline.write_text(bad, encoding="utf-8")
        result = run(tmp_path, *args)
        assert result.returncode and "profiler" in result.stderr
        assert not target.exists() and not (tmp_path / "out.csv").exists()
    baseline.write_text(previous, encoding="utf-8")
    result = run(tmp_path, *args)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("suffix, label", [("", "unknown"), (" profiler=future_v2", "future_v2")])
def test_even_equal_unverified_labels_cannot_pass_match(tmp_path, suffix, label):
    log = tmp_path / "game.log"
    log.write_text("\n".join([SAVED, BEGIN + suffix, EMPTY, END]), encoding="ascii")
    baseline = tmp_path / "previous.csv"
    result = run(tmp_path, "--lua-log", log, output=baseline)
    assert result.returncode == 0 and "Do not compare Lua times" in result.stdout
    with baseline.open(encoding="utf-8", newline="") as stream:
        assert {row["lua_profiler"] for row in csv.DictReader(stream)} == {label}
    result = run(tmp_path, "--lua-log", log, "--match-lua-profiler", baseline)
    assert result.returncode and "unverified Lua profiler" in result.stderr and not (tmp_path / "out.csv").exists()


def test_match_requires_lua_log(tmp_path):
    result = run(tmp_path, "--match-lua-profiler", tmp_path / "previous.csv")
    assert result.returncode and "--match-lua-profiler requires --lua-log" in result.stderr
    assert not (tmp_path / "out.csv").exists()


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
    [SAVED, BEGIN + " profiler=", EMPTY, END],
    [SAVED, BEGIN + " profiler=x profiler=y", EMPTY, END],
    [SAVED, BEGIN + " profiler=a/b", EMPTY, END],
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


def ranked(work, lines, count=40):
    log = work / "game.log"
    log.write_text("\n".join([SAVED, *lines, END]), encoding="ascii")
    target = work / "lua.json"
    result = run(work, "--lua-log", log, "--lua-report", target, "--rank", count=count)
    assert result.returncode == 0, result.stderr
    return json.loads(target.read_text(encoding="utf-8"))


def top_five(number, first=1):
    return [TAG + f"frame frame={number} calls=6 self_us=16.000 omitted=1 dropped=0 crossed=0",
            *(TAG + f"row frame={number} group=route key_hex={first+i:02x} key_cut=0 "
              f"calls=1 inclusive_us=50.000 self_us={5-i}.000" for i in range(5))]


def test_report_uses_all_frames_and_bounds_only_absent_keys(tmp_path):
    # Frame 0 is outside the 40 selected CSV rows. The last two are the longest by wall time.
    lines = [TAG + "begin first=0 last=100", *top_five(0, 65)]
    lines.extend(EMPTY.replace("37", str(i)) for i in range(1, 100))
    report = ranked(tmp_path, [*lines, *top_five(100, 66)], count=101)
    full, tail = report["all"], report["longest_1pct"]
    assert full["frames"] == full["measured_frames"] == 101
    assert full["observed_calls"] == 12 and full["observed_self_us"]["sum"] == 32
    assert full["shown_self_us"] == 30 and full["omitted_keys"] == 2
    assert full["unseen_key_upper_us"] == 2
    by_key = {row["key"]: row for row in full["keys"]}
    assert by_key["A"]["observed_self_us"] == 5 and by_key["A"]["upper_us"] == 6
    assert by_key["B"]["observed_self_us"] == by_key["B"]["upper_us"] == 9
    assert by_key["B"]["peak_frame"] == 100 and by_key["B"]["shown_calls"] == 2
    # A and D overlap, but both must beat E. A wholly unseen key can tie
    # or beat F. The order of display must not settle either ambiguity.
    assert {name: row["confirmed_rank"] for name, row in by_key.items()} == {
        "B": 1, "C": 2, "A": None, "D": None, "E": 5, "F": None,
    }
    assert tail["frames"] == 2 and tail["keys"][0]["key"] == "B"
    assert tail["observed_self_us"]["p95"] == 16
    assert len((tmp_path / "out.csv").read_text().splitlines()) == 41


def test_rank_requires_strict_separation_even_from_an_unseen_tie(tmp_path):
    report = ranked(tmp_path, [SINGLE, *top_five(39, 65)])
    # The hidden sixth key could tie the fifth, even though no other shown key can.
    assert [r["confirmed_rank"] for r in report["longest_1pct"]["keys"]] == [1, 2, 3, 4, None]
    assert all(r["confirmed_rank"] is None for r in report["all"]["keys"])


def test_visible_challenger_can_reach_the_leader_in_an_omitted_frame(tmp_path):
    # A leads B by one. B could be the omitted unit in the second frame.
    # The unseen-key cap alone (two) cannot explain this ambiguity.
    second = top_five(39, 70)
    second[0] = second[0].replace("16.000", "6.000")
    second[1:] = [row.split(" self_us=")[0] + " self_us=1.000" for row in second[1:]]
    lines = [TAG + "begin first=0 last=39", *top_five(0, 65)]
    lines.extend(EMPTY.replace("37", str(i)) for i in range(1, 39))
    full = ranked(tmp_path, [*lines, *second])["all"]
    a, b = full["keys"][:2]
    assert full["unseen_key_upper_us"] == 2 < a["observed_self_us"] == b["upper_us"]
    assert a["confirmed_rank"] is None and b["confirmed_rank"] is None


def test_exact_ties_and_a_real_zero_without_omissions(tmp_path):
    frame = TAG + "frame frame=39 calls=3 self_us=2.000 omitted=0 dropped=0 crossed=0"
    rows = [TAG + f"row frame=39 group=route key_hex={key} key_cut=0 calls=1 inclusive_us=1 self_us={own}"
            for key, own in (("41", 1), ("42", 1), ("43", 0))]
    report = ranked(tmp_path, [SINGLE, frame, *rows])
    assert [r["confirmed_rank"] for r in report["longest_1pct"]["keys"]] == [None, None, 3]


def test_report_unknown_partial_and_cut_names_never_become_zero_or_exact(tmp_path):
    rows = top_five(39, 65)
    rows[1] = rows[1].replace("key_cut=0", "key_cut=1")
    rows[0] = rows[0].replace("dropped=0 crossed=0", "dropped=1 crossed=2")
    report = ranked(tmp_path, [SINGLE, *rows])
    full = report["all"]
    assert full["unknown_frames"] == 39 and full["partial_frames"] == 1
    assert full["dropped"] == 1 and full["crossed"] == 2
    assert full["observed_self_us"]["median"] == 16
    assert full["cut_rows"] == 1 and full["cut_self_us"] == 5
    assert "A" not in {row["key"] for row in full["keys"]}
    for group in (full, report["longest_1pct"]):
        assert group["unseen_key_upper_us"] is None
        assert all(row["upper_us"] is None for row in group["keys"])


def test_lua_report_empty_tail_and_known_zero(tmp_path):
    report = ranked(tmp_path, [BEGIN, EMPTY])
    assert report["all"]["observed_self_us"]["median"] == 0
    assert report["longest_1pct"]["observed_self_us"] is None
    assert report["longest_1pct"]["unknown_frames"] == 1
    assert report["longest_1pct"]["observed_calls"] is None
    assert report["longest_1pct"]["spikes"]["shown_frames"] is None
    assert report["longest_1pct"]["spikes"]["frame_numbers"] is None
    assert report["all"]["spikes"]["frame_numbers"] == []
    assert report["longest_1pct"]["spikes"]["hidden_peak_upper_us"] is None


def spike_rows(number):
    return [TAG + f"frame frame={number} calls=7 self_us=16000.002 omitted=1 dropped=0 crossed=0",
            *(TAG + f"row frame={number} group=route key_hex={65+i:02x} key_cut=0 "
              f"calls={2 if i == 0 else 1} inclusive_us=6000 self_us={own}"
              for i, own in enumerate((5000, 4000, 3000, 2000, 1000.001)))]


def test_spikes_count_frame_once_and_bound_only_missing_keys(tmp_path):
    lines = [TAG + "begin first=0 last=39", *spike_rows(0)]
    lines.extend(EMPTY.replace("37", str(i)) for i in range(1, 39))
    lines.extend([TAG + "frame frame=39 calls=2 self_us=2500 omitted=0 dropped=0 crossed=0",
                  TAG + "row frame=39 group=route key_hex=5a key_cut=0 calls=1 inclusive_us=2500 self_us=1500",
                  TAG + "row frame=39 group=route key_hex=41 key_cut=0 calls=1 inclusive_us=2000 self_us=1000"])
    report = ranked(tmp_path, lines)
    window = report["all"]["spikes"]
    assert window["threshold_us_exclusive"] == 1000
    assert window["shown_frames"] == window["frame_count_upper"] == 2
    assert window["shown_rows"] == 6 and window["shown_self_us"] == 16500.001
    assert window["hidden_peak_upper_us"] == 1000.001 and window["possible_hidden_frames"] == 1
    assert window["unseen_key_self_upper_us"] == 1000.001
    by_key = {row["key"]: row["spikes"] for row in report["all"]["keys"]}
    a, z = by_key["A"], by_key["Z"]
    assert a["rows"] == [dict(frame=0, calls=2, self_us=5000, inclusive_us=6000, partial=False)]
    assert a["shown_frames"] == a["frame_count_upper"] == 1
    assert a["shown_calls"] == 2
    assert a["shown_self_us"] == a["self_upper_us"] == 5000
    assert z["shown_frames"] == 1 and z["frame_count_upper"] == 2
    assert z["shown_self_us"] == 1500 and z["self_upper_us"] == 2500.001
    tail = report["longest_1pct"]
    assert tail["spikes"]["hidden_peak_upper_us"] == 0
    assert tail["spikes"]["shown_self_us"] == 1500
    exact = {row["key"]: row["spikes"] for row in tail["keys"]}
    assert exact["A"]["rows"] == [] and exact["A"]["frame_count_upper"] == 0
    assert exact["Z"]["frame_count_upper"] == 1


def test_window_lists_cut_only_spike_frames_once_without_guessing_identity(tmp_path):
    prefix = "41" * 160
    # Two distinct long keys can export the same prefix. A complete key
    # matching that prefix in another frame must keep only its own sample.
    cut = TAG + f"row frame=39 group=route key_hex={prefix} key_cut=1 calls=1 inclusive_us=1500 self_us=1500"
    report = ranked(tmp_path, [
        WINDOW,
        TAG + "frame frame=37 calls=1 self_us=1500 omitted=0 dropped=0 crossed=0",
        cut.replace("frame=39", "frame=37").replace("key_cut=1", "key_cut=0"),
        EMPTY.replace("37", "38"),
        TAG + "frame frame=39 calls=2 self_us=3000 omitted=0 dropped=0 crossed=0", cut, cut,
    ])
    full, tail = report["all"], report["longest_1pct"]
    assert full["spikes"]["frame_numbers"] == [37, 39]
    assert tail["spikes"]["frame_numbers"] == [39]
    assert tail["spikes"]["cut_rows"] == 2 and tail["keys"] == []
    key, = full["keys"]
    assert key["key_hex"] == prefix and key["shown_calls"] == 1
    assert [row["frame"] for row in key["spikes"]["rows"]] == [37]


def test_hidden_cap_at_threshold_excludes_spikes_even_with_omissions(tmp_path):
    rows = spike_rows(39)
    rows[0] = rows[0].replace("16000.002", "16000.000")
    rows[-1] = rows[-1].replace("1000.001", "1000.000")
    tail = ranked(tmp_path, [SINGLE, *rows])["longest_1pct"]
    assert tail["spikes"]["hidden_peak_upper_us"] == 1000
    assert tail["spikes"]["possible_hidden_frames"] == tail["spikes"]["unseen_key_self_upper_us"] == 0
    assert tail["spikes"]["shown_rows"] == 4
    assert tail["keys"][-1]["spikes"]["shown_calls"] == 0


@pytest.mark.parametrize("reason", ["cut", "crossed", "dropped", "missing"])
def test_spikes_preserve_observations_without_claiming_completeness(tmp_path, reason):
    lines = spike_rows(39)
    if reason == "cut":
        lines[1] = lines[1].replace("key_cut=0", "key_cut=1")
    elif reason != "missing":
        lines[0] = lines[0].replace(reason + "=0", reason + "=1")
    report = ranked(tmp_path, [SINGLE, *lines])
    window = report["all" if reason == "missing" else "longest_1pct"]
    spikes = window["spikes"]
    assert spikes["shown_frames"] == 1 and spikes["shown_rows"] == 5
    assert spikes["cut_rows"] == int(reason == "cut")
    assert spikes["unseen_key_self_upper_us"] is None
    assert spikes["frame_count_upper"] is spikes["hidden_peak_upper_us"] is spikes["possible_hidden_frames"] is None
    assert len(window["keys"]) == 5 - spikes["cut_rows"]
    for row in window["keys"]:
        evidence = row["spikes"]
        assert evidence["rows"][0]["partial"] == (reason in ("crossed", "dropped"))
        assert evidence["frame_count_upper"] is evidence["self_upper_us"] is None


@pytest.mark.parametrize("reason", ["cut", "crossed", "dropped", "rounded"])
def test_bounds_require_complete_identity_and_calls_within_each_population(tmp_path, reason):
    rows = top_five(39)
    if reason == "cut":
        rows[1] = rows[1].replace("key_cut=0", "key_cut=1")
    elif reason == "rounded":
        # Five rounded rows sum to 15.000. The rounded frame total alone
        # cannot rule out a small sixth row, even when it is also 15.000.
        rows[0] = rows[0].replace("16.000", "15.000")
    else:
        rows[0] = rows[0].replace(reason + "=0", reason + "=1")
    report = ranked(tmp_path, [SINGLE, *rows])
    assert report["all"]["unseen_key_upper_us"] is None
    tail = report["longest_1pct"]
    assert tail["unseen_key_upper_us"] == (0.003 if reason == "rounded" else None)
    assert all((row["upper_us"] is None) == (reason != "rounded") for row in tail["keys"])
    assert all((row["confirmed_rank"] is None) == (reason != "rounded") for row in tail["keys"])


def test_report_preserves_existing_destination(tmp_path):
    log = tmp_path / "game.log"
    log.write_text("\n".join([SAVED, BEGIN, EMPTY, END]), encoding="ascii")
    target = tmp_path / "lua.json"
    target.write_text("existing", encoding="ascii")
    result = run(tmp_path, "--lua-log", log, "--lua-report", target)
    assert result.returncode and target.read_text(encoding="ascii") == "existing"
    assert not (tmp_path / "out.csv").exists()


@pytest.mark.parametrize("total", ["24.999", "25.001"])
def test_complete_coverage_survives_independent_rounding(tmp_path, total):
    frame = FRAME.replace("25.000", total).replace("dropped=1 crossed=2", "dropped=0 crossed=0")
    group = ranked(tmp_path, [SINGLE, frame, CHILD, PARENT])["longest_1pct"]
    assert group["shown_fraction"] == 1
    assert group["shown_self_us"] == 25
    assert group["observed_self_us"]["sum"] == float(total)


def test_rounding_cannot_hide_omitted_time_in_another_frame(tmp_path):
    first = top_five(38)
    first[0] = first[0].replace("16.000", "14.999")
    lines = [TAG + "begin first=38 last=39", *first, *top_five(39)]
    report = ranked(tmp_path, lines)
    assert report["all"]["shown_fraction"] == pytest.approx((14.999 + 15) / (14.999 + 16))


def test_invalid_rank_leaves_both_output_paths_free(tmp_path):
    log = tmp_path / "game.log"
    log.write_text("\n".join([SAVED, BEGIN, EMPTY, END]), encoding="ascii")
    report = tmp_path / "lua.json"
    args = ("--lua-log", log, "--lua-report", report, "--rank")

    def broken(i):
        return dict(sample(i), extra_gpu_us=2, extra_start=9, extra_end=8)

    result = run(tmp_path, *args, sample_row=broken)
    assert result.returncode and "Invalid extra interval" in result.stderr
    assert not report.exists() and not (tmp_path / "out.csv").exists()
    assert run(tmp_path, *args).returncode == 0


def test_output_alias_and_bad_csv_destination_leave_no_report(tmp_path):
    log = tmp_path / "game.log"
    log.write_text("\n".join([SAVED, BEGIN, EMPTY, END]), encoding="ascii")
    report = tmp_path / "lua.json"
    args = ("--lua-log", log, "--lua-report", report)
    (tmp_path / "nested").mkdir()
    for output in (tmp_path / "nested" / ".." / report.name, tmp_path / "missing" / "out.csv"):
        result = run(tmp_path, *args, output=output)
        assert result.returncode and not report.exists()


def test_second_output_collision_rolls_back_only_the_new_file(tmp_path):
    from dx12_trace_summary import write_outputs

    report, selected = tmp_path / "lua.json", tmp_path / "out.csv"
    selected.write_bytes(b"other writer")
    with pytest.raises(FileExistsError):
        write_outputs([(report, b"new"), (selected, b"ours")])
    assert not report.exists()
    assert selected.read_bytes() == b"other writer"


def test_report_requires_log(tmp_path):
    result = run(tmp_path, "--lua-report", tmp_path / "lua.json")
    assert result.returncode and "--lua-report requires --lua-log" in result.stderr
    assert not (tmp_path / "out.csv").exists()


@pytest.mark.parametrize("bad", ["duplicate", "unsorted", "impossible_total"])
def test_report_rejects_unprovable_top_five(tmp_path, bad):
    rows = top_five(39)
    if bad == "duplicate":
        rows[2] = rows[2].replace("key_hex=02", "key_hex=01")
    elif bad == "unsorted":
        rows[1], rows[2] = rows[2], rows[1]
    else:
        rows[0] = rows[0].replace("16.000", "19.000")
    log = tmp_path / "game.log"
    log.write_text("\n".join([SAVED, SINGLE, *rows, END]), encoding="ascii")
    result = run(tmp_path, "--lua-log", log, "--lua-report", tmp_path / "lua.json")
    assert result.returncode and "Invalid Lua top" in result.stderr
    assert not (tmp_path / "out.csv").exists()


def test_exclusive_gc_tail_starts_after_other_tracked_workers():
    from dx12_trace_summary import gc_tail_us

    row = sample(0)
    row.update(lua_gc_end=row["join_start"] + 250, game_end=row["join_start"] + 210)
    assert gc_tail_us(row) == 40
    row.update(bones_end=row["lua_gc_end"])
    assert gc_tail_us(row) == 0
