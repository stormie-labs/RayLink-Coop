"""While the scope's lens view is up, the view around the scope keeps the player's own field of view (engine/src/xrGame).

The owner: "картинка вокруг прицела не должна приближаться вообще". The stock zoom narrowed the whole screen by the optic's
factor (CActor::currentFOV) while the lens drew its own magnified view on top. With the lens up the main camera stays at
g_fov; only the lens magnifies. This reads the code (comments cut out) and proves the order.
"""
from native_slice import ROOT, TOKENS, definition

GAME = ROOT / "engine/src/xrGame"


def code(where, signature):
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), definition(where, signature))


def test_the_main_camera_keeps_its_field_of_view_while_the_lens_is_up():
    body = code(GAME / "Actor.cpp", "float CActor::currentFOV(")
    hold = body.find("coop::pip::lens_leads()")
    zoom = body.find("GetZoomFactor() * (0.75f)")
    assert hold >= 0, "the main camera does not ask whether a lens leads the zoom"
    assert hold < zoom, "the optic's zoom narrows the main camera before the lens view is asked"
    assert "return g_fov" in body[hold:zoom], "with a lens leading the main camera does not keep g_fov"


def test_lens_leads_is_the_lead_of_this_frame():
    body = code(GAME / "coop/coop_pip.cpp", "bool lens_leads(")
    assert "g_leads" in body, "lens_leads() does not answer the lead frame() keeps"
    frame = code(GAME / "coop/coop_pip.cpp", "void frame(")
    assert "g_leads = zoomed" in frame, "an optic's lens does not take the zoom while the player zooms through it"
