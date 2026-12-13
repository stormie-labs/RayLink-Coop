"""Travel events follow the local load screen, generation and script lock, including late releases."""
import os
import subprocess

from native_slice import ROOT, build, definition, scratch
from travel_summary import summarize


def test_travel_timing():
    src = ROOT / "engine/src"
    coop = src / "xrGame/coop"
    load = coop / "coop_join_transition_load.cpp"
    hooks = "\n".join(definition(load, "void " + name + "(") for name in (
        "set_script_input_disabled", "load_screen_input", "load_screen_off", "client_go_live",
        "observe_travel_motion", "player_load_step", "client_prepared", "client_on_load_wait", "client_on_level_move_result"))
    hooks += "\n" + definition(load, "bool client_send_move(")
    hooks += "\n" + definition(coop / "coop_join_transition.cpp", "void client_on_transition_state(")
    hooks += "\n" + definition(coop / "coop_join_swap.cpp", "void arrival_step(")
    with scratch("travel_timing") as work:
        unit = work / "travel.cpp"
        unit.write_text(PROBE.replace("@HOOKS@", hooks), encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /DNOMINMAX", [unit, src / "xrCoop/coop_wire.cpp"],
                    work / "travel.exe", [coop, src, src / "xrCoop"])
        for setting in (None, "0", "11", "1"):
            env = dict(os.environ)
            env.pop("RAYLINK_TRAVEL_TIMINGS", None)
            if setting:
                env["RAYLINK_TRAVEL_TIMINGS"] = setting
            lines = subprocess.check_output([exe], cwd=work, env=env, text=True, timeout=15).splitlines()
            if setting != "1":
                assert not lines
                continue
            motion = subprocess.check_output([exe, "motion"], cwd=work, env=env, text=True, timeout=15)
            rows = summarize(motion.splitlines())
            assert [(r["mode"], r["outcome_to_movement_edge_ms"] is not None) for r in rows] == [
                ("coop", True), ("server", True), ("server", False), ("server", False)]
            for row in rows[:2]:
                assert [e["event"] for e in row["events"]] == [
                    "request", row["outcome"], "movement_edge"]
            events = []
            for line in lines:
                tag, *fields = line.split()
                assert tag == "[travel]"
                events.append(dict(field.split("=", 1) for field in fields))
            assert len({e["pid"] for e in events}) == len({e["freq"] for e in events}) == 1
            assert int(events[0]["freq"]) > 0
            ticks = [int(e["qpc"]) for e in events]
            assert ticks == sorted(ticks) and ticks[0] > 0
            paths = {}
            for e in events:
                paths.setdefault(int(e["seq"]), []).append(e["event"])
                assert e["reason"]
            assert paths == {
                1: ["request", "fade_signal", "prepared", "accepted", "wait_begin", "input_locked", "world_up", "enter",
                    "hold_released", "live", "input_unlocked"],
                2: ["request", "refused"],
                3: ["request", "accepted", "wait_begin", "world_up", "live"],
                4: ["fade_signal", "prepared", "accepted", "wait_begin", "input_locked", "cancelled",
                    "hold_released", "input_unlocked"],
                5: ["request", "accepted", "fade_signal", "prepared", "wait_begin", "input_locked", "world_up", "enter",
                    "hold_released", "input_unlocked", "host_arrived"],
                6: ["request", "cancelled"],
                7: ["request", "refused"],
                8: ["request", "accepted", "wait_begin", "prepared", "enter", "hold_released", "input_unlocked",
                    "world_up", "live"],
                9: ["request", "fade_signal", "cancelled"],
                10: ["request", "fade_signal", "cancelled"],
                11: ["request", "fade_signal", "wait_begin", "prepared", "accepted", "world_up", "live"],
            }
            assert [(e["mode"], e["role"]) for e in events if e["event"] == "request"] == [
                ("coop", "client"), ("server", "client"), ("server", "client"), ("coop", "host"), ("coop", "host"),
                ("coop", "host"), ("server", "client"), ("coop", "client"), ("coop", "client"), ("coop", "client")]
            trips = summarize(lines)
            assert [t["seq"] for t in trips] == list(paths)
            assert [t["outcome"] for t in trips] == [
                "live", "refused", "live", "cancelled", "host_arrived", "cancelled", "refused", "live",
                "cancelled", "cancelled", "live"]
            assert trips[0]["request_to_live_ms"] >= 0 and trips[0]["observed_locked_ms"] >= 0
            assert trips[2]["observed_locked_ms"] is None
            assert trips[7]["observed_locked_ms"] is None
            assert trips[7]["request_to_live_ms"] >= 0
            assert trips[3]["request_to_outcome_ms"] is None
            assert trips[4]["request_to_live_ms"] is None and trips[4]["request_to_outcome_ms"] >= 0
            assert [[e["event"] for e in t["events"]] for t in trips] == list(paths.values())
            assert [int(e["epoch"]) for e in events if e["seq"] == "1"] == [7, 7] + [8] * 9
            assert [e["reason"] for e in events if e["event"] == "prepared"] == [
                "group", "group", "group", "join", "group"]
            for index in (0, 4):
                assert 0 <= trips[index]["prepared_to_local_ready_ms"] <= trips[index]["prepared_to_host_enter_ms"]
            assert 0 <= trips[7]["prepared_to_host_enter_ms"] <= trips[7]["prepared_to_local_ready_ms"]
            for index in (0, 4, 7):  # group client, host, same-epoch server move with early Enter
                row = trips[index]
                assert 0 <= row["prepared_to_collision_ready_ms"] <= row["prepared_to_local_ready_ms"]
                assert 0 <= row["prepared_to_geometry_files_ms"] <= row["prepared_to_local_ready_ms"]
                assert 0 <= row["prepared_to_visuals_chunk_ms"] <= row["prepared_to_local_ready_ms"]
                assert 0 < row["prepared_to_shader_table_begin_ms"] <= row["prepared_to_geometry_files_ms"]
                assert row["shader_table_ms"] > 0 and row["shader_table_end_to_geometry_files_ms"] >= 0
            assert all(t["prepared_to_geometry_files_ms"] is None
                       for i, t in enumerate(trips) if i not in (0, 4, 7))
            assert all(t["prepared_to_collision_ready_ms"] is None
                       for i, t in enumerate(trips) if i not in (0, 4, 7))
            assert trips[10]["prepared_to_local_ready_ms"] is None  # generic client_go_live without screen proof

            # Missing optional samples cannot suppress an ordinary transition event.
            fields = ("collision_ready", "geometry_files", "visuals_chunk")
            for mode in ("missing", "shader_table", *fields):
                output = subprocess.check_output([exe, mode], cwd=work, env=env, text=True, timeout=15)
                lines = output.splitlines()
                rows = summarize(lines)
                assert [[e["event"] for e in t["events"]] for t in rows] == list(paths.values())
                raw = [dict(pair.split("=", 1) for pair in line.split()[1:]) for line in lines]
                assert {r["seq"] for r in rows if r["shader_table_ms"] is not None} == (
                    {1, 5, 8} if mode == "shader_table" else set())
                assert all(r["shader_table_end_to_geometry_files_ms"] is None for r in rows)
                for field in fields:
                    expected = {1, 5, 8} if mode == field else set()
                    assert {int(e["seq"]) for e in raw if int(e[field + "_qpc"]) > 0} == expected
                    for row in rows:
                        elapsed = row["prepared_to_" + field + "_ms"]
                        if row["seq"] in expected:
                            assert 0 < elapsed <= row["prepared_to_local_ready_ms"]
                        else:
                            assert elapsed is None


