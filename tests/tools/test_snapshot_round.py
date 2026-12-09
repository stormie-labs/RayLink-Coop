"""Exercise the real snapshot round, list repair and delivery accounting without a game or network."""

import subprocess

import pytest

from native_slice import ROOT, build, definition, scratch


@pytest.fixture(scope="module")
def rounds():
    src = ROOT / "engine/src"
    game = src / "xrGame/coop"
    source = (game / "coop_snapshots.cpp").read_text(encoding="utf-8-sig")
    send = definition(source, "void host_send_snapshots()")
    # Keep the real scheduling, selection and packet flush. One synthetic entry per
    # packet makes the emitted sequence observable without constructing actors.
    start = send.index("CEntityAlive* alive")
    end = send.index("if (in_packet &&", start)
    send = send[:start] + "entry.id = obj->ID();\n" + send[end:]
    check = definition(source, "bool check_puppet_list()")
    code = PROBE.replace("@SELECT@", definition(source, "void select_round_objects("))
    code = code.replace("@WALK@", definition(source, "void walk_round_objects("))
    code = code.replace("@CHECK@", check).replace("@SEND@", send)
    server = game / "srv/coop_srv_mode.cpp"
    code = code.replace("@PASSES@", definition(server, "bool passes_to("))
    code = code.replace("@PLAYERS@", definition(server, "void to_players("))
    code = code.replace("@PEER@", definition(game / "coop_net.cpp", "void to_peer("))
    code = code.replace("@LEVEL@", definition(game / "coop_levels.cpp", "bool on_host_level("))
    host = src / "xrCoop/hostplay/coop_host_audience.h"
    code = code.replace("@HOST_RECEIVES@", definition(host, "inline bool host_receives("))
    code = code.replace("@HOST_AUDIENCE@", definition(host, "inline bool host_audience("))
    deliver = definition(game / "hostplay/coop_hostplay_mode.cpp", "void deliver(Msg type,")
    code = code.replace("@HOST_DELIVER@", deliver.replace(" override", ""))
    with scratch("snapshot_round") as work:
        unit = work / "round.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /O2 /std:c++17", [unit], work / "round.exe", [src, game])
        yield exe


def test_coop_round_reuses_only_verified_order(rounds):
    subprocess.run([rounds, "coop"], cwd=rounds.parent, check=True, timeout=15)


def test_server_round_repairs_then_reselects(rounds):
    subprocess.run([rounds, "server"], cwd=rounds.parent, check=True, timeout=15)


def test_server_audience_during_join_travel_and_return(rounds):
    subprocess.run([rounds, "audience"], cwd=rounds.parent, check=True, timeout=15)


