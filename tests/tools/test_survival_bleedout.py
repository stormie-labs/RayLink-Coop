"""Run the owner's real frame, including the give-up key, the pause and the damage cut."""
import subprocess

import pytest

from native_slice import ROOT, build, declaration, definition

pytestmark = pytest.mark.native


def test_wounded_frame(module_work):
    source = ROOT / "engine/src"
    owner = source / "xrGame/coop"
    constants = ("kDamageMsPerHealth", "kStateRefreshMs", "kRaisedRefreshMs", "kGiveUpHoldMs")
    parts = [PRELUDE, definition(owner, "enum class Life : u8") + ";"]
    parts.extend(declaration(owner, "constexpr u32 " + name + " =") for name in constants)
    parts.extend([WORLD, definition(owner, "void local_frame(CActor* a, u64 t)"), CASES])
    unit = module_work / "bleedout.cpp"
    unit.write_text("\n".join(parts), encoding="utf-8")
    exe = build(module_work, "cl /nologo /std:c++17 /EHsc /utf-8", [unit], module_work / "bleedout.exe",
                includes=[source / "xrCoop"])
    subprocess.run([exe], check=True, timeout=10)


PRELUDE = r"""
#include <atomic>
#include <cstdio>
#include "coop_revive_hold.h"
using namespace coop;
using u8 = uint8_t;
using u32 = uint32_t;
using u64 = uint64_t;
"""

WORLD = r"""
struct CActor {};
struct Player {
    Life life = Life::Wounded;
    u64 bleed_end = 11000, last_sent = 0, giveup_start = 0, evac_end = 0, respawn_at = 0;
    uint16_t seq = 1;
    bool giveup_armed = false;
    revive::LiftView lift;
    revive::BleedPause bleed_pause;
} g_me;
std::atomic<bool> g_hook_fell{false};
std::atomic<u32> g_hook_damage{0};
enum Action { kUSE };
bool held = false;
bool action_down(Action) { return held; }
void enter_wounded(CActor*, u64) { g_me.life = Life::Wounded; }
void enter_dead(CActor*, u64) { g_me.life = Life::Dead; }
void send_my_state(u64) {}
void hold_controls(CActor*) {}
void evacuated_frame(CActor*, u64) {}
void spectate_frame(u64) {}
void newchar_frame(u64) {}
void finish_respawn(CActor*, u64) {}
"""

CASES = r"""
#define CHECK(x) if (!(x)) { std::fprintf(stderr, "failed at %d: %s\n", __LINE__, #x); return 1; }
int main() {
    CActor actor;
    local_frame(&actor, 10999);
    CHECK(g_me.life == Life::Wounded)
    local_frame(&actor, 11000);
    CHECK(g_me.life == Life::Dead)

    // Holding use from before the fall must not count as giving up.
    g_me = Player{};
    held = true;
    local_frame(&actor, 1000);
    local_frame(&actor, 4200);
    CHECK(g_me.life == Life::Wounded && !g_me.giveup_armed)
    held = false;
    local_frame(&actor, 4300);
    held = true;
    local_frame(&actor, 4400);
    local_frame(&actor, 7399);
    CHECK(g_me.life == Life::Wounded)
    local_frame(&actor, 7400);
    CHECK(g_me.life == Life::Dead)

    // One loss of 0.01 health takes a second once, even while the clock is paused.
    g_me = Player{};
    held = false;
    CHECK(g_me.lift.on_reviving(1000, 1, 2, 1, 3000, 0))
    local_frame(&actor, 1000);
    g_hook_damage = 10;
    local_frame(&actor, 1050);
    CHECK(g_me.bleed_end == 10050)
    local_frame(&actor, 1100);
    CHECK(g_me.bleed_end == 10100 && g_me.life == Life::Wounded)

    // Ten successive losses can exhaust a ten-second clock in a fraction of a second.
    g_me = Player{};
    for (u64 frame = 1; frame <= 10; ++frame) {
        CHECK(g_me.life == Life::Wounded)
        g_hook_damage = 10;
        local_frame(&actor, 1000 + frame * 16);
    }
    CHECK(g_me.life == Life::Dead)
}
"""
