"""DX12 texture uploads and render-path regressions without starting the game."""

import struct
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, definition


LAYERS = ROOT / "engine/src/Layers"
DDS = LAYERS / "xrRenderDX12"


def test_level_read_ahead_checks_budget_before_opening_archive_members():
    source = ROOT / "engine/src/xrCore/level_preload.cpp"
    worker = definition(source, "void run(std::string level, u64 budget)")
    start = definition(source, "void start(LPCSTR level)")

    assert "budget_mb <= 0" in start
    assert "std::thread(run, std::string(level), budget)" in start
    budget_check = definition(worker, "if (u64(file.size) > budget - total)")
    assert "continue;" in budget_check
    assert worker.index(budget_check) < worker.index("FS.r_open(full)")
    assert worker.index("u64(length) <= budget - total") < worker.index("xr_malloc(size)")


def test_r4_background_compile_writes_the_cache_format_used_by_the_game():
    renderer = LAYERS / "xrRenderPC_R4/r4.cpp"
    writer = definition(renderer, "static bool write_r4_shader_cache(")
    compiler = definition(renderer, "HRESULT CRender::shader_compile(")
    warmup = definition(renderer, "static void run(xr_string root, xr_string variant)")
    ahead = definition(compiler, "if (shader_precompile::t_ahead)")

    assert writer.index("file->w_u32(*source_crc)") < writer.index("file->w_u32(crc32(") < writer.index("file->w(")
    assert "!useGeneratedShaderCache" in ahead
    assert "write_r4_shader_cache(file_name, code, &source_crc)" in ahead
    assert "write_r4_shader_cache(file_name, pShaderBuf, useGeneratedShaderCache ? &source_crc : nullptr)" in compiler
    assert "header_size = 2 * sizeof(u32)" in warmup
    assert "memcpy(&bytecode_crc, buf.data() + sizeof(u32)" in warmup
    assert "bytecode_crc != crc32(code, len)" in warmup


@pytest.fixture(scope="module")
def dx12_upload_runner(module_work):
    source = (DDS / "dx12DDS.cpp").read_text(encoding="utf-8")
    loader = source[source.index("namespace dds12"):source.index("\nnamespace\n{\n// Not taken from windowscodecs")]
    (module_work / "dds_load.inc").write_text(loader + "\n}", encoding="utf-8")
    validator = definition(DDS / "dx12Device.cpp", "static bool FitsInitialTextureData")
    (module_work / "validate_upload.inc").write_text(validator, encoding="utf-8")
    squish = ROOT / "engine/src/3rd party/NVTT/src/nvtt/squish"
    # This experimental compressor is unused by Squish's public API and has an unresolved writer.
    sources = [Path(__file__).with_name("fixtures") / "dx12_upload.cpp"]
    sources.extend(path for path in sorted(squish.glob("*.cpp")) if path.name != "singlechannelfit.cpp")
    return build(module_work, "cl /nologo /std:c++17 /EHsc /O2 /utf-8", sources, module_work / "dx12_upload.exe",
                 [module_work, DDS, squish], [Path("d3d12.lib"), Path("dxgi.lib")])


def test_2d_upload_ignores_slice_pitch(dx12_upload_runner):
    subprocess.run([dx12_upload_runner], check=True, timeout=20)


def test_odd_dxt_dimensions_decode_without_resizing(dx12_upload_runner, tmp_path):
    header = bytearray(128)
    struct.pack_into("<4s7I", header, 0, b"DDS ", 124, 0x81007, 51, 64, 3328, 0, 1)
    struct.pack_into("<II4s", header, 76, 32, 4, b"DXT5")
    struct.pack_into("<I", header, 108, 0x1000)
    transparent = bytes(8) + bytes.fromhex("00 f8 00 00 00 00 00 00")
    red = bytes.fromhex("ff 00 00 00 00 00 00 00") + transparent[8:]
    path = tmp_path / "partial_blocks.dds"
    path.write_bytes(header + (transparent + red * 15) * 13)
    subprocess.run([dx12_upload_runner, path], check=True, timeout=20)


def test_pda_ui_draws_in_its_screen_texture_and_restores_scene_target():
    renderer = LAYERS / "xrRenderPC_R4/r4_R_render.cpp"
    begin = definition(renderer, "bool CRender::BeginPdaUI()")
    end = definition(renderer, "void CRender::EndPdaUI()")
    render = definition(ROOT / "engine/src/xrGame/Level.cpp", "void CLevel::OnRender()")
    assert "TargetMain->rt_ui_pda" in begin
    assert "IsSVPFrame()" in begin
    assert "u_setrt(pda, nullptr, nullptr, nullptr)" in begin
    assert "ClearRenderTargetView(pda->pRT" in begin
    assert "HW.pBaseRT" in end and "HW.pBaseZB" in end
    order = ("Render->BeginPdaUI()", "pda->Draw()", "Render->EndPdaUI()", "inherited::OnRender()")
    offsets = [render.index(call) for call in order]
    assert offsets == sorted(offsets)


def test_pda_capture_uses_main_target():
    source = (LAYERS / "xrRenderPC_R4/r4_R_render.cpp").read_text(encoding="utf-8")
    capture = source.split("void CRender::RenderToTarget", 1)[1]
    assert "RT = &TargetMain->rt_ui_pda;" in capture


def test_tree_draw_checks_exact_geometry_within_hash_run():
    source = (LAYERS / "xrRender/r__dsgraph_render.cpp").read_text(encoding="utf-8")
    draw = source.split("The packet's pass", 1)[1]
    assert "same_instance_geometry" in draw


def test_framegen_provider_change_recreates_swap_chain():
    source = (LAYERS / "xrRenderDX10/dx10HW.cpp").read_text(encoding="utf-8")
    reset = source.split("void CHW::Reset(HWND hwnd)", 1)[1]
    assert "m_FrameGenChainMode != framegen::swap_chain_mode()" in reset
