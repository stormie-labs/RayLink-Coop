"""Compile the camera capture and seated branch of the remote player's update."""

import subprocess

from native_slice import ROOT, build, definition, uncommented


def test_seat_light(module_work):
    players = ROOT / "engine/src/xrGame/coop"
    drive = definition(players, "bool drive_avatar(CAI_Stalker* avatar)\n")
    placement = drive.index("Fmatrix xform;")
    assert drive.index("vehicles::doll_frame") < drive.index("vehicles::seated") < placement
    src = r"""
#include <cassert>
#include <cmath>
#include <cstdint>
#include <deque>
#include <map>
#include <cstdio>
#define PROF_EVENT(name) ((void)0)
using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using s64 = int64_t;
template<typename T> using xr_deque = std::deque<T>;
struct Fmatrix {};
const Fmatrix Fidentity{};
struct Direction {
    float h=.6f, p=.4f;
    float length2=1.f;
    float square_magnitude() const { return length2; }
    void getHP(float& yaw, float& pitch) const { yaw=h; pitch=p; }
    void setHP(float yaw, float pitch) { h=yaw; p=pitch; }
    static void generate_orthonormal_basis_normalized(Direction, Direction&, Direction& right) {
        right.h=42;
    }
};
using Fvector = Direction;
constexpr float EPS_S = .00001f;
struct CCameraBase {
    struct Direction dir;
    struct Direction Direction() { return dir; }
};
struct CCar {
    CCameraBase cam;
    bool first=true;
    CCameraBase* Camera() { return &cam; }
    bool HUDView() { return first; }
};
struct Movement { int GetVelocity() { return 0; } };
struct CCharacterPhysicsSupport { Movement* movement() { return nullptr; } };
struct Item { u16 object_id() { return 0; } };
using PIItem = Item*;
struct Bag { int GetActiveSlot() { return 0; } PIItem ActiveItem() { return nullptr; } };
enum { eacFirstEye, eacLookAt };
struct CActor {
    bool g_Alive() { return true; }
    int Position() { return 50; }
    CCharacterPhysicsSupport* character_physics_support() { return nullptr; }
    float coop_model_yaw() { return .1f; }
    struct { float yaw=.2f, pitch=-.3f; } torso;
    auto coop_torso() { return torso; }
    u32 MovingState() { return 2; }
    struct { u32 val=1; } m_current_legs, m_current_torso, m_current_head;
    Bag inventory() { return {}; }
    CCar* car = nullptr;
    CCar* Holder() { return car; }
    CCameraBase cam;
    CCameraBase* cam_Active() { return &cam; }
    int active_cam() { return view; }
    int view=eacFirstEye;
};
struct CAI_Stalker {
    u16 ID() { return 14; }
    CAI_Stalker& sight() { return *this; }
    void coop_set_rotations(Fmatrix,Fmatrix,Fmatrix) {}
};
namespace vehicles {
    bool passenger=false, doll=false, occupied=false;
    bool riding() { return passenger; }
    bool doll_frame(CAI_Stalker*) { return doll; }
    bool seated(u16) { return occupied; }
}
namespace join { u16 to_host(u16 id) { return id; } }
template<class T> T smart_cast(T v) { return v; }
struct Game {
    CActor actor;
    bool online=true;
    bool active() { return online; }
    CActor* CurrentEntity() { return &actor; }
    u64 now_ms() { return 2000; }
};
Game& Level() { static Game g; return g; }
Game& mgr() { return Level(); }
CActor* g_actor = &Level().actor;
float angle_normalize(float v) { return v; }
float angle_normalize_signed(float v) { return v; }
int capture_instrument() { return 0; }
constexpr u16 kNoId=65535;
constexpr u32 kInterpDelayMs=100;
struct State {
    u32 time_ms=0, mstate=0, active_slot=0, active_item=0, legs=0, torso=0, head=0;
    int pos=0, vel=0, instrument=0;
    float body_yaw=0, torso_yaw=0, torso_pitch=0;
};
"""
    src += definition(players, "struct Sample\n{\n\tState s;") + ";\n" + definition(players, "struct Track\n{\n\txr_deque<Sample> samples;") + ";\n"
    src += r"""
std::map<u16,Track> g_tracks;
bool interpolate(Track& t, u64 time, State& out) {
    if (t.samples.empty()) return false;
    assert(time==1900);
    out=t.samples.back().s;
    return true;
}
bool reached_placement=false;
"""
    torch = players.parent
    local = uncommented(definition(torch, "void CTorch::Update("))
    assert "if (!coop::players::aim_seat_light(actor, dir, right) && !m_bUseInertion && actor->HUDview())" in local
    for signature in ("void end_stream(", "bool seated_angles(", "bool aim_seat_light(CActor* actor, Fvector& dir, Fvector& right)\n", "bool capture(State& s)", "bool avatar_view(u16 avatar_id, float& yaw, float& pitch)\n"):
        src += definition(players, signature) + "\n"
    src += drive[:placement] + "reached_placement=true; return true; }\n"
    src += r"""
bool near(float a, float b) { return std::abs(a-b)<.00001f; }
int main() {
    CActor& a=Level().actor;
    State s;
    assert(capture(s) && near(s.torso_yaw,.2f) && near(s.torso_pitch,-.3f));
    Fvector beam{-.3f,.4f}, right;
    assert(!aim_seat_light(&a,beam,right) && near(beam.h,-.3f));
    CCar car;
    a.car=&car;
    assert(capture(s));
    bool driver=near(s.torso_yaw,.6f) && near(s.torso_pitch,-.4f);
    mgr().online=false;
    assert(!aim_seat_light(&a,beam,right) && near(beam.h,-.3f));
    mgr().online=true;
    assert(aim_seat_light(&a,beam,right) && near(beam.h,s.torso_yaw) && near(beam.p,-s.torso_pitch) && right.h==42);
    CActor other;
    other.car=&car;
    assert(!aim_seat_light(&other,beam,right));
    car.cam.dir.length2=0.f;
    assert(!aim_seat_light(&a,beam,right));
    assert(capture(s) && near(s.torso_yaw,.2f) && near(s.torso_pitch,-.3f));
    car.cam.dir.length2=1.f;
    car.first=false;
    car.cam.dir={1.3f,-.9f};
    assert(capture(s));
    bool chase=near(s.torso_yaw,1.3f) && near(s.torso_pitch,0.f);
    assert(aim_seat_light(&a,beam,right) && near(beam.h,1.3f) && near(beam.p,0.f));
    a.car=nullptr;
    vehicles::passenger=true;
    a.cam.dir={1.1f,-.8f};
    assert(capture(s));
    bool passenger=near(s.torso_yaw,1.1f) && near(s.torso_pitch,.8f);
    assert(aim_seat_light(&a,beam,right) && near(beam.h,1.1f) && near(beam.p,-.8f));
    a.view=eacLookAt;
    assert(capture(s));
    bool external=near(s.torso_yaw,1.1f) && near(s.torso_pitch,0.f);
    assert(aim_seat_light(&a,beam,right) && near(beam.h,1.1f) && near(beam.p,0.f));
    vehicles::passenger=false;
    assert(!aim_seat_light(&a,beam,right));
    assert(capture(s) && near(s.torso_yaw,.2f) && near(s.torso_pitch,-.3f));

    CAI_Stalker proxy;
    float yaw=0, pitch=0;
    vehicles::doll=true;
    assert(drive_avatar(&proxy) && !avatar_view(14,yaw,pitch));
    Track& t=g_tracks[14];
    t.samples.push_back({s,1900});
    assert(drive_avatar(&proxy) && !reached_placement && !t.placed);
    bool observer=avatar_view(14,yaw,pitch) && near(yaw,.2f) && near(pitch,-.3f);
    vehicles::doll=false;
    vehicles::occupied=true;
    t.samples.back().s.torso_yaw=1.5f;
    assert(drive_avatar(&proxy) && !reached_placement && !t.placed);
    bool host=avatar_view(14,yaw,pitch) && near(yaw,1.5f);
    fprintf(stderr,"driver=%d chase=%d passenger=%d external=%d observer=%d host=%d\n",
            driver,chase,passenger,external,observer,host);
    assert(driver && chase && passenger && external && observer && host);
    end_stream(t);
    assert(!avatar_view(14,yaw,pitch));
    vehicles::occupied=false;
    assert(!drive_avatar(&proxy));
    t.samples.push_back({s,1900});
    assert(drive_avatar(&proxy) && reached_placement);
    assert(!t.seat_view);
}
"""
    path = module_work / "seat.cpp"
    path.write_text(src, encoding="utf-8")
    runner = build(module_work, "cl /nologo /EHsc /std:c++17", [path], module_work / "seat.exe")
    subprocess.run([runner], check=True, timeout=30)
