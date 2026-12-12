import csv
import json
import sys

import pytest

from dx12_trace_summary import breakdown, main, rank_windows, select
from dx12_trace_fixture import sample


def measured(i):
    row = sample(i)
    for name in ("move", "output", "sound", "dynamic", "portal", "sun", "combine"):
        row[name + "_start"] = row[name + "_end"] = 0
    start = row["start"]
    row.update(static_start=start + 200, static_end=start + 1200, end=start + 8000)
    return row


def test_gc_steps_and_sun_use_the_same_windows_without_charging_nested_work_twice():
    rows = [measured(i) for i in range(101)]
    original = rank_windows(rows)
    assert "gc_steps" not in original and "sun" not in original
    assert "lua_gc_steps" not in select(rows)[0]
    for i, row in enumerate(rows):
        row.update(lua_gc_steps=0, lua_gc_steps_us=0, lua_gc_step_max_us=0,
                   sun_far_map_us=-1, sun_far_restores=0)
        if i >= 20:
            row.update(lua_gc_steps=2, lua_gc_steps_us=900, lua_gc_step_max_us=700, sun_far_map_us=300)
    rows[-1].update(lua_gc_steps=1, lua_gc_steps_us=100, lua_gc_step_max_us=100,
                    sun_far_map_us=-1, sun_far_restores=1)
    selected = select(rows)
    assert selected[-1]["lua_gc_steps"] == 1
    assert selected[-1]["lua_gc_step_max_us"] == selected[-1]["lua_gc_steps_us"] == 100
    report = rank_windows(rows)
    gc = report.pop("gc_steps")
    sun = report.pop("sun")
    assert report == original
    assert gc["typical"]["metrics"]["lua_gc_steps"]["measured_frames"] == 20
    assert gc["typical"]["metrics"]["lua_gc_steps"]["positive_frames"] == 0
    tail = gc["longest_1pct"]["metrics"]
    assert tail["lua_gc_steps_us"]["median"] == 500
    assert tail["lua_gc_step_max_us"]["peak_frame"] == 99
    assert sun["typical"]["metrics"]["sun_far_map_us"]["median"] is None
    assert sun["longest_1pct"]["metrics"]["sun_far_map_us"]["measured_frames"] == 1
    assert sun["longest_1pct"]["metrics"]["sun_far_restores"]["peak_frame"] == 100


@pytest.mark.parametrize("values", [(1,), (0, 1, 0), (1, 2, 1), (2, 10, 11), (-1, 0, 0)])
def test_bad_gc_step_columns_are_rejected_even_outside_selected_frames(values):
    rows = [measured(i) for i in range(101)]
    rows[50].update(zip(("lua_gc_steps", "lua_gc_steps_us", "lua_gc_step_max_us"), values))
    with pytest.raises(ValueError, match="GC steps"):
        select(rows)


def test_far_shadow_groups_exclude_mixed_passes_and_keep_gpu_coverage_independent():
    rows = [measured(i) for i in range(40)]
    for row in rows:
        row.update(sun_passes=1, sun_far_calls=1, sun_far_restores=-1, sun_far_map_us=9999)
    rows[0].update(sun_far_restores=0, sun_far_map_us=520, sun_gpu_us=2000)
    rows[1].update(sun_far_restores=1, sun_far_map_us=12, sun_gpu_us=1500)
    rows[2].update(sun_far_restores=1, sun_far_map_us=14, sun_gpu_us=8000, fence=0)
    rows[3].update(sun_far_restores=1, sun_passes=2)
    rows[4].update(sun_far_restores=0, sun_far_calls=2)
    split = rank_windows(rows)["sun"]["far_history"]
    assert split["excluded_frames"] == 37
    assert split["without_restore"]["frames"] == 1
    assert split["without_restore"]["metrics"]["sun_far_map_us"]["median"] == 520
    assert split["restored"]["frames"] == 2
    restored = split["restored"]["metrics"]
    assert restored["sun_far_map_us"]["median"] == 13
    assert restored["sun_gpu_us"]["measured_frames"] == 1
    assert restored["sun_gpu_us"]["median"] == 1500
    assert restored["sun_far_capture_us"]["measured_frames"] == 0


