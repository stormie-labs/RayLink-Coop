"""The swap chain's size goes through choose_video_mode, and the saved vid_mode is never written there
(engine/src/Layers/xrRenderDX10/dx10HW.cpp CHW::selectResolution and screen_video_mode).

A fullscreen vid_mode the output does not have takes the output's desktop for the session and says so in one line; the
player's vid_mode stays as the player set it (stock executed `vid_mode <first listed>` and saved 800x600 over it). The native
tests (tests/test_video_mode_rules.cpp) prove the rule; this reads the two functions (comments cut out) and proves the wiring.
"""
import re

from native_slice import ROOT, TOKENS, definition

RENDER = ROOT / "engine/src/Layers/xrRenderDX10"


def body(signature: str) -> str:
    text = definition(RENDER, signature)
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), text)


def test_select_resolution_takes_the_size_from_the_rule_and_writes_no_setting():
    select = body("void CHW::selectResolution(")
    assert "Console->Execute" not in select, "selectResolution must not run a console command (it saved over vid_mode)"
    assert "screen_video_mode(m_pOutput)" in select
    # the only write of the saved size is stock's fill of an empty one
    writes = re.findall(r"psCurrentVidMode\[[01]\]\s*=(?!=)", select)
    assert writes == [], f"selectResolution assigns psCurrentVidMode: {writes}"


def test_screen_video_mode_asks_the_rule_and_says_the_fallback_once():
    screen = body("static coop::device::video_mode screen_video_mode(")
    assert re.search(r"coop::device::choose_video_mode\(\s*static_cast<int>\(g_screenmode\)", screen)
    assert "DesktopCoordinates" in screen, "the desktop is the output's own"
    assert re.search(r"psCurrentVidMode\[[01]\]\s*=(?!=)", screen) is None, "the saved vid_mode is never written"
    assert '"! [render] vid_mode %ux%u not supported, using the desktop mode %ux%u"' in screen
    assert screen.count("Msg(") == 1
