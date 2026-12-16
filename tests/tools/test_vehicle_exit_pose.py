"""Replay a seat release followed by queued player snapshots and a fresh walking position."""

import subprocess

from native_slice import ROOT, build, definition, uncommented


def test_exit_pose(module_work):
    coop = ROOT / "engine/src/xrGame/coop"
    players = coop
    unpark = definition(coop, "void unpark(")
    src = r"""
#include <cassert>
#include <cmath>
#include <cstdint>
#include <deque>
#include <map>
#include <algorithm>
#include <cstdio>
using u16=uint16_t;
using u32=uint32_t;
using s32=int32_t;
using u64=uint64_t;
using s64=int64_t;
template<typename T> using xr_deque=std::deque<T>;
template<typename T> T _min(T a,T b) { return std::min(a,b); }
float angle_lerp(float a,float b,float k) { return a+(b-a)*k; }
constexpr u64 kStreamGapMs=3000;
constexpr size_t kMaxSamples=32;
constexpr float EPS_S=.00001f;
constexpr bool TRUE=true;
struct Fvector {
    float x=0,y=0,z=0;
    void set(Fvector v) { *this=v; }
    void set(float a,float b,float c) { x=a; y=b; z=c; }
    void lerp(Fvector a,Fvector b,float k) { x=a.x+(b.x-a.x)*k; }
    void mad(Fvector v,float dt) { x+=v.x*dt; }
    float square_magnitude() { return x*x+y*y+z*z; }
    void normalize() {}
    float getH() { return 0.f; }
};
struct Fmatrix {
    Fvector k{0,0,1},c{};
    void setHPB(float,float,float) {}
    void set(Fmatrix v) { *this=v; }
};
struct CAI_Stalker {
    Fmatrix frame;
    float collision_x=-99;
    Fmatrix& XFORM() { return frame; }
    bool g_Alive() { return true; }
    void set_enable_movement_collision(bool) { collision_x=frame.c.x; }
    void setVisible(bool) {}
};
CAI_Stalker proxy;
CAI_Stalker* body_here(u16) { return &proxy; }
struct Sitter { bool parked=true,hidden=false; };
namespace instrument {
    void advance(int&,u32) {}
    int interpolate(int,int,float) { return 0; }
}
struct State {
    u32 time_ms=0,mstate=0;
    Fvector pos,vel;
    float body_yaw=0, torso_yaw=0, torso_pitch=0;
    int instrument=0;
};
struct Clock { u64 time=1000; u64 now_ms() {return time;} };
Clock& mgr() { static Clock clock; return clock; }
namespace players {
"""
    src += definition(players, "struct Sample\n{\n\tState s;") + ";\n" + definition(players, "struct Track\n{\n\txr_deque<Sample> samples;") + ";\n"
    src += "std::map<u16,Track> g_tracks;\n"
    for signature in ("void end_stream(", "void push_sample(", "bool interpolate(Track&"):
        src += definition(players, signature) + "\n"
    if "players::on_seat_exit(" in unpark:
        src += definition(players, "void on_seat_exit(u16 avatar_id, const Fvector& seat, const Fvector& at)\n")
    src += "\n}\n" + unpark
    src += r"""
using namespace players;
int main() {
    // A car turned by ninety degrees has no separation along X.
    State seated, pose;
    seated.pos.z=.4f;
    push_sample(14,seated);
    proxy.frame.c=seated.pos;
    Sitter passenger;
    unpark(14,passenger,{0,0,2});
    seated.time_ms+=50;
    mgr().time+=50;
    push_sample(14,seated);
    assert(interpolate(g_tracks.at(14),1100,pose) && pose.pos.z==2.f);

    for (float side : {-1.f,1.f}) {
        g_tracks.clear();
        mgr().time=1000;
        proxy.frame.c={side*.35f,.7f,0.f};
        Sitter sitter;
        State packet,shown;
        packet.time_ms=900;
        packet.pos=proxy.frame.c;
        packet.vel.x=3;
        packet.mstate=1;
        push_sample(14,packet);
        packet.time_ms+=50;
        mgr().time+=50;
        push_sample(14,packet);
        Fvector exit{side*2.f,0.f,0.f};
        unpark(14,sitter,exit);
        assert(!sitter.parked && proxy.collision_x==exit.x);
        auto& t=g_tracks[14];
        assert(interpolate(t,950,shown));
        fprintf(stderr,"collision at %.2f, next pose %.2f\n",proxy.collision_x,shown.pos.x);
        assert(shown.pos.x==exit.x && shown.vel.x==0 && shown.mstate==0);
        packet.time_ms+=50;
        mgr().time+=50;
        push_sample(14,packet);
        assert(interpolate(t,1200,shown) && shown.pos.x==exit.x);
        packet.time_ms+=50;
        mgr().time+=50;
        packet.pos.x=side*2.15f;
        packet.vel.x=0;
        push_sample(14,packet);
        assert(interpolate(t,1300,shown) && shown.pos.x==packet.pos.x);
        packet.time_ms-=50;
        packet.pos.x=.35f;
        push_sample(14,packet);
        assert(interpolate(t,1300,shown) && shown.pos.x==side*2.15f);
        packet.time_ms+=100;
        packet.pos.x=.5f;
        mgr().time+=50;
        push_sample(14,packet);
        assert(interpolate(t,1400,shown) && shown.pos.x==.5f);
        proxy.frame.c={side*.35f,.7f,0.f};
        sitter.parked=true;
        unpark(14,sitter,exit);
        packet.pos.x=side*.35f;
        mgr().time+=1500;
        packet.time_ms+=1500;
        push_sample(14,packet);
        assert(interpolate(t,2800,shown) && shown.pos.x==packet.pos.x);
    }
}
"""
    path = module_work / "exit.cpp"
    path.write_text(src, encoding="utf-8")
    runner = build(module_work, "cl /nologo /EHsc /std:c++17", [path], module_work / "exit.exe")
    subprocess.run([runner], check=True, timeout=30)