def test_sun_queues_keep_zero_missing_and_repeated_views_out_of_far_history_comparisons():
    rows = [measured(i) for i in range(40)]
    legacy = dict(sun_passes=1, sun_far_calls=1, sun_far_restores=1)
    for row in rows:
        row.update(legacy)
    assert "sun_far_static_packets" not in rank_windows(rows)["sun"]["typical"]["metrics"]
    assert "sun_far_static_packets" not in select(rows)[0]
    for row in rows:
        for cascade in ("near", "middle", "far"):
            row[f"sun_{cascade}_static_packets"] = -1
            row[f"sun_{cascade}_dynamic_packets"] = -1
    rows[0].update(sun_near_static_packets=8, sun_far_static_packets=0, sun_far_dynamic_packets=4)
    rows[1].update(sun_passes=2, sun_far_calls=2, sun_far_static_packets=999)
    rows[-1].update(sun_far_restores=0, sun_middle_dynamic_packets=7, sun_far_static_packets=15)
    selected = select(rows)
    assert selected[0]["sun_far_static_packets"] == 0
    assert selected[0]["sun_middle_dynamic_packets"] is None
    assert selected[-1]["sun_middle_dynamic_packets"] == 7
    report = rank_windows(rows)
    assert report["tail_excess"] == []
    sun = report["sun"]
    assert sun["typical"]["metrics"]["sun_near_static_packets"]["maximum"] == 8
    assert sun["longest_1pct"]["metrics"]["sun_middle_dynamic_packets"]["median"] == 7
    far = sun["far_history"]
    assert far["excluded_frames"] == 1
    hit = far["restored"]["metrics"]
    assert hit["sun_far_static_packets"]["measured_frames"] == 1
    assert hit["sun_far_static_packets"]["maximum"] == 0
    assert hit["sun_far_dynamic_packets"]["median"] == 4
    assert far["without_restore"]["metrics"]["sun_far_static_packets"]["median"] == 15


def test_far_capture_and_map_cost_is_paired_before_ranking():
    rows = [measured(i) for i in range(40)]
    for row in rows:
        row.update(sun_passes=1, sun_far_calls=1, sun_far_restores=1,
                   sun_far_capture_us=-1, sun_far_map_us=-1)
    rows[0].update(sun_far_capture_us=1, sun_far_map_us=90)
    rows[1].update(sun_far_capture_us=80, sun_far_map_us=0)
    rows[2].update(sun_far_capture_us=500)
    rows[3].update(sun_far_map_us=600)
    far = rank_windows(rows)["sun"]["far_history"]
    metric = "sun_far_capture_plus_map_us"
    assert far["restored"]["metrics"][metric] == dict(
        measured_frames=2, positive_frames=2, median=85.5, p95=91, maximum=91, peak_frame=0)
    assert far["without_restore"]["metrics"][metric]["measured_frames"] == 0


def test_move_detail_matches_slow_period_without_charging_level_work_twice():
    rows = [measured(i) for i in range(40)]
    for row in rows:
        row.update(move_start=row["start"], move_end=row["start"] + 75)
    legacy = rank_windows(rows)
    assert "move" not in legacy and "move_game_events_us" not in select(rows)[0]
    for row in rows:
        row.update(move_client_receive_us=-1, move_game_events_us=-1,
                   move_spawn_events_us=-1, move_level_inherited_us=-1)
    rows[0].update(move_client_receive_us=0, move_game_events_us=44, move_level_inherited_us=15)
    rows[-1].update(move_spawn_events_us=33)
    selected = select(rows)
    assert selected[0]["move_client_receive_us"] == 0
    assert selected[0]["move_spawn_events_us"] is None
    assert selected[-1]["move_spawn_events_us"] == 33
    report = rank_windows(rows)
    assert report["tail_excess"] == legacy["tail_excess"]
    assert report["typical"] == legacy["typical"]
    typical = report["move"]["typical"]["metrics"]
    assert "move_spawn_sort_us" not in typical
    rows[0]["move_spawn_sort_wait_us"] = -1
    partial = rank_windows(rows)["move"]["typical"]["metrics"]
    assert partial["move_spawn_sort_wait_us"]["median"] is None
    assert "move_spawn_sort_us" not in partial
    rows[0].update(move_spawn_sort_wait_us=0, move_spawn_sort_us=11)
    expanded = rank_windows(rows)
    metrics = expanded["move"]["typical"]["metrics"]
    assert metrics["move_spawn_sort_wait_us"]["median"] == 0
    assert metrics["move_spawn_sort_us"]["median"] == 11
    assert expanded["tail_excess"] == report["tail_excess"]
    assert typical["move_game_events_us"]["measured_frames"] == 1
    assert typical["move_client_receive_us"]["median"] == 0
    assert typical["move_spawn_events_us"]["median"] is None
    assert report["move"]["longest_1pct"]["metrics"]["move_spawn_events_us"]["median"] == 33
    spike = report["engine_cadence"]["period_tails"][0]["slowest"][0]
    assert spike["frame"] == 0 and spike["move_us"] == 75
    assert spike["move_game_events_us"] == 44 and spike["move_level_inherited_us"] == 15
    assert spike["move_spawn_events_us"] is None and spike["move_client_receive_us"] == 0
    assert spike["partition_us"] == legacy["engine_cadence"]["period_tails"][0]["slowest"][0]["partition_us"]


