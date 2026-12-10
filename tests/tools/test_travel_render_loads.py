"""Renderer load records have no attempt ID, including during a measured transition."""
import json

import pytest

from travel_summary import main
from travel_render_loads import render_loads


LOAD = ("* [12:34:56.789]  [DX12-load] render_ms=10.000 shader_slots=7 shaders_ms=6.000 crc_fast=1 "
        "shader_thread_crc_calls=3 shader_thread_crc_ms=1.500 geometry_ms=2.000 visuals_ms=0.500 "
        "details_ms=0.250 sectors_to_lights_ms=0.125")
ZERO = ("[DX12-load] render_ms=0.000 shader_slots=0 shaders_ms=0.000 crc_fast=0 "
        "shader_thread_crc_calls=0 shader_thread_crc_ms=0.000 geometry_ms=0.000 visuals_ms=0.000 "
        "details_ms=0.000 sectors_to_lights_ms=0.000")


MATERIAL = ("[DX12-shader-load] early_bump=0 early_reads=0 bump_waits=0 bump_wait_ms=0.000 "
            "texture_requests=1 texture_ms=0.100 vs_ps_hits=3 vs_ps_misses=2 variants=2 variants_ms=4.000 "
            "vs_ps_lookup_ms=4.500 material_calls=2 material_ms=5.900 slowest_slot=6 slowest_ms=4.000")
STAGES = ("[DX12-shader-stages] inclusive=1 cache_hits=3 cache_files=4 cache_read_ms=0.300 "
          "compile_calls=1 compile_ms=2.500 create_calls=4 create_ms=1.000 reflect_calls=4 reflect_ms=0.500")
CACHE = ("[DX12-shader-cache] generated_hits=2 package_hits=1 absent=1 truncated=0 source_crc_miss=0 "
         "bytecode_crc_miss=0 cached_create_failed=0 compile_failed=0 compiled_create_failed=0 "
         "validate_calls=4 validate_ms=0.200")


def test_interleaved_profiles_are_joined_only_by_local_id_and_never_added_to_wall_time():
    a, b = " load_id=18446744073709551615", " load_id=2"
    first, old, second = render_loads([LOAD + a, LOAD, LOAD + b, MATERIAL + b, STAGES + a,
                                      CACHE, CACHE + a, MATERIAL + a, STAGES + b])
    assert "shader_profile" not in old
    assert first["phases"] == second["phases"] == old["phases"]
    assert first["outside_phases_ms"] == old["outside_phases_ms"]
    profile = first["shader_profile"]
    assert profile["load_id"] == 2**64 - 1 and profile["missing"] == []
    assert profile["stages"]["line"] == 5 and profile["stages"]["compile_ms"] == 2.5
    assert profile["load"]["slowest_slot"] == 6 and profile["load"]["line"] == 8
    assert profile["cache"]["package_hits"] == 1
    assert second["shader_profile"]["missing"] == ["cache"]
    assert "cache" not in second["shader_profile"]


def test_profile_ids_are_local_to_each_input_log(tmp_path, capsys):
    logs = [tmp_path / name for name in ("a.log", "b.log")]
    for log in logs:
        log.write_text(LOAD + " load_id=1")
    main(["--render-loads", *map(str, logs)])
    rows = json.loads(capsys.readouterr().out)
    assert [row["shader_profile"]["missing"] for row in rows] == [["load", "stages", "cache"]] * 2


@pytest.mark.parametrize("bad", [
    LOAD + " load_id=1", LOAD + " load_id=0", LOAD + " load_id=18446744073709551616",
    STAGES + " load_id=2", STAGES + " load_id=1", CACHE.replace("package_hits=1", "package_hits=0") + " load_id=1",
    MATERIAL.replace("slowest_slot=6", "slowest_slot=7") + " load_id=1",
    MATERIAL.replace("material_calls=2", "material_calls=0") + " load_id=1",
    MATERIAL.replace("4.000", "nan") + " load_id=1",
    CACHE.replace("validate_calls=4", "validate_calls=-1") + " load_id=1",
    CACHE.split(" validate_ms")[0] + " load_id=1",
])
def test_invalid_or_ambiguous_shader_records_report_the_source_line(bad):
    with pytest.raises(ValueError, match="line 3"):
        render_loads([LOAD + " load_id=1", STAGES + " load_id=1", bad])


