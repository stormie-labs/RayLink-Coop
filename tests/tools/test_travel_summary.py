"""A local counter can time one participant, never a pair of machines."""
import json

import pytest

from travel_summary import main, summarize


def mark(event, tick, *, pid=7, epoch=1, seq=1, freq=10_000_000, mode="coop", role="client", reason="exit"):
    return (f"* [travel] pid={pid} seq={seq} qpc={2**55 + tick} freq={freq} "
            f"mode={mode} role={role} epoch={epoch} event={event} reason={reason}")


def test_prepared_screen_intervals_need_no_local_vote_and_can_finish_in_either_order():
    first, second = summarize([
        mark("prepared", 100, reason="group"), mark("prepared", 110, pid=9, reason="join"),
        mark("world_up", 120, reason="screen"), mark("enter", 110, pid=9, reason="host"),
        mark("enter", 145, reason="host"), mark("world_up", 159, pid=9, reason="enter"),
    ])
    assert first["prepared_to_local_ready_ms"] == pytest.approx(.002)
    assert first["prepared_to_host_enter_ms"] == pytest.approx(.0045)
    assert second["prepared_to_host_enter_ms"] == 0
    assert second["prepared_to_local_ready_ms"] == pytest.approx(.0049)
    assert first["request_to_outcome_ms"] is None


@pytest.mark.parametrize("marks", [
    [mark("wait_begin", 1, reason="prepared"), mark("world_up", 2, reason="screen"),
     mark("enter", 3, reason="host")],  # old log, no explicit screen timestamp
    [mark("prepared", 1), mark("world_up", 2, reason="join"), mark("enter", 3, reason="alone")],
    [mark("prepared", 1), mark("world_up", 2, reason="arrival")],
    [mark("prepared", 1), mark("world_up", 2, reason="screen", epoch=2), mark("enter", 3, reason="host", epoch=2)],
    [mark("prepared", 1), mark("cancelled", 2), mark("enter", 3, reason="host")],
])
def test_screen_summary_does_not_infer_missing_or_unrelated_events(marks):
    row, = summarize(marks)
    assert row["prepared_to_local_ready_ms"] is None and row["prepared_to_host_enter_ms"] is None
    assert len(row["events"]) == len(marks)


def test_cli_keeps_partial_intervals_on_the_same_screen(tmp_path, capsys):
    log = tmp_path / "load.log"
    log.write_text("\n".join([
        mark("prepared", 1, reason="group"), mark("world_up", 2, reason="screen"),
        mark("prepared", 10, reason="join"), mark("enter", 20, reason="host"),
        mark("cancelled", 21),
    ]))
    main([str(log)])
    row, = json.loads(capsys.readouterr().out)
    assert row["prepared_to_local_ready_ms"] is None
    assert row["prepared_to_host_enter_ms"] == pytest.approx(.001)
    assert row["outcome"] == "cancelled" and len(row["events"]) == 5


def test_collision_publication_is_separate_from_observation_and_bound_to_its_screen():
    def up(tick, published, **fields):
        return mark("world_up", tick, **fields) + f" collision_ready_qpc={2**55 + published}"

    row, = summarize([mark("prepared", 1), up(100, 8, reason="screen")])
    assert row["prepared_to_collision_ready_ms"] == pytest.approx(.0007)
    assert row["events"][1]["collision_ready_qpc"] == 2**55 + 8
    boundary, = summarize([mark("prepared", 1), up(100, 100, reason="screen")])
    assert boundary["prepared_to_collision_ready_ms"] == pytest.approx(.0099)
    for marks in (
        [up(100, 8, reason="screen")],
        [mark("prepared", 1), mark("world_up", 100, reason="screen")],
        [mark("prepared", 1), up(100, 8, reason="join")],
        [mark("prepared", 1), up(100, 8, reason="enter", epoch=2)],
        [mark("prepared", 1), mark("world_up", 100, reason="screen") + " collision_ready_qpc=0"],
        [mark("prepared", 1), up(100, 0, reason="screen")],
        [mark("prepared", 1), up(100, 1, reason="screen")],
        [mark("prepared", 1), up(100, 101, reason="screen")],
        [mark("prepared", 1), mark("cancelled", 2), up(100, 8, reason="screen")],
        [mark("prepared", 1), up(100, 8, reason="enter"), mark("prepared", 101)],
    ):
        assert summarize(marks)[0]["prepared_to_collision_ready_ms"] is None


def test_shader_table_is_a_paired_span_inside_one_screen():
    base = 2**55

    def up(start, end, **fields):
        return (mark("world_up", 100, **fields) + f" shader_table_begin_qpc={start} shader_table_end_qpc={end}"
                + f" geometry_files_qpc={base + 90}")

    prepared = mark("prepared", 1)
    row, = summarize([prepared, up(base + 3, base + 83, reason="screen")])
    assert row["prepared_to_shader_table_begin_ms"] == pytest.approx(.0002)
    assert row["shader_table_ms"] == pytest.approx(.008)
    assert row["shader_table_end_to_geometry_files_ms"] == pytest.approx(.0007)
    assert row["events"][1]["shader_table_begin_qpc"] == base + 3
    assert row["events"][1]["shader_table_end_qpc"] == base + 83
    zero, = summarize([prepared, mark("world_up", 100, reason="enter")
                       + f" shader_table_begin_qpc={base + 100} shader_table_end_qpc={base + 100}"])
    assert zero["shader_table_ms"] == 0 and zero["shader_table_end_to_geometry_files_ms"] is None
    for marks in (
        [prepared, mark("world_up", 100, reason="screen")],
        [prepared, up(0, base + 10, reason="screen")],
        [prepared, up(base + 2, 0, reason="screen")],
        [prepared, up(base + 1, base + 10, reason="screen")],
        [prepared, up(base + 4, base + 3, reason="screen")],
        [prepared, up(base + 2, base + 101, reason="screen")],
        [prepared, up(base + 2, base + 10, reason="join")],
        [prepared, up(base + 2, base + 10, reason="enter", epoch=2)],
        [prepared, up(base + 2, base + 10, reason="screen"), mark("prepared", 101)],
    ):
        row, = summarize(marks)
        assert row["shader_table_ms"] is None and row["prepared_to_shader_table_begin_ms"] is None
        assert row["shader_table_end_to_geometry_files_ms"] is None