def test_move_details_reject_invalid_negative_values_even_outside_selected_frames():
    rows = [measured(i) for i in range(101)]
    rows[50]["move_game_events_us"] = -2
    with pytest.raises(ValueError, match="move_game_events_us"):
        select(rows)


def test_period_tails_split_markers_and_keep_gpu_and_nested_sun_out_of_the_partition():
    rows = [measured(i) for i in range(104)]
    for i, row in enumerate(rows):
        limit = row["end"] if i in (0, 3) else 0
        row.update(limit_start=limit, limit_end=limit, opaque_start=row["start"], opaque_end=row["start"],
                   sun_far_accum_us=-1, sun_far_accum_direct_us=-1, sun_far_accum_pso_creates=-1,
                   sun_far_accum_pso_create_us=-1, sun_gpu_us=1800)
    # The unrecorded gap belongs to frame 2, before the next limiter marker.
    for row in rows[3:]:
        for key, value in row.items():
            if value and (key in ("start", "end") or key.endswith(("_start", "_end", "_queue"))):
                row[key] += 50_000
    rows[2].update(sun_far_accum_us=5000, sun_far_accum_direct_us=4900, sun_far_accum_pso_creates=2,
                   sun_far_accum_pso_create_us=4800, fence=0)
    rows[1].update(sun_far_accum_us=100, sun_far_accum_direct_us=0, sun_far_accum_pso_creates=0,
                   sun_far_accum_pso_create_us=0)
    rows[-1].update(sun_far_accum_us=7000)
    report = rank_windows(rows)
    limited, scene = report["engine_cadence"]["period_tails"]
    assert limited["limit_span"] is True and limited["intervals"] == 2
    assert limited["slowest"][0]["frame"] == 0
    assert scene["limit_span"] is False and scene["opaque_span"] is True
    assert scene["intervals"] == 101 and [s["frame"] for s in scene["slowest"]] == [2, 1]
    spike, tied = scene["slowest"]
    assert spike["interval_us"] == 60_000 and spike["between_us"] == 52_000
    assert sum(spike["partition_us"].values()) + spike["between_us"] == pytest.approx(spike["interval_us"])
    assert spike["sun_gpu_us"] is None and spike["marked_gpu_us"] is None
    assert spike["sun_far_accum_direct_us"] == 4900 and spike["sun_far_accum_pso_create_us"] == 4800
    assert tied["sun_gpu_us"] == 1800 and tied["sun_far_accum_pso_creates"] == 0
    assert limited["slowest"][0]["sun_far_accum_pso_creates"] is None
    assert report["sun"]["typical"]["metrics"]["sun_far_accum_pso_create_us"]["maximum"] == 4800
    exported = {row["frame"]: row for row in select(rows)}
    assert exported[0]["sun_far_accum_direct_us"] is None
    assert exported[1]["sun_far_accum_pso_creates"] == 0
    assert exported[2]["sun_far_accum_pso_create_us"] == 4800


def test_period_tails_keep_legacy_markers_unknown_and_skip_discontinuous_traces():
    rows = [measured(i) for i in range(40)]
    group, = rank_windows(rows)["engine_cadence"]["period_tails"]
    assert group["limit_span"] is None and group["opaque_span"] is None
    assert "sun_far_accum_direct_us" not in group["slowest"][0]
    rows[-1]["frame"] += 1
    assert "period_tails" not in rank_windows(rows)["engine_cadence"]


def test_engine_cadence_includes_between_frame_time_and_omits_the_unfinished_last_interval():
    # 101 intervals. The slowest two are adjacent, and one long gap is outside the recorded iteration.
    intervals = [10_000] * 96 + [16_700, 25_000, 33_300, 50_000, 100_001]
    rows = []
    time = 2**55
    for i, duration in enumerate([*intervals, 0]):
        row = measured(i)
        shift = time - row["start"]
        for key, value in row.items():
            if value and (key in ("start", "end") or key.endswith(("_start", "_end", "_queue"))):
                row[key] += shift
        rows.append(row)
        time += duration
    report = rank_windows(rows)
    cadence = report["engine_cadence"]
    assert cadence["intervals"] == 101
    assert cadence["seconds"] == pytest.approx(sum(intervals) / 1e6)
    assert cadence["avg_fps"] == pytest.approx(101e6 / sum(intervals))
    assert cadence["mean_ms"] == pytest.approx(sum(intervals) / 101_000)
    assert cadence["slowest_intervals"] == 2
    assert cadence["low_1pct_fps"] == pytest.approx(2e6 / 150_001)
    assert cadence["percentiles_ms"] == pytest.approx(dict(p50=10, p95=10, p99=50, p999=100.001))
    assert cadence["above_ms"] == {"16.7": 4, "25": 3, "33.3": 2, "50": 1, "100": 1}
    assert cadence["worst"]["frame"] == 100
    assert cadence["worst"]["interval_ms"] == pytest.approx(100.001)
    assert cadence["worst"]["between_ms"] == pytest.approx(92.001)
    assert cadence["worst"]["recorded_ms"] == 8
    assert cadence["displayed_fps"] is None and cadence["generated_fps"] is None
    assert report["tail_excess"] == []


