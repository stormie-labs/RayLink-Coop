"""A local counter can time one participant, never a pair of machines."""
import json

import pytest

from travel_summary import main, summarize


def mark(event, tick, *, pid=7, epoch=1, seq=1, freq=10_000_000, mode="coop", role="client"):
    return (f"* [travel] pid={pid} seq={seq} qpc={2**55 + tick} freq={freq} "
            f"mode={mode} role={role} epoch={epoch} event={event} reason=exit")


def test_interleaved_clocks_and_disjoint_input_holds():
    rows = summarize([
        "noise", mark("request", 0), mark("accepted", 0, pid=9, role="host"),
        mark("input_locked", 11), mark("hold_released", 24),
        mark("input_unlocked", 31), mark("input_locked", 40, epoch=2),
        mark("input_unlocked", 60, epoch=2), mark("live", 71, epoch=2),
        mark("cancelled", 10, pid=9, role="host"),
    ])
    client, host = rows
    assert client["outcome"] == "live"
    assert client["request_to_live_ms"] == pytest.approx(.0071)
    assert client["observed_locked_ms"] == pytest.approx(.004)
    assert client["events"][2]["from_request_ms"] == pytest.approx(.0024)
    assert [point["epoch"] for point in client["events"]] == [1, 1, 1, 1, 2, 2, 2]
    assert host["outcome"] == "cancelled"
    assert host["request_to_live_ms"] is None
    assert all(point["from_request_ms"] is None for point in host["events"])


def test_missing_unlock_between_two_lock_edges_invalidates_total():
    row, = summarize([mark("input_locked", 11), mark("input_locked", 13), mark("input_unlocked", 31)])
    assert row["observed_locked_ms"] is None


def test_arrival_and_refusal_have_distinct_end_times_even_if_unlock_follows():
    host, refused = summarize([
        mark("request", 0, role="host"), mark("host_arrived", 100, role="host"),
        mark("input_unlocked", 105, role="host"),
        mark("request", 110, seq=2), mark("refused", 150, seq=2),
    ])
    assert host["outcome"] == "host_arrived"
    assert host["request_to_live_ms"] is None
    assert host["request_to_outcome_ms"] == pytest.approx(.01)
    assert refused["request_to_outcome_ms"] == pytest.approx(.004)


def test_refused_incomplete_and_missing_edges_stay_visible():
    rows = summarize([mark("request", 0), mark("refused", 12), mark("input_locked", 20, seq=2),
                      mark("input_unlocked", 21, seq=3), mark("live", 22, seq=3)])
    assert [row["outcome"] for row in rows] == ["refused", "incomplete", "live"]
    assert all(row["observed_locked_ms"] is None and row["request_to_live_ms"] is None for row in rows)


@pytest.mark.parametrize("line", [mark("live", -1), mark("live", 1, freq=5), mark("live", 1, freq=0),
                                 mark("request", 3), "[travel] pid=7", mark("live", 4) + " pid=8"])
def test_invalid_or_ambiguous_clock_is_reported_with_line_number(line):
    with pytest.raises(ValueError, match="line 2"):
        summarize([mark("request", 0), line])


def test_files_are_separate_even_with_identical_process_ids(tmp_path, capsys):
    paths = [tmp_path / name for name in ("left.log", "right.log")]
    paths[0].write_bytes(b"\xff\n" + mark("request", 0).encode())
    paths[1].write_text(mark("live", 99, mode="server"), encoding="utf-8")
    main([str(path) for path in paths])
    result = json.loads(capsys.readouterr().out)
    assert [row["mode"] for row in result] == ["coop", "server"]
    assert [row["source"] for row in result] == list(map(str, paths))
    assert all(row["request_to_live_ms"] is None for row in result)
