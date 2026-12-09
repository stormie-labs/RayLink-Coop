import pytest

from dx12_trace_fixture import sample
from dx12_trace_summary import partition_ticks, select


def test_sun_details_preserve_absence_zero_and_repeat_without_double_counting():
    rows = [sample(i) for i in range(40)]
    assert "sun_passes" not in select(rows)[-1]
    partition = partition_ticks(rows[-1])
    fields = ["sun_passes", "sun_rays_us", "sun_far_restores", "sun_blend_calls", "sun_blend_us"]
    fields.extend(f"sun_{cascade}_{metric}" for cascade in ("near", "middle", "far")
                  for metric in ("calls", "prepare_us", "traverse_us", "capture_us", "map_us", "accum_us"))
    for row in rows:
        row.update(dict.fromkeys(fields, -1))
        row["sun_passes"] = 0
    values = {key: i for i, key in enumerate(fields)}
    values.update(sun_passes=2, sun_far_restores=1, sun_middle_capture_us=0)
    rows[-1].update(values)
    result = select(rows)
    assert result[0]["sun_passes"] == 0
    assert result[0]["sun_far_restores"] is None
    assert {key: result[-1][key] for key in fields} == values
    assert partition_ticks(rows[-1]) == partition


def test_waits_are_separate_and_old_probes_remain_readable():
    rows = [sample(i) for i in range(40)]
    assert select(rows)[-1]["limit_us"] is None
    row = rows[-1]
    row.update(limit_start=row["start"] + 20, limit_end=row["start"] + 70,
               inactive_start=row["end"] - 150, inactive_end=row["end"])
    result = select(rows)[-1]
    assert (result["limit_us"], result["inactive_us"]) == (50, 150)
    assert result["frame_us"] == 8039
    row["limit_end"] = row["end"] + 1
    with pytest.raises(ValueError, match="limit"):
        select(rows)


def test_disjoint_groups_and_exposed_worker_tail():
    rows = [sample(i) for i in range(60)]
    rows[-1]["game_end"] = rows[-1]["join_start"] + 240
    rows[-1]["bones_end"] = rows[-1]["join_start"] + 120
    rows[-1]["fence"] = 0
    rows[-1]["marked_gpu_us"] = -1
    selected = select(rows)
    assert len({r["frame"] for r in selected}) == 40
    assert {r["group"] for r in selected} == {"median", "long"}
    assert selected[-1]["frame"] == 59
    assert selected[-1]["last_at_join"] == "game"
    assert selected[-1]["worker_tail_us"] == 240
    assert selected[-1]["fence_wait_delta_us"] == 10
    assert selected[-1]["marked_gpu_us"] is None
    assert selected[0]["last_at_join"] == "main"
    assert selected[0]["worker_tail_us"] == 0


def test_queue_delay_and_overlap_exclude_work_on_the_window_thread():
    rows = [sample(i) for i in range(40)]
    row = rows[-1]
    row["game_end"] = row["join_start"] + 200
    row["bones_tid"] = row["tid"]
    row["bones_queue"] = 0
    row["lua_gc_queue"] = row["lua_gc_start"] = row["lua_gc_end"] = row["lua_gc_tid"] = 0
    result = select(rows)[-1]
    assert result["main_tid"] == 1
    assert result["game_tid"] == 2
    assert result["game_queue_delay_us"] == 50
    assert result["game_render_overlap_us"] == 7300
    assert result["game_join_overlap_us"] == 200
    assert result["join_after_last_us"] == 100
    assert result["bones_queue_delay_us"] is None
    assert result["bones_render_overlap_us"] == 0
    assert result["lua_gc_render_overlap_us"] is None
    row["game_queue"] = row["game_start"] + 1
    with pytest.raises(ValueError, match="game"):
        select(rows)


def test_wait_delta_spans_skipped_present():
    rows = [sample(i) for i in range(40)]
    rows[-2]["fence_wait_total_us"] = -1
    selected = select(rows)
    assert selected[-2]["fence_wait_delta_us"] is None
    assert selected[-1]["fence_wait_delta_us"] == 20


def test_ties_missing_stages_and_ambiguous_intervals():
    rows = [sample(i) for i in range(40)]
    for row in rows:
        row["end"] = row["start"] + 8000
        row["static_start"] = row["static_end"] = 0
    assert len({r["frame"] for r in select(rows)}) == 40
    assert all(r["static_us"] is None for r in select(rows))
    rows[0]["game_end"] = rows[0]["join_end"] + 1
    with pytest.raises(ValueError):
        select(rows)
    with pytest.raises(ValueError):
        select(rows[1:])