def test_cadence_splits_contiguous_spans_and_times_each_until_the_next_start():
    rows = [measured(i) for i in range(40)]
    for i, row in enumerate(rows):
        limit = row["end"] if i in (2, 3, 39) else 0
        opaque = row["start"] if i != 3 else 0
        row.update(limit_start=limit, limit_end=limit, opaque_start=opaque, opaque_end=opaque)
    # A long gap belongs to frame 3, even though frame 4 starts a different segment.
    for row in rows[4:]:
        for key, value in row.items():
            if value and (key in ("start", "end") or key.endswith(("_start", "_end", "_queue"))):
                row[key] += 30_000
    rate = rank_windows(rows)["engine_cadence"]
    runs = rate["segments"]
    assert [(s["first_frame"], s["next_start_frame"], s["limit_span"], s["opaque_span"])
            for s in runs] == [(0, 2, False, True), (2, 3, True, True),
                                (3, 4, True, False), (4, 39, False, True)]
    assert [s["intervals"] for s in runs] == [2, 1, 1, 35]
    assert sum(s["seconds"] for s in runs) == pytest.approx(rate["seconds"])
    assert runs[2]["mean_ms"] == 40 and runs[2]["avg_fps"] == 25


def test_cadence_keeps_missing_opaque_columns_unknown_when_pacing_is_recorded():
    rows = [dict(measured(i), limit_start=0, limit_end=0) for i in range(40)]
    segment, = rank_windows(rows)["engine_cadence"]["segments"]
    assert segment["limit_span"] is False and segment["opaque_span"] is None


def test_engine_cadence_accepts_counter_wrap_and_withholds_rates_across_missing_frames():
    rows = [measured(i) for i in range(40)]
    for i, row in enumerate(rows):
        row.update(frame=(2**32 - 10 + i) % 2**32, hz=2_000_000)
    measured_rate = rank_windows(rows)["engine_cadence"]
    assert measured_rate["avg_fps"] == 200 and measured_rate["mean_ms"] == 5
    assert measured_rate["worst"]["frame"] == rows[0]["frame"]
    assert measured_rate["segments"] == [dict(first_frame=2**32 - 10, next_start_frame=29,
                                               intervals=39, seconds=0.195, mean_ms=5, avg_fps=200,
                                               limit_span=None, opaque_span=None)]
    rows[-1]["frame"] += 1
    incomplete = rank_windows(rows)["engine_cadence"]
    assert incomplete["discontinuities"] == 1
    assert incomplete["avg_fps"] is None and incomplete["low_1pct_fps"] is None
    assert "percentiles_ms" not in incomplete and "segments" not in incomplete
    for i, row in enumerate(rows):
        row["frame"] = i - 1
    with pytest.raises(ValueError, match="32-bit"):
        rank_windows(rows)


def test_partition_never_charges_nested_draws_or_parallel_jobs_twice():
    row = measured(1)
    start = row["start"]
    row.update(game_start=start + 7600, game_end=start + 7700, bones_end=start + 7650)
    costs = breakdown(row)
    assert sum(costs.values()) == 8000
    assert costs["render"] == 6300
    assert costs["static"] == 1000
    assert costs["join_with_worker"] == 200
    assert costs["join_other"] == 100
    assert costs["unmarked"] == 400
    row["game_tid"] = row["tid"]
    costs = breakdown(row)
    assert costs["game"] == 100
    assert costs["join_with_worker"] == 100
    assert costs["join_other"] == 100


