import json
from pathlib import Path

import pytest

from travel_observations import attach
from travel_summary import main


def trip(source="player.log", outcome="live"):
    return dict(source=source, pid=9, seq=2, freq=1000, outcome=outcome,
                events=[dict(event="request", qpc=200), dict(event=outcome, qpc=400)])


def observations(tmp_path: Path, events: list[str]) -> Path:
    path = tmp_path / "marks.csv"
    (tmp_path / "capture.bin").write_bytes(b"fixture")
    path.write_text("source,pid,seq,freq,request_qpc,event,qpc,evidence,position\n" +
                    "".join(f"player.log,9,2,1000,200,{event},capture.bin,frame-{i}\n"
                            for i, event in enumerate(events)), encoding="utf-8")
    return path


@pytest.mark.parametrize("response,quality", [(520, 510), (510, 520)])
def test_latest_required_image_sets_time_in_one_clock(tmp_path, response, quality):
    rows = [trip(str(tmp_path / name)) for name in ("player.log", "other.log")]
    events = ["scene,410", f"input,{response}", f"quality,{quality}", "ack,540"]
    attach(rows, observations(tmp_path, events))
    assert rows[0]["usable_ms"] == 320
    assert rows[0]["observations"]["scene"]["from_request_ms"] == 210
    assert rows[0]["observations"]["ack"]["position"] == "frame-3"
    assert rows[1]["usable_ms"] is None


@pytest.mark.parametrize("event", ["accepted", "fade_signal", "request"])
@pytest.mark.parametrize("response,quality,expected", [
    (420, 501, None), (420, 500, None), (501, 420, None), (500, 420, None), (499, 499, 299),
])
def test_cli_usability_ends_before_next_attempt_even_without_motion(
        tmp_path, capsys, event, response, quality, expected):
    log = tmp_path / "player.log"
    marks = [(9, 2, 200, "request"), (9, 2, 400, "live"), (10, 3, 410, "accepted"),
             (9, 3, 500, event), (9, 4, 600, "request")]
    log.write_text("".join(
        f"[travel] pid={pid} seq={seq} qpc={tick} freq=1000 mode=coop role=client epoch=1 event={name} reason=board\n"
        for pid, seq, tick, name in marks
    ))
    path = observations(tmp_path, ["scene,410", f"input,{response}", f"quality,{quality}", "ack,550"])
    main([str(log), "--observations", str(path)])
    row = json.loads(capsys.readouterr().out)[0]
    assert row["usable_ms"] == expected and row["movement_window"] is None
    assert row["observations"]["quality"]["qpc"] == quality
    assert row["observations"]["input"]["from_request_ms"] == response - 200
    assert row["observations"]["ack"]["position"] == "frame-3"


def test_host_usability_uses_exact_ticks_on_its_own_clock(tmp_path):
    source = str(tmp_path / "player.log")
    row = trip(source, "host_arrived")
    tick = 2**55
    later = dict(source=source, pid=9, seq=3, freq=1000, outcome="incomplete",
                 events=[dict(event="accepted", qpc=tick + 1)])
    earlier = dict(later, events=[dict(event="accepted", qpc=410)])
    other = [dict(earlier, freq=2000), dict(earlier, source=str(tmp_path / "other.log"))]
    path = observations(tmp_path, ["scene,410", "quality,420", f"input,{tick}"])
    attach([later, *other, row], path)
    assert row["usable_ms"] is not None
    later["events"][0]["qpc"] = tick
    attach([later, *other, row], path)
    assert row["usable_ms"] is None and row["observations"]["input"]["qpc"] == tick


@pytest.mark.parametrize("outcome,events", [
    ("live", ["scene,410", "input,420"]), ("cancelled", ["scene,410", "input,420", "quality,430"]),
    ("incomplete", []), ("refused", []),
])
def test_partial_or_failed_trip_is_retained(tmp_path, outcome, events):
    row = trip(str(tmp_path / "player.log"), outcome)
    attach([row], observations(tmp_path, events))
    assert row["usable_ms"] is None and row["outcome"] == outcome


@pytest.mark.parametrize("old,new", [
    (",1000,", ",999,"), (",200,", ",201,"), (",9,", ",7,"), ("scene,410", "scene,199"),
    ("capture.bin", "missing.bin"), ("frame-0", ""), ("input,420", "scene,420"),
    ("input,420", "input,300"), ("scene,410", "unknown,410"),
])
def test_mixed_clocks_invalid_order_and_missing_evidence_are_rejected(tmp_path, old, new):
    path = observations(tmp_path, ["scene,410", "input,420"])
    path.write_text(path.read_text().replace(old, new))
    with pytest.raises(ValueError):
        attach([trip(str(tmp_path / "player.log"))], path)


@pytest.mark.parametrize("ticks,covered", [(299_999_999, False), (300_000_000, True), (310_000_000, True)])
def test_movement_window_uses_local_ticks_without_delaying_usability(tmp_path, ticks, covered):
    row = trip(str(tmp_path / "player.log"))
    row["freq"] = 10_000_000
    start = 2**55
    path = observations(tmp_path, [
        "scene,410", "input,420", f"movement_end,{start + ticks}", f"movement_start,{start}",
        f"quality,{start + 2000}",
    ])
    path.write_text(path.read_text().replace(",1000,200,", ",10000000,200,"))
    attach([row], path)
    window = row["movement_window"]
    assert window["duration_ms"] == pytest.approx(ticks / 10_000)
    assert window["at_least_30s"] is covered
    assert row["usable_ms"] == (start + 2000 - 200) * 1000 / row["freq"]
    assert row["observations"]["movement_end"]["position"] == "frame-2"


