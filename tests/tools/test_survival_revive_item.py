"""A revive takes one use of the reviver's medkit, not the whole medkit.

A G.A.M.M.A. medkit counts two uses (booster_multi, max_uses = 2); a revive is one use of it, as when its owner uses it. The
slice runs the engine's own host_on_revive_request (coop_survival.cpp) and death::host_spend_revive_item (coop_death.cpp) over
stubs, once per process kind that decides a revive: the co-op host (Coop) and, in a server world, the world server and a map
server (Server). A two-use medkit keeps one use and its
writer's change goes out as a decider's write (items::decider_wrote, as a script's set_remaining_uses); a medkit with one use
left, and an item that counts no uses, go whole."""
import subprocess

import pytest

from native_slice import ROOT, block, build

ENGINE = ROOT / "engine" / "src"
DECIDERS = ["coop_host", "world_server", "map_server"]


def survival_functions():
    game = ENGINE / "xrGame" / "coop"
    survival = (game / "coop_survival.cpp").read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    death = (game / "coop_death.cpp").read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    spend = block(death, "void host_spend_revive_item(") if "\nvoid host_spend_revive_item(" in death else ""
    return spend, block(survival, "void host_on_revive_request(")


@pytest.fixture(scope="module")
def runner(module_work):
    cpp = module_work / "revive_item.cpp"
    spend, request = survival_functions()
    cpp.write_text(HARNESS.replace("@DEATH@", spend).replace("@SURVIVAL@", request), encoding="utf-8")
    coop = ENGINE / "xrCoop"
    return build(module_work, "cl /nologo /std:c++17 /EHsc /utf-8", [cpp, coop / "coop_wire.cpp"],
                 module_work / "revive_item.exe", includes=[ROOT / "tests", coop])


@pytest.mark.parametrize("mode", DECIDERS)
@pytest.mark.parametrize("case", ["two_uses", "one_use", "no_uses"])
def test_revive_spends_one_use(runner, mode, case):
    done = subprocess.run([str(runner), mode, case], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stdout + done.stderr


HARNESS = r'''
#include "coop_revive_hold.h"
#include "coop_owner_rules.h"
#include "support/fake_mode.h"

#include <cstdio>
#include <cstring>
#include <map>
#include <string>

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using xr_string = std::string;
template<class K, class V> using xr_map = std::map<K, V>;

void Msg(const char*, ...) {}

// The items as the engine has them: an eatable counts its uses (CEatableItem::m_iRemainingUses).
struct CEatableItem
{
    u8 uses = 1, max_uses = 1;
    u8 GetRemainingUses() const { return uses; }
    void SetRemainingUses(u8 v) { if (v <= max_uses) uses = v; }
};
struct shared_str
{
    const char* s;
    const char* c_str() const { return s; }
};
struct CGameObject;
struct CInventoryItem
{
    CGameObject* owner = nullptr;
    CEatableItem* eat = nullptr;
    CEatableItem* cast_eatable_item() { return eat; }
    CGameObject& object() { return *owner; }
};
struct CGameObject
{
    unsigned destroyed = 0;
    CInventoryItem* item = nullptr;
    shared_str section{"medkit"};
    void DestroyObject() { ++destroyed; }
    shared_str cNameSect() const { return section; }
};
template <class T> T smart_cast(CGameObject* o);
template <> CInventoryItem* smart_cast<CInventoryItem*>(CGameObject* o) { return o ? o->item : nullptr; }

namespace coop {
t::FakeMode* current_mode;
Mode& mode() { return *current_mode; }
struct Manager { u64 now_ms() const { return 1000; } };
Manager mgr() { return {}; }

namespace items {
unsigned decider_writes;
owner::Setter written;
void decider_wrote(CInventoryItem*, owner::Setter what)
{
    ++decider_writes;
    written = what;
}
}

namespace death {
@DEATH@
}

namespace survival {
using revive::Refusal;
using revive::RefNone;
using revive::OpRevive;
constexpr u32 kRevivePendingMs = 5000;
struct { u64 requests_in = 0; } g_stat;
struct Hold
{
    void close() {}
    bool stop(u64, u16, u16) { return false; }
};
struct HostRec
{
    Hold hold;
    u64 revive_pending_until = 0;
};
xr_map<u16, HostRec> g_host;
struct { float revive_health = 0.5f; } g_world_rules;
CGameObject* medkit;
unsigned orders, answers, refusals;
const HostRec* host_rec_if(u16 id)
{
    const auto it = g_host.find(id);
    return it == g_host.end() ? nullptr : &it->second;
}
bool host_revive_busy(const HostRec*, u64, u16, u16) { return false; }
Refusal host_revive_verdict(u16, u16, u16, u16, bool, CGameObject*& item_obj)
{
    item_obj = medkit;
    return RefNone;
}
const char* refusal_text(u8) { return "refused"; }
void host_refuse(PeerId, u16, u8) { ++refusals; }
void host_tell_stopped(u16, u16, u16) {}
xr_string nick_of(u16) { return "player"; }
PeerId peer_of_character(u16) { return 7; }
void host_send_order(u16, const Writer&) { ++orders; }
void host_answer(PeerId, const Writer&) { ++answers; }

@SURVIVAL@
}
}

using namespace coop;

int main(int argc, char** argv)
{
    if (argc != 3)
        return 2;
    t::FakeMode m(t::mode_case(argv[1]));
    current_mode = &m;
    const std::string kind = argv[2];
    CEatableItem eat;
    CGameObject obj;
    CInventoryItem item;
    item.owner = &obj;
    obj.item = &item;
    if (kind == "two_uses")
    {
        eat.max_uses = 2;
        eat.uses = 2;
        item.eat = &eat;
    }
    else if (kind == "one_use")
    {
        eat.max_uses = 2;
        eat.uses = 1;
        item.eat = &eat;
    }
    survival::medkit = &obj;
    survival::host_on_revive_request(5, 7, 9, 3, 66);
    const bool revived = survival::orders == 1 && survival::answers == 1 && survival::refusals == 0;
    bool ok = revived;
    if (kind == "two_uses")
        ok = ok && obj.destroyed == 0 && eat.uses == 1 && items::decider_writes == 1 && items::written == owner::Setter::Uses;
    else
        ok = ok && obj.destroyed == 1 && items::decider_writes == 0;
    std::printf("%s %s %s: revived %d, destroyed %u, uses %u, decider writes %u\n", ok ? "PASS" : "FAIL", argv[1], argv[2],
        int(revived), obj.destroyed, unsigned(eat.uses), items::decider_writes);
    return ok ? 0 : 1;
}
'''
