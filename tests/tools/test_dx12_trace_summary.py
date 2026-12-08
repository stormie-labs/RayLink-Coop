import pytest

from dx12_trace_summary import select


def sample(i):
    start = i * 10000 + 1
    row = dict(frame=i, hz=1000000, start=start, end=start + 8000 + i,
               join_start=start + 7500, join_end=start + 7800, tid=1, fence=i + 1,
               marked_gpu_us=6500, fence_wait_total_us=10 * i)
    for name in ("move", "render", "output", "sound", "static", "dynamic", "portal", "sun", "combine",
                 "game", "bones", "lua_gc", "pre_render", "transforms"):
        row[name + "_start"] = start + 100
        row[name + "_end"] = start + 7400
    return row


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