def test_join_counts_intersections_once_and_distinguishes_main_thread_work():
    rows = [measured(i) for i in range(100)]
    row = rows[-1]
    start = row["join_start"]
    # GC overlaps 200 ticks but the shorter game task finishes last.
    # The main thread executes bones inside their overlap.
    row.update(lua_gc_end=start + 200, game_start=start + 120, game_end=start + 250,
               bones_start=start + 150, bones_end=start + 180, bones_tid=row["tid"])
    report = rank_windows(rows)["join"]
    assert report["typical"]["frames"] == 20
    window = report["longest_1pct"]
    assert window["frames"] == window["all_workers_measured_frames"] == 1
    assert window["longest_before_last"] == [
        dict(frame=99, longest="lua_gc", overlap_us=200, last=["game"]),
    ]
    metrics = window["metrics"]
    for name, value in {
        "join_us": 300, "tracked_union_us": 250, "uncovered_us": 50,
        "main_task_us": 30, "shared_background_us": 50,
        "lua_gc_overlap_us": 200, "lua_gc_background_us": 200, "lua_gc_solo_background_us": 120,
        "game_overlap_us": 130, "game_solo_background_us": 50,
        "bones_overlap_us": 30, "bones_background_us": 0, "bones_solo_background_us": 0,
    }.items():
        assert metrics[name]["sum"] == metrics[name]["maximum"] == value
        assert metrics[name]["peak_frame"] == 99

    # Tied finishers are reported together. Tied longest overlaps have no
    # unique winner, even if they both finish before another task.
    row.update(transforms_start=start + 220, transforms_end=start + 250)
    tied = rank_windows(rows)["join"]["longest_1pct"]
    assert tied["longest_before_last"][0]["last"] == ["transforms", "game"]
    row.update(pre_render_end=start + 200)
    assert rank_windows(rows)["join"]["longest_1pct"]["longest_before_last"] == []


def test_join_missing_spans_are_unknown_and_end_at_join_start_is_measured_zero():
    rows = [measured(i) for i in range(101)]
    for name in ("game", "bones", "lua_gc", "transforms", "pre_render"):
        for field in ("queue", "start", "end", "tid"):
            rows[-1][f"{name}_{field}"] = 0
    rows[-2]["game_end"] = rows[-2]["join_start"]
    for field in ("queue", "start", "end", "tid"):
        rows[-2]["lua_gc_" + field] = 0
    window = rank_windows(rows)["join"]["longest_1pct"]
    assert window["frames"] == 2 and window["all_workers_measured_frames"] == 0
    metrics = window["metrics"]
    assert metrics["join_us"]["measured_frames"] == 2
    for name in ("game_overlap_us", "tracked_union_us", "game_solo_background_us"):
        assert metrics[name]["measured_frames"] == 1
        assert metrics[name]["sum"] == metrics[name]["positive_frames"] == 0
        assert metrics[name]["over_5ms_frames"] == []
    missing = metrics["lua_gc_overlap_us"]
    assert missing["measured_frames"] == 0
    assert missing["sum"] is missing["maximum"] is missing["peak_frame"] is missing["over_5ms_frames"] is None
    assert rank_windows(rows[-100:])["join"]["longest_1pct"]["longest_before_last"] is None


def test_join_uses_entire_tail_and_integer_ticks_for_strict_threshold():
    rows = [measured(i) for i in range(2001)]
    for i, row in enumerate(rows):
        # Shift the clock above exact float precision and leave room for a
        # 5 ms join. Equal frame lengths put the final 21 in the tail.
        shift = 2**55 + i * 100000
        for key in row:
            if row[key] and (key in ("start", "end") or key.endswith(("_start", "_end", "_queue"))):
                row[key] += shift
        row["hz"] = 10_000_000
        row["join_end"] = row["end"] = row["join_start"] + 60000
    for i, ticks in ((1979, 60000), (1980, 50001), (1981, 50000), (2000, 50001)):
        rows[i]["lua_gc_end"] = rows[i]["join_start"] + ticks
    tail = rank_windows(rows)["join"]["longest_1pct"]
    gc = tail["metrics"]["lua_gc_overlap_us"]
    assert tail["frames"] == gc["measured_frames"] == 21
    assert gc["over_5ms_frames"] == [1980, 2000]
    assert gc["peak_frame"] == 1980 and gc["maximum"] == pytest.approx(5000.1)
    assert gc["positive_frames"] == 3 and gc["sum"] == pytest.approx(15000.2)


def test_nested_contact_uses_the_recorded_pass_and_preserves_partial_coverage():
    row = measured(0)
    row.update(contact_start=501, contact_end=801, contact_gpu_us=-1)
    assert breakdown(row)["contact"] == 300
    assert breakdown(row)["static"] == 700
    del row["contact_end"]
    with pytest.raises(ValueError, match="contact"):
        breakdown(row)


