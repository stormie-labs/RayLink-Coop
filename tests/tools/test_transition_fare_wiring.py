"""The fare of a group's level change is a step of the move on the decider (engine sources read as text; no build). The rules
themselves are tested natively: the board and the vote in tests/test_transition_wait.cpp, the decider's steps in the slice
tests/test_item_state_send.cpp (group_fares), the player's machine in tests/lua/test_transition_fare.lua.

  Coop (the host decides the group's move):
    - the player prices an offer, the host owns the quote facts, consent checks and debit;
    - Decided -> Going goes through one place, host_commit: the destination is captured, every fare of the roster is taken
      (the fare, or all he has left; a change the book refuses undoes them all), and only then Going is sent; both ways to
      Going (after the inventory scans, at once) use it;
    - a traveller who leaves the session or joins again voids his ticket through host_traveller_gone, which cancels a decided
      attempt that still waits for its fares;
    - an exit the level's scripts switched off is no exit for any lookup (exit_here, level_changer_of_goal: exit_usable).
  Server (the world server decides one player's LevelMove): no board, no fare; a TransitionVote is ignored there.

  COOP_ENGINE_SRC=<dir>  read engine/src from this copy instead (mutation checks)
"""
import os
from pathlib import Path

from native_slice import ROOT, definition

SRC = Path(os.environ.get("COOP_ENGINE_SRC") or ROOT / "engine" / "src")
COOP = SRC / "xrGame" / "coop"
TRANSITION = COOP / "coop_join_transition.cpp"


def source(path):
    # Comments in GSC files are cp1251; latin-1 reads any byte. No '\r' (a checkout may have CRLF).
    return path.read_bytes().decode("latin-1").replace("\r", "")


def fn(path, signature):
    text = source(path)
    assert signature in text, f"{signature} not in {path}"
    return definition(text, signature)


def order(body, *parts):
    at = [body.find(part) for part in parts]
    assert all(i >= 0 for i in at), dict(zip(parts, at))
    assert at == sorted(at), dict(zip(parts, at))


def test_going_follows_the_fares_in_one_place():
    commit = fn(TRANSITION, "void host_commit(u64 now)")
    order(commit, "host_prepare_destination(", "host_take_fares()", "travel::board_go(", "State::Going", "host_board_send(")
    step = fn(TRANSITION, "void host_board_step(u64 now)")
    # nothing else publishes Going or captures the destination
    assert "State::Going" not in step and "host_prepare_destination(" not in step and "travel::board_go(" not in step
    assert step.count("host_commit(now)") == 2  # after the scans and at once
    order(step, "host_roster_matches()", "if (g_board.roster_left)", "host_movers_ready(now)", "host_commit(now)")


def test_fares_are_taken_from_the_deciders_book_or_all_he_has():
    take = fn(COOP / "coop_join_transition_load.cpp", "bool host_take_fares()")
    assert "money::host_charge_fares(" in take and "give_money" not in take
    charge = fn(COOP / "coop_money.cpp", "bool host_charge_fares(")
    order(charge, "read_balance(", "std::min(row.fare, balance)", "write_balance(", "host_return_fares(")
    assert "host_adjust(" not in charge
    watch = fn(COOP / "coop_join_transition_load.cpp", "void host_load_watch(")
    order(watch, "reload_overdue(", "host_return_fares(", "transition_world_replaced(")


def test_the_decider_checks_the_quote_without_running_the_players_formula():
    vote = fn(TRANSITION, "void host_on_transition_vote(PeerId from, Reader& r)")
    order(vote, "board.matches(from", "board.accepts(from", "money::host_can_pay(from", "transition::apply_vote(")
    assert "host_price_yes" not in source(TRANSITION)
    tariff = source(ROOT / "gamedata/scripts/coop_transition_fare.script")
    assert "with_identity" not in tariff and "fft.cost_to_travel(" in tariff
    assert "host_route_matches(v.route, v.changer)" in vote
    route = fn(TRANSITION, "bool host_route_matches(")
    order(route, "restrictor_here(", "exit_here(", '"coop_transition_route", "resolve"', "exit_at_drop(drop) == goal")


def test_a_traveller_who_leaves_cancels_a_decided_attempt():
    gone = fn(TRANSITION, "void host_traveller_gone(PeerId peer)")
    assert "g_board.scans.erase(peer)" in gone and "roster_left = true" in gone
    join = COOP / "coop_join.cpp"
    for signature in ("void on_peer_left(PeerId id)", "bool host_rejoin_peer(PeerId peer, const char* why)"):
        body = fn(join, signature)
        assert "host_traveller_gone(" in body, signature
        assert "g_board.scans.erase(" not in body, signature


def test_a_switched_off_exit_is_no_exit_for_any_lookup():
    record = fn(TRANSITION, "CSE_ALifeLevelChanger* exit_record(u16 id, transition::ExitFacts& f)")
    assert "IsLevelChangerEnabled()" in record
    for signature in ("CSE_ALifeLevelChanger* exit_here(u16 id)", "CSE_ALifeLevelChanger* level_changer_of_goal(u16 id)"):
        body = fn(TRANSITION, signature)
        assert "exit_record(id, f)" in body and "transition::exit_usable(f)" in body, signature
        assert "objects().object(" not in body, signature  # no second lookup around the rule


def test_the_world_server_takes_no_vote():
    vote = fn(TRANSITION, "void host_on_transition_vote(PeerId from, Reader& r)")
    head = vote[: vote.find("transition::VoteMsg v;")]
    assert "mode().group_travels()" in head