@pytest.mark.parametrize("stage", ["geometry_files", "visuals_chunk"])
def test_render_samples_are_independent_of_collision_and_full_readiness(stage):
    def up(tick, published, **fields):
        return mark("world_up", tick, **fields) + f" {stage}_qpc={published}"

    base = 2**55
    row, = summarize([mark("prepared", 1), up(100, base + 100, reason="enter")])
    assert row[f"prepared_to_{stage}_ms"] == pytest.approx(.0099)
    assert row["events"][1][f"{stage}_qpc"] == base + 100
    other = "geometry_files" if stage == "visuals_chunk" else "visuals_chunk"
    assert row[f"prepared_to_{other}_ms"] is None
    assert row["prepared_to_collision_ready_ms"] is None
    assert row["outcome"] == "incomplete"
    legacy, = summarize([mark("prepared", 1), mark("world_up", 100, reason="screen")
                         + f" collision_ready_qpc={base + 8}"])
    assert legacy[f"prepared_to_{stage}_ms"] is None
    assert legacy["prepared_to_collision_ready_ms"] == pytest.approx(.0007)
    for marks in (
        [up(100, base + 8, reason="screen")],
        [mark("prepared", 1), up(100, 0, reason="screen")],
        [mark("prepared", 1), up(100, base + 1, reason="screen")],
        [mark("prepared", 1), up(100, base + 101, reason="screen")],
        [mark("prepared", 1), up(100, base + 8, reason="join")],
        [mark("prepared", 1), up(100, base + 8, reason="screen", epoch=2)],
        [mark("prepared", 1), mark("cancelled", 2), up(100, base + 8, reason="screen")],
        [mark("prepared", 1), up(100, base + 8, reason="screen"), mark("prepared", 101)],
    ):
        assert summarize(marks)[0][f"prepared_to_{stage}_ms"] is None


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
                                 mark("request", 3), "[travel] pid=7", mark("live", 4) + " pid=8", mark("world_up", 4) + " geometry_files_qpc=-1",
                                mark("world_up", 4) + " visuals_chunk_qpc=-1",
                                mark("world_up", 4) + " shader_table_begin_qpc=-1",
                                mark("world_up", 4) + " shader_table_end_qpc=-1"])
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


@pytest.mark.parametrize("mode", ["coop", "server"])
@pytest.mark.parametrize("delayed", [True, False])
def test_screen_release_and_global_input_flag_are_distinct(mode, delayed):
    events = [("request", 0, "exit"), ("hold_released", 10, "script_locked" if delayed else "screen")]
    if delayed:
        events.append(("live", 15, "phase"))
    events.append(("input_unlocked", 30, "script" if delayed else "screen"))
    row, = summarize(mark(event, tick, mode=mode, reason=reason) for event, tick, reason in events)
    assert row["request_to_screen_input_clear_ms"] == pytest.approx(.003 if delayed else .001)
    assert row["screen_script_tail_ms"] == pytest.approx(.002 if delayed else 0)
    assert row["observed_locked_ms"] is None


def test_script_tail_requires_matching_release_but_no_request():
    release = mark("hold_released", 10, reason="script_locked")
    unlock = mark("input_unlocked", 30, reason="script")
    row, = summarize([release, unlock])
    assert row["screen_script_tail_ms"] == pytest.approx(.002)
    assert row["request_to_screen_input_clear_ms"] is None
    for marks in ([release], [unlock], [release, mark("input_unlocked", 30, reason="screen")],
                  [release, mark("input_unlocked", 30, reason="script", epoch=2)],
                  [release, mark("input_locked", 20), unlock]):
        row, = summarize(marks)
        assert row["screen_script_tail_ms"] is None


def test_last_screen_release_supersedes_an_earlier_clear_flag():
    row, = summarize([mark("request", 0), mark("hold_released", 10, reason="screen"),
                      mark("hold_released", 20, reason="script_locked")])
    assert row["request_to_screen_input_clear_ms"] is None
    assert row["screen_script_tail_ms"] is None


@pytest.mark.parametrize("mode,outcome", [("coop", "host_arrived"), ("server", "live")])
def test_motion_requires_success_in_the_same_world(mode, outcome):
    request = mark("request", 0, mode=mode)
    done = mark(outcome, 10, mode=mode)
    motion = mark("movement_edge", 30, reason="actor_state", mode=mode)
    row, = summarize([request, done, motion])
    assert row["request_to_movement_edge_ms"] == pytest.approx(.003)
    assert row["outcome_to_movement_edge_ms"] == pytest.approx(.002)
    for end in (mark("cancelled", 10, mode=mode), mark(outcome, 10, mode=mode, epoch=2)):
        row, = summarize([request, end, motion])
        assert row["request_to_movement_edge_ms"] is None
        assert row["outcome_to_movement_edge_ms"] is None
