"""Run the map server's real queued-return and transfer-event frame over the real Holder.

Server: the map server reports offline roots, the world owns their grants. Pending
Create/Remove events and a return queued by ALife can meet in the same frame.
Co-op: its playing host's switch vote never enters the map server's transfer rules.
Only ALife bodies, Lua callbacks and unrelated frame services are stubbed here.
"""
import subprocess

import pytest
from native_slice import ROOT, build, definition

XRCOOP = ROOT / "engine/src/xrCoop"
SOURCE = ROOT / "engine/src/xrGame/coop/srv/coop_levels_xfer.cpp"

HARNESS = r'''
#include "srv/coop_xfer_holder.h"
#include "srv/coop_levels_keeper.h"
#include "srv/coop_grant_rules.h"
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <vector>
using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
template<class T> using xr_vector = std::vector<T>;
namespace xfer = coop::xfer;
namespace grant = coop::levels::grant;
constexpr auto kSelf = xfer::Peer(1);
constexpr u64 kRefusedMs = 10000;
using coop::PeerId;
using coop::levels::LeadAsk;
using coop::levels::LeadVote;
using coop::levels::lead_vote;
namespace luabind { template<class T> struct functor { void operator()(u16) const {} }; }
struct Lua { bool functor(const char*, luabind::functor<void>&) { return false; } };
struct CSE_ALifeDynamicObject {
    u16 ID = 42;
    bool m_bOnline = false;
    u16 level = 1;
    float o_Position = 0.f;
    bool can_switch_offline() const { return true; }
    std::vector<uint8_t> state{9};
    const char* name_replace() const { return "resident"; }
};
std::map<u16, CSE_ALifeDynamicObject> objects;
struct Registry {
    CSE_ALifeDynamicObject* object(u16 id, bool) {
        auto it = objects.find(id);
        return it == objects.end() ? nullptr : &it->second;
    }
};
void xfer_on_switched_offline(u16);
struct Alife {
    Registry& objects() { static Registry r; return r; }
    float online_distance() const { return 10.f; }
    float offline_distance() const { return 15.f; }
    void switch_offline(CSE_ALifeDynamicObject* e) {
        e->m_bOnline = false;
        xfer_on_switched_offline(e->ID);
    }
};
Alife& alife_rw() { static Alife a; return a; }
struct AI {
    Alife* get_alife() { return &alife_rw(); }
    Alife& alife() { return alife_rw(); }
    Lua& script_engine() { static Lua l; return l; }
};
AI& ai() { static AI a; return a; }
struct Resettable { void reset() {} void frame(u32, bool) {} };
struct State {
    std::unique_ptr<xfer::Holder> holder;
    int lock = 0;
    bool handing_back = false;
    xr_vector<u16> asks, gives, gone, up, recalls;
    u32 holder_world = 1, journal_acked = 0, ids_slice = 0;
    u32 creates = 0, removes = 0, refusals = 0, handbacks = 0, recall_sent = 0, recall_kept = 0;
    // Counters of canceled ordinary returns; forced hand-backs never pass this queue.
    u32 returns_online = 0, returns_superseded = 0;
    std::map<u16, u64> refused_until;
    std::set<u16> handed_back, settling, watched, quiet, departed, releasing;
    std::map<u16, u64> pinned;
    Resettable batch, offline_flush, replay_gate, done_waits;
    struct { u32 sent = 0, votes = 0, no_holder = 0, creatures = 0, in_reach = 0, asked = 0; float nearest = 10000.f; } seen;
 void reset() { holder.reset(); asks.clear(); gives.clear(); gone.clear(); }
} g;
auto& outbox = g; auto& lootState = g; auto& leaseState = g;
struct xrCriticalSectionGuard { explicit xrCriticalSectionGuard(int&) {} };
struct { u32 dwFrame = 1; } Device;
u32 generation = 1;
namespace join {
    u16 to_local(u16 id) { return id; }
    u16 to_host(u16 id) { return id; }
    u32 world_generation() { return generation; }
    bool host_player_in_world(u16) { return true; }
}
namespace net { bool live() { return true; } }
namespace entities {
    bool applying = false;
    bool client_applying() { return applying; }
    bool client_wants_online(u16) { return false; }
}
bool world_up() { return true; }
bool is_map_server() { return true; }
u64 clock_ms = 100;
struct Manager { u64 now_ms() { return clock_ms; } bool active() { return true; } };
Manager& mgr() { static Manager m; return m; }
bool coop_host = false;
struct Mode {
    bool decides_world() const { return coop_host; }
    bool leads_level() const { return !coop_host; }
};
Mode& mode() { static Mode m; return m; }
enum class SwitchVote { Default, Online, Offline };
int transfer_votes = 0;
bool xfer_stock_rules(u16);
namespace levels { bool xfer_stock_rules(u16 id) { ++transfer_votes; return ::xfer_stock_rules(id); } }
namespace world { bool is_player_character(const CSE_ALifeDynamicObject*) { return false; } }
u16 unit_of(const CSE_ALifeDynamicObject* e) { return e->ID; }
bool transfers(const CSE_ALifeDynamicObject*) { return true; }
float observer_distance(float) { return 0.f; }
float switch_distance(CSE_ALifeDynamicObject*) { return 0.f; }
template<class T> T _min(T a, T b) { return std::min(a, b); }
#define PROF_EVENT(name) do {} while (false)
void Msg(const char*, ...) {}
std::vector<xfer::Packet> sent;
void send_up(const std::vector<xfer::Packet>& packets) {
    sent.insert(sent.end(), packets.begin(), packets.end());
}
std::vector<uint8_t> state_with_logic(CSE_ALifeDynamicObject* e) { return e->state; }
bool apply_ok = true;
bool client_apply_state(u16 id, const std::vector<uint8_t>& state) {
    auto* e = ai().alife().objects().object(id, true);
    if (!e || e->m_bOnline || !apply_ok) return false;
    e->state = state;
    return true;
}
grant::Refusal client_apply_refusal(u16&) { return grant::Refusal::OnlineHere; }
u16 level_of_object(u16 id) { return objects.at(id).level; }
u16 my_level() { return 1; }
void client_transfer_offline(CSE_ALifeDynamicObject* e, bool) {
    if (e) e->m_bOnline = false;
}
void client_remember_held() {}
void client_send_markers() {}
void client_replay_done() {}
void client_flush_up() {}
void client_loot(u64) {}
void client_stream(u64) {}
void client_body(u64) {}
void client_audit(u64) {}
void client_ids(u64) {}
void client_logic(u64) {}
void client_send_all() {}
// PRODUCTION
bool released() {
    return std::any_of(sent.begin(), sent.end(), [](const auto& p) { return p.op == xfer::Op::ReleasePrepare; });
}
void receive(xfer::Op op, u32 gen) {
    send_up(g.holder->on_packet(xfer::detail::packet(op, 42, gen, xfer::kWorld, kSelf, {3}), 1));
}
void hold(u32 gen = 7) {
    g.holder->want_online(42, 0);
    receive(xfer::Op::Grant, gen);
    receive(xfer::Op::Done, gen);
    g.holder->take_events();
    sent.clear();
}
#define EXPECT(condition) do { if (!(condition)) { std::printf("FAILED %s:%d: %s\n", __FILE__, __LINE__, #condition); return 1; } } while (false)
int main(int argc, char** argv) {
    if (argc != 2) return 2;
    const std::string scenario = argv[1];
    objects.emplace(42, CSE_ALifeDynamicObject{});
    auto& e = objects.at(42);
    g.holder = std::make_unique<xfer::Holder>(kSelf);
    if (scenario == "coop-isolated") {
        coop_host = true;
        EXPECT(client_switch_vote(42) == SwitchVote::Default);
        EXPECT(transfer_votes == 0);
        return 0;
    }
    if (scenario == "spawn-ack" || scenario == "spawn-before-flush") {
        if (scenario == "spawn-before-flush") xfer_on_switched_offline(42);
        g.holder->spawned(42, {2}, 0);
        if (scenario == "spawn-ack") xfer_on_switched_offline(42);
        receive(xfer::Op::Ack, 7);
        sent.clear();
        xfer_client_frame();
        EXPECT(released());
        EXPECT(g.holder->frozen(42));
        return 0;
    }
    if (scenario == "refused-then-expired") {
        g.holder->want_online(42, 0);
        receive(xfer::Op::Abort, 0);
        xfer_client_frame();
        sent.clear();
        EXPECT(!xfer_stock_rules(42));
        xfer_client_frame();
        EXPECT(sent.empty()); // an actual refusal still throttles the unresolved request
        clock_ms += kRefusedMs;
        EXPECT(!xfer_stock_rules(42));
        xfer_client_frame();
        EXPECT(std::any_of(sent.begin(), sent.end(), [](const auto& p) { return p.op == xfer::Op::TakeReq; }));
        return 0;
    }
    if (scenario == "forced-grant" || scenario == "other-level-grant") {
        g.holder->want_online(42, 0);
        receive(xfer::Op::Grant, 7);
        if (scenario == "forced-grant") e.m_bOnline = true;
        else e.level = 2;
        sent.clear();
        xfer_client_frame();
        EXPECT(released());
        EXPECT(g.holder->frozen(42));
        return 0;
    }
    hold();
    if (scenario == "cooldown-after-grant") {
        receive(xfer::Op::Abort, 7);
        g.holder->want_online(42, 2);
        receive(xfer::Op::Grant, 8);
        receive(xfer::Op::Done, 8);
        xfer_client_frame();
        xfer_on_switched_offline(42);
        xfer_client_frame();
        receive(xfer::Op::Ack, 9);
        receive(xfer::Op::Done, 9);
        xfer_client_frame();
        EXPECT(!g.holder->authors(42));
        sent.clear();
        EXPECT(!xfer_stock_rules(42));
        xfer_client_frame();
        EXPECT(std::any_of(sent.begin(), sent.end(), [](const auto& p) { return p.op == xfer::Op::TakeReq; }));
        return 0;
    }
    if (scenario == "leave-rejoin") {
        u32 gen = 7;
        for (u32 round = 0; round < 3; ++round) {
            e.m_bOnline = false;
            xfer_on_switched_offline(42);
            sent.clear();
            xfer_client_frame();
            EXPECT(released());
            receive(xfer::Op::Ack, gen + 1);
            receive(xfer::Op::Done, gen + 1);
            g.asks.push_back(42); // the player came back while the old Remove still awaited its frame
            sent.clear();
            xfer_client_frame();
            EXPECT(std::any_of(sent.begin(), sent.end(), [](const auto& p) { return p.op == xfer::Op::TakeReq; }));
            receive(xfer::Op::Grant, gen + 2);
            receive(xfer::Op::Done, gen + 2);
            sent.clear();
            xfer_client_frame();
            EXPECT(!released());
            EXPECT(g.holder->authors(42));
            EXPECT(!g.holder->frozen(42));
            EXPECT(g.holder->gen(42) == gen + 2);
            e.m_bOnline = true; // ALife can publish the new hold after its settling update
            gen += 2;
        }
        return 0;
    }
    xfer_on_switched_offline(42);
    if (scenario == "online-again") e.m_bOnline = true;
    else if (scenario == "new-grant") {
        receive(xfer::Op::Abort, 7);
        g.holder->want_online(42, 2);
        receive(xfer::Op::Grant, 8);
        receive(xfer::Op::Done, 8);
    } else if (scenario == "forced-stop") {
        e.m_bOnline = true;
        xfer_hand_back(100);
        EXPECT(released());
        EXPECT(g.holder->frozen(42));
        return 0;
    } else if (scenario == "recall") {
        e.m_bOnline = true;
        g.recalls.push_back(42);
    } else if (scenario == "frozen") {
        send_up(g.holder->want_offline(42, {8}, 99));
        sent.clear();
    } else if (scenario == "replaced-world") ++generation;
    else if (scenario == "duplicate") xfer_on_switched_offline(42);
    else if (scenario == "grant-repeat") receive(xfer::Op::Grant, 7);
    else if (scenario != "still-offline") return 2;
    if (scenario != "frozen") sent.clear();
    xfer_client_frame();
    if (scenario == "online-again" || scenario == "new-grant" || scenario == "replaced-world") {
        EXPECT(!released());
        EXPECT(!g.holder->frozen(42));
        if (scenario == "new-grant") {
            EXPECT(g.holder->gen(42) == 8);
            EXPECT(g.settling.count(42) == 1);
            EXPECT(g.returns_superseded == 1);
        }
        if (scenario == "online-again") {
            EXPECT(e.m_bOnline);
            EXPECT(g.returns_online == 1);
        }
    } else if (scenario == "frozen") {
        EXPECT(!released());
        EXPECT(g.holder->frozen(42));
        EXPECT(*g.holder->state(42) == std::vector<uint8_t>{8});
    } else {
        EXPECT(released());
        EXPECT(g.holder->frozen(42));
        const auto count = std::count_if(sent.begin(), sent.end(), [](const auto& p) { return p.op == xfer::Op::ReleasePrepare; });
        EXPECT(count == 1);
    }
    return 0;
}
'''


