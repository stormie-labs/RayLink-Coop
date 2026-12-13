"""A player's character that a level change moves arrives where and how the rules of xrCoop/coop_arrival.h say (engine sources
read as text; no build). The rules themselves are tested natively: tests/test_arrival.cpp, built by tools/build_tests.cmd.

  B2044  a teleport moves only the place, and the player's actor takes its view from his character in the role swap: every
         decider that moves a character turns it to the angles of the point of arrival (join::face_arrival ->
         arrival::facing). Coop: the host's movers of a group transition (host_place_movers, the exit's or the trip's angles).
         Server: the world server's move of one player to another map server (on_level_move).
  B1001  the host marks a character it puts blind with the group's point of arrival (mark_arrival), and the client's ring goes
         around that point (arrival::anchor_of), not around the vertex the host gave him: a trip of a script takes that vertex
         on the level it leaves. Coop only: a Server move puts the character on the point itself, with no mark.

  COOP_ENGINE_SRC=<dir>  read engine/src from this copy instead (mutation checks)
"""
import os
from pathlib import Path

from native_slice import ROOT, definition

SRC = Path(os.environ.get("COOP_ENGINE_SRC") or ROOT / "engine" / "src")
COOP = SRC / "xrGame" / "coop"
SRV = COOP / "srv"


def source(path):
    # Comments in GSC files are cp1251; latin-1 reads any byte. No '\r' (a checkout may have CRLF).
    return path.read_bytes().decode("latin-1").replace("\r", "")


def fn(path, signature):
    text = source(path)
    assert signature in text, f"{signature} not in {path}"
    return definition(text, signature)


def test_face_arrival_gives_the_character_the_stock_facing():
    body = fn(COOP / "coop_join_characters.cpp", "void face_arrival(u16 proxy, const Fvector& angles)")
    assert "arrival::facing(" in body
    for field in ("o_Angle.set(", "o_model = f.model", "o_torso.yaw = f.torso_yaw", "o_torso.pitch = f.torso_pitch",
                  "o_torso.roll = f.torso_roll"):
        assert field in body, field


def test_coop_movers_face_the_point_of_arrival_and_carry_it_in_their_mark():
    place = fn(COOP / "coop_join_transition_load.cpp", "void host_place_movers(")
    assert "face_arrival(m.proxy, at.angles);" in place
    assert "mark_arrival(m.proxy, at.position);" in place
    prepare = fn(COOP / "coop_join_transition_load.cpp", "bool host_prepare_destination(u32 goal)")
    assert "same_destination(at, g_board.destination)" in prepare
    bind = fn(COOP / "coop_join_transition_load.cpp", "bool host_bind_destination(u32 goal)")
    assert "read_destination(goal, at)" in bind and "g_board.destination = at;" in bind
    prepare = fn(COOP / "coop_join_transition_load.cpp", "bool read_destination(u32 goal, Arrival& at)")
    assert "at.angles = g_board.guide.angles;" in prepare
    assert "at.angles = lc->m_tAngles;" in prepare
    release = fn(COOP / "coop_join_transition_load.cpp", "bool host_release(u32 goal)")
    assert "const Arrival& at = g_board.destination;" in release
    assert "host_place_movers(movers, at);" in release


def test_coop_late_one_carries_the_hosts_point_in_his_mark():
    bring = fn(COOP / "coop_join_characters.cpp", "void bring_proxy_to_level(")
    assert "mark_arrival(proxy.ID, actor->o_Position);" in bring


def test_server_move_faces_the_point_of_arrival():
    from native_slice import definition
    move = definition(COOP, "void on_level_move(PeerId from, const levels::wire::LevelMoveMsg& m)\n{")
    assert "join::face_arrival(proxy->ID, to_dir);" in move
    assert "proxy->o_Angle = to_dir;" not in move  # the view is o_torso: an o_Angle alone leaves the old one


def test_client_ring_goes_around_the_marked_point():
    registered = fn(COOP / "coop_join_swap.cpp", "void on_alife_registered()")
    assert "arrival::anchor_of(g_join.arrival_mark, own," in registered
    assert "arrival::place(own, anchor, ground)" in registered
    loaded = fn(COOP / "coop_join_swap.cpp", "void on_alife_objects_loaded(CALifeObjectRegistry& objects)")
    assert "g_join.arrival_mark = g_join.arrival_check ? proxy->m_ini_string.c_str() : \"\";" in loaded