@pytest.mark.parametrize("point", ["movement_start", "movement_end"])
def test_partial_movement_evidence_keeps_failed_attempt(tmp_path, point):
    row = trip(str(tmp_path / "player.log"), "cancelled")
    attach([row], observations(tmp_path, [f"{point},430"]))
    assert row["outcome"] == "cancelled" and row["usable_ms"] is None
    assert row["movement_window"] is None and point in row["observations"]


@pytest.mark.parametrize("events,reason", [
    (["movement_start,500", "movement_end,499"], "movement_end precedes movement_start"),
    (["scene,410", "movement_start,409"], "movement_start precedes visible scene"),
])
def test_impossible_movement_order_is_rejected(tmp_path, events, reason):
    with pytest.raises(ValueError, match=reason):
        attach([trip(str(tmp_path / "player.log"))], observations(tmp_path, events))


def test_cli_keeps_movement_evidence_with_its_own_attempt(tmp_path, capsys):
    log = tmp_path / "player.log"
    log.write_text("".join(
        f"[travel] pid=9 seq={seq} qpc={tick} freq=1000 mode=server role=client epoch=1 event={event} reason=exit\n"
        for seq, tick, event in [(2, 200, "request"), (2, 500, "cancelled"),
                                 (3, 600, "request"), (3, 700, "live")]
    ))
    path = observations(tmp_path, ["movement_start,450"])
    with path.open("a", encoding="utf-8") as stream:
        stream.write("player.log,9,3,1000,600,movement_end,30500,capture.bin,frame-3\n")
    main([str(log), "--observations", str(path)])
    rows = json.loads(capsys.readouterr().out)
    assert [row["outcome"] for row in rows] == ["cancelled", "live"]
    assert all(row["movement_window"] is None and row["usable_ms"] is None for row in rows)
    assert [list(row["observations"]) for row in rows] == [["movement_start"], ["movement_end"]]


@pytest.mark.parametrize("next_tick,crosses", [(200, True), (25_000, True), (30_500, True), (30_501, False)])
def test_next_local_request_bounds_movement_window_even_when_unfinished(tmp_path, next_tick, crosses):
    source = str(tmp_path / "player.log")
    row = trip(source)

    def request(seq, qpc, pid=9, log=source):
        return dict(source=log, pid=pid, seq=seq, freq=1000, outcome="incomplete",
                    events=[dict(event="request", qpc=qpc)])

    rows = [request(4, 45_000), request(1, 100), row, request(3, next_tick),
            request(3, 500, pid=10), request(3, 500, log=str(tmp_path / "other.log"))]
    attach(rows, observations(tmp_path, ["movement_start,500", "movement_end,30500"]))
    window = row["movement_window"]
    assert window["duration_ms"] == 30_000
    assert window["at_least_30s"] is (not crosses)
    assert window["next_request_qpc"] == next_tick
    assert window["crosses_next_request"] is crosses
    assert row["observations"]["movement_end"]["qpc"] == 30_500


@pytest.mark.parametrize("outcome,qualified", [
    ("host_arrived", True), ("incomplete", False), ("cancelled", False), ("refused", False),
])
def test_recording_length_survives_without_credit_for_failed_or_incomplete_trip(tmp_path, outcome, qualified):
    row = trip(str(tmp_path / "player.log"), outcome)
    attach([row], observations(tmp_path, ["movement_start,500", "movement_end,31500"]))
    window = row["movement_window"]
    assert window["duration_ms"] == 31_000 and window["at_least_30s"] is qualified
    assert window["next_request_qpc"] is None and not window["crosses_next_request"]


@pytest.mark.parametrize("event,tick,later_request,crosses", [
    ("accepted", 25_000, 40_000, True),
    ("fade_signal", 30_500, None, True),
    ("accepted", 30_501, None, False),
])
def test_cli_board_attempt_without_request_still_bounds_motion(
        tmp_path, capsys, event, tick, later_request, crosses):
    log = tmp_path / "player.log"
    marks = [(9, 2, 200, "request"), (9, 2, 400, "live"), (10, 3, 900, "accepted"), (9, 3, tick, event)]
    if later_request is not None:
        marks.append((9, 4, later_request, "request"))
    log.write_text("".join(
        f"[travel] pid={pid} seq={seq} qpc={qpc} freq=1000 mode=coop role=client epoch=1 event={name} reason=board\n"
        for pid, seq, qpc, name in marks
    ))
    path = observations(tmp_path, ["movement_start,500", "movement_end,30500"])
    main([str(log), "--observations", str(path)])
    rows = json.loads(capsys.readouterr().out)
    window = rows[0]["movement_window"]
    assert window["at_least_30s"] is (not crosses)
    assert window["duration_ms"] == 30_000 and window["next_attempt_qpc"] == tick
    assert window["crosses_next_attempt"] is crosses
    assert window["next_request_qpc"] == later_request and not window["crosses_next_request"]
    assert rows[2]["outcome"] == "incomplete" and rows[2]["events"][0]["from_request_ms"] is None