@pytest.fixture(scope="module")
def queued_return_runner(module_work):
    source = SOURCE.read_text(encoding="utf-8-sig")
    functions = [
        "void hand_back(", "void client_events(", "void client_requests(",
        "void client_recalls(", "void xfer_client_frame(",
        "void xfer_on_switched_offline(", "void xfer_hand_back(", "bool xfer_stock_rules(",
    ]
    code = "\n\n".join(definition(source, signature) for signature in functions)
    vote = ROOT / "engine/src/xrGame/coop/coop_alife.cpp"
    code += "\n\n" + definition(vote, "SwitchVote client_switch_vote(")
    cpp = module_work / "queued_return.cpp"
    cpp.write_text(HARNESS.replace("// PRODUCTION", code), encoding="utf-8")
    return build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8 /W4", [cpp],
                 module_work / "queued_return.exe", includes=[XRCOOP])


@pytest.mark.parametrize("scenario", [
    "online-again", "new-grant", "still-offline", "duplicate", "grant-repeat",
    "spawn-ack", "spawn-before-flush", "leave-rejoin", "cooldown-after-grant", "refused-then-expired",
    "frozen", "forced-grant", "other-level-grant", "forced-stop", "recall",
    "replaced-world", "coop-isolated",
])
def test_srv_queued_return_preserves_the_current_hold(queued_return_runner, scenario):
    run = subprocess.run([str(queued_return_runner), scenario], capture_output=True,
                         text=True, timeout=10, check=False)
    assert run.returncode == 0, f"{scenario}: exit {run.returncode:#x}\n{run.stdout}{run.stderr}"


def test_srv_transfer_frame_is_only_called_by_the_map_mode():
    mode = ROOT / "engine/src/xrGame/coop/srv/coop_srv_mode.cpp"
    source = mode.read_text(encoding="utf-8-sig")
    assert "levels::xfer_client_frame();" in definition(source, "class MapServerMode")
    hostplay = ROOT / "engine/src/xrGame/coop/hostplay"
    sources = list(hostplay.rglob("*.cpp"))
    assert sources
    assert all("xfer_client_frame" not in path.read_text(encoding="utf-8-sig") for path in sources)