def test_equal_tick_increases_do_not_create_a_unique_leader():
    rows = [measured(i) for i in range(100)]
    for i, row in enumerate(rows):
        extra = int(i == 99)
        a = row["end"]
        row.update(hz=10_000_000, limit_start=a, limit_end=a + 10 + extra,
                   inactive_start=a + 10 + extra, inactive_end=a + 21 + 2 * extra, end=a + 21 + 2 * extra)
    excess = rank_windows(rows)["tail_excess"]
    assert {r["part"] for r in excess} == {"limit", "inactive"}
    assert all(r["dominant_frames"] == 0 for r in excess)


def test_crossing_spans_are_explicit_and_ticks_are_converted_after_subtraction():
    row = measured(0)
    row.update(hz=2_000_000, sun_start=row["start"] + 600, sun_end=row["start"] + 1400)
    costs = breakdown(row)
    assert costs["overlap"] == 300
    assert sum(costs.values()) == 4000
    row["sun_end"] = row["end"] + 1
    with pytest.raises(ValueError):
        breakdown(row)


def test_worst_percent_counts_separate_episodes_and_pacing_without_claiming_causality():
    rows = [measured(i) for i in range(301)]
    for i in (0, 1, 180, 300):
        r = rows[i]
        r.update(limit_start=r["end"], limit_end=r["end"] + 1800, end=r["end"] + 1800)
    result = rank_windows(rows)
    assert result["tail_frames"] == 4
    assert result["tail_episodes"] == 3
    assert result["typical"][0]["part"] == "render"
    top = result["tail_excess"][0]
    assert top["part"] == "limit"
    assert top["median_delta_us"] == 1800
    assert top["dominant_frames"] == 4
    assert top["dominant_episodes"] == 3
    assert rank_windows([measured(i) for i in range(100)])["tail_excess"] == []


def test_opaque_details_use_rank_groups_and_keep_nested_costs_out_of_the_partition():
    rows = [measured(i) for i in range(101)]
    # Equal iteration lengths. Ranking keeps the first 20 near the median
    # and the last two in the longest 1%. The other rows must not leak in.
    for i, row in enumerate(rows):
        begin = row["start"] + 300
        row.update(hz=2_000_000, opaque_start=begin, opaque_end=begin + 401, opaque_gpu_us=i)
    original = rank_windows(rows)
    for i, row in enumerate(rows):
        value = i if i < 20 or i >= 99 else 9000
        row.update(opaque_draw_commands=80, opaque_target_prepares=6, opaque_target_binds=3,
                   opaque_pso_selects=30, opaque_pso_binds=25,
                   opaque_static_packets=value, opaque_dynamic_packets=10,
                   opaque_static_sort_us=11, opaque_dynamic_sort_us=12,
                   opaque_static_record_us=70, opaque_dynamic_record_us=80,
                   opaque_sort_waits=1, opaque_sort_wait_us=4,
                   opaque_pso_creates=2, opaque_pso_create_us=50, opaque_pso_max_us=30)
    ranked = rank_windows(rows)
    for key in ("typical", "tail_frames", "tail_episodes", "tail_excess"):
        assert ranked[key] == original[key]
    normal = ranked["opaque"]["typical"]
    tail = ranked["opaque"]["longest_1pct"]
    assert normal["frames"] == 20 and tail["frames"] == 2
    assert normal["metrics"]["opaque_static_packets"] == dict(
        measured_frames=20, positive_frames=19, median=9.5, p95=18, maximum=19, peak_frame=19)
    assert tail["metrics"]["opaque_static_packets"]["median"] == 99.5
    expected = dict(opaque_draw_commands=80, opaque_target_prepares=6, opaque_target_binds=3,
                    opaque_pso_selects=30, opaque_pso_binds=25,
                    opaque_us=200.5, opaque_gpu_us=99.5, opaque_dynamic_packets=10,
                    opaque_static_sort_us=11, opaque_dynamic_sort_us=12,
                    opaque_static_record_us=70, opaque_dynamic_record_us=80,
                    opaque_sort_waits=1, opaque_sort_wait_us=4,
                    opaque_pso_creates=2, opaque_pso_create_us=50, opaque_pso_max_us=30)
    for key, value in expected.items():
        assert tail["metrics"][key]["median"] == value
    assert tail["metrics"]["opaque_pso_max_us"]["peak_frame"] == 99


