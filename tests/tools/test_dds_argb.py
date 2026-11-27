"""Golden DDS bytes and portable input checks for the asset tools."""
import base64
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
RGBA = bytes.fromhex("01 02 03 00 05 06 07 7f")
DDS_2X1_HEADER = bytes.fromhex(
    "444453207c0000000f1000000100000002000000080000000000000001000000"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000200000004100000000000000200000000000ff00"
    "00ff0000ff000000000000ff0010000000000000000000000000000000000000"
)


def python_tool(name, *args, cwd=None, input_bytes=None):
    return subprocess.run(
        [sys.executable, "-I", str(TOOLS / name), *args],
        cwd=cwd, input=input_bytes, capture_output=True, check=False,
    )


@pytest.mark.parametrize(("option", "bgra"), [
    ([], bytes.fromhex("03 02 01 00 07 06 05 7f")),
    (["--clear-transparent-rgb"], bytes.fromhex("00 00 00 00 07 06 05 7f")),
])
def test_dds_cli_golden(tmp_path, option, bgra):
    result = python_tool("dds_argb.py", "2", "1", *option, cwd=tmp_path, input_bytes=RGBA)
    assert result.returncode == 0, result.stderr
    assert result.stdout == DDS_2X1_HEADER + bgra


@pytest.mark.parametrize(("width", "height", "rgba", "diagnostic"), [
    ("0", "1", RGBA, b"dimensions"),
    ("1", "-1", RGBA, b"dimensions"),
    (str(2**30), "1", b"", b"pitch"),
    ("2", "1", RGBA[:-1], b"8 RGBA bytes"),
    ("2", "1", RGBA + b"\0", b"8 RGBA bytes"),
])
def test_dds_cli_refuses_invalid_input(tmp_path, width, height, rgba, diagnostic):
    result = python_tool("dds_argb.py", width, height, cwd=tmp_path, input_bytes=rgba)
    assert result.returncode != 0
    assert diagnostic in result.stderr
    assert result.stdout == b""


def test_tracked_dds_round_trip():
    from dds_argb import encode_dds_argb

    textures = ROOT / "gamedata" / "textures" / "ui"
    icons = [
        textures / "coop" / f"ui_coop_{name}.dds"
        for name in ("allies", "glare", "hud", "hud3", "menu", "revive")
    ]
    fonts = sorted(textures.glob("ui_font_*.dds"))
    assert fonts
    for path in icons + fonts:
        data = path.read_bytes()
        height, width = struct.unpack_from("<2I", data, 12)
        rgba = bytearray(data[128:])
        rgba[0::4], rgba[2::4] = rgba[2::4], rgba[0::4]
        assert encode_dds_argb(width, height, rgba, clear_transparent_rgb=path.stem == "ui_coop_hud3") == data, path


@pytest.fixture
def atlas_workspace(tmp_path):
    tools = tmp_path / "tool checkout" / "tools"
    tools.mkdir(parents=True)
    for generator in TOOLS.glob("make_*atlas.mjs"):
        shutil.copyfile(generator, tools / generator.name)
    for helper in TOOLS.glob("dds_argb.*"):
        shutil.copyfile(helper, tools / helper.name)
    caller = tmp_path / "operator cwd"
    caller.mkdir()
    return tools, caller


