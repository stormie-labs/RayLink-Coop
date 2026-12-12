"""The scope's frame reads the player's weapon only once the level is ready (engine/src/xrGame/coop/coop_pip.cpp).

coop::pip::frame runs from the network pump at the top of CGamePersistent::OnFrame, before the stock frame's own
"level ready" return: while a new game loads, the actor object can exist without its conditions and inventory, and a read
of them crashed the start of every game. This reads the code (comments cut out) and proves the ready check comes first.
"""
from native_slice import ROOT, TOKENS, definition

PIP = ROOT / "engine/src/xrGame/coop/coop_pip.cpp"


def test_the_weapon_is_read_only_on_a_ready_level():
    body = TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(),
                      definition(PIP, "CWeapon* weapon_in_hands("))
    ready = body.find("bReady")
    assert ready >= 0, "no ready check of the level before the actor is read"
    for read in ("g_Alive()", "inventory()", "CurrentEntity()"):
        at = body.find(read)
        assert at > ready, f"{read} is read before the level is ready"
