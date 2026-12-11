"""A child that reaches a map server inside an online holder gets a server entity with it (engine/src/xrGame/coop/coop_entities.cpp).

client_on_spawn places a spawned child by its holder's state on this server. The holder's publication state (online_here: a spawn
commit still waiting for the holder's body says offline) is the wrong input: stock add_online_impl gave the holder's children their
server entities when it went online, so a child placed Offline then stays ALife-only in an online holder, and the holder's teardown
meets a listed child with no server entity (a world server's courier parcel in an NPC of a map server's level). The pure placement is
proven in test_mirror.cpp; this reads client_on_spawn (comments cut out) and proves the input.
"""
import re

from native_slice import ROOT, TOKENS, definition


def body() -> str:
    source = definition(ROOT / "engine/src/xrGame/coop/coop_entities.cpp", "void client_on_spawn(")
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), source)


def test_a_childs_placement_reads_the_holders_stock_state_here():
    code = body()
    call = re.search(r"mirror::placement\((.*?)\)\)", code, re.S)
    assert call, "client_on_spawn places no child by mirror::placement"
    args = call.group(1)
    assert "online_here(holder)" not in args, "the holder's publication state places the child"
    holder = re.search(r"const bool (\w+) = holder && holder->m_bOnline && !mode\(\)\.online_elsewhere\(holder->ID\);", code)
    assert holder and re.search(r"\b%s\b" % holder.group(1), args), "the holder's stock state here does not place the child"
