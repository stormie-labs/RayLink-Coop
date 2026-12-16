"""Run the game's phantom transitions with independently removable player bodies."""
import subprocess

import pytest

from native_slice import ROOT, build, definition, scratch

pytestmark = pytest.mark.native


def test_phantom_lost_target():
    owner = ROOT / "engine/src/xrGame/ai/phantom"
    methods = ["net_Relcase", "SwitchToState_internal", "UpdateFlyMedia", "UpdateCL"]
    source = MODEL + "\n".join(definition(owner, "void CPhantom::" + name + "(") for name in methods)
    with scratch("phantom-target") as work:
        unit = work / "flight.cpp"
        unit.write_text(source + CHECKS, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit], work / "flight.exe")
        subprocess.run([exe], cwd=work, check=True, timeout=10)


MODEL = r"""
#include <cstdio>
#include <string>
enum {FALSE, TRUE, sm_Looped};
struct Fvector {
    int x = 0;
    Fvector& sub(Fvector, Fvector) { return *this; }
    Fvector& normalize_safe() { return *this; }
    Fvector& mul(float) { return *this; }
    int distance_to_sqr(Fvector o) const { return (x-o.x)*(x-o.x); }
};
int _sqr(int x) { return x*x; }
struct Fmatrix { Fvector c; };
struct CObject {
    Fvector pos;
    Fvector Position() const { return pos; }
    void Center(Fvector& out) const { out=pos; }
    bool scheduled{};
    void UpdateCL() {}
    void MakeMeCrow() { scheduled=true; }
    void net_Relcase(CObject*) {}
};
struct Scene {
    CObject* local{};
    CObject* CurrentEntity() { return local; }
} scene;
Scene& Level() { return scene; }
namespace coop {
    struct Session {
        bool live{};
        bool active() const { return live; }
    } session;
    Session& mgr() { return session; }
}
namespace coop::npc_ai {
    CObject* nearest{};
    CObject* phantom_target(Fvector) { return nearest; }
}
struct IKinematicsAnimated {
    template<class... T> void PlayCycle(T...) {}
};
template<class T> T smart_cast(T v) { return v; }
struct Sound {
    template<class... T> void play_at_pos(T...) {}
    bool _feedback() { return false; }
    void set_position(Fvector) {}
    void stop() {}
};
struct SStateData { Sound sound; std::string particles; int motion{}; };
struct Effect { void UpdateParent(Fmatrix, Fvector) {} };
namespace Particles::Details { void Destroy(Effect*& v) { v=nullptr; } }
struct Callback {
    bool empty() const { return true; }
    void operator()() {}
    Callback& operator=(int) { return *this; }
    template<class T> void bind(T*, void(T::*)()) {}
};
struct CPhantom : CObject {
    using inherited=CObject;
    enum EState { stIdle, stBirth, stFly, stContact, stShoot };
    EState m_CurState=stBirth, m_TgtState=stBirth;
    void UpdateCL();
    SStateData m_state_data[5];
    CObject* m_enemy{};
    CObject* hit{};
    Effect* m_fly_particles{};
    Callback UpdateEvent;
    float fContactHit{}, fSpeed{};
    int steps{}, last{};
    IKinematicsAnimated model;
    IKinematicsAnimated* Visual() { return &model; }
    Fmatrix XFORM_center() { return {}; }
    int Radius() { return 2; }
    void PsyHit(CObject* o, float) { hit=o; }
    void UpdatePosition(Fvector v) { ++steps; last=v.x; }
    Effect* PlayParticles(const char*, bool, Fmatrix) { return nullptr; }
    static void animation_end_callback() {}
    void OnFlyState() {}
    void OnDeadState() {}
    void OnIdleState() {}
    void net_Relcase(CObject*);
    void SwitchToState_internal(EState);
    void UpdateFlyMedia();
};
"""

CHECKS = r"""
#define CHECK(x) if (!(x)) { std::fprintf(stderr, "failed: %s\n", #x); return 1; }
int main() {
    CPhantom offscreen;
    offscreen.UpdateCL();
    CHECK(!offscreen.scheduled)
    CObject actor{};
    scene.local=&actor;
    CPhantom solo;
    solo.SwitchToState_internal(CPhantom::stFly);
    CHECK(solo.m_enemy==&actor)
    solo.SwitchToState_internal(CPhantom::stContact);
    solo.net_Relcase(&actor);
    solo.UpdateFlyMedia();
    CHECK(solo.m_enemy==&actor && solo.steps==1)
    solo.net_Relcase(&actor);
    solo.SwitchToState_internal(CPhantom::stIdle);
    CHECK(solo.hit==&actor)
    coop::session.live=true;
    for (auto state : {CPhantom::stBirth, CPhantom::stFly, CPhantom::stContact, CPhantom::stIdle}) {
        offscreen.scheduled=false;
        offscreen.m_CurState=offscreen.m_TgtState=state;
        offscreen.UpdateCL();
        CHECK(offscreen.scheduled)
    }
    CObject departed{}, local{}, peer{};
    peer.pos.x=9;
    scene.local=&local;
    coop::npc_ai::nearest=&peer;
    CPhantom f;
    f.m_enemy=&departed;
    f.SwitchToState_internal(CPhantom::stFly);
    f.net_Relcase(&peer);
    CHECK(f.m_enemy==&departed)
    f.net_Relcase(&departed);
    CHECK(!f.m_enemy)
    f.UpdateFlyMedia();
    CHECK(f.m_enemy==&peer && f.steps==1 && f.last==9)
    f.SwitchToState_internal(CPhantom::stContact);
    f.net_Relcase(&peer);
    f.UpdateFlyMedia();
    f.SwitchToState_internal(CPhantom::stIdle);
    CHECK(!f.hit && !f.m_enemy && f.steps==1 && f.m_CurState==CPhantom::stIdle)
    CPhantom pending;
    scene.local=nullptr;
    coop::npc_ai::nearest=nullptr;
    pending.SwitchToState_internal(CPhantom::stFly);
    pending.UpdateFlyMedia();
    CHECK(pending.steps==0)
    coop::npc_ai::nearest=&peer;
    pending.UpdateFlyMedia();
    CHECK(pending.m_enemy==&peer && pending.steps==1)
    pending.SwitchToState_internal(CPhantom::stContact);
    pending.net_Relcase(&peer);
    coop::npc_ai::nearest=nullptr;
    pending.SwitchToState_internal(CPhantom::stIdle);
    CHECK(!pending.hit && pending.m_CurState==CPhantom::stIdle)
    CPhantom valid;
    valid.m_enemy=&local;
    valid.SwitchToState_internal(CPhantom::stContact);
    valid.SwitchToState_internal(CPhantom::stIdle);
    CHECK(valid.hit==&local)
}
"""
