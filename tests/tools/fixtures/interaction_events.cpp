// The production handlers run against a server inventory and a window which never received Hide.
#include "support/fake_mode.h"
#include "xrCoop/coop_ledger.h"
#include <cstdio>
#include <algorithm>
#include <array>
#include <atomic>
#include <cstdlib>
#include <crtdbg.h>
#include <initializer_list>
#include <map>
#include <mutex>
#include <string>
#include <vector>
using u8 = unsigned char;
using u16 = unsigned short;
using u32 = unsigned;
using u64 = unsigned long long;
using PeerId = u32;
template<class T> using xr_vector = std::vector<T>;
constexpr u16 kNoId = 65535;
#define VERIFY(expr) do { if (!(expr)) std::exit(11); } while (false)
struct CCustomRocket
{
	bool m_bLaunched = false;
	int detached = 0;
	void H_SetParent(void*) { ++detached; }
} object, other;
#include "coop/coop_detach_event.h"
struct ObjectsStub { CCustomRocket* net_Find(u16 id) { return id == 7 ? &object : nullptr; } };
struct LevelStub { ObjectsStub Objects; bool Server = true; };
LevelStub Level() { return {}; }
template<class T, class U> T smart_cast(U* obj) { return static_cast<T>(obj); }
const t::FakeMode* current;
const t::FakeMode& mode() { return *current; }
bool OnClient() { return mode().actor_is_player() && !mode().decides_here() && mode().roles(); }
bool OnServer() { return !OnClient(); }
struct CRocketLauncher
{
	using ROCKETIT = std::vector<CCustomRocket*>::iterator;
	std::vector<CCustomRocket*> m_rockets, m_launched_rockets;
	void DetachRocket(u16, bool);
};
constexpr int ContNone = 0;
#include "xrCoop/coop_trade_permit.h"
namespace trade_permit = coop::trade_permit;
#include "view.inc"
ViewState g_view;
std::vector<int> g_peers, g_open, g_permits, g_queued, g_pending, g_callbacks;
std::mutex g_deal_lock;
std::atomic<bool> g_have_queued;
std::atomic<u32> g_search_now;
u16 g_search_sent;
u8 g_search_kind;

