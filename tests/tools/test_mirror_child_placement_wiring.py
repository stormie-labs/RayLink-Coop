"""A child that reaches a map server while its holder waits for its body gets a server entity once that body is committed
(engine/src/xrGame/coop/coop_entities.cpp, coop_spawn_commit.cpp).

client_on_spawn places a spawned child by its holder's publication (online_here): while a spawn commit waits for the holder's body
the child stays offline, since an item spawned before its holder's game object has nobody to attach to. Stock add_online_impl gave
entities only to the children the holder had when it went online, so the publication of the body (both PublishOnline paths of the
spawn commit) must give the ones that came meanwhile theirs: else such a child stays ALife-only in an online holder and the holder's
teardown meets a listed child with no server entity (a world server's courier parcel in an NPC of a map server's level). The pure
placement is proven in test_mirror.cpp; this reads the code (comments cut out) and proves the wiring.
"""
import re

from native_slice import ROOT, TOKENS, definition

COOP = ROOT / "engine/src/xrGame/coop"


def code(path, signature) -> str:
    source = definition(path, signature)
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), source)


def test_a_child_is_placed_by_its_holders_publication():
    call = re.search(r"mirror::placement\((.*?)\)\)", code(COOP / "coop_entities.cpp", "void client_on_spawn("), re.S)
    assert call and "online_here(holder)" in call.group(1), "the child is not placed by its holder's publication"


def test_a_committed_body_brings_the_children_that_came_meanwhile():
    body = code(COOP / "coop_entities.cpp", "u32 children_follow_body(")
    assert "bring_child_online(child)" in body and "ID_to_entity(id)" in body
    for signature in ("void finish_squad(", "void frame()"):
        source = code(COOP / "coop_spawn_commit.cpp", signature)
        publish = re.search(r"Action::PublishOnline\)\s*\{(.*?)host_on_switch\(", source, re.S)
        assert publish and "children_follow_body(" in publish.group(1), f"{signature} publishes a body without its children"