PROBE = r"""
#include <windows.h>
#include <cassert>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include "xrCoop/coop_transition.h"
#include "xrCoop/coop_ui_rules.h"
#include "xrCoop/srv/coop_levels_wire.h"
using u32=unsigned;
using u64=unsigned long long;
using u16=unsigned short;
u64 logged_prepared_qpc{};
void Msg(const char* fmt,...) {
    if (strncmp(fmt,"[travel]",8)) return;
    char line[512];
    va_list args;
    va_start(args,fmt);
    const int size=vsnprintf(line,sizeof(line),fmt,args);
    va_end(args);
    assert(size>0 && size<int(sizeof(line)));
    if (strstr(line," event=prepared ")) {
        const auto* tick=strstr(line," qpc=");
        assert(tick && sscanf_s(tick," qpc=%llu",&logged_prepared_qpc)==1);
    }
    puts(line);
}
namespace coop::join {
struct Mode {
    bool group=true,host=false,player=true;
    bool group_travels() const { return group; }
    bool decides_world() const { return host; }
    bool actor_is_player() const { return player; }
    void on_world_live() {}
} answers;
Mode& mode() { return answers; }
enum class Phase { Live,LoadingWorld,ReceivingWorld };
struct Manager {
    u32 epoch=7;
    u32 self() const { return 1; }
    bool active() const { return true; }
    u32 world_epoch() const { return epoch; }
    Manager& session() { return *this; }
    u64 now_ms() { return 100; }
    Phase state=Phase::Live;
    Phase phase() { return state; }
    void set_phase(Phase p) { state=p; }
    void set_world_epoch(u32 e) { epoch=e; }
    bool is_live_client() { return state==Phase::Live; }
    template<class... T> void send(T...) {}
} manager;
Manager& mgr() { return manager; }
}
bool g_bDisableAllInput{};
namespace coop::join { extern u32 g_world_generation; }
#include "coop_travel_timing.h"
namespace CDB { class MODEL {}; }
namespace coop::join {
u32 g_world_generation=1;
struct Input { int calls{}; void DeactivateSoft() { ++calls; } } input,*pInput=&input;
struct {
    transition::SeatHold move_hold;
    levels::wire::LevelMoveMsg held_move;
    bool move_held{};
    ui_rules::LoadScreenInput screen_input;
    transition::LoadScreen screen;
    u32 screen_level{},load_waits_bad{},move_seq=1,move_sent_at{},move_refused{},move_changer{};
    bool move_board{},moving{};
    u64 inventory_deadline{};
} g_load;
struct {
    bool guide_yes{},consent{},zone_in{};
    u16 withdrawn_from{},zone_changer{};
    u32 view_bad{},consent_goal{},view_at{},fare{},fare_quote{},fare_attempt{},refresh_serial{},refreshes{};
    u64 scan_hold_until{};
    transition::Intent intent;
    transition::StateMsg view;
} g_board;
struct { u32 epoch=9; u16 my_proxy{}; bool swap_done=true,load_issued=true; u64 receive_started{}; } g_join;
struct { unsigned dwPrecacheFrame{}; bool Paused() { return false; } } Device;
struct Actor {
    bool moving{};
    bool g_Alive() { return true; }
    bool IsTalking() { return false; }
    bool Holder() { return false; }
    bool AnyMove() { return moving; }
    u16 ID() { return 7; }
} actor, *g_actor=&actor;
struct UI {
    bool dialog{},bVisible{};
    bool TopInputReceiver() { return dialog; }
    bool IsActive() { return false; }
} ui,*Console=&ui;
UI* CurrentGameUI() { return &ui; }
UI* MainMenu() { return &ui; }
struct { Actor* CurrentEntity() { return g_actor; } } level;
auto& Level() { return level; }
struct TestLevel {
    struct {
        unsigned reads{};
        CDB::MODEL model;
        auto* GetStaticModel() { return &model; }
    } ObjectSpace;
} test_level, *g_pGameLevel=&test_level;
bool world_up() { return true; }
void load_screen_line(bool) {}
void send_load_ready() {}
namespace sync { void on_client_live() {} void reset() {} }
constexpr int kRefusalsLogged=2;
using Wait=levels::wire::LoadWaitMsg;
const char* phase_name(Phase) { return ""; }
void client_seat_steps_now() {}
void world_leaving(u32) {}
void transition_world_replaced() {}
struct CharState { enum class CharStep { None }; CharStep char_step{}; } g_char;
namespace debug { void keep_own_flags_through_next_reset() {} }
namespace voice { void keep_session_state_through_next_reset() {} }
void arrival_begin(const char*,u16) {}
std::string level_name_by_id(u16) { return ""; }
namespace arrival { struct Vitals4 { float health{}; }; }
arrival::Vitals4 own_vitals() { return {}; }

u32 g_arrival_from=2,g_arrival_lines=0,kArrivalGiveUpMs=99999,kArrivalLines=60;
struct {
    bool active(){return true;}
    void set_to(const char*) {}
    void frame(float,u64) {}
    void arrived(u64) {}
    bool stale(u64,u64) { return false; }
    bool due(u64) { return false; }
    std::string finish(arrival::Vitals4) { return {}; }
} g_arrival;
void client_stays_on_level() {}
namespace hud_text { void say(const char*,const char*) {} }
struct lua_State {};
namespace vehicles { bool local_seat_attached() { return false; } }
namespace script {
enum class CallResult { Done };
template<class F> CallResult call_now(const char*,const char*,F,void*) { assert(false); return CallResult::Done; }
}
namespace requests { void reopen_inventory() {} }
bool inventory_ready(u64,bool) { return true; }
void move_out(const levels::wire::LevelMoveMsg&,u64) {}
@HOOKS@
void exercise_motion() {
    auto sample=[](bool moving) { actor.moving=moving; player_load_step(100); };
    for (int i=0;i<4;++i) {
        answers.host=answers.group=i==0;
        travel::request(12,"exit");
        travel::finish(i==0 ? "host_arrived" : "live","phase");
        sample(true);
        sample(false);
        ui.dialog=true;
        sample(true);
        ui.dialog=false;
        sample(true);
        sample(false);
        g_bDisableAllInput=true;
        sample(true);
        g_bDisableAllInput=false;
        sample(true);
        sample(false);
        assert(travel::current.watch_motion);
        if (i==2) ++g_world_generation;
        if (i==3) travel::end_session();
        sample(true);
        sample(false);
        sample(true);
        assert(!travel::current.watch_motion);
    }
}
void exercise() {
    Wait packet;
    packet.epoch=8;
    auto receive=[&](int state){
        packet.state=state;
        Writer w;
        assert(packet.write(w));
        Reader r(w.ptr(),w.size());
        client_on_load_wait(kHostPeer,r);
    };
    auto going=[](u16 goal, transition::State state=transition::State::Going){
        transition::StateMsg board;
        board.state=state;
        board.changer=goal;
        Writer w;
        board.write(w);
        Reader r(w.ptr(),w.size());
        client_on_transition_state(kHostPeer,r);
    };
    using Result=levels::wire::LevelMoveResultMsg;
    auto reply=[](u32 seq,bool go){
        Result m;
        m.seq=seq;
        m.verdict=go ? Result::Go : Result::Refused;
        m.reason=go ? Result::None : Result::Cap;
        Writer w;
        m.write(w);
        Reader r(w.ptr(),w.size());
        client_on_level_move_result(kHostPeer,r);
    };
    travel::request(12,"exit");
    travel::request(12,"exit");
    going(12);
    going(12);
    receive(Wait::Prepared);
    assert(g_load.screen.loading());
    manager.state=Phase::LoadingWorld;
    g_join.load_issued=g_join.swap_done=true;
    receive(Wait::Prepared);
    player_load_step(101);
    player_load_step(102);
    assert(input.calls==1 && g_bDisableAllInput);
    ++g_world_generation;
    set_script_input_disabled(true);
    // A stale screen must not consume this attempt's one world_up slot.
    travel::screen_world_up("screen", packet.epoch-1, g_pGameLevel);
    assert(!travel::current.up);
    player_load_step(103);
    receive(Wait::Enter);
    player_load_step(104);
    assert(g_bDisableAllInput);
    set_script_input_disabled(false);
    assert(!g_bDisableAllInput);
    answers.group=false;
    auto move=[](u16 changer){
        levels::wire::LevelMoveMsg m;
        m.changer=changer;
        m.seq=++g_load.move_seq;
        assert(client_send_move(m,100));
    };
    move(13);
    reply(1,false);
    reply(2,false);
    move(14);
    reply(3,true);
    travel::reset_world(8);
    client_go_live();
    going(15);
    packet.epoch=9;
    receive(Wait::Prepared);
    assert(g_load.screen.loading());
    manager.state=Phase::LoadingWorld;
    g_join.load_issued=g_join.swap_done=true;
    player_load_step(105);
    packet.epoch=7;
    receive(Wait::Cancel);
    assert(g_bDisableAllInput);
    packet.epoch=9;
    receive(Wait::Cancel);
    player_load_step(106);
    assert(!g_bDisableAllInput);
    answers.group=true; answers.host=true;
    travel::request(16,"exit");
    travel::board_go(16);
    travel::host_started();
    going(16);
    receive(Wait::Prepared);
    player_load_step(107);
    ++g_world_generation;
    player_load_step(108);
    receive(Wait::Enter);
    player_load_step(109);
    Device.dwPrecacheFrame=1;
    arrival_step(110);
    Device.dwPrecacheFrame=0;
    arrival_step(111);
    arrival_step(112);
    travel::request(17,"exit");
    reply(3,false); // duplicate reply cannot close a different attempt
    travel::local_refusal("busy");
    travel::withdraw("vote");
    // A server move keeps its epoch. A pre-existing script lock is not a
    // measured lock edge. Early Enter can release the screen before Live.
    answers.host=answers.group=false;
    set_script_input_disabled(true);
    move(19);
    travel::withdraw("board_idle"); // unrelated board traffic cannot cancel a numbered move
    reply(4,true);
    travel::reset_world(9);
    manager.state=Phase::LoadingWorld;
    receive(Wait::Prepared);
    player_load_step(113);
    ++g_world_generation;
    Device.dwPrecacheFrame=1;
    receive(Wait::Enter);
    player_load_step(114);
    assert(!g_bDisableAllInput && manager.state==Phase::LoadingWorld);
    Device.dwPrecacheFrame=0;
    player_load_step(115);
    assert(manager.state==Phase::Live);

    // An ordinary server join can receive the same Prepared without ever travelling.
    manager.state=Phase::LoadingWorld;
    receive(Wait::Prepared);
    player_load_step(116);
    load_screen_off();
    client_go_live();
    // A final report holds input before the load screen. Cancellation and a silent host both release it.
    g_board.scan_hold_until=200;
    player_load_step(120);
    assert(g_bDisableAllInput);
    going(0,transition::State::Cancelled);
    player_load_step(121);
    assert(!g_bDisableAllInput && !g_board.scan_hold_until);
    g_board.scan_hold_until=200;
    player_load_step(199);
    assert(g_bDisableAllInput);
    player_load_step(200);
    assert(!g_bDisableAllInput && !g_board.scan_hold_until);
    // A change of board after Going. Retrying the same exit is a new request.
    answers.group=true;
    travel::request(20,"exit");
    going(20);
    going(0,transition::State::Idle);
    travel::request(20,"exit");
    going(20);
    going(20,transition::State::Waiting);
    travel::request(20,"exit");
    going(20);
    travel::reset_world(10);
    going(0,transition::State::Idle); // old board cleared after the new world took over
    travel::prepared(10,true);
    client_go_live();
    assert(test_level.ObjectSpace.reads == (travel::enabled() ? 3u : 0u));
    answers.player=false;
    travel::request(18,"exit");
    going(18);
    receive(Wait::Prepared);
}
}
bool collision_sample, geometry_sample, visuals_sample, shader_sample;
CDB::ShaderTableTimes CDB::TravelShaderTable(const MODEL& model,u64 after) {
    using namespace coop::join;
    assert(&model==test_level.ObjectSpace.GetStaticModel() && g_world_generation!=g_load.screen.world);
    assert(after && after==logged_prepared_qpc);
    if (!shader_sample) return {};
    LARGE_INTEGER tick;
    do { QueryPerformanceCounter(&tick); } while (u64(tick.QuadPart)<=after+1);
    return {after+1,u64(tick.QuadPart)};
}
u64 CDB::TravelCollisionReady(const MODEL& model,u64 after) {
    using namespace coop::join;
    assert(&model==test_level.ObjectSpace.GetStaticModel() && g_world_generation!=g_load.screen.world);
    assert(after && after==logged_prepared_qpc);
    ++test_level.ObjectSpace.reads;
    if (!collision_sample) return 0;
    LARGE_INTEGER tick;
    do { QueryPerformanceCounter(&tick); } while (u64(tick.QuadPart)<=after);
    return tick.QuadPart;
}
u64 CDB::TravelGeometryFiles(const MODEL& model,u64 after) {
    using namespace coop::join;
    assert(&model==test_level.ObjectSpace.GetStaticModel() && g_world_generation!=g_load.screen.world);
    assert(after && after==logged_prepared_qpc);
    if (!geometry_sample) return 0;
    LARGE_INTEGER tick;
    do { QueryPerformanceCounter(&tick); } while (u64(tick.QuadPart)<=after);
    return tick.QuadPart;
}
u64 CDB::TravelVisualsChunk(const MODEL& model,u64 after) {
    using namespace coop::join;
    assert(&model==test_level.ObjectSpace.GetStaticModel() && g_world_generation!=g_load.screen.world);
    assert(after && after==logged_prepared_qpc);
    if (!visuals_sample) return 0;
    LARGE_INTEGER tick;
    do { QueryPerformanceCounter(&tick); } while (u64(tick.QuadPart)<=after);
    return tick.QuadPart;
}
int main(int argc,char** argv) {
    shader_sample=argc==1 || !strcmp(argv[1],"shader_table");
    collision_sample=argc==1 || !strcmp(argv[1],"collision_ready");
    geometry_sample=argc==1 || !strcmp(argv[1],"geometry_files");
    visuals_sample=argc==1 || !strcmp(argv[1],"visuals_chunk");
    if (argc==2 && !strcmp(argv[1],"motion")) coop::join::exercise_motion();
    else coop::join::exercise();
}
"""
