import pytest

from dx12_trace_summary import breakdown, rank_windows
from test_dx12_trace_summary import sample


def measured(i):
    row = sample(i)
    for name in ("move", "output", "sound", "dynamic", "portal", "sun", "combine"):
        row[name + "_start"] = row[name + "_end"] = 0
    start = row["start"]
    row.update(static_start=start + 200, static_end=start + 1200, end=start + 8000)
    return row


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
