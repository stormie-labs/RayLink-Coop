"""Drop the first idle update from the real group transition publisher."""
import subprocess

from native_slice import ROOT, build, definition


def test_board_idle_retry(module_work):
    engine = ROOT / "engine/src"
    core = engine / "xrGame/coop"
    source = module_work / "publication.cpp"
    source.write_text(r"""
#include "coop_protocol.h"
#include "coop_transition.h"
#include <cstdlib>
#define CHECK(x) do { if (!(x)) std::exit(__LINE__); } while (false)
using namespace coop;
using u32 = uint32_t;
using u64 = uint64_t;
struct {
    u64 board_sent_at = 0;
    u32 board_sent_sig = 0;
    bool board_sent_idle = true;
    uint8_t idle_repeats = 0;
    transition::StateMsg board_view, view;
    u64 view_at = 0;
    u32 view_bad = 0, consent_goal = 0;
    bool consent = false, guide_yes = false, going = false;
} g_board;
struct {
    bool move_held = false;
    u64 move_sent_at = 0;
    struct { bool active() const { return false; } } load;
    struct { bool holds() const { return false; } } screen;
} g_load;
namespace travel {
    void going(u32) {}
    void board_left_going() {}
    void withdraw(const char*) {}
}
constexpr int kRefusalsLogged = 1;
#define Msg(...) std::abort()
void client_on_transition_state(PeerId, Reader&);
struct Link {
    int packets = 0;
    bool active() const { return true; }
    u64 now_ms() const { return u64(packets) * 100; }
    Link& session() { return *this; }
    void broadcast(Lane lane, Msg kind, Writer& w) {
        CHECK(lane == Lane::Reliable && kind == Msg::TransitionState);
        if (++packets == 2) return;
        Reader r(w.data().data(), w.data().size());
        client_on_transition_state(kHostPeer, r);
    }
} link;
Link& mgr() { return link; }
std::string goal_level_name(u32) { return "l01_escape"; }
""" + "\n".join(definition(core, sig) for sig in (
        "u32 board_signature(", "void host_board_send(", "void client_on_transition_state(PeerId from, Reader& r)\n{",
        "bool group_moves() {", "bool inventory_departing()\n{")) + r"""
int main() {
    using namespace transition;
    Status idle, active;
    active.state = State::Going;
    active.goal = 7;
    host_board_send(idle, 100);
    CHECK(!link.packets);
    host_board_send(active, 200);
    host_board_send(idle, 300);
    CHECK(link.packets == 2 && inventory_departing());
    host_board_send(idle, 300 + kStateEveryMs - 1);
    CHECK(link.packets == 2);
    host_board_send(idle, 300 + kStateEveryMs);
    CHECK(!inventory_departing());
    for (int i = 2; i < 10; ++i) host_board_send(idle, 300 + i * kStateEveryMs);
    CHECK(link.packets == 5);
    active.state = State::Waiting;
    host_board_send(active, 6000);
    host_board_send(idle, 6100);
    host_board_send(active, 6200);
    host_board_send(active, 6600);
    CHECK(link.packets == 8 && g_board.view.state == State::Waiting && !inventory_departing());
}
""", encoding="utf-8")
    exe = build(module_work, "cl /nologo /EHsc /std:c++17 /utf-8",
                [source, engine / "xrCoop/coop_wire.cpp"],
                module_work / "publication.exe", includes=[engine / "xrCoop"])
    subprocess.run([exe], check=True, timeout=15)


def test_split_move_ignores_stale_answer(module_work):
    engine = ROOT / "engine/src"
    source = module_work / "split.cpp"
    source.write_text(r"""
#include "coop_protocol.h"
#include "srv/coop_levels_wire.h"
#include <cstdlib>
void Msg(const char*, ...) {}
using namespace coop;
using u32 = uint32_t;
struct {
    u32 move_sent_at = 100, move_seq = 8, move_refused = 0, move_changer = 7;
    bool move_board = false;
} g_load;
struct { bool guide_yes = true; } g_board;
struct Mirror { bool decides_world() const { return false; } };
Mirror mode() { return {}; }
void client_stays_on_level() { std::abort(); }
namespace hud_text { void say(const char*, const char*) { std::abort(); } }
namespace travel {
    int accepted = 0;
    struct { bool active = true, finished = false, pending_move = true; } current;
""" + definition(engine / "xrGame/coop", "inline bool take_move()") + r"""
    void accept(const char*) { ++accepted; }
    void stop(const char*, bool) { std::abort(); }
}
""" + definition(engine / "xrGame/coop", "void client_on_level_move_result(PeerId from, Reader& r)\n{") + r"""
int main() {
    using Reply = levels::wire::LevelMoveResultMsg;
    auto answer = [](u32 seq, Reply::Verdict verdict) {
        Reply m;
        m.seq = seq;
        m.level = 3;
        m.verdict = verdict;
        if (verdict == Reply::Refused) m.reason = Reply::Gate;
        Writer w(16);
        m.write(w);
        Reader reader(w.data().data(), w.data().size());
        client_on_level_move_result(kHostPeer, reader);
    };
    for (auto v : {Reply::Go, Reply::Together, Reply::Refused}) answer(7, v);
    if (!travel::current.pending_move || travel::accepted || g_load.move_board || g_load.move_sent_at != 100) return 1;
    answer(8, Reply::Go);
    answer(8, Reply::Go);
    if (travel::current.pending_move || travel::accepted != 1 || g_load.move_sent_at) return 2;
}
""", encoding="utf-8")
    exe = build(module_work, "cl /nologo /EHsc /std:c++17 /utf-8",
                [source, engine / "xrCoop/coop_wire.cpp"],
                module_work / "split.exe", includes=[engine / "xrCoop"])
    subprocess.run([exe], check=True, timeout=15)
