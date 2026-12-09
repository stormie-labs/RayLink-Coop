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
