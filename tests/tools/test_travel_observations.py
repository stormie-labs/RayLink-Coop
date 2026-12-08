from pathlib import Path

import pytest

from travel_observations import attach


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
