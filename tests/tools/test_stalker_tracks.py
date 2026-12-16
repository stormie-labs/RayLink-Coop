"""Advance the host's unseen stalker by the same clock as its rendered copy.

Compile the real scheduler viewer list, animation hook and renderer clock. A
missing update freezes the motion sent to the guest, while advancing twice
would make a visible motion run at double speed.
"""
import subprocess

import pytest

from native_slice import ROOT, build, definition


@pytest.fixture(scope="module")
def tracks(module_work):
    src = ROOT / "engine/src"
    game = src / "xrGame"
    view = definition(src / "xrEngine", "namespace shedule_viewers\n{\nnamespace\n{")
    hook = definition(game, "IC void CStalkerAnimationManager::update_tracks()")
    clock = definition(src / "Layers/xrRender", "void CKinematicsAnimated::UpdateTracks()")
    gate = definition(game / "coop", "bool undrawn_tracks(bool waited, const Fvector& at)\n")
    crow = definition(game, "BOOL CCustomMonster::AlwaysTheCrow()")
    test = PROBE.replace("@CROW@", crow).replace("@VIEWS@", view).replace("@GATE@", gate)
    test = test.replace("@CLOCK@", clock).replace("@HOOK@", hook)
    unit = module_work / "motion.cpp"
    unit.write_text(test, encoding="utf-8")
    return build(module_work, "cl /nologo /EHsc /std:c++17 /O2", [unit],
                 module_work / "motion.exe", [src])


@pytest.mark.parametrize("role", ["host", "map", "solo", "client", "facing", "fight"])
def test_motion_clock_is_independent_of_host_camera(tracks, role):
    subprocess.run([tracks, role], check=True, timeout=10)