PROBE = r"""
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include "xrCoop/coop_puppet_index.h"
#include "xrCoop/srv/coop_mapserver_rules.h"
void Msg(const char*,...) {}
namespace probe {
using coop::Msg, coop::Lane, coop::PeerId, coop::kInvalidPeer, coop::kHostPeer, coop::kNoLevel;
namespace puppet_index=coop::puppet_index;
using u64=uint64_t;
using u32=uint32_t;
using u16=uint16_t;
template<class T> using xr_vector=std::vector<T>;
#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr,"%s\n",#expr); return 1; } } while(false)
#define PROF_EVENT(x)
enum class PeerState { Connecting, Joined };
struct PeerInfo { PeerId id; PeerState state; bool here, joining, plays; };
struct Stats { u64 sent_count=0; };
struct Writer;
struct LocalLink { bool admits(Msg type) const { return type!=Msg::EntitySnapshot; } };
struct Manager {
    u64 now=0;
    std::vector<PeerInfo> peers;
    Stats traffic;
    int reads=0;
    bool world=true, hostplay=false;
    LocalLink link;
    const LocalLink* local() const { return hostplay ? &link : nullptr; }
    bool is_host() const { return world; }
    bool active() const { return true; }
    void send(PeerId id,Lane,Msg type,const Writer&){
        if(id!=kHostPeer || link.admits(type)) ++traffic.sent_count;
    }
    u64 now_ms() const { return now; }
    Manager& session() { return *this; }
    template<class F> void for_each_joined(F f) const { for (auto& p:peers) f(p); }
    const Stats& stats(u16) { ++reads; return traffic; }
} manager;
Manager& mgr() { return manager; }
using Session=Manager;
@HOST_RECEIVES@
@HOST_AUDIENCE@
namespace levels {
    namespace wire=coop::levels::wire;
    using LevelId=u16;
    struct Seat { LevelId level; };
    bool unseated=false;
    LevelId mine=1, echo=kNoLevel;
    bool split(){ return true; }
    LevelId my_level(){ return mine; }
    LevelId echo_now(){ return echo; }
    LevelId level_of_player(PeerId id) {
        for(auto& p:manager.peers) if(p.id==id) return p.here ? 1 : 2;
        return kNoLevel;
    }
    struct Table {
        const Seat* find(PeerId id) {
            static Seat row;
            row.level=level_of_player(id);
            return unseated ? nullptr : &row;
        }
    };
    struct { Table table; } g;
    @LEVEL@
}
bool passes_to(Msg,PeerId);
struct Mode {
    bool delivers_to_anyone(Msg type,PeerId except) const {
        return !manager.hostplay || host_audience(manager,type,except);
    }
    bool decides_world() const { return manager.world; }
    bool reaches(PeerId id,Msg type) const { return manager.hostplay || passes_to(type,id); }
} current;
Mode& mode() { return current; }
@PASSES@
namespace debug { bool enabled=false; bool on(){ return enabled; } }
namespace frame_costs {
    struct Book { int snapshot_skips=0; } book;
    enum class Part { Snapshots };
    struct Scope { Scope(Book&,Part) {} };
}
namespace sync {
    frame_costs::Book& frame_costs_book(){ return frame_costs::book; }
    bool host_peer_joining(PeerId id) {
        for(auto& p:manager.peers) if(p.id==id) return p.joining;
        return false;
    }
}
int checks=0;
struct CGameObject {
    int id,coop_o_order;
    bool destroyed=false;
    bool getDestroy() const { ++checks; return destroyed; }
    int ID() const { return id; }
};
namespace world { bool is_player_proxy(int id){return id==3;} }
std::vector<CGameObject*> level;
template<class F> void walk_level_creatures(F f){ for(auto* obj:level) f(obj); }
puppet_index::Index<CGameObject> g_puppet_list;
std::vector<CGameObject*> g_round_objects,g_walk_objects;
u64 g_last_snapshot=0,g_snapshot_rounds=0,g_snapshot_entries=0,g_list_checks=0,g_list_differs=0,g_snapshots_sent=0;
u32 g_list_lines=0;
constexpr int kListLines=5,kListCheckEvery=150,kSnapshotIntervalMs=66;
constexpr size_t kSnapshotHeader=6,kSnapshotCountAt=4,kSnapshotBudget=1100;
struct Writer {
    int id=0;
    void clear(){id=0;}
    void u32(uint32_t){}
    void u16(uint16_t){}
    void patch_u16(size_t,uint16_t){}
    size_t size() const {return kSnapshotHeader+kSnapshotBudget;}
    const int* ptr() const {return &id;}
    void bytes(const int* p,size_t){id=*p;}
} g_snapshot_packet,g_snapshot_entry;
std::vector<int> emitted;
bool extra_send=false;
namespace net {
    void queue(PeerId,Msg,const Writer&,Lane lane) {
        if(lane!=Lane::Unreliable) std::abort();
    }
    @PEER@
}
@PLAYERS@
@HOST_DELIVER@
namespace net {
    void host_broadcast(Msg type,const Writer& w,Lane lane) {
        emitted.push_back(w.id);
        if(manager.hostplay) deliver(type,w,lane,kInvalidPeer);
        else to_players(type,w,lane,kInvalidPeer);
        if(extra_send) ++manager.traffic.sent_count;
    }
}
@SELECT@
@WALK@
@CHECK@
#include "coop_snapshot_audience.inl"
@SEND@
void run() {
    checks=0;
    emitted.clear();
    manager.now+=66;
    host_send_snapshots();
}
int test(int argc,char** argv) {
    CHECK(argc==2);
    CGameObject a{1,1},b{2,2},player{3,3},gone{4,4,true};
    level={&a,&b,&player,&gone};
    g_puppet_list.add(&b);
    g_puppet_list.add(&a);
    g_puppet_list.add(&player);
    if(!strcmp(argv[1],"coop")) {
        g_puppet_list.add(&gone);
        manager.hostplay=true;
        run();
        CHECK(!checks && g_snapshot_rounds==0 && frame_costs::book.snapshot_skips==1);
        manager.peers={{1,PeerState::Joined,true,false,true}};
        host_send_snapshots();
        CHECK(!checks);
        run();
        CHECK((emitted==std::vector<int>{1,2}));
        CHECK(g_list_checks==1 && !g_list_differs);
        CHECK(checks==8); // four listed, four walked, no third scan
        a.coop_o_order=5;
        run();
        CHECK((emitted==std::vector<int>{2,1}));
        CHECK(checks==4 && g_list_checks==1);
        CHECK(manager.reads==0);
        debug::enabled=true;
        run();
        CHECK(g_audience.sends==2 && !g_audience.false_empty);
        CHECK((emitted==std::vector<int>{2,1}));
        manager.peers.clear();
        run();
        CHECK(!checks && emitted.empty());
        manager.peers={{1,PeerState::Joined,true,true,true}};
        run();
        CHECK(g_audience.joining==1 && g_audience.sends==2);
        manager.peers.front().joining=false;
        run();
        CHECK(g_audience.sends==4 && !g_audience.count_mismatch);
        return 0;
    }
    if(!strcmp(argv[1],"audience")) {
        CHECK(!coop::mapserver::bridge_takes(Msg::EntitySnapshot));
        debug::enabled=true;
        manager.peers={{1,PeerState::Connecting,true,false,false}};
        run();
        CHECK(g_audience.no_candidate==1 && g_audience.sends==0);
        CHECK((emitted==std::vector<int>{1,2})); // observation never suppresses a packet
        auto& p=manager.peers.front();
        p.state=PeerState::Joined;
        p.joining=true;
        run();
        CHECK(g_audience.joining==1 && g_audience.no_candidate==1 && g_audience.sends==0);
        CHECK(g_audience.candidate_without_send==1 && !g_audience.count_mismatch);
        p.joining=false; // even a non-playing slot must follow the actual broadcast route
        run();
        CHECK(g_audience.sends==2 && !g_audience.count_mismatch);
        p.here=false; // moved to another level
        run();
        CHECK(g_audience.no_candidate==2 && g_audience.sends==2);
        levels::unseated=true;
        run();
        levels::unseated=false;
        levels::mine=kNoLevel;
        run();
        levels::mine=1;
        CHECK(g_audience.sends==6); // neither uncertain placement may rule out a recipient
        p.here=true;
        levels::echo=1;
        run();
        levels::echo=kNoLevel;
        CHECK(g_audience.no_candidate==3 && g_audience.sends==6);
        manager.peers.clear();
        run();
        CHECK(g_audience.no_candidate==4);
        manager.world=false; // virtual peers of a map session all belong to that map
        manager.peers={{1,PeerState::Joined,true,true,true},{2,PeerState::Joined,true,false,true}};
        run();
        CHECK(g_audience.joining==2 && g_audience.sends==8);
        manager.peers.front().joining=false;
        run();
        CHECK(g_audience.sends==12 && !g_audience.false_empty && !g_audience.count_mismatch);
        manager.peers.clear();
        coop::mapserver::VirtualPeers visitors;
        coop::levels::wire::LevelMapMsg::Player row{};
        row.peer=1; row.proxy=101;
        const auto place=[&](u16 level,bool live) {
            row.level=level; row.in_world=live;
            visitors.update(1,{row});
            manager.peers.clear();
            for(const auto& [id,v]:visitors.on())
                manager.peers.push_back({id,PeerState::Joined,true,!v.in_world,true});
            run();
        };
        place(1,true);
        place(2,true);
        CHECK(g_audience.sends==14 && g_audience.no_candidate==5);
        place(1,false);
        CHECK(g_audience.sends==14 && g_audience.joining==3);
        place(1,true);
        row.proxy=102;
        place(1,false);
        place(1,true);
        CHECK(g_audience.sends==18 && g_audience.joining==4 && !g_audience.count_mismatch);
        manager.peers.clear();
        extra_send=true;
        run();
        CHECK(g_audience.false_empty==1 && g_audience.count_mismatch==1);
        extra_send=false;
        g_puppet_list.clear();
        run();
        CHECK(g_audience.no_packets==1 && g_audience.false_empty==1);
        CHECK(g_audience.candidate_without_send==3);
        SnapshotProbe interrupted;
        manager.traffic.sent_count=0;
        interrupted.finish();
        CHECK(g_audience.resets==1 && g_audience.false_empty==1);
        return 0;
    }
    CHECK(!strcmp(argv[1],"server"));
    g_puppet_list.remove(&b);
    run();
    CHECK(g_list_differs==1 && g_list_checks==1);
    CHECK((emitted==std::vector<int>{1,2}));
    CHECK(g_puppet_list.size()==4);
    g_snapshot_rounds=150;
    run();
    CHECK(g_list_checks==2 && g_list_differs==1 && checks==8);
    return 0;
}
}
int main(int argc,char** argv) { return probe::test(argc,argv); }
"""
