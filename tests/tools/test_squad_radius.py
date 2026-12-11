"""Exercise stock ALife entry and exit and the map grant radius with a dispersed squad."""

import subprocess

import pytest

from native_slice import ROOT, build, declaration, definition, scratch

GAME = ROOT / "engine/src/xrGame"
GROUP = GAME / "alife_online_offline_group.cpp"
DYNAMIC = GAME / "alife_dynamic_object.cpp"
CORE = GAME / "coop/coop_alife.cpp"
TRANSFER = GAME / "coop/srv/coop_levels_xfer.cpp"

STUBS = r"""
#include <algorithm>
#include <cmath>
#include <map>
#include <string>
#define VERIFY3(condition, message, name) ((void)0)
constexpr float flt_max = 1e30f;
using std::min;
template<class T> T _min(T a, T b) { return min(a,b); }
template<class T, class U> T smart_cast(U* p) { return dynamic_cast<T>(p); }
struct CSE_ALifeDynamicObject;
struct CSE_ALifeSchedulable { bool need_update(CSE_ALifeDynamicObject*) {return true;} };
struct World {
    bool online=false;
    World& scheduled(){return *this;}
    bool object(int,bool){return false;}
    void add(CSE_ALifeDynamicObject*){}
    void remove(CSE_ALifeDynamicObject*){}
    void switch_online(CSE_ALifeDynamicObject*){online=true;}
    void switch_offline(CSE_ALifeDynamicObject*){online=false;}
    float online_distance(){return 100;}
    float offline_distance(){return 150;}
} world;
struct CSE_ALifeDynamicObject {
    virtual ~CSE_ALifeDynamicObject()=default;
    int ID=1;
    float o_Position=300;
    bool can_switch_online(){return true;}
    bool can_switch_offline(){return true;}
    void on_failed_switch_online(){}
    World& alife(){return world;}
    void try_switch_online();
};
struct CSE_ALifeOnlineOfflineGroup : CSE_ALifeDynamicObject {
    using inherited1=CSE_ALifeDynamicObject;
    using MEMBERS=std::map<int,CSE_ALifeDynamicObject*>;
    MEMBERS m_members;
    const MEMBERS& squad_members() const {return m_members;}
    void try_switch_online();
    void try_switch_offline();
};
namespace coop {
enum class SwitchVote {Default,Online,Offline};
SwitchVote vote=SwitchVote::Default;
SwitchVote client_switch_vote(int){return vote;}
SwitchVote switch_vote(CSE_ALifeDynamicObject*){return vote;}
struct Manager {bool running=true; bool active() const {return running;}} manager;
Manager& mgr(){return manager;}
float observer_distance(float pos){return std::abs(pos);}
namespace squad { bool bound(const CSE_ALifeOnlineOfflineGroup&); }
namespace spawn_commit { bool held=false; bool held_back(const CSE_ALifeOnlineOfflineGroup*){return held;} }
}
"""

CASES = r"""
int main(int, char** argv) {
    std::string mode=argv[1];
    CSE_ALifeDynamicObject leader, near;
    CSE_ALifeOnlineOfflineGroup g;
    g.m_members={{1,&leader},{2,&near}};
    near.o_Position=100;
    if (mode=="host_entry") {
        g.try_switch_online();
        if (!world.online) return 1;
        near.o_Position=150;
        g.try_switch_offline();
        if (!world.online) return 2;
        near.o_Position=151;
        g.try_switch_offline();
        return world.online ? 3 : 0;
    }
    if (mode=="map_grant") {
        if (grant_distance(&g)!=100 || grant_distance(&leader)!=300) return 4;
        g.o_Position=0;
        near.o_Position=151;
        return grant_distance(&g)==151 ? 0 : 5;
    }
    if (mode=="held_back") {
        coop::spawn_commit::held=true;
        g.try_switch_online();
        if (world.online) return 10;
        coop::spawn_commit::held=false;
        g.try_switch_online();
        return world.online ? 0 : 11;
    }
    if (mode=="solo") {
        coop::manager.running=false;
        g.try_switch_online();
        return world.online ? 6 : 0;
    }
    if (mode=="unbound_entry" || mode=="unbound_exit") {
        bool enter=mode=="unbound_entry";
        coop::vote=enter ? coop::SwitchVote::Online : coop::SwitchVote::Offline;
        world.online=!enter;
        g.m_members[2]=nullptr;
        if(enter) g.try_switch_online(); else g.try_switch_offline();
        if(world.online==enter) return 7;
        g.m_members[2]=&near;
        if(enter) g.try_switch_online(); else g.try_switch_offline();
        return world.online==enter ? 0 : 8;
    }
    return 9;
}
"""


@pytest.fixture(scope="module")
def squad_runner():
    core = CORE.read_text(encoding="utf-8-sig")
    pieces = [STUBS, "namespace coop {"]
    for signature in ("bool squad::bound(", "float switch_distance("):
        pieces.append(definition(core, signature))
    pieces.extend(["}", definition(DYNAMIC, "void CSE_ALifeDynamicObject::try_switch_online()"),
                   definition(GROUP, "void CSE_ALifeOnlineOfflineGroup::try_switch_online()"),
                   definition(GROUP, "void CSE_ALifeOnlineOfflineGroup::try_switch_offline()"),
                   "namespace coop { float grant_distance(CSE_ALifeDynamicObject* e) {",
                   declaration(definition(TRANSFER, "bool xfer_stock_rules("), "const float distance ="),
                   "return distance; } } using coop::grant_distance;", CASES])
    with scratch("squad-radius") as work:
        cpp = work / "squad.cpp"
        cpp.write_text("\n".join(pieces), encoding="utf-8")
        yield build(work, "cl /nologo /EHsc /std:c++17 /utf-8 /W4", [cpp], work / "squad.exe")


@pytest.mark.parametrize("scenario", ["host_entry", "map_grant", "held_back", "solo", "unbound_entry", "unbound_exit"])
def test_squad_switch(squad_runner, scenario):
    subprocess.run([squad_runner, scenario], check=True, timeout=10)
