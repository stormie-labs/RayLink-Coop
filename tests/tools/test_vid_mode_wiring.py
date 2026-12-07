"""The swap chain's size goes through choose_video_mode, and the saved vid_mode is never written there
(engine/src/Layers/xrRenderDX10/dx10HW.cpp CHW::selectResolution and the shared renderer device helpers).

A fullscreen vid_mode the output does not have takes the output's desktop for the session and says so in one line; the
player's vid_mode stays as the player set it (stock executed `vid_mode <first listed>` and saved 800x600 over it). The native
tests (tests/test_video_mode_rules.cpp) prove the rule; this reads the two functions (comments cut out) and proves the wiring.
"""
import re

from native_slice import ROOT, TOKENS, definition

RENDER = ROOT / "engine/src/Layers/xrRenderDX10"
DEVICE = RENDER.parent / "xrRender/coop/device_output.h"


def body(signature: str, source=RENDER) -> str:
    text = definition(source, signature)
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), text)


def saved_size_writes(source: str):
    code = TOKENS.sub(lambda m: m.group() if m.group() in ("{", "}") else " ", source)
    return re.findall(r"\bpsCurrentVidMode\s*\[\s*[01]\s*\]\s*=(?!=)", code)


def test_select_resolution_takes_the_size_from_the_rule_and_writes_no_setting():
    select = body("void CHW::selectResolution(")
    assert "Console->Execute" not in select, "selectResolution must not run a console command (it saved over vid_mode)"
    assert "screen_video_mode(m_pOutput, g_screenmode, psCurrentVidMode, vid_mode_token)" in select
    writes = saved_size_writes(select)
    assert writes == [], f"selectResolution assigns psCurrentVidMode: {writes}"


def test_saved_size_write_detection():
    for index in ("[0]", "[ 1 ]", " [\n 0\t]"):
        assert saved_size_writes(f"psCurrentVidMode{index} = width;")
        assert not saved_size_writes(f"psCurrentVidMode{index} == width")
    assert not saved_size_writes("// psCurrentVidMode[ 0 ] = width;")
    assert not saved_size_writes('"psCurrentVidMode[1] = width;"')


def test_screen_video_mode_asks_the_rule_and_says_the_fallback_once():
    screen = body("static coop::device::video_mode screen_video_mode(", DEVICE)
    assert re.search(r"coop::device::choose_video_mode\(\s*static_cast<int>\(screen_mode\)", screen)
    assert "DesktopCoordinates" in screen, "the desktop is the output's own"
    assert "const u32* saved_size" in screen
    assert "psCurrentVidMode" not in screen
    assert '"! [render] vid_mode %ux%u not supported, using the desktop mode %ux%u"' in screen
    assert screen.count("Msg(") == 1


def test_device_note_lifetime_and_focus_resize():
    create = body("void CHW::CreateDevice(")
    destroy = body("void CHW::DestroyDevice(")
    assert create.index("QueryInterface(&pDevice)") < create.index("install_device_lost_note(pDevice)")
    assert destroy.index("remove_device_lost_note()") < destroy.index("_RELEASE(HW.pDevice)")
    for event in ("OnAppActivate", "OnAppDeactivate"):
        focus = body(f"void CHW::{event}(")
        assert focus.index("BeforeResize(true)") < focus.index("SetFullscreenState") < focus.index("resize_focus_images(")
    resize = body("static void resize_focus_images(", DEVICE)
    assert "R_CHK(chain->ResizeBuffers(cd.BufferCount, cd.Width, cd.Height, cd.Format, cd.Flags))" in resize
