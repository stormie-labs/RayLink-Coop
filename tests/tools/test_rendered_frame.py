from pathlib import Path
import re

from native_slice import definition


def test_rendered_frame_counts_only_completed_main_passes():
    src = Path(__file__).resolve().parents[2] / "engine/src"
    device = (src / "xrEngine/device.cpp").read_bytes().decode("latin1")
    lua = (src / "xrGame/script_render_device_script.cpp").read_bytes().decode("latin1")
    active = definition(device, "if (b_is_Active && Begin())")
    # The output timer ends before the counter advances, both inside the successful pass.
    assert re.search(r"\{\s*RL_FRAME_SPAN\(Output\);\s*End\(\);\s*}\s*"
                     r"g_rendered_frames\.completed\(\);\s*}\Z", active)
    assert device.count("g_rendered_frames.completed()") == 1
    tick = definition(device, "void CRenderDevice::FrameMove()")
    dispatch = tick.index("Device.seqFrame.Process(rp_Frame);")
    assert tick.index("g_rendered_frames.begin_tick();") < dispatch
    assert tick.index("dwTimeContinual =") < dispatch
    assert '.property("rendered_frame", &CRenderDevice::RenderedFrame)' in lua
    assert '.def_readonly("frame", &CRenderDevice::dwFrame)' in lua
