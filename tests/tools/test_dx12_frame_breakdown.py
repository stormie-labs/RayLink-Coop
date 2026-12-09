import csv
import json
import sys

import pytest

from dx12_trace_summary import breakdown, main, rank_windows
from dx12_trace_fixture import sample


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
    with output.open(encoding="utf-8", newline="") as stream:
        selected = {int(row["frame"]): row for row in csv.DictReader(stream)}
    for key in gpu:
        assert selected[100][key] == selected[98][key] == selected[97][key] == ""
        assert selected[99][key] == "0"
    assert (selected[100]["submit_us"], selected[100]["present_us"]) == ("7", "8")
    times = report["opaque"]["longest_1pct"]["metrics"]["opaque_gpu_us"]
    assert times["measured_frames"] == 1 and times["median"] == 0 and times["peak_frame"] == 99