@pytest.fixture
def atlas_inputs(atlas_workspace):
    _, caller = atlas_workspace
    deps = caller / "launcher workspace"
    playwright = deps / "node_modules" / "playwright-core"
    playwright.mkdir(parents=True)
    (deps / "package.json").write_text("{}", encoding="ascii")
    (playwright / "index.js").write_text(
        """
const icon = Buffer.from([1, 2, 3, 0, 5, 6, 7, 127]);
function pixels(width, height) {
  const rgba = Buffer.alloc(width * height * 4);
  icon.copy(rgba);
  return rgba.toString('base64');
}
function render(_, args) {
  if (args.svgs) {
    if (args.svgs[0].id !== 'coop_h3_map_arrow') throw new Error('Expected sorted icon inputs');
    return { rgba: pixels(args.W, args.H), rects: [{ id: args.svgs[0].id, x: 0, y: 0, w: 32, h: 32 }], png: 'cG5n' };
  }
  if (args.sources) {
    if (!args.sources.map_arrow) throw new Error('Expected icon inputs');
    return { rgba: pixels(args.atlasSize, args.atlasSize), atlas: 'data:image/png;base64,cG5n', sheet: 'data:image/png;base64,c2hlZXQ=' };
  }
  if (args.files[0].b64 !== 'Zm9udA==') throw new Error('Expected the font from the supplied workspace');
  return { W: 2, H: 1, alpha: 'AH8=', missing: [], cells: [], atlasPng: 'cG5n', samplePng: 'c2FtcGxl' };
}
exports.chromium = { launch: async () => ({
  newPage: async () => ({ setContent() {}, evaluate: render, close() {} }),
  close() {},
}) };
""".lstrip(), encoding="ascii",
    )
    icons = caller / "svg icons"
    icons.mkdir()
    for name in ("map_arrow", "map_arrow_dead", "map_badge_down", "map_pointer"):
        (icons / f"{name}.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="ascii")
    return deps, icons


def node_tool(atlas_workspace, name, *args):
    tools, cwd = atlas_workspace
    return subprocess.run(
        ["node", str(tools / f"make_{name}_atlas.mjs"), *args],
        cwd=cwd, capture_output=True, check=False,
    )


@pytest.mark.parametrize(("name", "payload"), [
    ("hud3", bytes.fromhex("00 00 00 00 07 06 05 7f")),
    ("allies", bytes.fromhex("03 02 01 00 07 06 05 7f")),
])
def test_icon_atlas_from_other_cwd(atlas_workspace, atlas_inputs, name, payload):
    _, cwd = atlas_workspace
    deps, icons = atlas_inputs
    output = cwd / "output assets"
    preview_dir = cwd / "preview files"
    preview_dir.mkdir()
    preview = preview_dir / "hud atlas.png" if name == "hud3" else preview_dir
    result = node_tool(atlas_workspace, name, "--deps-root", deps.name, "--icons", icons.name,
                       "--gamedata", output.name, "--preview", str(preview))
    assert result.returncode == 0, result.stderr
    data = (output / "textures/ui/coop" / f"ui_coop_{name}.dds").read_bytes()
    assert data[128:136] == payload
    assert (output / "configs/ui/textures_descr" / f"ui_coop_{name}.xml").is_file()
    preview_file = preview if name == "hud3" else preview / "ui_coop_allies.png"
    assert preview_file.read_bytes() == b"png"


def test_font_atlas_from_other_cwd(atlas_workspace, atlas_inputs):
    tools, cwd = atlas_workspace
    deps, _ = atlas_inputs
    font = deps / "node_modules" / "fixture-font" / "fixture.woff2"
    font.parent.mkdir()
    font.write_bytes(b"font")
    spec = tools.parent / "font spec.json"
    spec.write_text(
        '{"heights":[1080],"fonts":[{"name":"fixture","weight":400,"size":20,'
        '"files":[{"path":"node_modules/fixture-font/fixture.woff2"}]}]}',
        encoding="ascii",
    )
    out, preview = cwd / "font output", cwd / "font preview"
    result = node_tool(atlas_workspace, "font", "--deps-root", deps.name, "--spec", spec.name,
                       "--out", str(out), "--preview", str(preview))
    assert result.returncode == 0, result.stderr
    assert (out / "fixture_h1080.dds").read_bytes() == DDS_2X1_HEADER + bytes.fromhex("ff ff ff 00 ff ff ff 7f")
    assert (preview / "fixture_h1080_sample.png").read_bytes() == b"sample"


@pytest.mark.parametrize("name", ["hud3", "allies", "font"])
def test_atlas_requires_explicit_deps_root(atlas_workspace, name):
    result = node_tool(atlas_workspace, name, "--icons", "missing icons") if name != "font" else node_tool(
        atlas_workspace, name,
    )
    assert result.returncode != 0
    assert b"--deps-root" in result.stderr


@pytest.mark.parametrize("name", ["hud3", "allies"])
def test_icon_atlas_refuses_missing_icons(atlas_workspace, atlas_inputs, name):
    deps, _ = atlas_inputs
    omitted = node_tool(atlas_workspace, name, "--deps-root", deps.name)
    assert omitted.returncode != 0
    assert b"--icons" in omitted.stderr
    missing = node_tool(atlas_workspace, name, "--deps-root", deps.name, "--icons", "missing svg icons")
    assert missing.returncode != 0
    assert b"missing svg icons" in missing.stderr


@pytest.fixture
def stock_overlays(tmp_path):
    stock = tmp_path / "stock scripts"
    expected = {}
    for overlay in sorted((ROOT / "gamedata/configs/scripts").glob("*/mod_*_coop_scorcher.ltx")):
        source_name = overlay.stem.removeprefix("mod_").removesuffix("_coop_scorcher") + ".ltx"
        source = stock / overlay.parent.name / source_name
        source.parent.mkdir(parents=True, exist_ok=True)
        original = overlay.read_bytes().replace(b"\r\n", b"\n")
        expected[Path(overlay.parent.name) / overlay.name] = original.replace(
            b"gamedata\\scripts\\coop_scorcher.script", b"gamedata\\scripts\\coop_srv_scorcher.script", 1,
        )
        antenna = re.findall(rb"^!\[(sr_psy_antenna@[^\]]+)\]", original, re.MULTILINE)
        if antenna:
            dead = b"sr_idle@nil" if source_name.startswith("bun_") else b"nil"
            text = b"".join(b"[" + name + b"]\non_info2 = {+bar_deactivate_radar_done} " + dead + b"\n"
                            for name in antenna)
        elif source_name.startswith("rad_antenna"):
            text = b"[sr_idle@nil]\n[sr_idle@check_switch]\n"
        elif source_name.startswith("rad_sound"):
            text = b"[sr_idle@off]\non_game_timer2 = 100 | nil\n"
        else:
            text = b"[sr_idle@off]\non_signal = sound_end | sr_idle@nil\n"
        source.write_bytes(text)
    assert len(expected) == 21
    return stock, expected


def test_scorcher_overlays_from_other_cwd(tmp_path, stock_overlays):
    stock, expected = stock_overlays
    result = python_tool("gen_scorcher_overlays.py", "--stock-scripts", stock.name,
                         "--gamedata", "generated assets", cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    scripts = tmp_path / "generated assets/configs/scripts"
    assert {file.relative_to(scripts): file.read_bytes() for file in scripts.glob("*/*.ltx")} == expected


def test_scorcher_refuses_missing_input(tmp_path, stock_overlays):
    stock, _ = stock_overlays
    output = tmp_path / "generated assets"
    missing = stock / "bunker" / "bunker_primary_switcher.ltx"
    missing.unlink()
    result = python_tool("gen_scorcher_overlays.py", "--stock-scripts", stock.name,
                         "--gamedata", output.name, cwd=tmp_path)
    assert result.returncode != 0
    assert missing.name.encode("ascii") in result.stderr
    assert not output.exists()
