"""Replay a missing snapshot in the receiving copy without delaying game state."""
import subprocess

from native_slice import ROOT, build, definition


def test_snapshot_gap_motion_and_state(module_work):
    src = ROOT / "engine/src/xrGame/coop"
    receive = definition(src, "void client_on_snapshot(PeerId, Reader& r)\n{")
    drive = definition(src, "bool drive_mirror(CGameObject* obj, mirror_pose::Book& book)\n{")
    note = receive.index("note_motion_gap(t, now, remote_time, s.health)")
    assert receive.index("continue; // latest wins") < note < receive.index("t.last_remote = remote_time")
    assert drive.index("show_motion(it->second, now, s)") < drive.index("obj->XFORM().set(xform)")
    parts = [
        definition(src, "struct Shown\n{\n\tconst MirrorSample*") + ";",
        definition(src, "void note_motion_gap("),
        definition(src, "bool interpolate(const MirrorTrack& t,"),
        definition(src, "bool show_motion("),
    ]
    unit = module_work / "resume.cpp"
    unit.write_text(PROBE.replace("@SOURCE@", "\n".join(parts)), encoding="utf-8")
    program = build(module_work, "cl /nologo /EHsc /std:c++17 /O2", [unit], module_work / "resume.exe")
    subprocess.run([program], check=True, timeout=10)


PROBE = r"""
#include <algorithm>
#include <cstdlib>
#include <vector>
#include <cmath>
using u64 = unsigned long long;
using u32 = unsigned;
constexpr u32 kInterpDelayMs=120, kSnapshotIntervalMs=66;
#define check(x) do { if (!(x)) std::exit(__LINE__); } while (false)
static unsigned rotations;
struct Point {
    float x=0;
    void lerp(Point a,Point b,float k) { x=a.x+(b.x-a.x)*k; }
    void slerp(Point a,Point b,float k) { ++rotations; lerp(a,b,k); }
};
float angle_lerp(float a,float b,float k){return a+(b-a)*k;}
float clampr(float x,float a,float b){return std::clamp(x,a,b);}
struct MirrorSample {
    u64 local_time;
    Point pos;
    float health=1, yaw=0;
    Point aim[3]{};
};
struct MirrorTrack {
    std::vector<MirrorSample> samples;
    u64 motion_until=0;
    u32 last_remote=1000;
};
using Fvector = Point;
using Fquaternion = Point;
@SOURCE@
int main() {
    MirrorTrack t;
    Shown s;
    check(!show_motion(t,1000,s));
    note_motion_gap(t,1500,1500,1.f);
    check(t.motion_until==0);
    t.samples.push_back({1000,{0}});
    note_motion_gap(t,1300,1078,1.f);
    check(t.motion_until==0);
    note_motion_gap(t,1110,1156,1.f);
    check(t.motion_until==0);
    note_motion_gap(t,1121,1131,1.f);
    check(t.motion_until==0);
    note_motion_gap(t,1121,1132,1.f);
    check(t.motion_until==1124);
    note_motion_gap(t,1320,1300,1.f);
    check(t.motion_until==1518);
    t.samples.push_back({1300,{3},0.5f});
    rotations=0;
    check(show_motion(t,1320,s));
    check(rotations==3);
    check(std::abs(s.pos.x-1.34f)<0.001f);
    check(s.sample==&t.samples.back());
    float x=s.pos.x;
    for(u64 now=1321;now<=1518;++now) {
        Shown original;
        check(interpolate(t,now-kInterpDelayMs,original));
        check(show_motion(t,now,s));
        check(s.sample==original.sample && s.pos.x>=x && s.pos.x<=original.pos.x);
        x=s.pos.x;
    }
    check(x==3);
    t.motion_until=1550;
    check(show_motion(t,1420,s));
    check(s.pos.x<3 && s.sample==&t.samples.back());
    t.motion_until=1600;
    note_motion_gap(t,1519,1378,0.f);
    check(t.motion_until==0);
    t.samples.back().health=0;
    note_motion_gap(t,1620,1600,1.f);
    check(t.motion_until==0);
    t.samples.back().health=1;
    t.last_remote=0xffffff80u;
    note_motion_gap(t,1430,32,1.f);
    check(t.motion_until==1460);
}
"""