def test_loads_stay_separate_and_crc_stays_inside_shaders(tmp_path, capsys):
    a, b = tmp_path / "a.log", tmp_path / "b.log"
    travel = "[travel] pid=4 seq=7 qpc=100 freq=1000 mode=server role=client epoch=1 event=request reason=test"
    a.write_bytes(b"\xff\n" + "\n".join((LOAD, travel, "[DX12-shader-stages] compile_calls=20", LOAD)).encode())
    b.write_text(LOAD.replace("shader_slots=7", "shader_slots=9"), encoding="utf-8-sig")
    main(["--render-loads", str(a), str(b)])
    rows = json.loads(capsys.readouterr().out)
    assert [(r["source"], r["line"], r["shader_slots"]) for r in rows] == [
        (str(a), 2, 7), (str(a), 5, 7), (str(b), 1, 9)]
    row = rows[0]
    assert "seq" not in row and "epoch" not in row and "compile_calls" not in row
    assert row["render_ms"] == 10 and row["outside_phases_ms"] == 1.125
    assert [p["phase"] for p in row["phases"]] == [
        "shaders", "geometry", "visuals", "details", "sectors_to_lights"]
    assert row["phases"][0] == dict(phase="shaders", ms=6, render_pct=60)
    assert row["shader_thread_crc_calls"] == 3 and row["shader_thread_crc_ms"] == 1.5
    assert row["crc_pct_of_shaders"] == 25 and row["shaders_minus_recorded_crc_ms"] == 4.5
    main([str(a)])
    trip, = json.loads(capsys.readouterr().out)
    assert trip["seq"] == 7 and trip["shader_table_ms"] is None


def test_zero_and_print_rounding(tmp_path, capsys):
    log = tmp_path / "game.log"
    log.write_text(ZERO + "\n" + LOAD.replace("10.000", "8.873"), encoding="utf-8")
    main(["--render-loads", str(log)])
    empty, rounded = json.loads(capsys.readouterr().out)
    assert empty["crc_pct_of_shaders"] is None
    assert all(p["ms"] == 0 and p["render_pct"] is None for p in empty["phases"])
    assert rounded["outside_phases_ms"] == 0 and rounded["rounding_overlap_ms"] == .002


@pytest.mark.parametrize("phase", ["shaders", "geometry", "visuals", "details", "sectors_to_lights"])
@pytest.mark.parametrize("total,part", [("0.001", "0.002"), ("0.000", "0.001")])
def test_rounding_cannot_extend_a_single_phase(tmp_path, capsys, phase, total, part):
    log = tmp_path / "game.log"
    row = ZERO.replace("render_ms=0.000", f"render_ms={total}")
    log.write_text(row.replace(f"{phase}_ms=0.000", f"{phase}_ms={part}"))
    with pytest.raises(SystemExit):
        main(["--render-loads", str(log)])
    out, err = capsys.readouterr()
    assert not out and "line 1" in err and phase in err


def test_nested_crc_and_shader_can_equal_their_parent(tmp_path, capsys):
    log = tmp_path / "game.log"
    row = ZERO.replace("render_ms=0.000", "render_ms=0.001").replace("shaders_ms=0.000", "shaders_ms=0.001")
    row = row.replace("calls=0", "calls=1").replace("crc_ms=0.000", "crc_ms=0.001")
    log.write_text(row)
    main(["--render-loads", str(log)])
    report, = json.loads(capsys.readouterr().out)
    assert report["phases"][0]["render_pct"] == report["crc_pct_of_shaders"] == 100
    log.write_text(row.replace("crc_ms=0.001", "crc_ms=0.002"))
    with pytest.raises(SystemExit):
        main(["--render-loads", str(log)])
    assert "inconsistent shader-thread CRC duration" in capsys.readouterr().err


@pytest.mark.parametrize("bad", [
    LOAD.split(" details_ms")[0], LOAD + " shaders_ms=1.000", LOAD.replace("10.000", "8.871"),
    LOAD.replace("1.500", "6.001"), LOAD.replace("calls=3", "calls=0"),
    LOAD.replace("0.250", "-0.250"), LOAD.replace("0.125", "NaN"),
    LOAD.replace("0.125", "0.12"), LOAD.replace("fast=1", "fast=2"),
])
def test_bad_renderer_row_rejects_entire_report(tmp_path, capsys, bad):
    path = tmp_path / "game.log"
    path.write_text(LOAD + "\n" + bad)
    with pytest.raises(SystemExit):
        main(["--render-loads", str(path)])
    out, err = capsys.readouterr()
    assert not out and "line 2" in err


def test_renderer_mode_requires_records_and_rejects_attempt_observations(tmp_path, capsys):
    path = tmp_path / "game.log"
    path.write_text("[DX12-shader-cache] generated_hits=1")
    with pytest.raises(SystemExit):
        main(["--render-loads", str(path)])
    assert "no DX12 load records" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["--render-loads", "--observations", "unused.csv", str(path)])
    assert "not allowed with argument" in capsys.readouterr().err