PROBE = r"""
#include <atomic>
#include <initializer_list>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include "xrCoop/coop_viewers.h"
using u32 = uint32_t;
using u64 = uint64_t;
struct Fvector {
    float x=0, y=0, z=0;
    float distance_to_sqr(const Fvector& v) const {return (x-v.x)*(x-v.x);}
    float distance_to(const Fvector& v) const {return std::sqrt(distance_to_sqr(v));}
};
struct { Fvector vCameraPosition; u32 dwTimeGlobal=0; } Device;
constexpr float CROW_RADIUS=30;
#define ENGINE_API
#include "xrEngine/sheduler_viewers.h"
@VIEWS@
using BOOL = int;
struct CCustomMonster {
    Fvector position{0,0,-75};
    bool alive=true, combat=true;
    bool g_Alive() const { return alive; }
    bool is_base_monster_with_enemy() const { return combat; }
    const Fvector& Position() const { return position; }
    BOOL AlwaysTheCrow();
};
@CROW@
bool g_dedicated_server=false;
namespace coop::npc_ai {
int g_headless_tracks=1;
struct { u64 asked=0, waited=0, undrawn=0; } g_tracks;
@GATE@
}
#define _DBG_SINGLE_USE_MARKER
#define RDEVICE Device
struct CKinematicsAnimated {
    using Callback=bool(float, CKinematicsAnimated&);
    Callback* GetUpdateTracksCalback() {return nullptr;}
    u32 Update_LastTime=0;
    float phase=0;
    void LL_UpdateTracks(float dt, bool, bool) {phase+=dt;}
    void UpdateTracks();
};
@CLOCK@
#define IC inline
struct CStalkerAnimationManager {
    CKinematicsAnimated* m_skeleton_animated;
    bool callback=false;
    Fvector position{300,0,0};
    Fvector Position() const {return position;}
    CStalkerAnimationManager& object() {return *this;}
    bool need_update() const {return callback;}
    void update_tracks();
};
@HOOK@
#define CHECK(x) do { if (!(x)) {std::fprintf(stderr,"%s at %u ms\n",#x,Device.dwTimeGlobal);return 1;} } while(false)
int main(int argc, char** argv) {
    if (argc!=2) return 2;
    const bool host=std::strcmp(argv[1],"host")==0;
    g_dedicated_server=std::strcmp(argv[1],"map")==0;
    const Fvector guest{299,0,0};
    CKinematicsAnimated skeleton;
    CStalkerAnimationManager npc{&skeleton};
    if (std::strcmp(argv[1],"fight")==0) {
        const Fvector viewer{0,0,0}, forward{0,0,1};
        CCustomMonster m;
        CHECK(!m.AlwaysTheCrow());
        shedule_viewers::set_views(&viewer,&forward,1,100,60);
        CHECK(m.AlwaysTheCrow());
        m.combat=false;
        CHECK(!m.AlwaysTheCrow());
        m.combat=true;
        m.alive=false;
        CHECK(!m.AlwaysTheCrow());
        m.alive=true;
        m.position.z=-101;
        CHECK(!m.AlwaysTheCrow());
        m.position.z=-75;
        shedule_viewers::set_views(&viewer,&forward,1,70,60);
        CHECK(!m.AlwaysTheCrow());
        shedule_viewers::set_views(&viewer,&forward,1,100,40);
        CHECK(!m.AlwaysTheCrow());
        shedule_viewers::set_views(&viewer,&forward,1,100,0);
        CHECK(!m.AlwaysTheCrow());
        shedule_viewers::set_views(&viewer,&forward,1,100,60);
        Device.dwTimeGlobal+=coop::viewers::kFreshMs+1;
        CHECK(!m.AlwaysTheCrow());
        return 0;
    }
    if (std::strcmp(argv[1],"facing")==0) {
        Device.dwTimeGlobal=16;
        const Fvector players[]={{200,0,0},{375,0,0}};
        const Fvector forward[]={{0,0,1},{-1,0,0}};
        const Fvector target{300,0,0};
        shedule_viewers::set_views(players,forward,2,100,60);
        CHECK(shedule_viewers::frame_update(target));
        CHECK(shedule_viewers::animation_update(target));
        npc.update_tracks();
        CHECK(skeleton.phase>0);
        CHECK(!shedule_viewers::frame_update({450,0,0}));
        CHECK(!shedule_viewers::frame_update({200,0,-80}));
        CHECK(shedule_viewers::frame_update({200,0,99}));
        CHECK(!shedule_viewers::frame_update({200,0,101}));
        CHECK(shedule_viewers::frame_update({200,0,-59}));
        CHECK(!shedule_viewers::frame_update({200,90,0}));
        Device.dwTimeGlobal+=coop::viewers::kFreshMs+1;
        CHECK(!shedule_viewers::frame_update(target));
        shedule_viewers::set_views(players,nullptr,2,100,60);
        CHECK(!shedule_viewers::frame_update(target));
        const Fvector turned[]={{0,0,-1},{1,0,0}};
        shedule_viewers::set_views(players,turned,2,100,60);
        CHECK(!shedule_viewers::frame_update(target));
        CHECK(shedule_viewers::frame_update({450,0,0}));
        CHECK(shedule_viewers::frame_update({200,0,-100}));
        CHECK(!shedule_viewers::animation_update({200,0,80}));
        const Fvector unknown[]={{0,0,0},{0,0,0}};
        shedule_viewers::set_views(players,unknown,2,100,60);
        CHECK(!shedule_viewers::animation_update(target));
        CHECK(shedule_viewers::frame_update({325,0,0}));
        shedule_viewers::set_views(players,forward,2,100,0);
        CHECK(!shedule_viewers::frame_update({325,0,0}));
        shedule_viewers::set_views(players,forward,2,0,60);
        CHECK(!shedule_viewers::frame_update({325,0,0}));
        for (float radius : {0.f, 40.f}) {
            shedule_viewers::set_views(players,forward,2,100,radius);
            CHECK(!shedule_viewers::frame_update(target));
        }
        shedule_viewers::set_views(players,forward,2,160,120);
        CHECK(shedule_viewers::frame_update({200,0,-115}));
        CHECK(!shedule_viewers::frame_update({200,0,121}));
        shedule_viewers::set_views(players,forward,2,70,60);
        CHECK(!shedule_viewers::frame_update(target));
        shedule_viewers::set_views(players,forward,2,200,60);
        CHECK(!shedule_viewers::frame_update({200,0,101}));
        shedule_viewers::clear();
        CHECK(!shedule_viewers::frame_update(target));
        return 0;
    }
    // The guest is next to the NPC. The host looks away for 20 frames,
    // looks back for 10, and turns away again. The map never draws.
    for (int step=1;step<=40;++step) {
        Device.dwTimeGlobal+=16;
        if (host) shedule_viewers::set_views(&guest,nullptr,1,100,60);
        npc.update_tracks();
        if (host && step>20 && step<=30) skeleton.UpdateTracks();
        const float expected=(host || g_dedicated_server) ? 0.016f*step : 0.f;
        CHECK(std::abs(skeleton.phase-expected)<0.0001f);
    }
    CHECK(shedule_viewers::stats().frame_queries==0);
    // Disabled headless policy, distant, stale, and disconnected viewers.
    coop::npc_ai::g_headless_tracks=0;
    float before=skeleton.phase;
    npc.position.x=400;
    Device.dwTimeGlobal+=16;
    npc.update_tracks();
    CHECK(skeleton.phase==before);
    npc.position.x=300;
    Device.dwTimeGlobal+=coop::viewers::kFreshMs+1;
    npc.update_tracks();
    CHECK(skeleton.phase==before);
    shedule_viewers::clear();
    Device.dwTimeGlobal+=16;
    npc.update_tracks();
    CHECK(skeleton.phase==before);
    npc.callback=true;
    npc.update_tracks();
    CHECK(skeleton.phase>before);
    return 0;
}
"""
