#ifdef ITEM_STATE_SEND_SLICE

#include "coop_initial_rules.h"
#include "coop_limits.h"
#include "coop_newchar.h"
#include "coop_online_reconcile_rules.h"
#include "srv/coop_levels_journal.h"
#include <bitset>
#include "coop_owner_rules.h"
#include "coop_protocol.h"
#include "coop_session.h"
#include "coop_spawn.h"
#include "coop_ledger.h"
#include "srv/coop_srv_departure_rules.h"
#include "coop_transition.h"
#include "coop_wire.cpp"
#include "support/fake_mode.h"
#ifdef TRAVEL_LUA
extern "C"
{
#include "lua.h"
#include "lauxlib.h"
#include "lualib.h"
}
#endif

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <mutex>
#include <new>
#include <set>
#include <string>

using namespace coop;
// This executable is the isolated, single-threaded travel slice. Count even short-lived vector copies.
static size_t allocations = 0;
void* operator new(std::size_t n)
{
	++allocations;
	if (void* p = std::malloc(n ? n : 1)) return p;
	throw std::bad_alloc();
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
using s16 = int16_t;
using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using s64 = int64_t;
using shared_str = std::string;
template<class T> using xr_vector = std::vector<T>;
template<class T> using xr_set = std::set<T>;
template<class K, class V> using xr_map = std::map<K, V>;
using UpgradeList = xr_vector<shared_str>;

template<class T> T _min(T a, T b) { return std::min(a, b); }
template<class T> T _max(T a, T b) { return std::max(a, b); }

namespace join
{
u32 g_world_generation = 1;
u32 world_generation() { return g_world_generation; }
}
#include "item_state_types.inc"

struct CActor;
struct CActorCondition
{
	float GetHealth() const { return 1.f; }
	std::string wounds() const { return {}; }
	std::string GetCurBoosterInfluences() const { return {}; }
};
struct NET_Packet
{
	void write_start() {}
	void w_begin(int) {}
	void w(const void*, size_t) {}
	void w_vec3(const struct Fvector&) {}
	struct { u8 data[1]{}; int count = 1; } B;
};
struct CInventoryItem
{
	u16 id;
	ItemData state;
	owner::Holder by_object = owner::Holder::Nobody;
	owner::Holder by_entity = owner::Holder::Nobody;
	const CActor* parent = nullptr;
	bool destroyed = false;
	float condition = 0.375f;
	const CActor* H_Parent() const { return parent; }
	float GetCondition() const { return condition; }
	bool getDestroy() const { return destroyed; }
	u16 object_id() const { return id; }
	u16 ID() const { return id; }
	const CInventoryItem& object() const { return *this; }
	shared_str cNameSect() const { return state.has_uses ? "kit" : "gun"; }
	CInventoryItem* cast_eatable_item() { return state.has_uses ? this : nullptr; }
	u8 GetRemainingUses() const { return state.uses; }
	u8 GetMaxUses() const { return 5; }
	void SetRemainingUses(u8 uses) { state.uses = uses; }
};
using CEatableItem = CInventoryItem;
using PIItem = CInventoryItem*;

struct CWeapon : CInventoryItem
{
	std::vector<shared_str> m_ammoTypes = {"rounds"};
	u16 ID() const { return id; }
	const CWeapon* H_Parent() const { return nullptr; }
};
// The unload supplies a count directly; the section lookup only serves unspecified counts.
#define READ_IF_EXISTS(settings, getter, section, key, fallback) (fallback)

struct CTorch : CInventoryItem { bool torch_active() const { return false; } };
template<class T> T smart_cast(CInventoryItem*) { return nullptr; }
struct Fvector
{
	float x{}, y{}, z{};
	void set(float, float, float) {}
	float distance_to(const Fvector&) const { return 0.f; }
};
struct CCameraBase { float pitch{}, yaw{}; };
struct CActor
{
	bool g_Alive() const { return true; }
	float distance = 0.f;
	Fvector Position() const { return {distance, 0.f, 0.f}; }
	CCameraBase* cam_Active() { return nullptr; }
	void MoveActor(Fvector, Fvector) {}
	CActorCondition health;
	CActorCondition& conditions() { return health; }
	void save(NET_Packet&) {}
	u32 MovingState() const { return 0; }
	struct Inventory { u32 ModifyFrame() const { return 0; } xr_vector<PIItem> m_all; } inv;
	u16 ID() const { return 0; }
	bool getDestroy() const { return false; }
	Inventory& inventory() { return inv; }
} actor, first_guest, second_guest;
CActor* Actor() { return &actor; }

struct CSE_Abstract
{
	virtual ~CSE_Abstract() = default;
	u16 ID_Parent = 0;
	shared_str s_name = "kit";
};
struct CSE_ALifeInventoryItem : CSE_Abstract { float m_fCondition = 1.f; UpgradeList m_upgrades; };
template<class T> T smart_cast(CSE_Abstract* e) { return dynamic_cast<T>(e); }
namespace world
{
xr_map<u16, CSE_Abstract*> saved;
CSE_Abstract* alife_entity(u16 id) { return saved[id]; }
}
t::FakeMode* current;
coop::Mode& coop::mode() { return *current; }
bool is_live_mirror() { return !mode().decides_here(); }
std::vector<Blob> boards, to_second;
std::string trace; // the decider's steps in order: $ a fare taken, + returned, G Going sent, C Cancelled sent, S the save
unsigned roster_copies = 0;
std::vector<Blob> resets;
unsigned join_requests = 0;
u32 session_epoch = 0;
enum class Phase { ReceivingWorld };
bool measure_writes = false;
size_t board_bytes = 0, ticket_bytes = 0;
struct TestSession
{
	void set_world_epoch(u32 epoch) const { session_epoch = epoch; }
	u32 world_epoch() const { return session_epoch; }
	const PeerInfo* peer(PeerId id) const
	{
		for (const auto& guest : guests) if (guest.id == id) return &guest;
		return nullptr;
	}
	void kick(PeerId, RejectReason, const char*) const { std::abort(); }
	void send(PeerId, Lane, coop::Msg type, const Writer& w) const
	{
		if (type == coop::Msg::SessionReset) resets.push_back(w.data());
		if (type == coop::Msg::JoinRequest) ++join_requests;
	}
	std::vector<PeerInfo> guests;
	std::vector<PeerInfo> peers() const { ++roster_copies; return guests; }
	template<class F> void for_each_joined(F f) const { for (const auto& peer : guests) f(peer); }
	void broadcast(Lane, coop::Msg type, const Writer& w) const
	{
		if (measure_writes) board_bytes += w.size();
		else if (type == coop::Msg::TransitionState)
		{
			boards.push_back(w.data());
			if (w.size() && w.data()[0] == 2) trace += 'G';
			if (w.size() && w.data()[0] == 3) trace += 'C';
		}
	}
	std::vector<PeerInfo> players() const
	{
		++roster_copies;
		auto all = guests;
		PeerInfo host;
		host.id = 0;
		host.local = true;
		host.state = PeerState::Joined;
		all.push_back(host);
		return all;
	}
};
struct Manager
{
	TestSession clients;
	const TestSession& session() const { return clients; }
	u64 clock = 1;
	u32 self() const { return 1; }
	bool is_host() const { return mode().decides_world(); }
	u64 now_ms() const { return clock; }
	bool is_live_client() const { return is_live_mirror(); }
	bool active() const { return true; }
	void stop(const char*) const { std::abort(); }
	void set_phase(Phase) const {}
	struct { void complete() const {} } level_exit;
} manager;
const Manager& mgr() { return manager; }

xr_map<u16, CInventoryItem*> live_items;
CInventoryItem* find_item(u16 id)
{
	auto it = live_items.find(id);
	return it == live_items.end() ? nullptr : it->second;
}
unsigned captures = 0;
void capture_object(CInventoryItem* item, ItemData& d) { ++captures; d = item->state; }
owner::Holder holder_by_object(CInventoryItem* item, const CActor*) { return item->by_object; }
owner::Holder holder_by_entity(u16 id, const CActor*) { return live_items.at(id)->by_entity; }

namespace writing { bool writes(u16) { return mode().decides_here(); } }
namespace requests { bool client_lease_waiting(u16) { return false; } }
namespace join { u16 to_host(u16 id) { return id + 100; } }
u32 take_changes(u16 id, const ItemData&) { return id == 12 ? itemtags::Uses : 0; }
void Msg(const char*, ...) {}

std::vector<Blob> outgoing, to_guest;
std::vector<coop::Msg> sent_types;
namespace net
{
void client_send(coop::Msg type, const Writer& w)
{
	if (measure_writes) { ticket_bytes += w.size(); return; }
	sent_types.push_back(type);
	outgoing.push_back(w.data());
}
void host_broadcast(coop::Msg, const Writer&) {}
void host_send(PeerId id, coop::Msg type, const Writer& w)
{
	if (measure_writes) { ticket_bytes += w.size(); return; }
	if (id == 2 && type == coop::Msg::ItemState) to_second.push_back(w.data());
	if (id == 1 && type == coop::Msg::ItemState)
		to_guest.push_back(w.data());
}
}

constexpr u8 kFactsDecider = 1;
std::map<u16, u8> facts;
void note_facts(u16 id, u8 source) { facts[id] = source; }
void decider_wrote(CInventoryItem*, owner::Setter) {}

std::mutex g_lock;
Stats g_stats;
xr_map<u16, TakeBase> g_take_base;
u32 g_stream = 1, g_seq = 0;

#include "item_state_methods.inc"

// A save must cover the actor even when the checkpoint store is unavailable.
struct CSE_ALifeCreatureActor
{
	int m_tGraphID{}, m_tNodeID{};
	struct { float x, y, z; } o_Position{};
};
enum class Kind { Arrival };
struct Record
{
	std::string level;
	float pos[3];
	int level_vertex, game_vertex, game_time_ms;
	Kind kind;
	bool valid() const { return true; }
};
struct { xr_vector<u16> in_world; } g_host;
int game_time_ms() { return 0; }
std::string level_of(int) { return {}; }
void host_set_arrival(u16, const Record&) {}
namespace coop::checkpoint
{
bool rides_with_host(bool, int, int) { return false; }
void arrival_spot(float*, unsigned, float*) {}
}
namespace coop::levels
{
using LevelId = int;
int level_of_vertex(int) { return 0; }
int fixture_level = 0;
int level_of_player(PeerId) { return fixture_level; }
}
namespace join
{
PeerId peer_of_proxy(u16) { return 0; }
bool client_loading_world() { return false; }
}
struct CALifeObjectRegistry
{
	CSE_Abstract* object(u16 id, bool) { return world::alife_entity(id); }
};
bool same_str(const shared_str& section, const char* value) { return section == value; }
namespace survival
{
enum class Life { Alive };
Life life_of(u16) { return Life::Alive; }
const char* life_name(Life) { return "alive"; }
}
constexpr int mcCrouch = 1, mcAccel = 2;
bool is_mirror() { return is_live_mirror(); }
bool condition_carried() { return false; }
bool g_pGameLevel = true;
std::vector<float> autosaves;
struct TestLevel
{
	void Send(NET_Packet&, int)
	{
		trace += 'S';
		autosaves.push_back(smart_cast<CSE_ALifeInventoryItem*>(world::alife_entity(101))->m_fCondition);
	}
	struct { CActor* net_Find(u16 id) { return id == 501 ? &second_guest : &first_guest; } } Objects; CActor* CurrentEntity() { return Actor(); } };
TestLevel Level() { return {}; }
template<class T> T smart_cast(CActor* value) { return value; }
bool ensure_loaded() { return false; }
namespace travel
{
void local_refusal(const char*) {}
void request(u16, const char*) {}
}
namespace hud_text { void say(const char*, const char*) {} }
u16 level_changer_of(NET_Packet&) { return 5; }
void client_level_trip(NET_Packet&) {}
void client_stays_on_level() {}
void client_level_move(u16, u64) {}
using join::to_host;
void condition_carry_take(u32);
#include "support/item_state_travel.h"
#include "item_level_change.inc"
void host_place_movers(const xr_vector<Mover>& movers, const Arrival&) { placed = movers.size(); }

namespace
{
void expect(bool condition, const char* message)
{
	if (!condition)
	{
		std::fprintf(stderr, "%s\n", message);
		std::exit(1);
	}
}

void add_kit(CInventoryItem& kit, bool in_box)
{
	live_items.emplace(kit.id, &kit);
	kit.by_entity = in_box ? owner::Holder::Other : owner::Holder::Nobody;
	kit.state.has_uses = kit.state.has_cond = true;
	kit.state.uses = 5;
	kit.state.cond = 60000;
}

void replay(CInventoryItem& kit, u16 uses_version, u16 condition_version = 0)
{
	if (uses_version || condition_version)
	{
		itemtags::FieldVersions arriving;
		arriving.set(itemtags::Uses, uses_version);
		arriving.set(itemtags::Cond, condition_version);
		item_versions_arrive(kit.id, arriving, owner::versions_mask(arriving));
	}
	stage_uses(kit.id, 2);
	apply_staged_uses();
	expect(kit.state.uses == 2 && g_staged_uses.empty(), "the authoritative Uses did not reach the object");
}

void next_foreign_scan()
{
	xr_vector<u16> touched;
	touched.swap(g_touched);
	send_foreign(touched);
}

size_t report_trailer()
{
#ifdef ITEM_REVISIONS
	return mode().group_travels() ? 4 : 0;
#else
	return 0;
#endif
}

ItemData received_state(size_t packet, u16 host_id)
{
	expect(packet < outgoing.size(), "expected an outgoing ItemState packet");
	const auto& bytes = outgoing[packet];
	Reader r(bytes.data(), bytes.size());
	expect(r.u8() == u8(Op::State) && r.u16() == host_id, "unexpected ItemState operation or item");
	r.str();
	r.u8();
	const auto size = r.varu();
	ItemData state;
	expect(r.ok() && size + report_trailer() == r.remaining() && read_data(r.cursor(), size_t(size), state), "invalid ItemState blob");
	return state;
}

void mirror_reports(bool server, bool tracked)
{
	CInventoryItem kit{1};
	add_kit(kit, server);
	if (tracked)
	{
		itemtags::FieldVersions prior;
		prior.set(itemtags::Cond, 3);
		item_versions_arrive(kit.id, prior, itemtags::Cond);
		actor.inv.m_all.push_back(&kit);
		scan_local(false);
		actor.inv.m_all.clear();
	}
	replay(kit, server ? 7 : 0, server && tracked ? 3 : 0);
	expect(g_sent.count(kit.id) == unsigned(tracked), "replay changed which items are tracked");
	scan_local(false);
	expect(outgoing.empty(), "replay was sent from a former owner's snapshot");
	next_foreign_scan();
	expect(outgoing.empty(), "replay was sent as a foreign touch");
}

void receive_item(const Blob& bytes, PeerId from = 1)
{
	Reader r(bytes.data(), bytes.size());
	items::on_item_state(from, r);
}

Blob condition_report(u16 condition, u16 version = 0, u32 revision = 1)
{
	ItemData d;
	d.has_cond = true;
	d.cond = condition;
	itemtags::FieldVersions versions;
	versions.set(itemtags::Cond, version);
	attach_versions(d, versions);
	Blob data;
	write_data(d, data);
	Writer packet(64);
	write_state(packet, 101, "kit", 0, data);
	if (report_trailer()) packet.u32(revision);
	return packet.data();
}

void register_guest(PeerId id)
{
	PeerInfo p;
	p.id = id;
	p.state = PeerState::Joined;
	manager.clients.guests.push_back(p);
}

void reenter(PeerId id, u16 proxy)
{
	expect(!resets.empty() && sync::host_peer_joining(id) && join::proxy_of_peer(id) == kNoId, "missing reset");
	Reader message(resets.back().data(), resets.back().size());
	auto* world = current;
	t::FakeMode mirror(t::mode_case(mode().group_travels() ? "coop_client" : "server_client"));
	current = &mirror;
	const auto before = join_requests;
	join::client_on_session_reset(kHostPeer, message);
	expect(join_requests == before + 1 && session_epoch == join::g_join.epoch, "reset did not request the new snapshot");
	current = world;
	join::snapshot_proxy = proxy;
	Reader empty(nullptr, 0);
	join::player_join_request(id, empty);
	join::player_world_loaded(id, empty);
	expect(!sync::host_peer_joining(id) && join::host_player_in_world(proxy), "fresh join did not complete");
}

void recover_overflow(const char* role)
{
	expect(net::host_queue_overflow(1) && net::g_overflow_drops, "no fresh snapshot requested on overflow");
	register_guest(1);
	Reader empty(nullptr, 0);
	const bool map = !mode().decides_world();
	auto* original = current;
	t::FakeMode world_server(t::mode_case("world_server"));
	if (map)
	{
		join::server_player_in_world(1);
		expect(sync::host_peer_joining(1), "map released a partial queue");
		me.peers.seats[1] = avatar.ID;
		report_join_overflows();
		report_join_overflows();
		auto batches = levels::outbox.batch.take();
		expect(batches.size() == 1 && batches[0].entries.size() == 1, "map did not request exactly one replacement");
		auto& entry = batches[0].entries.front();
		levels::journal::FreshJoinBody body;
		Reader wire(entry.body.data(), entry.body.size());
		expect(entry.op == levels::wire::LevelEntityHead::FreshJoin && levels::journal::reads_whole(wire, body) &&
		    body.peer == 1 && body.level == me.args.level, "map requested the wrong seat");
		current = &world_server;
		levels::fixture_level = me.args.level;
		expect(levels::apply_fresh_join(3, entry), "world refused the map request");
	}
	else if (std::string(role) == "world_server") join::host_watch_joins();
	else join::player_world_loaded(1, empty);
	expect(resets.size() == 1 && !net::host_queue_overflow(1) && items::g_join_held.empty(), "incomplete join survived reset");
	reenter(1, avatar.ID);
	join::player_world_loaded(1, empty);
	expect(join::g_completed_joins[1] == 1, "repeat load was admitted");
	if (map)
	{
		current = original;
		join::server_player_came(1, avatar.ID);
		join::server_player_in_world(1);
		join::server_player_in_world(1);
		expect(!sync::host_peer_joining(1) && join::host_player_in_world(avatar.ID), "map never finished recovery");
	}
}

void receiver_lifecycle(const char* role, const std::string& scenario)
{
	const bool pressure = scenario == "q511" || scenario == "q512" || scenario == "overflow";
	const size_t count = scenario == "overflow" ? kJoinHeldMax - 1 : scenario == "q511" ? 511 : 512;
	const bool unload = scenario == "unload" || scenario == "unload-joining" || pressure;
	CWeapon source;
	if (unload)
	{
#ifdef ITEM_REVISIONS
		if (pressure && mode().group_travels()) g_reports.sent = u32(count);
#endif
		source.id = 4;
		source.by_entity = owner::Holder::Other;
		source.state.has_main = true;
		live_items.emplace(source.id, &source);
		expect(client_spawn_ammo(&source, 6, "rounds", avatar.ID - 100), "client did not queue the operation");
		items::frame();
		expect(outgoing.size() == 2, "expected the pair of item messages");
	}

	t::FakeMode receiver(t::mode_case(role));
	receiver.place(1, t::Spot::Here);
	current = &receiver;
	const bool joining = scenario != "frames" && scenario != "unload";
	join::g_join.peers[1] = {avatar.ID, joining};
	if (joining) sync::host_begin_join(1);
	Device.dwPrecacheFrame = 20;
	if (unload)
	{
		CSE_ALifeItemWeapon saved;
		saved.ID_Parent = avatar.ID;
		saved.s_name = "gun";
		saved.a_elapsed = 6;
		world::saved[104] = &saved;
		++join::g_world_generation;
		for (const Blob& bytes : outgoing) receive_item(bytes);
		expect(!items::boxed && saved.a_elapsed == 6 && items::g_join_held.empty(), "old world processed the operation");
		join::g_join.world_seen = join::g_world_generation;
		if (pressure)
		{
			for (size_t i = 0; i < count; ++i) receive_item(condition_report(30000, 0, u32(i + 1)));
			expect(items::g_join_held[1].size() == count, "setup did not fill this connection");
		}
		for (const Blob& bytes : outgoing) receive_item(bytes);
		if (scenario == "overflow")
		{
			recover_overflow(role);
			expect(!items::boxed && saved.a_elapsed == 6 && !g_stats.join_taken, "fresh join replayed part of discarded operation");
			return;
		}
		if (joining)
		{
			expect(!items::boxed && saved.a_elapsed == 6, "operation applied during join");
			join::g_join.peers.at(1).loading = false;
			sync::host_end_join(1);
		}
		if (pressure)
		{
			expect(items::boxed + saved.a_elapsed == 6, "full join queue split the quantity change");
			expect(items::boxed == 6, "join lost the whole operation");
			for (const Blob& bytes : outgoing) receive_item(bytes);
		}
		if (mode().where(1) == Where::Here)
		{
			expect(items::boxed + saved.a_elapsed == 6, "precache changed the total quantity on the receiver");
			expect(items::boxed == 6 && saved.a_elapsed == 0, "the receiver skipped the operation");
			receive_item(outgoing.front());
			expect(items::boxed == 6, "repeated packet duplicated the operation");
		}
		else
			expect(!items::boxed && saved.a_elapsed == 0, "the world duplicated the map writer's operation or lost the state");
		return;
	}

	CSE_ALifeInventoryItem saved;
	saved.ID_Parent = avatar.ID;
	world::saved[101] = &saved;
	if (scenario == "replace")
	{
		g_versions[101].set(itemtags::Cond, 7);
		receive_item(condition_report(60000, 7));
		join::on_world_created();
		join::g_join.world_seen = join::g_world_generation;
		join::g_join.peers.at(1).loading = false;
		sync::host_end_join(1);
		receive_item(condition_report(13000));
		expect(saved.m_fCondition == items::dequant(13000), "new world inherited the old field version");
		return;
	}
	if (scenario == "frames")
	{
		g_versions[101].set(itemtags::Cond, 7);
		u32 revision = 0;
		for (u16 value : {31000, 24000, 13000})
		{
			items::frame();
			receive_item(condition_report(value, 7, ++revision));
			expect(saved.m_fCondition == items::dequant(value), "precache lost the receiver's current version");
			receive_item(condition_report(60000, 6, ++revision));
			expect(saved.m_fCondition == items::dequant(value), "precache accepted a stale version");
			--Device.dwPrecacheFrame;
		}
		return;
	}

	const Blob old = condition_report(61000);
	for (size_t i = 0; i < kJoinHeldMax; ++i) receive_item(old);
	expect(items::g_join_held[1].size() == kJoinHeldMax, "the previous queue was not full");
	if (scenario == "generation")
		join::g_join.world_seen = ++join::g_world_generation;
	else
	{
		sync::on_peer_left(1);
		join::g_join.peers.erase(1);
		join::g_join.peers[1] = {avatar.ID, true};
		sync::host_begin_join(1);
	}
	receive_item(condition_report(19000));
	join::g_join.peers.at(1).loading = false;
	sync::host_end_join(1);
	expect(saved.m_fCondition == items::dequant(19000), "old reports occupied the new connection's queue");
	expect(g_stats.join_taken == 1 && g_stats.rejected[u32(Reason::NoProxy)] == 0, "wrong join replayed or new state refused");
}


// A guest's report history keeps kHistory reports for the host. The next one drops the oldest: it is counted, and only the
// first drop since the history was cleared asks for the line in the log.
void evictions()
{
#ifdef ITEM_EVICTIONS
	ItemReports history;
	for (size_t n = 0; n < ItemReports::kHistory; ++n)
	{
		Writer w(8);
		w.u8(1);
		expect(!history.remember(w, 0), "a report within the history was dropped");
	}
	expect(history.evicted == 0, "a full history counted a drop");
	Writer one(8), two(8), three(8);
	expect(history.remember(one, 0) && history.evicted == 1, "report 8193 dropped the oldest silently");
	expect(!history.remember(two, 0) && history.evicted == 2, "the second drop was not counted or logged again");
	history.clear();
	for (size_t n = 0; n < ItemReports::kHistory; ++n)
	{
		Writer w(8);
		history.remember(w, 0);
	}
	expect(history.remember(three, 0) && history.evicted == 3, "a drop after a clear was not logged or the count was lost");
	expect(history.retry_due(5000), "retry timer not started");
	history.reset();
	expect(history.evicted == 0, "another session inherited evictions");
	for (size_t n = 0; n < ItemReports::kBatch; ++n)
	{
		Writer w(8);
		history.remember(w, 0);
	}
	expect(history.retry_due(1000), "another session inherited the retry timer");
#else
	expect(false, "the full report history drops its oldest report without a count");
#endif
}

void last_frame(bool server)
{
	CInventoryItem device{1};
	add_kit(device, false);
	device.parent = &actor;
	actor.inv.m_all = {&device};
	scan_local(false);
	const u32 epoch = server ? 7 : 8; // individual move keeps epoch 7, the group enters the next one
	device.condition = 0.25f;
	device.state.cond = 16384;
	CInventoryItem moved{2}, replaced{3}, gone{4}, dropped{5};
	for (auto* item : {&moved, &replaced, &gone, &dropped})
	{
		item->parent = &actor;
		item->state.has_uses = true;
		actor.inv.m_all.push_back(item);
	}
	gone.destroyed = true;
	dropped.parent = nullptr;
	condition_carry_take(epoch);
	actor.inv.m_all = {&device};
	expect(outgoing.empty(), "the departing world must not receive a late packet");

	// A loaded proxy becomes actor 0. The host still has the previous periodic report.
	g_sent.clear();
	CSE_ALifeInventoryItem loaded;
	loaded.m_fCondition = 60000.f / 65535.f;
	CSE_ALifeInventoryItem other, different, destroyed, stale;
	other.ID_Parent = 42;
	different.s_name = "bread";
	world::saved = {{101, &loaded}, {102, &other}, {103, &different}, {104, &destroyed}, {105, &stale}};
	CALifeObjectRegistry registry;
	u16 stance = 0, torch = 0;
	expect(!condition_carry_extras(epoch + 1, stance, torch, registry), "a rollback used the old inventory");
	expect(condition_carry_extras(epoch, stance, torch, registry), "the player did not carry a live actor");
	expect(other.m_fCondition == 1.f && different.m_fCondition == 1.f && destroyed.m_fCondition == 1.f &&
	    stale.m_fCondition == 1.f, "travel overwrote an unrelated item");
	const float spawned = loaded.m_fCondition;
	device.condition = spawned;
	device.state.cond = u16(spawned * 65535.f + 0.5f);
	scan_local(true);
	const auto report = received_state(0, 101);
	if (spawned != 0.25f || !report.has_cond || report.cond != 16384)
		std::fprintf(stderr, "after load %.6f, resync %u (expected 0.25, 16384)\n", spawned, unsigned(report.cond));
	expect(spawned == 0.25f, "last-frame condition lost at spawn");
	expect(report.has_cond && report.cond == 16384, "first resync reverted the item");
}

void local_changes(bool server)
{
	CInventoryItem kit{1}, other_kit{2}, held_kit{3};
	for (auto* item : {&kit, &other_kit, &held_kit})
		add_kit(*item, server);
	actor.inv.m_all = {&kit, &other_kit, &held_kit};
	scan_local(false);
	actor.inv.m_all = {&held_kit};

	// A repeat spawn can restage an entity with deltas still pending in its former owner's snapshot.
	kit.state.cond = 41000;
	other_kit.state.uses = 4;
	held_kit.state.uses = 3;
	replay(kit, 7, 9);
	replay(other_kit, 8);
	const auto& baseline = g_sent.at(kit.id);
	ItemData cached;
	expect(read_data(baseline.data(), baseline.size(), cached) && cached.has_versions && cached.versions_mask == itemtags::Uses &&
	    cached.versions.get(itemtags::Uses) == 7 && cached.cond == 60000, "replay must advance only Uses in the cached report");
	scan_local(false);
	expect(outgoing.size() == 3, "a real change was lost or reported twice");
	const auto held = received_state(0, 103);
	const auto wear = received_state(1, 101);
	const auto doses = received_state(2, 102);
	expect(held.has_uses && held.uses == 3, "the owner's dose change was lost");
	expect(wear.has_cond && wear.cond == 41000 && wear.uses == 2, "the former owner's condition change was lost");
	expect(doses.has_uses && doses.uses == 2, "a different pre-replay Uses baseline was overwritten");

	CWeapon gun;
	gun.id = 4;
	gun.by_entity = owner::Holder::Other;
	gun.state.has_main = true;
	gun.state.main_count = 0;
	live_items.emplace(gun.id, &gun);
	outgoing.clear();
	expect(client_spawn_ammo(&gun, 6, "rounds", 9), "the foreign unload was refused locally");
	send_spawns(g_spawns);
	next_foreign_scan();
	expect(outgoing.size() == 2, "the unload did not send ammo and the emptied gun state exactly once");
	Reader ammo(outgoing[0].data(), outgoing[0].size());
	expect(ammo.u8() == u8(Op::SpawnAmmo), "the unload did not send SpawnAmmo first");
	ammo.u32();
	ammo.u32();
	const auto weapon = ammo.u16();
	const auto parent = ammo.u16();
	const auto section = ammo.str();
	const auto rounds = ammo.u16();
	expect(ammo.ok() && weapon == 104 && parent == 109 && section == "rounds" && rounds == 6, "wrong unload payload");
	const auto empty = received_state(1, 104);
	expect(empty.has_main && empty.main_count == 0, "the foreign report lacks the unloaded magazine's count");
}
}

int main(int argc, char** argv)
{
	expect(argc == 3, "expected a mode and a scenario");
	const bool server = std::string(argv[1]) == "server";
	const std::string scenario = argv[2];
	const char* kind = scenario == "level-save" ? argv[1] : scenario == "map-writer" ? "map_server" :
	    (server || std::string(argv[1]) == "map") ? "server_client" : "coop_client";
	t::FakeMode process(t::mode_case(kind));
	current = &process;
	if (scenario == "split-pickup")
	{
		CInventoryItem split{11}, pickup{12};
		add_kit(pickup, server);
		split.state.has_box = true;
		split.state.box = 30;
		actor.inv.m_all = {&split};
		scan_local(false);
		split.state.box = 20;
		actor.inv.m_all.push_back(&pickup);
		g_scan_now = true;
		items::frame();
		expect(!g_scan_now && outgoing.size() == 2, "one scan must report split and take");
		expect(received_state(0, 111).box == 20, "reserved count missing");
		const auto taken = received_state(1, 112);
		expect(taken.has_uses && !taken.has_cond, "split published stale condition of simultaneous pickup");
	}
	else if (scenario == "level-save")
	{
		CInventoryItem live{1}, moved{2}, stale{3}, gone{4}, missing{5}, other{6};
		actor.inv.m_all = {&live, &moved, &stale, &gone, &missing, &other};
		for (auto* item : actor.inv.m_all)
			item->parent = &actor;
		actor.inv.m_all.push_back(nullptr);
		CSE_ALifeInventoryItem owned, transferred, dropped, destroyed;
		CSE_Abstract non_item;
		world::saved = {{1, &owned}, {2, &transferred}, {3, &dropped}, {4, &destroyed}, {6, &non_item}};
		transferred.ID_Parent = 42;
		stale.parent = nullptr;
		gone.destroyed = true;
		host_on_level_change({});
		host_on_level_change({});
		const auto saved = owned.m_fCondition;
		live.condition = saved; // spawn reads the ALife condition, even without a checkpoint
		expect(live.condition == (std::string(kind) == "coop_host" ? 0.375f : 1.f),
		    "level save lost the live condition or wrote a mirror or ghost");
		expect(transferred.m_fCondition == 1.f && dropped.m_fCondition == 1.f && destroyed.m_fCondition == 1.f,
		    "level save changed an item no longer owned by the actor");
	}
	else if (scenario == "unload" || scenario == "unload-joining" || scenario == "frames" ||
	    scenario == "q511" || scenario == "q512" || scenario == "overflow" ||
	    scenario == "slot" || scenario == "replace" || scenario == "generation")
		receiver_lifecycle(server ? "world_server" : std::string(argv[1]) == "map" ? "map_server" : "coop_host", scenario);
	else if (scenario == "evict")
		evictions();
	else if (scenario == "last-frame")
		last_frame(server);
	else if (scenario == "ground-or-box")
		mirror_reports(server, false);
	else if (scenario == "formerly-held")
		mirror_reports(server, true);
	else if (scenario == "local-changes")
		local_changes(server);
	else
	{
		expect(server && scenario == "map-writer", "unknown scenario");
		CInventoryItem kit{1};
		add_kit(kit, false);
		replay(kit, 0);
		expect(g_versions.at(1).get(itemtags::Uses) == 1 && facts.at(1) == kFactsDecider,
		    "the map writer did not advance the Uses version and notify the world");
	}
}

#else

#include "test_util.h"

#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <process.h>

namespace
{
namespace fs = std::filesystem;

// Keep one private build for all scenarios in this process. A caller-supplied output stays with its owner.
struct SliceScratch
{
	fs::path path;

	explicit SliceScratch(const fs::path& parent)
	{
		unsigned attempt = 0;
		do
			path = parent / (std::to_string(_getpid()) + "_" + std::to_string(++attempt));
		while (!fs::create_directory(path));
	}

	SliceScratch(const SliceScratch&) = delete;
	SliceScratch& operator=(const SliceScratch&) = delete;

	~SliceScratch()
	{
		std::error_code ec;
		fs::remove_all(path, ec);
		if (ec)
			std::fprintf(stderr, "Cannot clean item state slice (error %d)\n", ec.value());
	}
};

fs::path slice_parent()
{
	const char* output = std::getenv("COOP_TEST_OUT");
	const auto base = output && *output ? fs::absolute(output) : fs::absolute(__argv[0]).parent_path();
	const auto parent = base / "item_state_send";
	fs::create_directories(parent);
	return parent;
}

TEST(item_state_send_private_build_cleans_only_its_directory)
{
	const auto parent = slice_parent();
	const SliceScratch other(parent);
	fs::path released;
	{
		const SliceScratch scratch(parent);
		released = scratch.path;
		REQUIRE(released != other.path);
		REQUIRE(fs::create_directory(released / "generated"));
	}
	CHECK(!fs::exists(released));
	CHECK(fs::is_directory(other.path));
}

fs::path build_item_state_slice()
{
	const fs::path source_test = fs::absolute(__FILE__);
	const fs::path root = source_test.parent_path().parent_path();
	const fs::path engine = root / "engine/src";
	const char* output = std::getenv("COOP_TEST_OUT");
	auto out = slice_parent();
	if (!output || !*output)
	{
		static const SliceScratch scratch(out);
		out = scratch.path;
	}
	const auto script = root / "tests/tools/item_state_slice.py";
	const std::string generate = "python -B \"" + script.string() + "\" \"" + (engine / "xrGame/coop").string() +
	    "\" \"" + out.string() + "\"";
	REQUIRE(std::system(generate.c_str()) == 0);
	const fs::path exe = out / "item_state_send.exe";
	const std::string compile = "cl /nologo /std:c++17 /EHsc /utf-8 /DITEM_STATE_SEND_SLICE /I\"" + engine.string() + "\" /I\"" + (engine / "xrCoop").string() +
	    "\" /I\"" + out.string() + "\" /Fo\"" + (out / "item_state_send.obj").string() + "\" /Fe\"" + exe.string() + "\" \"" +
	    source_test.string() + "\"";
	REQUIRE(std::system(compile.c_str()) == 0);
	return exe;
}

void run_scenario(const char* mode, const char* scenario)
{
	static const auto exe = build_item_state_slice();
	const auto command = "call \"" + exe.string() + "\" " + mode + " " + scenario;
	const int status = std::system(command.c_str());
	if (status != 0)
		t::report_failure(__FILE__, __LINE__, std::string(mode) + " " + scenario + " exited " + std::to_string(status));
}
}

TEST(item_state_send_coop_queue) { for (auto s : {"q511", "q512", "overflow"}) run_scenario("coop", s); }
TEST(item_state_send_world_overflow) { run_scenario("server", "overflow"); }
TEST(item_state_send_map_queue) { for (auto s : {"q511", "q512", "overflow"}) run_scenario("map", s); }
TEST(item_state_send_coop_evict) { run_scenario("coop", "evict"); }
TEST(item_state_send_coop_lifecycle)
{
	for (const auto* scenario : {"unload", "unload-joining", "frames", "replace", "generation", "slot"})
		run_scenario("coop", scenario);
}
TEST(item_state_send_server_lifecycle)
{
	for (const auto* scenario : {"unload", "unload-joining", "frames", "replace", "generation", "slot"})
		run_scenario("server", scenario);
}
TEST(item_state_send_map_lifecycle)
{
	for (const auto* scenario : {"unload", "unload-joining", "frames", "replace", "generation", "slot"})
		run_scenario("map", scenario);
}
TEST(item_state_send_guest_transition) { run_scenario("coop", "last-frame"); }
TEST(item_state_send_server_transition) { run_scenario("server", "last-frame"); }

TEST(item_state_send_level_save_coop)
{
	run_scenario("coop_host", "level-save");
	run_scenario("coop_client", "level-save");
}

TEST(item_state_send_level_save_server)
{
	run_scenario("world_server", "level-save");
	run_scenario("map_server", "level-save");
	run_scenario("server_client", "level-save");
}

TEST(item_state_send_level_save_none)
{
	run_scenario("none", "level-save");
}

TEST(item_state_send_coop_mirror)
{
	run_scenario("coop", "ground-or-box");
	run_scenario("coop", "formerly-held");
	run_scenario("coop", "local-changes");
	run_scenario("coop", "split-pickup");
}

TEST(item_state_send_server_mirror_and_map_writer)
{
	run_scenario("server", "ground-or-box");
	run_scenario("server", "formerly-held");
	run_scenario("server", "local-changes");
	run_scenario("server", "split-pickup");
	run_scenario("server", "map-writer");
}

#endif
