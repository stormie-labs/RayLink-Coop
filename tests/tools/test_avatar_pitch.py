"""Run the actual avatar drive and interpolation with a recording skeleton."""

import subprocess

from native_slice import ROOT, build, definition


def test_avatar_pitch(module_work):
    players = ROOT / "engine/src/xrGame/coop"
    functions = (
        "struct Sample\n{\n\tState s;",
        "struct Track\n{",
        "void end_stream(Track& t)",
        "bool interpolate(Track&",
        "bool drive_avatar(CAI_Stalker* avatar)\n{",
        "bool avatar_view(u16 avatar_id, float& yaw, float& pitch)\n{",
    )
    src = r"""
#include <cassert>
#include <cmath>
#include <cstdint>
#include <deque>
#include <map>
#include <algorithm>
#include "xrCoop/coop_avatar_pose_rules.h"
namespace avatar_pose = coop::avatar_pose;
#define PROF_EVENT(name) ((void)0)
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using s64 = int64_t;
template<typename T> using xr_deque = std::deque<T>;
template<typename T> T _min(T a, T b) { return std::min(a,b); }
float angle_lerp(float a, float b, float k) { return a + (b-a)*k; }
struct Vec {
    float x=0,y=0,z=0;
    void set(Vec v) { *this=v; }
    void lerp(Vec a, Vec b, float k) { x = a.x+(b.x-a.x)*k; }
    void mad(Vec, float) {}
};
struct Fmatrix {
    Vec c;
    float pitch = 0, yaw = 0;
    void setXYZ(float x, float y, float) { pitch=x; yaw=y; }
    void rotateY(float y) { yaw=y; }
    void set(Fmatrix m) { *this=m; }
};
const Fmatrix Fidentity{};
struct Sight {
    float spine=0, shoulder=0, head=0;
    void coop_set_rotations(const Fmatrix& a, const Fmatrix& b, const Fmatrix& c) {
        spine=a.pitch; shoulder=b.pitch; head=c.pitch;
    }
};
struct MotionID { u32 val; };
struct IKinematicsAnimated { void PlayCycle(MotionID) {} };
struct CAI_Stalker {
    Fmatrix root;
    Sight bones;
    u16 ID() { return 12; }
    bool g_Alive() { return true; }
    Fmatrix& XFORM() { return root; }
    Sight& sight() { return bones; }
    IKinematicsAnimated* Visual() { return nullptr; }
};
template<class T> T smart_cast(T v) { return v; }
struct Clock { u64 time = 1100; u64 now_ms() { return time; } };
Clock& mgr() { static Clock clock; return clock; }
constexpr u32 kInterpDelayMs = 100;
constexpr u64 kStreamGapMs = 3000;
namespace vehicles {
    bool in_car = false, in_seat = false;
    bool doll_frame(CAI_Stalker*) { return in_car; }
    bool seated(u16) { return in_seat; }
}
namespace sound { void on_avatar_move(CAI_Stalker*, u32, u32) {} }
namespace entities { bool motion_valid(IKinematicsAnimated*, u32) { return true; } }
namespace survival { bool down=false; bool avatar_pose_override(CAI_Stalker*) { return down; } }
namespace instrument {
    struct State {};
    void advance(State&,u32) {}
    State interpolate(State, State, float) { return {}; }
    bool stationary(u32,float,float,float,bool) { return true; }
    bool motion_present(u32) { return false; }
}
bool music=false;
bool instrument_pose(CAI_Stalker*, instrument::State) { return music; }
void instrument_forget(u16) {}
struct State {
    Vec pos, vel;
    float torso_pitch=0, torso_yaw=0, body_yaw=0;
    u32 mstate=0, legs=0, torso=0, head=0;
    instrument::State instrument;
};
"""
    for signature in functions:
        src += definition(players, signature) + (";\n" if signature.startswith("struct") else "\n")
        if signature.startswith("struct Track"):
            src += "std::map<u16,Track> g_tracks;\n"
    src += r"""
bool near(float x, float y) { return std::abs(x-y) < 0.0001f; }
int main() {
    CAI_Stalker player;
    assert(!drive_avatar(&player));
    auto& t = g_tracks[12];
    State a,b;
    a.torso_pitch=-1.f; b.torso_pitch=1.f;
    a.body_yaw=b.body_yaw=.7f;
    a.pos.x=3; b.pos.x=5; b.mstate=1;
    t.samples.push_back({a,1000});
    t.samples.push_back({b,1200});
    t.last_rx=1200;
    const auto& pose=player.bones;
    auto check=[&](float pitch) {
        assert(near(pose.spine,-pitch*.2f));
        assert(near(pose.shoulder,-pitch*.7f));
        assert(near(pose.head,-pitch*.1f));
    };
    for (int i=0;i<=4;++i) {
        mgr().time=1100+50*i;
        assert(drive_avatar(&player));
        check(-1.f+i*.5f);
        assert(near(player.root.c.x,3.f+i*.5f) && near(player.root.yaw,-.7f));
        assert(t.mstate==u32(i>=2));
    }
    for (bool* override_pose : {&survival::down, &music, &vehicles::in_car, &vehicles::in_seat}) {
        *override_pose=true;
        assert(drive_avatar(&player)); check(0.f);
        *override_pose=false;
        assert(drive_avatar(&player)); check(1.f);
    }
    end_stream(t);
    assert(!drive_avatar(&player)); check(0.f);
    float yaw=0, pitch=0;
    assert(!avatar_view(12,yaw,pitch));
    a.torso_pitch=0.f;
    t.samples.push_back({a,1200});
    assert(drive_avatar(&player)); check(0.f);
    t.samples.back().s.torso_pitch=3.f;
    assert(drive_avatar(&player)); check(1.5f);
    t.samples.back().s.torso_pitch=-3.f;
    assert(drive_avatar(&player)); check(-1.5f);
    return 0;
}
"""
    path = module_work / "avatar.cpp"
    path.write_text(src, encoding="utf-8")
    runner = build(module_work, "cl /nologo /EHsc /std:c++17", [path], module_work / "avatar.exe",
                   includes=[ROOT / "engine/src"])
    subprocess.run([runner], check=True, timeout=30)