def test_opaque_coverage_distinguishes_legacy_missing_unmatched_and_measured_zero():
    rows = [measured(i) for i in range(101)]
    unknown = dict(measured_frames=0, positive_frames=None, median=None, p95=None, maximum=None, peak_frame=None)
    old = rank_windows(rows)["opaque"]
    assert old["typical"]["metrics"]["opaque_us"] == unknown
    assert old["typical"]["metrics"]["opaque_target_binds"] == unknown
    assert old["longest_1pct"]["metrics"]["opaque_pso_creates"] == unknown
    for row in rows:
        row.update(opaque_start=0, opaque_end=0, opaque_gpu_us=-1, opaque_pso_creates=-1)
    rows[-2].update(opaque_gpu_us=900, fence=0, opaque_pso_creates=0)
    start = rows[-1]["start"] + 1
    rows[-1].update(opaque_start=start, opaque_end=start, opaque_gpu_us=0)
    report = rank_windows(rows)["opaque"]
    assert report["typical"]["metrics"]["opaque_gpu_us"] == unknown
    metrics = report["longest_1pct"]["metrics"]
    assert metrics["opaque_static_record_us"] == unknown
    zero = dict(measured_frames=1, positive_frames=0, median=0, p95=0, maximum=0, peak_frame=100)
    assert metrics["opaque_us"] == metrics["opaque_gpu_us"] == zero
    assert metrics["opaque_pso_creates"] == dict(zero, peak_frame=99)


def test_selected_csv_and_rank_require_a_matched_gpu_submission(tmp_path, monkeypatch, capsys):
    rows = [measured(i) for i in range(101)]
    gpu = ("opaque_gpu_us", "sun_gpu_us", "combine_gpu_us", "marked_gpu_us")
    for row in rows:
        row.update(dict.fromkeys(gpu, 0), submit_us=7, present_us=8)
    rows[-1].update(dict.fromkeys(gpu, 900), fence=0)
    rows[-3].update(dict.fromkeys(gpu, -1))
    rows[-4]["fence"] = 0
    trace, output = tmp_path / "trace.csv", tmp_path / "selected.csv"
    with trace.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    monkeypatch.setattr(sys, "argv", ["summary", str(trace), str(output), "--rank"])
    main()
    report, _ = json.JSONDecoder().raw_decode(capsys.readouterr().out)
    assert report["engine_cadence"]["intervals"] == 100
    assert report["join"]["longest_1pct"]["frames"] == 2
    with output.open(encoding="utf-8", newline="") as stream:
        selected = {int(row["frame"]): row for row in csv.DictReader(stream)}
    for key in gpu:
        assert selected[100][key] == selected[98][key] == selected[97][key] == ""
        assert selected[99][key] == "0"
    assert (selected[100]["submit_us"], selected[100]["present_us"]) == ("7", "8")
    times = report["opaque"]["longest_1pct"]["metrics"]["opaque_gpu_us"]
    assert times["measured_frames"] == 1 and times["median"] == 0 and times["peak_frame"] == 99

def test_gc_peak_overlap_and_observed_cycle_end():
    from dx12_trace_summary import summarize

    row = sample(1)
    assert "lua_gc_peak_join_us" not in summarize(row, None)
    a = row["join_start"]
    row.update(lua_gc_end=a+200, lua_gc_steps=3, lua_gc_steps_us=350, lua_gc_step_max_us=300,
               lua_gc_peak_start=a-200, lua_gc_peak_end=a+100, lua_gc_peak_step=2,
               lua_gc_cycle_start=a+110, lua_gc_cycle_end=a+150, lua_gc_cycle_bytes=123456)
    result = summarize(row, None)
    assert result["lua_gc_peak_join_us"] == 100
    assert result["lua_gc_peak_step"] == 2
    assert result["lua_gc_cycle_bytes"] == 123456
    for key, value in (("lua_gc_peak_step", 4), ("lua_gc_peak_end", a+101),
                       ("lua_gc_cycle_start", a), ("lua_gc_cycle_bytes", -1)):
        with pytest.raises(ValueError, match="GC"):
            summarize(dict(row, **{key: value}), None)
    row.update(lua_gc_cycle_start=0, lua_gc_cycle_end=0, lua_gc_cycle_bytes=-1)
    assert summarize(row, None)["lua_gc_cycle_bytes"] is None
    del row["lua_gc_peak_step"]
    with pytest.raises(ValueError, match="GC"):
        summarize(row, None)


def test_gc_rank_counts_all_frames_and_reports_only_observed_completions():
    rows = [measured(i) for i in range(101)]
    for row in rows:
        row.update(lua_gc_steps=0, lua_gc_steps_us=0, lua_gc_step_max_us=0,
                   lua_gc_peak_start=0, lua_gc_peak_end=0, lua_gc_peak_step=0,
                   lua_gc_cycle_start=0, lua_gc_cycle_end=0, lua_gc_cycle_bytes=-1)
    row = rows[50]
    a = row["join_start"]
    row.update(lua_gc_end=a+100, lua_gc_steps=1, lua_gc_steps_us=100, lua_gc_step_max_us=100,
               lua_gc_peak_start=a, lua_gc_peak_end=a+100, lua_gc_peak_step=1,
               lua_gc_cycle_start=a, lua_gc_cycle_end=a+100, lua_gc_cycle_bytes=0)
    report = rank_windows(rows)["gc_timing"]
    assert report["measured_frames"] == report["overlapping_frames"] == 1
    assert report["peak_join_total_us"] == 100
    assert report["observed_cycle_completions"] == [
        dict(frame=50, completing_step=1, start_qpc=a, end_qpc=a+100, heap_bytes=0)]