def test_seat_release_observer(module_work):
    client = ROOT / "engine/src/xrGame/coop"
    receive = uncommented(definition(client, "void client_on_seat("))
    assert receive.index("client_world();") < receive.index("g_table.apply(m);")
    first = receive.index("client_world();") + len("client_world();")
    last = receive.index("g_table.apply(m);")
    src = r"""
#include <cassert>
using u16=unsigned short;
enum class SeatOp { Released, Refused, Granted };
struct Message {
    SeatOp op=SeatOp::Released;
    u16 car=31, seat=1, character=12;
    float exit[3]={5,0,1};
};
struct Table {
    u16 held=12;
    u16 at(u16 car,u16 seat) const { return car==31 && seat==1 ? held : 65535; }
} g_table;
namespace join { u16 my_proxy() {return 19;} u16 to_local(u16 id) {assert(id!=my_proxy()); return id+7;} }
struct Fvector {
    float x=0,y=0,z=0;
    Fvector& set(float a,float b,float c) { x=a; y=b; z=c; return *this; }
    void set(Fvector v) { *this=v; }
};
struct CAI_Stalker {
    Fvector c;
    bool valid=true, alive=true;
    bool getDestroy() {return !valid;}
    bool g_Alive() {return alive;}
    CAI_Stalker& XFORM() {return *this;}
} body;
struct Game {
    struct { CAI_Stalker* net_Find(u16 id) {assert(id==19); return &body;} } Objects;
};
Game& Level() {static Game game; return game;}
namespace world { bool active=true; bool is_player_proxy(u16 id) {return active && id==19;} }
template<class T> T smart_cast(T v) {return v;}
namespace players {
    int calls=0;
    void on_seat_exit(u16 id,const Fvector& from,const Fvector& at) {
        assert(id==19 && from.x==0 && at.x==5 && at.z==1);
        ++calls;
    }
}
void receive(const Message& m) {
""" + receive[first:last] + r"""
}
int main() {
    Message m;
    m.op=SeatOp::Granted; receive(m);
    m.op=SeatOp::Refused; receive(m);
    m.op=SeatOp::Released;
    m.seat=0; receive(m); m.seat=1;
    g_table.held=m.character=19; receive(m);
    g_table.held=m.character=12;
    world::active=false; receive(m); world::active=true;
    body.valid=false; receive(m); body.valid=true;
    body.alive=false; receive(m); body.alive=true;
    assert(players::calls==0 && body.c.x==0);
    receive(m);
    assert(players::calls==1 && body.c.x==5);
    g_table.held=65535; receive(m);
    assert(players::calls==1);
}
"""
    path = module_work / "observer.cpp"
    path.write_text(src, encoding="utf-8")
    runner = build(module_work, "cl /nologo /EHsc /std:c++17", [path], module_work / "observer.exe")
    subprocess.run([runner], check=True, timeout=30)
