"""A player's character that a level change moves arrives where and how the rules of xrCoop/coop_arrival.h say (engine sources
read as text for travel, with the proxy save function compiled separately).
The rules themselves are tested natively: tests/test_arrival.cpp, built by tools/build_tests.cmd.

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
import subprocess
from pathlib import Path

from native_slice import ROOT, build, definition

SRC = Path(os.environ.get("COOP_ENGINE_SRC") or ROOT / "engine" / "src")
COOP = SRC / "xrGame" / "coop"


def test_face_arrival_gives_the_character_the_stock_facing():
    body = definition(COOP, "void face_arrival(u16 proxy, const Fvector& angles)\n{")
    assert "arrival::facing(" in body
    for field in ("o_Angle.set(", "o_model = f.model", "o_torso.yaw = f.torso_yaw", "o_torso.pitch = f.torso_pitch",
                  "o_torso.roll = f.torso_roll"):
        assert field in body, field


def test_coop_movers_face_the_point_of_arrival_and_carry_it_in_their_mark():
    place = definition(COOP, "void host_place_movers(const xr_vector<Mover>& movers, const Arrival& at)\n{")
    assert "face_arrival(m.proxy, at.angles);" in place
    assert "mark_arrival(m.proxy, at.position);" in place
    release = definition(COOP, "bool host_release(u32 goal)\n{")
    if "Arrival at;" in release:
        # A single-step release must send the host and the movers to the same point.
        assert "transition::is_guide(goal)" in release
        assert "level_changer_of_goal(u16(goal))" in release
        guide, exit_path = release.split("const CSE_ALifeLevelChanger* lc =", 1)
        for body, position, angles in ((guide, "g_board.guide.position", "g_board.guide.angles"),
                                       (exit_path, "lc->m_tNextPosition", "lc->m_tAngles")):
            assert f"P.w_vec3({position});" in body and f"at.position = {position};" in body
            assert f"P.w_vec3({angles});" in body and f"at.angles = {angles};" in body
        assert exit_path.index("at.angles = lc->m_tAngles;") < exit_path.index("host_place_movers(movers, at);")
        assert release.index("host_place_movers(movers, at);") < release.index("Level().Send(P,")
        return
    prepare = definition(COOP, "bool host_prepare_destination(u32 goal)\n{")
    assert "same_destination(at, g_board.destination)" in prepare
    bind = definition(COOP, "bool host_bind_destination(u32 goal)\n{")
    assert "read_destination(goal, at)" in bind and "g_board.destination = at;" in bind
    prepare = definition(COOP, "bool read_destination(u32 goal, Arrival& at)\n{")
    assert "at.angles = g_board.guide.angles;" in prepare
    assert "at.angles = lc->m_tAngles;" in prepare
    assert "const Arrival& at = g_board.destination;" in release
    assert "host_place_movers(movers, at);" in release


def test_coop_late_one_carries_the_hosts_point_in_his_mark():
    bring = definition(COOP, "void bring_proxy_to_level(CSE_ALifeHumanStalker& proxy, LPCSTR nick)\n{")
    assert "mark_arrival(proxy.ID, actor->o_Position);" in bring


def test_server_move_faces_the_point_of_arrival():
    move = definition(COOP, "void on_level_move(PeerId from, const levels::wire::LevelMoveMsg& m)\n{")
    assert "join::face_arrival(proxy->ID, to_dir);" in move
    assert "proxy->o_Angle = to_dir;" not in move  # the view is o_torso: an o_Angle alone leaves the old one


def test_client_ring_goes_around_the_marked_point():
    registered = definition(COOP, "void on_alife_registered()\n{")
    assert "arrival::anchor_of(g_join.arrival_mark, own," in registered
    assert "arrival::place(own, anchor, ground)" in registered
    loaded = definition(COOP, "void on_alife_objects_loaded(CALifeObjectRegistry& objects)\n{")
    assert "g_join.arrival_mark = g_join.arrival_check ? proxy->m_ini_string.c_str() : \"\";" in loaded


def test_proxy_save_keeps_the_owners_view(module_work):
    """The host/map server persists a player proxy. The client takes o_torso when it loads that proxy."""
    fixture = ROOT / "tests" / "tools" / "fixtures" / "arrival_view.cpp"
    cpp = module_work / "arrival_view.cpp"
    cpp.write_text(fixture.read_text(encoding="utf-8").replace(
        "@SYNC@", definition(COOP, "void sync_server_entity(CGameObject* obj)\n{")), encoding="utf-8")
    exe = build(module_work, "cl /nologo /std:c++17 /EHsc /utf-8", [cpp], module_work / "view.exe")
    subprocess.run([str(exe)], check=True, timeout=15)