def test_optional_intervals_belong_only_to_their_load():
    extra = " before_shaders_ms=0.500 shaders_to_geometry_ms=0.625"
    skipped = " before_shaders_ms=0.000 shaders_to_geometry_ms=-1.000"
    full, old, partial = render_loads([LOAD + extra, LOAD, ZERO + skipped])
    assert full["outside_phases_ms"] == 0
    assert old["outside_phases_ms"] == 1.125
    assert {p["phase"] for p in full["phases"]} - {p["phase"] for p in old["phases"]} == {
        "before_shaders", "shaders_to_geometry"}
    assert [p["phase"] for p in partial["phases"]][-1] == "before_shaders"


@pytest.mark.parametrize("extra", [
    "before_shaders_ms=0.000", "shaders_to_geometry_ms=0.000",
    "before_shaders_ms=-1.000 shaders_to_geometry_ms=0.000",
    "before_shaders_ms=0.000 shaders_to_geometry_ms=-1.000",
    "before_shaders_ms=0.000 shaders_to_geometry_ms=-0.001",
    "before_shaders_ms=0.000 shaders_to_geometry_ms=1.130",
])
def test_invalid_intervals(extra):
    with pytest.raises(ValueError, match="line 1"):
        render_loads([LOAD + " " + extra])


def test_seven_positive_intervals_allow_four_microseconds_rounding():
    row, = render_loads([LOAD + " before_shaders_ms=0.500 shaders_to_geometry_ms=0.629"])
    assert row["rounding_overlap_ms"] == 0.004

PAIRS = "[DX12-material-pairs] unique_pairs=1 repeated_pairs=1 repeated_ms=4.125"
UNAVAILABLE = "[DX12-material-pairs] pairs_unavailable=allocation"
ID = " load_id=1"


def test_material_pairs_attach_by_id_on_both_sides_of_shader_load():
    b = " load_id=2"
    first, second, old = render_loads([LOAD + ID, LOAD + b, MATERIAL + b, PAIRS + ID, LOAD,
                                       UNAVAILABLE + b, MATERIAL + ID])
    profile = first["shader_profile"]
    assert profile["material_pairs"] == dict(line=4, unique_pairs=1, repeated_pairs=1, repeated_ms=4.125)
    assert second["shader_profile"]["material_pairs"] == dict(line=6, pairs_unavailable="allocation")
    assert "shader_profile" not in old
    assert profile["missing"] == ["stages", "cache"]
    assert "material_pairs" not in render_loads([LOAD + ID])[0]["shader_profile"]


@pytest.mark.parametrize("record", [
    PAIRS, PAIRS + " load_id=2", PAIRS + " load_id=0",
    PAIRS.replace("unique_pairs=1", "unique_pairs=4294967296") + ID,
    PAIRS.replace("repeated_pairs=1", "repeated_pairs=-1") + ID,
    PAIRS.replace("unique_pairs=1", "unique_pairs=0") + ID,
    PAIRS.replace("unique_pairs=1", "unique_pairs=7") + ID,
    PAIRS.replace("repeated_pairs=1", "repeated_pairs=0") + ID,
    PAIRS.replace("4.125", "NaN") + ID,
    PAIRS.replace("4.125", "18446744073709551.616") + ID,
    PAIRS.replace("4.125", "6.001") + ID,
    UNAVAILABLE.replace("allocation", "unknown") + ID,
    UNAVAILABLE + " unique_pairs=1" + ID,
    PAIRS + " pairs_unavailable=allocation" + ID,
])
def test_material_pairs_invalid_without_shader_details(record):
    with pytest.raises(ValueError, match="line 2"):
        render_loads([LOAD + ID, record])


@pytest.mark.parametrize("bad", [
    PAIRS.replace("unique_pairs=1", "unique_pairs=2"),
    PAIRS.replace("4.125", "5.901"),
])
def test_material_pairs_must_fit_shader_details_in_either_order(bad):
    for first, last in ((bad, MATERIAL), (MATERIAL, bad)):
        with pytest.raises(ValueError, match="line 3"):
            render_loads([LOAD + ID, first + ID, last + ID])


def test_material_pairs_reject_duplicate_and_missing_parent():
    with pytest.raises(ValueError, match="line 3"):
        render_loads([LOAD + ID, PAIRS + ID, UNAVAILABLE + ID])
    with pytest.raises(ValueError, match="line 1"):
        render_loads([PAIRS + ID, LOAD + ID])
    row, = render_loads([ZERO + ID, "[DX12-material-pairs] unique_pairs=0 repeated_pairs=0 repeated_ms=0.000" + ID])
    assert row["shader_profile"]["material_pairs"] == dict(line=2, unique_pairs=0, repeated_pairs=0, repeated_ms=0)