enum class Msg { ReqTransfer, ReqResult, ReqItemEvent };
enum class Reason { Ok, Moved, NotAllowed, Missing, Malformed, RateLimited, Busy, NotOwner, TooFar, Engine, Offline, NoProxy, Count };
struct Req { PeerId from; u32 seq; u16 proxy; Msg type; };
struct Reader
{
	unsigned seq;
	unsigned short values[3];
	int offset = 0;
	unsigned u32() { return seq; }
	unsigned short u16() { return values[offset++]; }
	unsigned char u8() { return 0; }
	void vec3(float* p) { std::fill(p, p + 3, 0.f); }
	bool ok() { return true; }
	int remaining() { return 0; }
	std::string str() { return {}; }
};
#include "xrCoop/coop_moves.h"
namespace moves = coop::moves;
using xr_string = std::string;
struct Fvector {
    Fvector& set(float, float, float) { return *this; }
    float distance_to(Fvector) const { return 1; }
};
bool g_pGameLevel = true;
namespace sync { bool joining; bool host_peer_joining(PeerId) { return joining; } }
struct { bool dwPrecacheFrame = false; } Device;
namespace join { u16 proxy_of_peer(PeerId peer) { return mode().leads_level() ? static_cast<u16>(peer + 100) : kNoId; } }
namespace validate { bool finite3(float*) { return true; } bool vec_finite(Fvector) { return true; } }
namespace join { u32 generation = 1; u32 world_generation() { return generation; } }
constexpr int BadNumber = 0, CatMove = 1, BadMoveRange = 2, kMoveLocal = 1, kMovePos = 2, kReachRange = 3, kDropPosRange = 3;
bool note_bad(int) { return false; }
int diagnostics;
void log_message(const char*, ...) { ++diagnostics; }
#define Msg(...) log_message(__VA_ARGS__)
const char* msg_name(enum Msg) { return ""; }
const char* reason_name(Reason) { return ""; }
namespace lua_errors {
struct LogBudget { unsigned burst; bool allow() { return false; } };
}
constexpr unsigned kLogBurst = 20;
lua_errors::LogBudget g_log{kLogBurst};
#include "counts.inc"
HostCounters g_h;
int attempts, moves_done;
bool allow(PeerId, int) { ++attempts; return true; }
struct Writer {
    explicit Writer(int) {}
    unsigned seq, subject;
    bool ok;
    Reason reason;
    void u32(unsigned n) { seq = n; }
    void boolean(bool b) { ok = b; }
    void u8(unsigned n) { reason = Reason(n); }
    void u16(unsigned n) { subject = n; }
};
Reason result;
int delivered;
bool lost;
namespace net {
void host_send(PeerId peer, Msg type, const Writer& w)
{
    VERIFY(peer >= 7 && type == Msg::ReqResult && w.subject == (w.reason == Reason::NoProxy ? unsigned(kNoId) : 5u) && w.ok == (w.reason == Reason::Ok));
    if (!lost) { result = w.reason; ++delivered; }
}
}
struct Entity {
    u16 ID_Parent = 42, m_tGraphID = 0;
    bool m_bOnline = true;
    std::vector<u16> children;
    Fvector o_Position;
} inventory_item, box;
using CSE_Abstract = Entity;
using CSE_ALifeDynamicObject = Entity;
using CSE_ALifeInventoryBox = Entity;
using CSE_ALifeInventoryItem = Entity;
using CSE_Temporary = Entity;
bool missing, closed, reject;
namespace world { Entity* server_entity(u16 id) { return id == 5 ? (missing ? nullptr : &inventory_item) : &box; } }
namespace events {
u16 root_of(u16 id) { return id; }
void host_set_drop_position(u16, Fvector) {}
void host_on_parent_changed(u16, u16, u16) { std::abort(); }
}
bool is_player(u16 id) { return id > 100; }
bool is_container(u16) { return true; }
Fvector position_of(u16) { return {}; }
u16 reach_point(u16 id) { return id; }
moves::Side move_side(const Req& q, u16 id) { return {id == q.proxy ? moves::Side::Mine : moves::Side::Box, closed}; }
void host_take_carried(const Req&, u16, bool, const std::string&) {}
struct NetStub { void w_vec3(Fvector) {} };
using NET_Packet = NetStub;
struct CGameObject {
    u16 ID() { return 42; }
    CGameObject* H_Parent() { return this; }
    CGameObject& inventory() { return *this; }
    bool CanTakeItem(CGameObject*) { return true; }
    static void u_EventGen(NetStub&, int, u16) {}
    static void u_EventSend(NetStub&) {}
} online;
using CInventoryOwner = CGameObject;
using CInventoryItem = CGameObject;
CGameObject* valid_go(u16) { return &online; }
struct Offline {
    bool get_alife() { return true; }
    Offline& alife() { return *this; }
    Offline& objects() { return *this; }
    Offline& graph() { return *this; }
    Entity* object(u16, bool) { return nullptr; }
    void attach(Entity&, Entity*, u16, bool, bool) {}
    void detach(Entity&, Entity*, u16, bool, bool) {}
} offline;
Offline& ai() { return offline; }
Offline& alife_rw() { return offline; }
enum { GE_TRADE_SELL, GE_TRADE_BUY, GE_OWNERSHIP_REJECT, GE_OWNERSHIP_TAKE, GE_CHANGE_POS };
void inject_item_event(int kind, u16 parent, u16 item)
{
    VERIFY(item == 5);
    if (kind == GE_TRADE_SELL) { VERIFY(inventory_item.ID_Parent == parent); inventory_item.ID_Parent = kNoId; }
    else {
        VERIFY(kind == GE_TRADE_BUY && inventory_item.ID_Parent == kNoId);
        if (parent != 42 && reject) return;
        inventory_item.ID_Parent = parent;
        if (parent != 42) ++moves_done;
    }
}
Reason apply_move(u16, u16, u16, const Fvector*);
Reason admitted_move(u16 item, u16 src, u16 dst, const Fvector* pos, xr_string&)
{
    return apply_move(item, src, dst, pos);
}
namespace script {
unsigned facts;
unsigned cb_int(unsigned n) { return n; }
void queue_callback(const char*, std::initializer_list<unsigned>) { ++facts; }
}
#include "xrCoop/coop_protocol.h"
using coop::kMaxPeerSlots;
using coop::seq_newer;
#include "receipts.inc"
int scans;
struct MoveHistory : production::MoveHistory
{
    const MoveReceipt* find(u32 seq) const
    {
        ++scans;
        return production::MoveHistory::find(seq);
    }
};
#include "store.inc"
bool history_empty()
{
    return std::all_of(g_move_receipts.begin(), g_move_receipts.end(),
        [](const auto& h) { return !h.count && !h.cursor; });
}
std::map<PeerId, int> g_silencer_receipts;
static unsigned allocations;
static int __cdecl count_alloc(int kind, void*, size_t, int block, long, const unsigned char*, int)
{
    if (block != _CRT_BLOCK && (kind == _HOOK_ALLOC || kind == _HOOK_REALLOC)) ++allocations;
    return 1;
}
u32 g_move_world;
namespace spawn { struct QueuedRequest { PeerId peer; }; }
struct Queue {
    void clear(int) {}
    std::vector<std::string> keys() { return {}; }
    template<class T> void drop_if(const std::string&, T, int) {}
} g_spawn_queue;
int drop_queued;
void host_sync_leases() {}
void host_free_ids(int) {}
struct Leases {
    int drop(PeerId) { return 0; }
    int total() { return 0; }
    u32 epoch() { return 0; }
    int drop_all() { return 0; }
    void clear() {}
} g_leases;
// Unrelated session services reached by requests::reset. The receipt store, world
// and HostCounters above are shared with the real request handlers.
namespace requests {
using xrCriticalSectionGuard = std::lock_guard<std::mutex>;
std::mutex g_out_lock;
bool g_inventory_sealed;
ScriptMoveCounters g_script_moves;
std::vector<int> g_outbox, g_child_spawns, g_launches, g_inflight, g_detaching_silencers,
    g_rebuilds, g_limits, g_spawn_budgets, g_last_launch, g_admission, g_lua_forwarded,
    g_pool, g_specs, g_clone_slots, g_clone_prepared, g_clone_committed, g_clone_confirmed,
    g_clone_canonical, g_spec_actions, g_temp_leases, g_give_back, g_give_back_wait,
    g_removals, g_spawn_backlog;
u32 g_silencer_world, g_temps_world;
std::vector<CSE_Abstract*> g_lua_temps;
struct { size_t temps_left = 0; } g_lc;
void F_entity_Destroy(CSE_Abstract*) { std::abort(); }
struct Action {};
struct { void clear(void (*)(Action&)) {} } g_held;
struct { void reset() {} } g_destroy_pacer, g_spawn_pacer;
struct { bool used = false; void reset() { used = false; } } g_move_pacer;
void quarantine_expire(bool) {}
void client_reset_rebuilds() { g_rebuilds.clear(); }
}
#include "handlers.inc"
void take(PeerId peer, u32 seq)
{
	Reader r{seq, {5, 42, static_cast<u16>(peer + 100)}};
	host_on_move(peer, r, Msg::ReqTransfer);
}
int main(int argc, char** argv)
{
	_CrtSetReportMode(_CRT_ASSERT, _CRTDBG_MODE_FILE);
	_CrtSetReportFile(_CRT_ASSERT, _CRTDBG_FILE_STDERR);
    if (argc == 2 && std::string(argv[1]) == "roles")
    {
#define PRINT_ROLE(name) std::puts(#name);
        MODE_CASES(PRINT_ROLE)
#undef PRINT_ROLE
        return 0;
    }
	if (argc != 3) return 10;
	const std::string scenario = argv[1], role = argv[2];
    const auto& row = t::mode_case(argv[2]);
    VERIFY(role == row.name);
    const t::FakeMode process(row);
    current = &process;
	if (scenario == "disconnect")
	{
		g_search_now = g_search_sent = 42;
		g_search_kind = 2;
		g_view = {true, 2, 42, 123, true, 60, 50, {{5, 107, 60}}, trade_permit::window_of(42, 55, 500, 10)};
		VERIFY(trade_permit::window_keeps(g_view.remote, 42, 11, 1.f));
		reset();
		return g_search_now != kNoId || g_search_sent != kNoId || g_search_kind != ContNone || g_view.shown ||
		    g_view.kind || g_view.id != kNoId || g_view.sig || g_view.last_rebuild || g_view.labels ||
		    g_view.remote.terminal != trade_permit::kNoObject || g_view.remote.trader != trade_permit::kNoObject || g_view.remote.until ||
		    g_view.rebuild_at || !g_view.moves.empty();
	}
    if (scenario == "gone" || scenario == "repeat" || scenario == "delayed" || scenario == "both")
    {
        CRocketLauncher owner;
        if (scenario == "gone") { owner.DetachRocket(9, true); return diagnostics != int(!OnClient()) || object.detached; }
        if (scenario != "delayed") owner.m_rockets.push_back(&object);
        else owner.m_rockets.push_back(&other);
        if (scenario != "repeat") owner.m_launched_rockets.push_back(&object);
        owner.DetachRocket(7, true);
        if (scenario == "repeat") { owner.DetachRocket(7, false); VERIFY(diagnostics == int(OnServer())); }
        return object.detached != 1 || !object.m_bLaunched || other.detached || !owner.m_launched_rockets.empty();
    }
    if (scenario == "ownership")
    {
        take(8, 12);
        if (row.decider_here == coop::Decider::This)
            return moves_done != 1 || attempts != 1 || delivered != 1 || result != Reason::Ok;
        VERIFY(!attempts && !moves_done && history_empty() && inventory_item.ID_Parent == 42);
        if (role == "world_server") return delivered != 1 || result != Reason::NoProxy;
        return delivered || (row.sends_up != (role != "none"));
    }
    VERIFY(mode().leads_level());
    if (scenario == "allocation")
    {
        closed = true;
        const auto hook = _CrtSetAllocHook(count_alloc);
        void* probe = std::malloc(sizeof(MoveReceipt));
        _CrtSetAllocHook(hook);
        VERIFY(probe && allocations > 0);
        std::free(probe);
        unsigned total = 0;
        for (int session = 0; session < 2; ++session)
        {
            allocations = 0;
            const auto prior = _CrtSetAllocHook(count_alloc);
            take(8, 1);
            const unsigned first = allocations;
            for (unsigned n = 2; n <= 128; ++n) take(8, n);
            const unsigned full = allocations;
            for (unsigned n = 129; n <= 260; ++n) take(8, n);
            _CrtSetAllocHook(prior);
            std::printf("session %d: create %u, fill %u, overwrite %u\n", session, first, full - first, allocations - full);
            total += allocations;
            VERIFY(g_h.move_evictions == 132 && result == Reason::NotAllowed);
            requests::reset();
        }
        return total != 0;
    }
    if (scenario == "half_range")
    {
        VERIFY(coop::ledger::client_view(100, 0xffffffffu, {{1, 5}, {0x7fffffffu, 20}, {0xffffffffu, 40}}) == 105);
        closed = true;
        take(8, 1);
        take(8, 0x80000001u);
        VERIFY(result == Reason::Moved && attempts == 1);
        take(8, 0x80000000u);
        return attempts != 2 || result != Reason::NotAllowed;
    }
    if (scenario == "overflow")
    {
        closed = true;
        for (int session = 0; session < 2; ++session)
        {
            for (unsigned n = 1; n <= 128; ++n) take(8, n);
            VERIFY(diagnostics == session && !g_h.move_evictions);
            take(8, 129);
            VERIFY(diagnostics == session + 1 && g_h.move_evictions == 1);
            take(8, 130);
            take(8, 130);
            VERIFY(diagnostics == session + 1 && g_h.move_evictions == 2 && g_move_receipts.at(8).count == 128);
            requests::g_move_pacer.used = true;
            requests::g_inventory_sealed = true;
            requests::g_script_moves.refused = 1;
            requests::g_rebuilds.push_back(42);
            requests::reset();
            VERIFY(!requests::g_move_pacer.used);
            VERIFY(history_empty() && !g_move_world && !g_h.move_evictions);
            VERIFY(!requests::g_inventory_sealed && !requests::g_script_moves.refused && requests::g_rebuilds.empty());
        }
        return 0;
    }
    if (scenario == "joining")
    {
        sync::joining = true;
        take(8, 150);
        sync::joining = false;
        take(8, 1);
        return delivered != 1 || moves_done != 1 || g_h.dropped_joining != 1;
    }
    if (scenario == "refused")
    {
        unsigned seq = 12;
        for (auto why : {Reason::Missing, Reason::NotAllowed, Reason::Moved})
        {
            missing = why == Reason::Missing;
            closed = why == Reason::NotAllowed;
            inventory_item.ID_Parent = why == Reason::Moved ? 43 : 42;
            take(8, seq);
            VERIFY(result == why);
            missing = closed = false;
            inventory_item.ID_Parent = 42;
            take(8, seq++);
            VERIFY(result == why && !moves_done);
        }
        return attempts != 3;
    }
    if (scenario == "fresh" || scenario == "evicted")
    {
        closed = true;
        for (unsigned n = 1; n <= 130; ++n) take(8, n);
        if (scenario == "fresh") return scans != 0 || attempts != 130;
        closed = false;
        take(8, 1);
        return result != Reason::Moved || attempts != 130 || scans != 1;
    }
    if (scenario == "wrap")
    {
        take(8, 0xffffffffu);
        inventory_item.ID_Parent = 42;
        take(8, 1);
        take(8, 0xffffffffu);
        return moves_done != 2 || attempts != 2 || result != Reason::Ok;
    }
    reject = scenario == "rollback";
    lost = scenario == "lost";
    take(8, 12);
    if (reject) return inventory_item.ID_Parent != 42 || result != Reason::Engine || moves_done;
    VERIFY(inventory_item.ID_Parent == 108 && moves_done == 1);
    if (scenario == "race") { take(7, 12); return result != Reason::Moved || moves_done != 1; }
    if (scenario == "timer") { take(8, 13); return result != Reason::Moved || moves_done != 1; }
    inventory_item.ID_Parent = 42;
    if (scenario == "reconnect") { on_peer_left(8); take(8, 1); return moves_done != 2; }
    if (scenario == "transition") { ++join::generation; take(8, 12); return moves_done != 2; }
    if (scenario == "reverse") { take(8, 11); return result != Reason::Moved || moves_done != 1; }
    lost = false;
    take(8, 12);
    return result != Reason::Ok || attempts != 1 || moves_done != 1 || delivered != (scenario == "lost" ? 1 : 2) || script::facts;
}
