"""An accepted position wakes a moving copy at any distance, even behind the camera."""
import subprocess

from native_slice import ROOT, build, definition


def test_snapshot_schedules_motion_without_moving_the_copy(module_work):
    src = ROOT / "engine/src/xrGame/coop"
    receive = definition(src, "void client_on_snapshot(PeerId, Reader& r)\n{")
    drive = definition(src, "bool drive_mirror(CGameObject* obj, mirror_pose::Book& book)\n{")
    pending = drive.split("MirrorTrack& track = it->second;", 1)[1].split("const attachments::State& attached", 1)[0]
    helper = ""
    if "schedule_motion(" in receive or "schedule_motion(" in pending:
        helper = definition(src, "void schedule_motion(")
    body = receive.split("g_pose_gap_said = false;", 1)[1].rsplit("}", 2)[0]
    unit = module_work / "motion.cpp"
    probe = PROBE.replace("@HELPER@", helper).replace("@APPLY@", body).replace("@PENDING@", pending)
    unit.write_text(probe, encoding="utf-8")
    program = build(module_work, "cl /nologo /EHsc /std:c++17 /O2", [unit],
                    module_work / "motion.exe", [])
    subprocess.run([program], check=True, timeout=10)


PROBE = r"""
#include <cstdlib>
#define check(x) do { if (!(x)) std::exit(__LINE__); } while (false)
#include <vector>
struct Point {
    float z;
    float distance_to_sqr(const Point& other) const { return (z-other.z)*(z-other.z); }
};
struct CGameObject {
    Point pos{-70};
    bool remote = true;
    int wakes = 0;
    const Point& Position() const { return pos; }
    void MakeMeCrow() { ++wakes; }
};
struct CSE_ALifeDynamicObject {};
template<class T> T smart_cast(void*) { return nullptr; }
namespace world {
    CGameObject* current = nullptr;
    CGameObject* object_here(int) { return current; }
    void* alife_entity(int) { return nullptr; }
}
namespace remote {
    bool is_remote_creature(CGameObject* p) { return p->remote; }
}
namespace spawn_commit {
    int repairs = 0;
    void repair_mirror(CSE_ALifeDynamicObject*) { ++repairs; }
}
struct Sample { Point pos; float health=1.f; };
struct Track { std::vector<Sample> samples; };
using MirrorTrack = Track;
@HELPER@
void advance(CGameObject* obj, float z, float health=1.f) {
    Track track{{Sample{Point{z},health}}};
    @PENDING@
}
void apply(bool alive, float z) {
    int id = 42;
    Track t{{Sample{Point{z}}}};
    @APPLY@
}
int main() {
    apply(false, -69);
    check(spawn_commit::repairs == 0);
    apply(true, -69);
    check(spawn_commit::repairs == 1);
    CGameObject obj;
    world::current = &obj;
    apply(true, -70);
    apply(true, -70.001f);
    apply(false, -69);
    check(obj.wakes == 0);
    apply(true, -130);
    check(obj.wakes == 1 && obj.pos.z == -70);
    obj.wakes = 0;
    obj.remote = false;
    apply(true, -69);
    check(obj.wakes == 0);
    obj.remote = true;
    apply(true, -69);
    check(obj.wakes == 1);
    obj.pos.z = -69.75f;
    advance(&obj, -69);
    check(obj.wakes == 2);
    check(obj.pos.z == -69.75f);
    advance(&obj, -69.75f);
    advance(&obj, -69, 0.f);
    check(obj.wakes == 2);
    advance(&obj, -130);
    check(obj.wakes == 3 && obj.pos.z == -69.75f);
    obj.pos.z = -130;
    advance(&obj, -130);
    check(obj.wakes == 3);
    obj.pos.z = 0.f;
    apply(true, 0.02f);
    advance(&obj, -0.02f);
    check(obj.wakes == 3);
    apply(true, 0.021f);
    advance(&obj, -0.021f);
    check(obj.wakes == 5 && obj.pos.z == 0.f);
    check(spawn_commit::repairs == 1);
}
"""