def test_main_thread_move_details_are_optional_and_do_not_change_frame_costs():
    rows = [measured(i) for i in range(40)]
    for row in rows:
        row.update(move_start=row["start"], move_end=row["start"] + 75)
    original = breakdown(rows[0])
    rows[0].update(move_objects_us=0, move_scheduler_us=42)
    rows[1].update(move_objects_us=-1, move_scheduler_us=-1)
    report = rank_windows(rows)
    metrics = report["move"]["typical"]["metrics"]
    assert metrics["move_objects_us"]["median"] == 0
    assert metrics["move_scheduler_us"]["median"] == 42
    assert select(rows)[1]["move_objects_us"] is None
    spike = report["engine_cadence"]["period_tails"][0]["slowest"][0]
    assert spike["move_objects_us"] == 0 and spike["move_scheduler_us"] == 42
    assert breakdown(rows[0]) == original
    rows[-1]["move_scheduler_us"] = -2
    with pytest.raises(ValueError, match="move_scheduler_us"):
        rank_windows(rows)


def test_scheduler_partition_preserves_total_and_legacy_columns():
    rows = [measured(i) for i in range(40)]
    for row in rows:
        row.update(move_start=row["start"], move_end=row["start"] + 75, move_scheduler_us=60)
    old = rank_windows(rows)
    assert "move_scheduler_actor_rest_us" not in old["move"]["typical"]["metrics"]
    for row in rows:
        row.update(move_scheduler_actor_rest_us=10, move_scheduler_actor_binder_dispatch_us=0, move_scheduler_other_us=50)
    rows[1].update(move_scheduler_actor_binder_dispatch_us=-1)
    report = rank_windows(rows)
    metrics = report["move"]["typical"]["metrics"]
    assert metrics["move_scheduler_us"] == old["move"]["typical"]["metrics"]["move_scheduler_us"]
    assert metrics["move_scheduler_actor_rest_us"]["median"] == 10
    assert metrics["move_scheduler_actor_binder_dispatch_us"]["median"] == 0
    assert metrics["move_scheduler_other_us"]["median"] == 50
    assert select(rows)[1]["move_scheduler_actor_binder_dispatch_us"] is None
    spike = report["engine_cadence"]["period_tails"][0]["slowest"][0]
    assert spike["move_scheduler_actor_rest_us"] == 10
    assert spike["partition_us"] == old["engine_cadence"]["period_tails"][0]["slowest"][0]["partition_us"]
    rows[-1]["move_scheduler_other_us"] = -2
    with pytest.raises(ValueError, match="move_scheduler_other_us"):
        rank_windows(rows)


def test_wall_time_rank_keeps_waits_and_unknown_out_of_top_three():
    rows = [measured(i) for i in range(1, 101)]
    for row in rows:
        row["hz"] = 2_000_000
    # One typical frame has a rare 4000-tick stage nested inside render.
    rare = rows[0]
    rare.update(output_start=rare["start"] + 1200, output_end=rare["start"] + 5200)
    tail = rows[-1]
    tail["end"] += 500
    report = rank_windows(rows)["wall_time_rank"]
    groups = {"typical": rows[:20], "longest_1pct": [tail]}
    for name, frames in groups.items():
        group = report[name]
        assert group["top"][0]["part"] == "render"
        assert group["top"][1]["part"] == "static"
        assert all(row["part"] not in {"join_other", "join_with_worker", "unmarked", "overlap"}
                   for row in group["top"])
        elapsed = sum((row["end"] - row["start"]) * 1_000_000 / row["hz"] for row in frames) / len(frames)
        assert group["mean_frame_us"] == pytest.approx(elapsed)
        assert elapsed == pytest.approx(
            sum(row["mean_us"] for row in group["top"]) + group["remaining_marked_us"]
            + sum(group["waiting_us"].values()) + sum(group["unknown_us"].values())
        )
    assert report["typical"]["top"][2] == {"part": "output", "mean_us": 100}
    assert len(report["longest_1pct"]["top"]) == 2
    assert report["typical"]["frames"] == 20
    assert report["longest_1pct"]["frames"] == 1
    assert report["longest_1pct"]["unknown_us"]["unmarked"] > report["typical"]["unknown_us"]["unmarked"]
