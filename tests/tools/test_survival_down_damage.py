"""What shortens the bleed-out of a player who is down.

A player who is down has his health pinned at kDownHealth; a condition update that takes it lower is damage, and damage
shortens his bleed-out (coop_survival.cpp local_frame). In G.A.M.M.A. psy damage drives the psy health of arszi_psy below zero,
and arszi_psy then writes health 0 into the actor every two game seconds (set_health_ex(0)) for as long as it stays there.
Counted as damage, each such write would take a second off the bleed-out every third of a real second. A value a script
writes straight into the health of a player who is already down is a kill of him, and a kill of a down player takes
nothing (intercept_actor_kill): only the condition update's own loss (a hit, change_health, bleeding) counts.

The slice runs the engine's actor_condition_hook over stubs on the machine of each kind of player (the owner of his own life
decides it, in both modes: the co-op host's own game and a co-op client, a player of a server world). It also checks that
CActorCondition::UpdateCondition calls the hook so, and that a psy phantom leaves a player who is down, as an aura and a
controller do (CPhantom::PsyHit)."""
import re
import subprocess

import pytest

from native_slice import ROOT, build, definition

ENGINE = ROOT / "engine" / "src"
GAME = ENGINE / "xrGame"
PLAYERS = ["coop_host", "coop_client", "server_client"]


@pytest.fixture(scope="module")
def runner(module_work):
    hook = definition(GAME / "coop", "void actor_condition_hook(CActorCondition& c, ConditionStep at)\n{")
    cpp = module_work / "down_damage.cpp"
    steps = definition(GAME / "coop", "enum class ConditionStep : u8")
    cpp.write_text(HARNESS.replace("@CONDITION_STEP@", steps).replace("@HOOK@", hook), encoding="utf-8")
    coop = ENGINE / "xrCoop"
    return build(module_work, "cl /nologo /std:c++17 /EHsc /utf-8", [cpp], module_work / "down_damage.exe",
                 includes=[ROOT / "tests", coop])


@pytest.mark.parametrize("mode", PLAYERS)
@pytest.mark.parametrize("case", ["script_zero_while_down", "update_loss_while_down", "script_zero_while_alive",
                                  "huge_update_loss_while_down", "script_and_update_loss"])
def test_down_damage(runner, mode, case):
    done = subprocess.run([str(runner), mode, case], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stdout + done.stderr


def test_update_condition_tells_the_hook_where_it_is_called():
    """The first line sees what was written into the health since the last update; the line after
    inherited::UpdateCondition() sees the update's own change."""
    body = definition(GAME, "void CActorCondition::UpdateCondition()\n{")
    calls = re.findall(r"coop::survival::actor_condition_hook\(\*this(?:, ([\w:]+))?\);", body)
    assert calls == ["coop::survival::ConditionStep::Start", "coop::survival::ConditionStep::Update"], calls
    assert body.index("ConditionStep::Start") < body.index("inherited::UpdateCondition();") < body.index("ConditionStep::Update")


def test_phantom_leaves_a_player_who_is_down():
    """CPhantom::PsyHit: the decider's copy strikes, and not a player who is down (as monster_aura.cpp and
    controller_psy_hit.cpp leave him)."""
    body = definition(GAME, "void CPhantom::PsyHit(")
    guard = body.find("coop::npc_ai::player_down(object)")
    assert guard >= 0 and guard < body.index("u_EventSend(P)"), body


HARNESS = r'''
#include "support/fake_mode.h"

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <string>


using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
template <class T> T _min(T a, T b) { return a < b ? a : b; }

struct Owner { bool local = true; bool Local() const { return local; } };
struct CActorCondition
{
    float health = 1.f, radiation = 0.f;
    Owner owner;
    float GetHealth() const { return health; }
    float GetRadiation() const { return radiation; }
    void SetRadiation(float r) { radiation = r; }
    const Owner& object() const { return owner; }
};

namespace coop {
t::FakeMode* current_mode;
Mode& mode() { return *current_mode; }
namespace health_ledger { void coop_set_health(CActorCondition& c, float v) { c.health = v; } }
namespace survival {
enum class Life : u8 { Alive, Wounded, Dead, Spectating, Respawning };
@CONDITION_STEP@;
constexpr float kDownHealth = 0.01f;
bool live() { return true; } // every row run here plays a character in a live session (the host's game, a client)
std::atomic<u8> g_hook_life{u8(Life::Alive)};
std::atomic<const CActorCondition*> g_hook_owner{nullptr};
float g_hook_rad = 0.f;
std::atomic<bool> g_hook_fell{false};
std::atomic<u32> g_hook_damage{0};

@HOOK@
}
}

using namespace coop::survival;

int main(int argc, char** argv)
{
    if (argc != 3)
        return 2;
    t::FakeMode m(t::mode_case(argv[1]));
    coop::current_mode = &m;
    const std::string kind = argv[2];
    CActorCondition c;
    bool ok = false;
    if (kind == "script_zero_while_alive")
    {
        c.health = 0.f; // a script's set_health_ex(0) on a standing player: he falls
        actor_condition_hook(c, ConditionStep::Start);
        ok = g_hook_fell.load() && g_hook_life.load() == u8(Life::Wounded) && c.health == kDownHealth;
    }
    else
    {
        g_hook_life.store(u8(Life::Wounded));
        g_hook_owner.store(&c);
        c.health = kDownHealth;
        if (kind == "script_zero_while_down")
        {
            // arszi_psy writes 0 every two game seconds while its psy health is below zero: ten such writes
            for (int i = 0; i < 10; ++i)
            {
                c.health = 0.f;
                actor_condition_hook(c, ConditionStep::Start);
                actor_condition_hook(c, ConditionStep::Update); // the update that follows changes nothing
            }
            ok = g_hook_damage.load() == 0 && c.health == kDownHealth;
        }
        else if (kind == "script_and_update_loss")
        {
            for (int i = 0; i < 180; ++i)
            {
                c.health = 0.f;
                actor_condition_hook(c, ConditionStep::Start);
                if (i == 90)
                    c.health = 0.f;
                actor_condition_hook(c, ConditionStep::Update);
            }
            ok = g_hook_damage.load() == 10 && c.health == kDownHealth;
        }
        else if (kind == "update_loss_while_down")
        {
            actor_condition_hook(c, ConditionStep::Start);
            c.health = 0.f; // a hit taken in this update
            actor_condition_hook(c, ConditionStep::Update);
            ok = g_hook_damage.load() == 10 && c.health == kDownHealth;
        }
        else if (kind == "huge_update_loss_while_down")
        {
            actor_condition_hook(c, ConditionStep::Start);
            c.health = -1e30f;
            actor_condition_hook(c, ConditionStep::Update);
            ok = g_hook_damage.load() == 100000 && c.health == kDownHealth;
        }
    }
    std::printf("%s %s %s: damage %u, health %.3f, fell %d\n", ok ? "PASS" : "FAIL", argv[1], argv[2], g_hook_damage.load(),
        c.health, int(g_hook_fell.load()));
    return ok ? 0 : 1;
}
'''
