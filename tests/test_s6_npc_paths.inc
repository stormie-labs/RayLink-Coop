// Test harness for the xrGame definitions inserted by test_s6_npc_paths.py.
// ALife storage and logging are local. Routing, queue writes, and the spawn handler come from production.
#include "test_util.h"
#include "support/fake_mode.h"
#include "srv/coop_grant_rules.h"
#include "srv/coop_levels_journal.h"
#include "srv/coop_levels_wire.h"
#include "coop_mirror.h"
#include "coop_reconcile.h"
#include "coop_spawn_commit_rules.h"

#include <algorithm>
#include <cstdarg>
#include <cstring>
#include <limits>
#include <map>
#include <optional>
#include <string_view>

// The production lines, as a stand's log would have them.
std::vector<std::string> g_log;
void Msg(const char* format, ...)
{
	char line[512];
	va_list args;
	va_start(args, format);
	std::vsnprintf(line, sizeof(line), format, args);
	va_end(args);
	g_log.emplace_back(line);
}

size_t log_lines_with(std::string_view part)
{
	return size_t(std::count_if(g_log.begin(), g_log.end(), [part](const std::string& l) { return l.find(part) != std::string::npos; }));
}

// PRODUCTION_ONLINE_SET_WIRE

namespace npc_fixture
{
using coop::EntityUp;
using coop::Msg;
using coop::PeerId;
using coop::Reader;
using coop::Where;
using coop::Writer;
using coop::kHostPeer;
using coop::kNoLevel;
using coop::Lane;
using coop::OnlineSetCompleteMsg;
using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using LPCSTR = const char*;
using string64 = char[64];
template <typename T> using xr_vector = std::vector<T>;
namespace wire = coop::levels::wire;
namespace grant = coop::levels::grant;
namespace mirror = coop::mirror;
namespace reconcile = coop::reconcile;

constexpr u16 kActor = 0, kNoId = 0xffff;
constexpr u16 kSpawn = 100, kReleased = 101, kItem = 102, kOldParent = 103, kNewParent = 104, kVictim = 105, kKiller = 106;
constexpr float flt_max = std::numeric_limits<float>::max();
constexpr u32 NET_PacketSizeLimit = 256;
constexpr bool TRUE = true, FALSE = false;
constexpr u16 M_SPAWN_UPDATE = 1, M_SPAWN_OBJECT_PHANTOM = 2, M_SPAWN_OBJECT_ASPLAYER = 4;
#define VERIFY(value) CHECK(value)

struct Fvector
{
	float x = 0.f;
	void set(float x_, float, float) { x = x_; }
	float distance_to(const Fvector& pos) const { return x >= pos.x ? x - pos.x : pos.x - x; }
};

struct NET_Packet
{
	struct { u8 data[NET_PacketSizeLimit]; u16 count; } B{};
	u32 r_pos = 0;
	template <typename T> void write(T value) { std::memcpy(B.data + B.count, &value, sizeof(value)); B.count += sizeof(value); }
	void w_u64(u64 value) { write(value); }
	void w_u16(u16 value) { write(value); }
	void r_begin(u16& type) { type = 0; }
	void r_stringZ(string64& section) { std::copy_n("fixture", sizeof("fixture"), section); }
};

struct ClientID { u32 value = 0; void set(u32 id) { value = id; } };
struct Flags16
{
	u16 value = 0;
	bool is(u16 flag) const { return (value & flag) != 0; }
	void set(u16 flag, bool on) { value = on ? value | flag : value & ~flag; }
};
struct xrClientData;
struct CSE_Abstract
{
	virtual ~CSE_Abstract() = default;
	u16 ID = kNoId, ID_Parent = kNoId, m_tGraphID = kNoId;
	xrClientData* owner = nullptr;
	bool net_Processed = false;
	Flags16 s_flags;
	u16 spawn_size = sizeof(u16);
	void Spawn_Write(NET_Packet& packet, bool) { packet.B.count = 0; packet.w_u16(ID); packet.B.count = spawn_size; }
	void UPDATE_Write(NET_Packet&) {}
	void set_name_replace(const char*) {}
};
struct CSE_ALifeObject : CSE_Abstract
{
	std::vector<u8> client_data;
	bool keep_saved_data_anyway() const { return false; }
};
struct CSE_ALifeDynamicObject : CSE_ALifeObject
{
	u32 m_tNodeID = 0;
	u16 m_tSpawnID = 1;
	bool m_bOnline = false;
	std::string s_name = "fixture";
	Fvector o_Position, o_Angle;
	xr_vector<u16> children;
	u32 rollbacks = 0;
	void switch_offline() { ++rollbacks; m_bOnline = false; }
	virtual LPCSTR __stdcall name() const { return s_name.c_str(); }
	const char* name_replace() const { return "fixture"; }
	void Spawn_Read(NET_Packet&) {}
};
struct CSE_ALifeCreatureAbstract : CSE_ALifeDynamicObject
{
	bool alive = true;
	bool g_Alive() const { return alive; }
};
struct CSE_ALifeCreatureActor : CSE_ALifeCreatureAbstract {};
struct CSE_ALifeMonsterAbstract : CSE_ALifeCreatureAbstract { u16 m_group_id = kNoId; };
struct CSE_ALifeTrader : CSE_ALifeDynamicObject {};
struct CSE_ALifeGroupAbstract { virtual ~CSE_ALifeGroupAbstract() = default; };
struct FixtureAggregate : CSE_ALifeMonsterAbstract, CSE_ALifeGroupAbstract {};
struct CSE_ALifeOnlineOfflineGroup : CSE_ALifeDynamicObject
{
	std::map<u16, CSE_ALifeMonsterAbstract*> members;
	unsigned binds = 0;
	const auto& squad_members() const { return members; }
	void on_after_game_load(); // defined below the ALife
};
struct ClientState { const char* getName() const { return "fixture"; } };
struct xrClientData { ClientID ID; CSE_Abstract* owner = nullptr; ClientState* ps = nullptr; };
u32 net_flags(bool, bool) { return 0; }
bool psNET_direct_connect = false;
struct xrServer
{
	xrClientData local{{1}}, remote{{2}};
	std::map<u16, CSE_Abstract*> entities;
	xr_vector<u16> conn_spawned_ids;
	std::vector<std::pair<u32, NET_Packet>> sent;
	xrClientData* GetServerClient() { return &local; }
	CSE_Abstract* ID_to_entity(u16 id) const
	{
		const auto it = entities.find(id);
		return it == entities.end() ? nullptr : it->second;
	}
	void SendTo(ClientID client, const NET_Packet& packet, u32) { sent.emplace_back(client.value, packet); }
	void SendBroadcast(ClientID client, const NET_Packet& packet, u32) { sent.emplace_back(client.value, packet); }
	void initial_spawn(CSE_Abstract* E, xrClientData* CL);
	void Perform_connect_spawn(CSE_Abstract* E, xrClientData* CL, NET_Packet& P);
} server;
struct CGameObject { std::string section = "fixture"; const std::string& cNameSect() const { return section; } };
struct FixtureObjects { CGameObject* net_Find(u16 id); };
struct FixtureLevel { bool bReady = false; xrServer* Server = &server; FixtureObjects Objects; };
FixtureLevel level;
FixtureLevel* g_pGameLevel = &level;
FixtureLevel& Level() { return *g_pGameLevel; }
template <typename T, typename U> T smart_cast(U* p) { return dynamic_cast<T>(p); }

struct FixtureAlife
{
	CSE_ALifeCreatureActor local_actor;
	std::map<u16, CSE_ALifeDynamicObject*> registered;
	unsigned switches = 0;
	unsigned object_reads = 0;
	unsigned removes = 0, adds = 0;
	std::vector<bool> registry_removes, registry_adds;

	FixtureAlife& graph() { return *this; }
	FixtureAlife& objects() { return *this; }
	auto begin() const { return registered.begin(); }
	auto end() const { return registered.end(); }
	FixtureAlife& server() { return *this; }
	CSE_ALifeCreatureActor* actor() { return &local_actor; }
	CSE_ALifeDynamicObject* object(u16 id, bool)
	{
		++object_reads;
		const auto it = registered.find(id);
		return it == registered.end() ? nullptr : it->second;
	}
	CSE_ALifeDynamicObject* ID_to_entity(u16) { return nullptr; }
	bool IsFreeID(u16) { return true; }
	u16 PerformIDgen(u16 id) { return id; }
	void register_object(CSE_ALifeDynamicObject* e, bool)
	{
		if (smart_cast<CSE_ALifeOnlineOfflineGroup*>(e))
			e->m_tGraphID = kNoId; // on_before_register leaves an unbound squad outside the graph
		registered.emplace(e->ID, e);
	}
	void switch_online(CSE_ALifeDynamicObject* e) { ++switches; e->m_bOnline = true; }
	void switch_offline(CSE_ALifeDynamicObject* e) { e->switch_offline(); }
	// CALifeSwitchManager's pair a squad's switch uses for each member (alife_switch_manager.cpp): defined below the commit hooks
	void remove_online(CSE_ALifeDynamicObject* e, bool update_registries);
	void add_online(CSE_ALifeDynamicObject* e, bool update_registries);
};

FixtureAlife alife;
// The stock binding of a loaded squad: each member it lists is looked up and bound.
void CSE_ALifeOnlineOfflineGroup::on_after_game_load()
{
	++binds;
	for (auto& m : members)
		m.second = smart_cast<CSE_ALifeMonsterAbstract*>(alife.object(m.first, true));
}
struct FixtureAi
{
	FixtureAlife& alife() { return npc_fixture::alife; }
	FixtureAlife* get_alife() { return &alife(); }
	const FixtureAi& game_graph() const { return *this; }
	bool valid_vertex_id(u16 graph) const { return graph != kNoId; }
};
FixtureAi ai() { return {}; }
FixtureAlife& alife_rw() { return alife; }

namespace squad { bool bound(const CSE_ALifeOnlineOfflineGroup&); }
// PRODUCTION_SQUAD_BOUND

struct Manager
{
	bool running = false;
	uint8_t roles = 0;
	u32 clock = 0;
	bool active() const { return running; }
	bool is_live_client() const { return running && coop::has(roles, coop::ProcessRole::Mirror); }
	u32 now_ms() const { return clock; }
	struct Session { u32 world_epoch() const { return 7; } };
	Session& session() { static Session s; return s; }
};
Manager& mgr() { static Manager manager; return manager; }
bool is_map_server() { return coop::has(mgr().roles, coop::ProcessRole::MapServer); }
bool is_mirror() { return coop::has(mgr().roles, coop::ProcessRole::Mirror); }
bool dedicated = false;
bool ghost_actor() { return dedicated || is_map_server(); }

namespace join
{
constexpr u32 kMaxPeerSlots = coop::kMaxPlayers + 1;
unsigned proxy_reads = 0;
std::map<PeerId, u16> proxies;
u16 proxy_of_peer(PeerId peer)
{
	++proxy_reads;
	const auto it = proxies.find(peer);
	return it == proxies.end() ? kNoId : it->second;
}
u16 to_local(u16 id) { return id; }
u16 to_host(u16 id) { return id; }
}
using join::kMaxPeerSlots;

struct xrCriticalSection {};
struct xrCriticalSectionGuard { explicit xrCriticalSectionGuard(xrCriticalSection&) {} };

namespace entities
{
int g_applying = 0;
struct ClientApply { ClientApply(); ~ClientApply(); };
// PRODUCTION_APPLY
}

namespace levels
{
namespace journal = coop::levels::journal;
namespace wire = npc_fixture::wire;
constexpr u32 kWithHolderLines = 8;
struct State
{
	// PRODUCTION_UP_RECORD
	std::vector<Up> up;
	journal::HeldMemory memory;
	std::set<u16> quiet;
	journal::ReleasesUnderWay releasing;
	u32 parents_unregistered = 0;
	u32 destroys_with_holder = 0;
	xrCriticalSection lock;
} g;
using JournalSender = State;
auto& outbox = g;
// The fixture's objects are no creatures of a squad: the head carries the id alone, a death or a release goes at the end
journal::ObjectHead head_of(u16 local_id)
{
	journal::ObjectHead h;
	h.id = local_id;
	return h;
}
journal::ObjectHead head_before_move(u16 item, const journal::ParentBefore&) { return head_of(item); }
journal::CreaturePlace place_of_creature(u16, journal::ObjectHead&)
{
	journal::CreaturePlace p;
	p.at = g.up.size();
	return p;
}
void client_unadopt(u16) { CHECK(false); }
// PRODUCTION_UP_HOOKS
// PRODUCTION_BIND_SQUAD
void up_member(u16, u16, bool) {}
void up_item_facts(u16) {}
u16 echo_now() { return reconcile::kNoEcho; }
u16 my_level() { return 3; }
}

struct LevelSide
{
	virtual ~LevelSide() = default;
	virtual void level_entity_up(EntityUp, u16, u16) = 0;
};
struct MapLevelSide final : LevelSide
{
	u32 m_nameless_infos = 0;
	// PRODUCTION_LEVEL_DISPATCH
} map_side;

struct Mode
{
	std::optional<t::FakeMode> answers;
	bool decides_world() const { return answers->decides_world(); }
	bool leads_level() const { return answers->leads_level(); }
	bool decides_here() const { return answers->decides_here(); }
	Where where(PeerId peer) const { return answers->where(peer); }
	LevelSide* level() { return answers->level() ? &map_side : nullptr; }
	bool online_elsewhere(u16 id) const { return answers->online_elsewhere(id); }
};
Mode& mode() { static Mode current; return current; }

// PRODUCTION_OBSERVER

namespace script { void note_released(u16) {} }
namespace items
{
void forget_item(u16) {}
bool read_initial(Reader&, CSE_Abstract*) { return true; } // the fixture's spawns carry no item state
}
namespace syncapi { void on_entity_destroyed(u16) {} }
struct CGameObject;
namespace world
{
bool is_player_proxy(u16 id) { return id == kOldParent; }
bool is_player_character(const CSE_Abstract* e) { return smart_cast<const CSE_ALifeCreatureActor*>(e) != nullptr; }
CGameObject* object_here(u16 id); // a body of entities::local_bodies; defined below them
// PRODUCTION_ALIFE_ENTITY
}
namespace spawn_commit
{
using namespace coop::spawn_commit;
// PRODUCTION_COMMIT_DECLARATIONS
void forget(u16 id);
void repair_mirror(CSE_ALifeDynamicObject* e, bool confirmed = false);
}
namespace entities
{
void host_on_switch(CSE_ALifeDynamicObject* entity, bool online);
u32 children_follow_body(CSE_ALifeDynamicObject* holder);
bool client_wants_online(u16 id);
}
void F_entity_Destroy(CSE_Abstract* e) { CHECK(e == nullptr); }
namespace spawn_commit
{
namespace
{
template <typename K, typename V> using xr_map = std::map<K, V>;
// PRODUCTION_COMMIT_STATE
}
// PRODUCTION_COMMIT_HOOKS
}
void xrServer::initial_spawn(CSE_Abstract* E, xrClientData* CL)
{
	// PRODUCTION_STOCK_SEND
}
// PRODUCTION_CONNECT_SPAWN
// The stock pair: remove_online cancels the attempt first (forget) and takes the body; add_online seals a new attempt around
// Process_spawn, with the local client of a level that is up.
void FixtureAlife::remove_online(CSE_ALifeDynamicObject* e, bool update_registries)
{
	++removes;
	registry_removes.push_back(update_registries);
	spawn_commit::forget(e->ID);
	e->m_bOnline = false;
}
void FixtureAlife::add_online(CSE_ALifeDynamicObject* e, bool update_registries)
{
	++adds;
	registry_adds.push_back(update_registries);
	spawn_commit::SwitchScope scope(e, update_registries);
	e->m_bOnline = true;
	npc_fixture::server.initial_spawn(e, &npc_fixture::server.local); // FixtureAlife::server() is the ALife's own accessor
}
namespace writing { std::set<u16> local; unsigned queries = 0; bool writes(u16 id) { ++queries; return local.count(id) != 0; } }
namespace net
{
void client_send(coop::Msg, const Writer&) {}
std::vector<std::pair<Msg, std::vector<u8>>> outbound;
void host_send(PeerId, Msg type, const Writer& w, Lane = Lane::Reliable) { outbound.emplace_back(type, w.data()); }
}
namespace requests
{
std::set<u16> leases;
unsigned lease_queries = 0;
bool client_lease_waiting(u16 id) { ++lease_queries; return leases.count(id) != 0; }
bool read_clone_initial(Reader&, u16, std::vector<u8>&) { return true; }
bool stage_clone_initial(CSE_ALifeDynamicObject*, const std::vector<u8>&, bool = false) { return true; }
bool clone_activate(u16) { return true; }
void clone_finish(u16, bool) {}
}

namespace events { bool client_parent_pending(u16) { return false; } }

namespace entities
{
enum class HostEventKind { Registered, Released };
struct HostEvent { HostEventKind kind; u16 id; bool online; bool applied = false; };
std::vector<HostEvent> g_host_events;
// PRODUCTION_ENTITY_HOOKS

bool spawn_group = false;
CSE_ALifeDynamicObject normal_spawn;
CSE_ALifeOnlineOfflineGroup group_spawn;
CSE_Abstract* F_entity_Create(const char*) { return spawn_group ? &group_spawn : &normal_spawn; }
bool update_revives = false;
void apply_update(CSE_ALifeDynamicObject* e, const NET_Packet&)
{
	if (auto* creature = smart_cast<CSE_ALifeCreatureAbstract*>(e); update_revives && creature) creature->alive = true;
}
void place_offline(CSE_ALifeDynamicObject*, const Fvector&, const Fvector&, u32, u16) {}
void write_switch(Writer& w, CSE_ALifeDynamicObject* e, bool) { w.u16(e->ID); }
u64 g_host_switches = 0;
void bring_child_online(CSE_ALifeDynamicObject* e) { alife.switch_online(e); }
void client_on_destroy(PeerId, Reader&) { CHECK(false); }
// every fixture spawn is new here: nothing is replaced, every clone state is empty
std::set<u16> local_bodies;
std::vector<std::pair<u16, bool>> switch_reports;
std::vector<u16> body_children; // holders whose committed body took the children that came meanwhile
void host_on_switch(CSE_ALifeDynamicObject* e, bool online) { switch_reports.emplace_back(e->ID, online); }
u32 children_follow_body(CSE_ALifeDynamicObject* holder) { body_children.push_back(holder->ID); return 0; }
void client_remove(u16) { CHECK(false); }
void squads_made_whole(const CSE_ALifeDynamicObject*) {}
bool mirror_log_allowed() { return false; }
bool log_allowed(unsigned&) { return false; }
struct { void add(u16, unsigned) {} void done(u16) {} } g_id_retry;
std::set<u16> g_refetched, g_online;
std::map<u16, unsigned> g_tracks;
void drop_dead_unbound(CSE_ALifeOnlineOfflineGroup&) {}
bool client_wants_online(u16 id) { return g_online.count(id) != 0; }
unsigned g_missing, g_mirror_stale, g_mirror_log_info, g_mirror_online_now, g_mirror_with_holder, g_mirror_broken_holder,
    g_client_spawns, g_stale_spawns, g_replaced;

// PRODUCTION_SPAWN

// The fixture has only the stored header fields; the production hash handler decides when and how to reconcile them.
int g_coop_reconcile = 1;
reconcile::Watch g_rc_watch;
reconcile::Watch g_rc_body_watch;
reconcile::Queue g_rc_repairs;
struct { u64 compared = 0, differed = 0, rosters_asked = 0, rosters_in = 0; } g_rc;
u32 g_rc_log = 0;
struct { u32 dwPrecacheFrame = 0; } Device;
bool world_up() { return mgr().active(); }
bool row_of(CSE_ALifeDynamicObject* e, reconcile::Row& r)
{
	r.id = e->ID;
	r.parent = e->ID_Parent;
	r.online = online_here(e);
	const auto* c = smart_cast<const CSE_ALifeCreatureAbstract*>(e);
	r.alive = !c || c->g_Alive();
	r.kind = reconcile::kind_of(e->s_name.c_str());
	return true;
}
reconcile::Row mapless_row(CSE_ALifeDynamicObject*, const reconcile::Row& row) { return reconcile::mapless(row); }
namespace xfer = coop::xfer;
// PRODUCTION_ROSTER_COLLECT
// PRODUCTION_ROSTER_HASH
// PRODUCTION_ROSTER_APPLY
}

namespace world
{
// The fixture body exposes the section identity used by the local receipt check.
CGameObject* object_here(u16 id)
{
	static CGameObject body;
	return entities::local_bodies.count(id) ? &body : nullptr;
}
}

CGameObject* FixtureObjects::net_Find(u16 id) { return world::object_here(id); }

namespace events
{
u16 root_of(u16 id) { return id; }
xrCriticalSection g_lock;
// PRODUCTION_EVENT_RECORDS
std::map<u16, ParentChange> g_parent_changes;
std::map<u16, u16> g_last_holder;
std::vector<Death> g_deaths;
// PRODUCTION_EVENT_HOOKS
}

void process(const char* name, bool active)
{
	const auto& c = t::mode_case(name);
	mgr() = {active, active ? c.answers.roles : u8{0}};
	mode().answers.emplace(c);
	dedicated = std::string_view(name) == "world_server";
	mode().answers->place(2, t::Spot::Joining);
	mode().answers->place(3, t::Spot::Elsewhere);
	alife = {};
	join::proxies.clear();
	join::proxy_reads = 0;
}

void check_observer(const char* name, bool active, float expected_distance, bool walk, unsigned object_reads)
{
	process(name, active);
	alife.local_actor.o_Position.x = 20.f;
	CSE_ALifeDynamicObject joining, away;
	joining.o_Position.x = 7.f;
	away.o_Position.x = 2.f;
	join::proxies = {{PeerId{2}, u16{200}}, {PeerId{3}, u16{201}}};
	alife.registered = {{u16{200}, &joining}, {u16{201}, &away}};
	CHECK_EQ(observer_distance({}), expected_distance);
	CHECK_EQ(join::proxy_reads, walk ? kMaxPeerSlots - 1 : 0u);
	CHECK_EQ(alife.object_reads, object_reads);
}

void check_spawn(u8 word, mirror::Placement expected, bool group = false, u16 graph = kNoId)
{
	alife = {};
	entities::g_online.clear();
	entities::normal_spawn = {};
	entities::group_spawn = {};
	entities::spawn_group = group;
	Writer packet;
	packet.u16(kSpawn);
	packet.u16(kNoId);
	packet.u8(word);
	const float zero[3] = {};
	packet.vec3(zero);
	packet.vec3(zero);
	packet.u32(0); // level vertex
	packet.u16(graph);
	packet.u16(0); // spawn packet length (the stub supplies a stock entity)
	packet.u16(0); // update packet length
	Reader r(packet.ptr(), packet.size());
	entities::client_on_spawn(kHostPeer, r);
	CHECK(r.ok());
	CHECK_EQ(r.remaining(), size_t{0});
	const auto* spawned = alife.object(kSpawn, true);
	REQUIRE(spawned != nullptr);
	CHECK_EQ(entities::g_online.count(kSpawn) == 1, expected != mirror::Placement::Offline);
	CHECK_EQ(spawned->m_bOnline, expected == mirror::Placement::OnlineNow);
	CHECK_EQ(alife.switches, expected == mirror::Placement::OnlineNow ? 1u : 0u);
}

void check_reports(bool record_local, bool report_up)
{
	entities::g_host_events.clear();
	events::g_parent_changes.clear();
	events::g_last_holder.clear();
	events::g_deaths.clear();
	levels::g.up.clear();

	CSE_ALifeDynamicObject spawned, item;
	spawned.ID = kSpawn;
	item.ID = kItem;
	alife.registered[kItem] = &item; // a map server journals the moves of its own ALife's objects only
	entities::host_on_entity_registered(&spawned);
	entities::host_on_entity_released(kReleased);
	events::host_on_parent_changed(kItem, kOldParent, kNewParent);
	events::host_on_death(kVictim, kKiller);

	CHECK_EQ(entities::g_host_events.size(), record_local ? size_t{2} : size_t{0});
	CHECK_EQ(events::g_parent_changes.size(), record_local ? size_t{1} : size_t{0});
	CHECK_EQ(events::g_deaths.size(), record_local ? size_t{1} : size_t{0});
	if (record_local)
	{
		REQUIRE(entities::g_host_events.size() == 2);
		CHECK_EQ(entities::g_host_events[0].kind, entities::HostEventKind::Registered);
		CHECK_EQ(entities::g_host_events[0].id, kSpawn);
		CHECK(!entities::g_host_events[0].applied);
		CHECK_EQ(entities::g_host_events[1].kind, entities::HostEventKind::Released);
		CHECK_EQ(entities::g_host_events[1].id, kReleased);
		CHECK(events::g_parent_changes.count(kItem) && events::g_parent_changes.at(kItem).old_parent == kOldParent);
		CHECK(events::g_deaths.size() == 1 && events::g_deaths.front().victim == kVictim &&
		    events::g_deaths.front().killer == kKiller);
	}
	const levels::State::Up expected[] = {
	    {wire::LevelEntityHead::Spawn, kSpawn, kNoId},
	    {wire::LevelEntityHead::Destroy, kReleased, kNoId},
	    {wire::LevelEntityHead::Parent, kItem, kNewParent},
	    {wire::LevelEntityHead::Died, kVictim, kKiller},
	};
	REQUIRE(levels::g.up.size() == (report_up ? std::size(expected) : 0));
	for (size_t i = 0; i < levels::g.up.size(); ++i)
	{
		CHECK_EQ(levels::g.up[i].op, expected[i].op);
		CHECK_EQ(levels::g.up[i].a, expected[i].a);
		CHECK_EQ(levels::g.up[i].b, expected[i].b);
	}
}

// Expected results are the HEAD paths in each process. They do not depend on Mode answers.
using Placement = mirror::Placement;
struct Expected
{
	float min_distance;
	unsigned object_reads;
	Placement unmarked, marked;
	bool local_records, world_reports;
};
constexpr auto vote = Placement::SwitchVote, now = Placement::OnlineNow;
constexpr Expected coop_host{2.f, 2, vote, vote, true, false};
constexpr Expected coop_client{20.f, 0, now, now, false, false};
constexpr Expected world_server{7.f, 1, vote, vote, true, false};
constexpr Expected map_server{2.f, 2, vote, vote, true, true};
constexpr Expected server_client{20.f, 0, vote, now, false, false};
constexpr Expected none{20.f, 0, vote, vote, false, false};

#define NPC_PATHS(name) \
	TEST(npc_s6_observer_##name) \
	{ \
		check_observer(#name, std::string_view(#name) != "none", name.min_distance, name.object_reads != 0, name.object_reads); \
	} \
	TEST(npc_s6_spawn_##name) \
	{ \
		process(#name, std::string_view(#name) != "none"); \
		check_spawn(0, Placement::Offline); \
		check_spawn(1, name.unmarked); \
		check_spawn(wire::kSpawnOnlineAtYourLevel, name.marked); \
		check_spawn(wire::kSpawnOnlineAtYourLevel, vote, true); \
		check_spawn(wire::kSpawnOnlineAtYourLevel, vote, false, 1); \
	} \
	TEST(npc_s6_reports_##name) \
	{ \
		process(#name, std::string_view(#name) != "none"); \
		check_reports(name.local_records, name.world_reports); \
	}
MODE_CASES(NPC_PATHS)
#undef NPC_PATHS

TEST(npc_s6_a_wire_squad_keeps_its_map_on_the_map_server)
{
	process("map_server", true);
	check_spawn(0, Placement::Offline, true, 1);
	CHECK_EQ(alife.object(kSpawn, true)->m_tGraphID, u16{1});

	process("coop_client", true);
	check_spawn(0, Placement::Offline, true, 1);
	CHECK_EQ(alife.object(kSpawn, true)->m_tGraphID, kNoId);
}

TEST(npc_s6_reports_map_server_during_world_apply)
{
	process("map_server", true);
	{
		entities::ClientApply apply;
		check_reports(false, false);
	}
	check_reports(true, true);
}

TEST(npc_s6_observer_coop_host_startup)
{
	check_observer("coop_host", false, 20.f, false, 0);
}

TEST(npc_s6_observer_world_server_startup)
{
	check_observer("world_server", false, flt_max, false, 0);
}

void prepare_commit(const char* name, CSE_ALifeDynamicObject& e)
{
	process(name, std::string_view(name) != "none");
	spawn_commit::reset();
	server = {};
	level = {};
	psNET_direct_connect = false;
	entities::local_bodies.clear();
	entities::g_rc_watch.reset();
	entities::g_rc_body_watch.reset();
	entities::g_rc_repairs.clear();
	requests::leases.clear();
	writing::local.clear();
	writing::queries = 0;
	requests::lease_queries = 0;
	entities::update_revives = false;
	entities::g_online.clear();
	entities::switch_reports.clear();
	entities::body_children.clear();
	g_log.clear();
	e.ID = kSpawn;
	e.m_bOnline = true;
	alife.registered[e.ID] = &e;
	server.entities[e.ID] = &e;
}

NET_Packet connect_spawn(CSE_Abstract& e, bool local)
{
	server.conn_spawned_ids.clear();
	e.net_Processed = false; // SendConnectionData resets this for each connecting client.
	NET_Packet packet;
	server.Perform_connect_spawn(&e, local ? &server.local : &server.remote, packet);
	return packet;
}

void check_deferred_initial(const char* name)
{
	CSE_ALifeDynamicObject e;
	prepare_commit(name, e);
	{
		spawn_commit::SwitchScope scope(&e, true);
		server.initial_spawn(&e, nullptr); // SLS_Default runs before the local client exists.
	}
	REQUIRE(spawn_commit::pending(&e) != nullptr);
	CHECK_EQ(spawn_commit::body_result(&e), spawn_commit::Result::Wait);
	CHECK(!spawn_commit::online_for_publication(&e, true));
	CHECK(server.sent.empty());
	connect_spawn(e, true); // Connection packets still obey the level-ready guard.
	CHECK(server.sent.empty());
	CHECK(!spawn_commit::pending(&e)->stamped);
	level.bReady = true;
	e.spawn_size = NET_PacketSizeLimit - spawn_commit::kTrailerSize;
	connect_spawn(e, true);
	CHECK(server.sent.empty());
	CHECK(!spawn_commit::pending(&e)->stamped);
	e.spawn_size = sizeof(u16);
	CSE_ALifeDynamicObject replacement;
	replacement.ID = e.ID;
	alife.registered[e.ID] = &replacement;
	connect_spawn(e, true);
	CHECK(server.sent.empty());
	CHECK(!spawn_commit::pending(&e)->stamped);
	alife.registered[e.ID] = &e;
	server.entities[e.ID] = &replacement;
	connect_spawn(e, true);
	CHECK(server.sent.empty());
	CHECK(!spawn_commit::pending(&e)->stamped);
	server.entities[e.ID] = &e;
	mgr().clock = spawn_commit::kMaxWaitMs - 1;
	spawn_commit::frame();
	REQUIRE(spawn_commit::pending(&e) != nullptr);
	const u64 token = spawn_commit::pending(&e)->attempt.token;
	level.bReady = true; // Load precedes net_start_client6's request for connection data.
	psNET_direct_connect = true; // A remote connection never borrows the direct client's receipt.
	const auto remote = connect_spawn(e, false);
	CHECK_EQ(spawn_commit::ticket(remote).token, u64{0});
	CHECK(!spawn_commit::pending(&e)->stamped);
	CHECK_EQ(spawn_commit::pending(&e)->attempt.token, token);
	NET_Packet packet = connect_spawn(e, true);
	CHECK_EQ(spawn_commit::ticket(packet).token, token);
	CHECK(spawn_commit::pending(&e)->stamped);
	CHECK_EQ(spawn_commit::pending(&e)->started, mgr().clock);
	mgr().clock = spawn_commit::kMaxWaitMs + 1;
	spawn_commit::frame(); // The receipt deadline starts when the actual local packet was queued.
	CHECK(e.m_bOnline);
	REQUIRE(spawn_commit::pending(&e) != nullptr);
	CHECK(entities::switch_reports.empty());
	{
		spawn_commit::Receipt receipt(packet);
		CHECK(!receipt.stale());
		entities::local_bodies.insert(e.ID);
		receipt.succeed();
	}
	spawn_commit::frame();
	CHECK(e.m_bOnline);
	CHECK_EQ(e.rollbacks, u32{0});
	CHECK_EQ(entities::switch_reports.size(), size_t{1});
	CHECK(spawn_commit::online_for_publication(&e, true));
	spawn_commit::frame();
	CHECK_EQ(entities::switch_reports.size(), size_t{1});
}

TEST(npc_initial_spawn_connects_on_coop_host) { check_deferred_initial("coop_host"); }
TEST(npc_initial_spawn_connects_on_map_server) { check_deferred_initial("map_server"); }

void check_commit_failures(const char* name)
{
	for (bool connect : {false, true})
	{
		CSE_ALifeDynamicObject e;
		prepare_commit(name, e);
		{
			spawn_commit::SwitchScope scope(&e, true);
			server.initial_spawn(&e, nullptr);
		}
		if (connect)
		{
			level.bReady = true;
			mgr().clock = 25;
			connect_spawn(e, true);
		}
		mgr().clock += spawn_commit::kMaxWaitMs;
		spawn_commit::frame();
		CHECK(!e.m_bOnline);
		CHECK_EQ(e.rollbacks, u32{1});
		CHECK(entities::switch_reports.empty());
		CHECK(spawn_commit::g_pending.empty());
		// The line names the cause a stand's log must tell apart: no connection spawn came, or the local level never answered
		CHECK_EQ(log_lines_with(connect ? "has no committed body (no local answer in time); switching offline"
		                                : "has no committed body (no local connection in time); switching offline"),
		    size_t{1});
	}
	// outcome: 0 the local spawn failed, 1 its receipt said yes but no body is here, 2 the spawn queue dropped it, 3 nothing was sent
	const char* const causes[] = {"(local spawn failed)", "(body gone)", "(dropped before spawn)", "(no local packet)"};
	for (u8 outcome : {u8{0}, u8{1}, u8{2}, u8{3}})
	{
		CSE_ALifeDynamicObject e;
		prepare_commit(name, e);
		level.bReady = true;
		{
			spawn_commit::SwitchScope scope(&e, true);
			if (outcome != 3)
			{
				server.initial_spawn(&e, &server.local);
			}
		}
		if (outcome != 3)
		{
			REQUIRE(!server.sent.empty());
			NET_Packet packet = server.sent.front().second;
			REQUIRE(spawn_commit::ticket(packet).token != 0);
			if (outcome == 2)
			{
				spawn_commit::discard(packet);
			}
			else
			{
				spawn_commit::Receipt receipt(packet);
				CHECK(!receipt.stale());
				if (outcome == 1)
				{
					receipt.succeed(); // A successful receipt without a real body still fails closed.
				}
			}
		}
		spawn_commit::frame();
		CHECK(!e.m_bOnline);
		CHECK_EQ(e.rollbacks, u32{1});
		CHECK(entities::switch_reports.empty());
		CHECK_EQ(log_lines_with(std::string("has no committed body ") + causes[outcome] + "; switching offline"), size_t{1});
		CHECK_EQ(log_lines_with("has no committed body"), size_t{1});
		// Never stuck: the rollback leaves no mark, the normal switch's next attempt commits and publishes it once
		e.m_bOnline = true;
		server.sent.clear();
		{
			spawn_commit::SwitchScope scope(&e, true);
			server.initial_spawn(&e, &server.local);
		}
		REQUIRE(!server.sent.empty());
		{
			spawn_commit::Receipt receipt(server.sent.front().second);
			CHECK(!receipt.stale());
			entities::local_bodies.insert(e.ID);
			receipt.succeed();
		}
		spawn_commit::frame();
		CHECK(e.m_bOnline);
		CHECK_EQ(e.rollbacks, u32{1});
		CHECK_EQ(entities::switch_reports.size(), size_t{1});
		CHECK(spawn_commit::g_pending.empty());
	}
}

TEST(npc_commit_failures_stay_closed_on_coop_host) { check_commit_failures("coop_host"); }
TEST(npc_commit_failures_stay_closed_on_map_server) { check_commit_failures("map_server"); }

void check_stale_and_retry(const char* name)
{
	CSE_ALifeDynamicObject e;
	prepare_commit(name, e);
	level.bReady = true;
	{
		spawn_commit::SwitchScope scope(&e, true);
		server.initial_spawn(&e, &server.local);
	}
	REQUIRE(!server.sent.empty());
	NET_Packet old = server.sent.front().second;
	const u64 old_token = spawn_commit::ticket(old).token;
	REQUIRE(old_token != 0);
	spawn_commit::forget(e.ID);
	server.sent.clear();
	level.bReady = false;
	{
		spawn_commit::SwitchScope scope(&e, true);
		server.initial_spawn(&e, nullptr);
	}
	REQUIRE(spawn_commit::pending(&e) != nullptr);
	CHECK(spawn_commit::pending(&e)->attempt.token != old_token);
	{
		spawn_commit::Receipt stale(old);
		CHECK(stale.stale());
		stale.succeed();
	}
	CHECK_EQ(spawn_commit::body_result(&e), spawn_commit::Result::Wait);
	level.bReady = true;
	NET_Packet fresh = connect_spawn(e, true);
	{
		spawn_commit::Receipt receipt(fresh);
		CHECK(!receipt.stale());
		receipt.defer();
	}
	CHECK_EQ(spawn_commit::body_result(&e), spawn_commit::Result::Wait);
	{
		spawn_commit::Receipt receipt(fresh);
		CHECK(!receipt.stale());
		entities::local_bodies.insert(e.ID);
		receipt.succeed();
	}
	spawn_commit::frame();
	CHECK(e.m_bOnline);
	CHECK_EQ(entities::switch_reports.size(), size_t{1});
	spawn_commit::reset();
	{ spawn_commit::Receipt stale(fresh); CHECK(stale.stale()); }
}

TEST(npc_stale_receipt_cannot_finish_retry_on_coop_host) { check_stale_and_retry("coop_host"); }
TEST(npc_stale_receipt_cannot_finish_retry_on_map_server) { check_stale_and_retry("map_server"); }

// A bound squad of two online members, its ALife and server entities in place.
void prepare_squad(const char* name, CSE_ALifeOnlineOfflineGroup& squad, CSE_ALifeMonsterAbstract& first,
    CSE_ALifeMonsterAbstract& last)
{
	prepare_commit(name, squad);
	first.ID = kItem;
	last.ID = kReleased;
	first.m_bOnline = last.m_bOnline = true;
	first.m_group_id = last.m_group_id = squad.ID;
	squad.members = {{first.ID, &first}, {last.ID, &last}};
	for (auto* e : {&first, &last})
	{
		alife.registered[e->ID] = e;
		server.entities[e->ID] = e;
	}
}

// The tagged local packet of `id` sent last (the broadcast copy of a spawn carries no ticket).
NET_Packet last_local_packet(u16 id)
{
	for (auto it = server.sent.rbegin(); it != server.sent.rend(); ++it)
	{
		const auto t = spawn_commit::ticket(it->second);
		if (t.token && t.id == id)
			return it->second;
	}
	return {};
}

// The local level's answer to the last packet of `id`: its body was made, or its spawn failed.
void answer(u16 id, bool body)
{
	NET_Packet packet = last_local_packet(id);
	REQUIRE(spawn_commit::ticket(packet).token != 0);
	spawn_commit::Receipt receipt(packet);
	CHECK(!receipt.stale());
	if (body)
	{
		entities::local_bodies.insert(id);
		receipt.succeed();
	}
}

// The stock switch of a bound squad on a level that is up (CSE_ALifeOnlineOfflineGroup::switch_online: add_online of each member
// without registries, inside the squad's scope).
void switch_squad_online(CSE_ALifeOnlineOfflineGroup& squad)
{
	squad.m_bOnline = true;
	spawn_commit::SwitchScope group_scope(&squad);
	for (auto& m : squad.members)
	{
		spawn_commit::SwitchScope member_scope(m.second, false);
		server.initial_spawn(m.second, &server.local);
	}
}

constexpr u32 kRetries = 2; // the times a member without a body is spawned again while the rest of its squad keeps theirs

void check_deferred_squad(const char* name, bool failed_member)
{
	CSE_ALifeOnlineOfflineGroup squad;
	CSE_ALifeMonsterAbstract first, last;
	prepare_squad(name, squad, first, last);
	{
		spawn_commit::SwitchScope group_scope(&squad);
		for (auto* e : {&first, &last})
		{
			spawn_commit::SwitchScope member_scope(e, false);
			server.initial_spawn(e, nullptr);
		}
	}
	spawn_commit::frame();
	CHECK_EQ(squad.rollbacks, u32{0});
	CHECK(entities::switch_reports.empty());
	level.bReady = true;
	for (auto* e : {&first, &last})
	{
		NET_Packet packet = connect_spawn(*e, true);
		{
			spawn_commit::Receipt receipt(packet);
			CHECK(!receipt.stale());
			if (!failed_member || e == &first)
			{
				entities::local_bodies.insert(e->ID);
				receipt.succeed();
			}
		}
		spawn_commit::frame();
		if (e == &first)
		{
			CHECK(entities::switch_reports.empty());
			CHECK_EQ(squad.rollbacks, u32{0});
		}
	}
	CHECK_EQ(squad.rollbacks, u32{0});
	if (failed_member)
	{
		// The member that came keeps its body; the other one is spawned again with a fresh ticket, the squad still unpublished
		CHECK_EQ(alife.removes, 1u);
		CHECK_EQ(alife.adds, 1u);
		CHECK(first.m_bOnline && last.m_bOnline && squad.m_bOnline);
		CHECK(entities::switch_reports.empty());
		answer(last.ID, true);
		spawn_commit::frame();
		CHECK_EQ(squad.rollbacks, u32{0});
	}
	REQUIRE(entities::switch_reports.size() == 1);
	CHECK(entities::switch_reports.front() == std::make_pair(squad.ID, true));
	CHECK(spawn_commit::g_pending.empty());
}

// A member whose body did not come is spawned again; the members that came keep theirs and the squad goes up once, whole.
void check_squad_keeps_members_that_came(const char* name)
{
	CSE_ALifeOnlineOfflineGroup squad;
	CSE_ALifeMonsterAbstract first, last;
	prepare_squad(name, squad, first, last);
	level.bReady = true;
	switch_squad_online(squad);
	const u64 old_token = spawn_commit::ticket(last_local_packet(last.ID)).token;
	answer(first.ID, true);
	answer(last.ID, false);
	spawn_commit::frame();
	CHECK_EQ(squad.rollbacks, u32{0});
	CHECK(squad.m_bOnline && first.m_bOnline && last.m_bOnline);
	CHECK_EQ(alife.removes, 1u); // the stock pair of the failed member only
	CHECK_EQ(alife.adds, 1u);
	CHECK(entities::switch_reports.empty());
	CHECK(!spawn_commit::online_for_publication(&squad, true));
	const u64 new_token = spawn_commit::ticket(last_local_packet(last.ID)).token;
	CHECK(new_token != 0 && new_token != old_token);
	CHECK_EQ(log_lines_with("has no body (local spawn failed); spawning it again, try 1 of 2"), size_t{1});
	CHECK_EQ(log_lines_with("has no committed body"), size_t{0});
	answer(last.ID, true);
	spawn_commit::frame();
	CHECK_EQ(squad.rollbacks, u32{0});
	REQUIRE(entities::switch_reports.size() == 1);
	CHECK(entities::switch_reports.front() == std::make_pair(squad.ID, true));
	CHECK(spawn_commit::g_pending.empty());
	CHECK(spawn_commit::online_for_publication(&squad, true));
}

// A member that never gets a body: past its retries the squad goes offline whole (a published squad is always whole), and the
// normal switch's next attempt of the squad commits.
void check_squad_member_out_of_retries(const char* name)
{
	CSE_ALifeOnlineOfflineGroup squad;
	CSE_ALifeMonsterAbstract first, last;
	prepare_squad(name, squad, first, last);
	level.bReady = true;
	switch_squad_online(squad);
	answer(first.ID, true);
	for (u32 attempt = 0; attempt <= kRetries; ++attempt)
	{
		answer(last.ID, false);
		spawn_commit::frame();
		if (attempt < kRetries)
		{
			CHECK_EQ(squad.rollbacks, u32{0});
			CHECK_EQ(alife.adds, attempt + 1);
		}
	}
	CHECK_EQ(squad.rollbacks, u32{1});
	CHECK_EQ(alife.adds, kRetries);
	CHECK(entities::switch_reports.empty());
	CHECK(spawn_commit::g_pending.empty());
	CHECK_EQ(log_lines_with("spawning it again"), size_t{kRetries});
	CHECK_EQ(log_lines_with("has no committed body (local spawn failed); squad"), size_t{1});
	CHECK_EQ(log_lines_with("switches offline whole, 1 of 2 member(s) had a body"), size_t{1});
	switch_squad_online(squad);
	answer(first.ID, true);
	answer(last.ID, true);
	spawn_commit::frame();
	CHECK_EQ(squad.rollbacks, u32{1});
	CHECK_EQ(entities::switch_reports.size(), size_t{1});
	CHECK(spawn_commit::g_pending.empty());
}

// No member came: nothing to keep, the squad goes offline at once and the normal switch brings it again.
void check_squad_without_bodies(const char* name)
{
	CSE_ALifeOnlineOfflineGroup squad;
	CSE_ALifeMonsterAbstract first, last;
	prepare_squad(name, squad, first, last);
	level.bReady = true;
	switch_squad_online(squad);
	answer(first.ID, false);
	answer(last.ID, false);
	spawn_commit::frame();
	CHECK_EQ(squad.rollbacks, u32{1});
	CHECK_EQ(alife.adds, 0u);
	CHECK(entities::switch_reports.empty());
	CHECK(spawn_commit::g_pending.empty());
	CHECK_EQ(log_lines_with("has no committed body (local spawn failed); squad"), size_t{2});
}

// A member joins a squad its players see already (register_member: the member's own switch, registries and all). Its failed
// body is spawned again; the squad and its other member never leave the players' view.
void check_join_of_published_squad(const char* name)
{
	CSE_ALifeOnlineOfflineGroup squad;
	CSE_ALifeMonsterAbstract first, last;
	prepare_squad(name, squad, first, last);
	level.bReady = true;
	entities::local_bodies.insert(first.ID);
	{
		spawn_commit::SwitchScope scope(&last, true);
		server.initial_spawn(&last, &server.local);
	}
	CHECK(!spawn_commit::online_for_publication(&squad, true));
	answer(last.ID, false);
	spawn_commit::frame();
	CHECK_EQ(squad.rollbacks, u32{0});
	CHECK(entities::switch_reports.empty());
	CHECK_EQ(alife.adds, 1u);
	REQUIRE(spawn_commit::pending(&last) != nullptr); // still tracked with no squad switch in flight
	answer(last.ID, true);
	spawn_commit::frame();
	CHECK(entities::switch_reports.empty()); // published with its squad already
	CHECK(spawn_commit::g_pending.empty());
	CHECK(spawn_commit::online_for_publication(&squad, true));
}

TEST(npc_squad_keeps_members_that_came_on_coop_host) { check_squad_keeps_members_that_came("coop_host"); }
TEST(npc_squad_keeps_members_that_came_on_map_server) { check_squad_keeps_members_that_came("map_server"); }
TEST(npc_squad_member_out_of_retries_on_coop_host) { check_squad_member_out_of_retries("coop_host"); }
TEST(npc_squad_member_out_of_retries_on_map_server) { check_squad_member_out_of_retries("map_server"); }
TEST(npc_squad_without_bodies_on_coop_host) { check_squad_without_bodies("coop_host"); }
TEST(npc_squad_without_bodies_on_map_server) { check_squad_without_bodies("map_server"); }
TEST(npc_join_of_published_squad_on_coop_host) { check_join_of_published_squad("coop_host"); }
TEST(npc_join_of_published_squad_on_map_server) { check_join_of_published_squad("map_server"); }

TEST(npc_initial_squad_waits_for_all_bodies_on_coop_host)
{
	check_deferred_squad("coop_host", false);
	check_deferred_squad("coop_host", true);
}

TEST(npc_initial_squad_waits_for_all_bodies_on_map_server)
{
	check_deferred_squad("map_server", false);
	check_deferred_squad("map_server", true);
}

// A squad granted to a map server binds only once every member is here as a free offline creature; else the first member that is
// not, and why, go back with the grant (srv/coop_levels_xfer.cpp client_events says it in the log).
TEST(npc_grant_of_squad_names_the_member_that_keeps_it_unbound_on_map_server)
{
	process("map_server", true);
	CSE_ALifeOnlineOfflineGroup squad;
	CSE_ALifeMonsterAbstract first, last;
	CSE_ALifeDynamicObject item;
	squad.ID = kSpawn;
	first.ID = kItem;
	last.ID = kReleased;
	item.ID = kReleased;
	squad.members = {{first.ID, nullptr}, {last.ID, nullptr}};
	alife.registered[first.ID] = &first;
	u16 member = kNoId;
	CHECK(levels::bind_squad(squad, member) == grant::Refusal::MemberAbsent);
	CHECK_EQ(member, last.ID);
	alife.registered[last.ID] = &last;
	last.m_bOnline = true; // brought online here by a grant of its own
	member = kNoId;
	CHECK(levels::bind_squad(squad, member) == grant::Refusal::MemberOnline);
	CHECK_EQ(member, last.ID);
	CHECK_EQ(std::string(grant::refusal_text(grant::Refusal::MemberOnline)), std::string("is online here"));
	last.m_bOnline = false;
	last.ID_Parent = kNewParent;
	CHECK(levels::bind_squad(squad, member) == grant::Refusal::MemberHeld);
	last.ID_Parent = kNoId;
	alife.registered[last.ID] = &item;
	CHECK(levels::bind_squad(squad, member) == grant::Refusal::MemberNotCreature);
	CHECK_EQ(squad.binds, 0u); // nothing is bound while one member is wrong
	alife.registered[last.ID] = &last;
	member = kNoId;
	CHECK(levels::bind_squad(squad, member) == grant::Refusal::None);
	CHECK_EQ(member, kNoId);
	CHECK_EQ(squad.binds, 1u);
	CHECK(squad.members.at(first.ID) == &first && squad.members.at(last.ID) == &last);
	CHECK(levels::bind_squad(squad, member) == grant::Refusal::None); // bound already: not bound again
	CHECK_EQ(squad.binds, 1u);
	alife = {};
}

// Mirrors own their local body attempt, never the authority's online decision.
void check_mirror_body_receipt(const char* name)
{
	CSE_ALifeMonsterAbstract e;
	prepare_commit(name, e);
	level.bReady = true;
	entities::g_online.insert(e.ID);
	{
		entities::ClientApply remote;
		alife.add_online(&e, true);
	}
	NET_Packet first = last_local_packet(e.ID);
	REQUIRE(spawn_commit::ticket(first).token != 0);
	const u64 token = spawn_commit::ticket(first).token;
	spawn_commit::frame(); // Still queued: no duplicate body request.
	CHECK_EQ(alife.adds, 1u);
	{ spawn_commit::Receipt refused(first); CHECK(!refused.stale()); }
	spawn_commit::frame();
	CHECK(e.m_bOnline);
	CHECK(entities::g_online.count(e.ID) != 0);
	CHECK_EQ(alife.adds, 2u);
	CHECK_EQ(alife.removes, 1u);
	CHECK(entities::switch_reports.empty());
	NET_Packet retry = last_local_packet(e.ID);
	REQUIRE(spawn_commit::ticket(retry).token != token);
	{ spawn_commit::Receipt stale(first); CHECK(stale.stale()); stale.succeed(); }
	answer(e.ID, true);
	spawn_commit::frame();
	CHECK(e.m_bOnline);
	CHECK(entities::local_bodies.count(e.ID) != 0);
	CHECK(spawn_commit::g_pending.empty());
	CHECK(entities::switch_reports.empty());
}
TEST(npc_mirror_receipt_recovers_coop_client) { check_mirror_body_receipt("coop_client"); }
TEST(npc_mirror_receipt_recovers_server_client) { check_mirror_body_receipt("server_client"); }

void check_mirror_body_retry_bound(const char* name)
{
	CSE_ALifeMonsterAbstract e;
	prepare_commit(name, e);
	level.bReady = true;
	entities::g_online.insert(e.ID);
	{
		entities::ClientApply remote;
		alife.add_online(&e, true);
	}
	for (u32 attempt = 0; attempt <= kRetries; ++attempt)
	{
		answer(e.ID, false);
		spawn_commit::frame();
	}
	CHECK_EQ(alife.adds, kRetries + 1);
	for (unsigned frame = 0; frame < 20; ++frame) { spawn_commit::repair_mirror(&e); spawn_commit::frame(); }
	CHECK_EQ(alife.adds, kRetries + 1);
	CHECK(e.m_bOnline);
	CHECK(entities::g_online.count(e.ID) != 0);
	CHECK(entities::switch_reports.empty());
	spawn_commit::reset();
}
TEST(npc_mirror_permanent_failure_stops_coop_client) { check_mirror_body_retry_bound("coop_client"); }
TEST(npc_mirror_permanent_failure_stops_server_client) { check_mirror_body_retry_bound("server_client"); }

void check_mirror_confirmed_body(const char* name)
{
	CSE_ALifeMonsterAbstract e;
	prepare_commit(name, e);
	level.bReady = true;
	entities::g_online.insert(e.ID);
	// The ALife record says online, but its local game object was lost.
	NET_Packet update;
	entities::apply_switch(&e, true, {}, {}, 0, 0, &update);
	CHECK_EQ(alife.adds, 1u);
	REQUIRE(spawn_commit::pending(&e) != nullptr);
	entities::apply_switch(&e, true, {}, {}, 0, 0, &update);
	CHECK_EQ(alife.adds, 1u); // Repeated online must not race the queued local body.
	for (u32 attempt = 0; attempt <= kRetries; ++attempt)
	{
		answer(e.ID, false);
		spawn_commit::frame();
	}
	const u32 spent = alife.adds;
	// A later authority confirmation can recover after a temporary refusal, without an offline switch.
	entities::apply_switch(&e, true, {}, {}, 0, 0, &update);
	CHECK_EQ(alife.adds, spent + 1);
	answer(e.ID, true);
	spawn_commit::frame();
	CHECK_EQ(entities::local_bodies.count(e.ID), size_t{1});
	CHECK(entities::switch_reports.empty());
}
TEST(npc_mirror_confirmed_online_recovers_coop_client) { check_mirror_confirmed_body("coop_client"); }
TEST(npc_mirror_confirmed_online_recovers_server_client) { check_mirror_confirmed_body("server_client"); }

void check_mirror_connection_attempt(const char* name)
{
	CSE_ALifeMonsterAbstract e;
	prepare_commit(name, e);
	level.bReady = true;
	entities::g_online.insert(e.ID);
	// A save already marked this entity online; no add_online scope precedes the connection spawn.
	NET_Packet initial = connect_spawn(e, true);
	REQUIRE(spawn_commit::ticket(initial).token != 0);
	NET_Packet update;
	entities::apply_switch(&e, true, {}, {}, 0, 0, &update);
	CHECK_EQ(alife.adds, 0u); // The connection's own pending packet protects it from another spawn.
	{ spawn_commit::Receipt receipt(initial); entities::local_bodies.insert(e.ID); receipt.succeed(); }
	spawn_commit::frame();
	CHECK(entities::switch_reports.empty());
}
TEST(npc_mirror_connection_tracks_coop_client) { check_mirror_connection_attempt("coop_client"); }
TEST(npc_mirror_connection_tracks_server_client) { check_mirror_connection_attempt("server_client"); }

void check_full_online_preserves_squad(const char* name)
{
	CSE_ALifeOnlineOfflineGroup squad;
	CSE_ALifeMonsterAbstract first, last;
	prepare_squad(name, squad, first, last);
	net::outbound.clear();
	const u64 before_switches = entities::g_host_switches;
	entities::host_send_online_to(2);
	CHECK_EQ(entities::g_host_switches - before_switches, u64{1});
	std::vector<u16> switches, listed;
	for (const auto& message : net::outbound)
	{
		Reader r(message.second.data(), message.second.size());
		if (message.first == Msg::EntitySwitch) switches.push_back(r.u16());
		if (message.first == Msg::OnlineSetComplete)
		{
			OnlineSetCompleteMsg complete;
			REQUIRE(complete.read(r));
			listed = complete.ids;
		}
	}
	CHECK(switches == std::vector<u16>{squad.ID});
	std::sort(listed.begin(), listed.end());
	std::vector<u16> all{squad.ID, first.ID, last.ID};
	std::sort(all.begin(), all.end());
	CHECK(listed == all); // Completeness must still protect every online member from removal.
}
TEST(npc_full_online_preserves_squad_coop_host) { check_full_online_preserves_squad("coop_host"); }
TEST(npc_full_online_preserves_squad_map_server) { check_full_online_preserves_squad("map_server"); }

void check_mirror_cancelled_attempts(const char* name)
{
	for (unsigned cancellation = 0; cancellation != 5; ++cancellation)
	{
		CSE_ALifeMonsterAbstract e, replacement;
		prepare_commit(name, e);
		level.bReady = true;
		entities::g_online.insert(e.ID);
		{ entities::ClientApply remote; alife.add_online(&e, true); }
		NET_Packet old = last_local_packet(e.ID);
		REQUIRE(spawn_commit::ticket(old).token != 0);
		{ spawn_commit::Receipt refused(old); }
		if (cancellation == 0) entities::g_online.erase(e.ID);
		if (cancellation == 1) e.alive = false;
		if (cancellation == 2) { replacement.ID = e.ID; alife.registered[e.ID] = &replacement; server.entities[e.ID] = &replacement; }
		if (cancellation == 3) ++e.m_tSpawnID;
		if (cancellation == 4) spawn_commit::reset();
		spawn_commit::frame();
		CHECK_EQ(alife.adds, 1u);
		CHECK(spawn_commit::g_pending.empty());
		{ spawn_commit::Receipt stale(old); CHECK(stale.stale()); }
		CHECK(entities::switch_reports.empty());
	}
}
TEST(npc_mirror_cancelled_attempts_coop_client) { check_mirror_cancelled_attempts("coop_client"); }
TEST(npc_mirror_cancelled_attempts_server_client) { check_mirror_cancelled_attempts("server_client"); }

void check_mirror_existing_body_survives_repeat(const char* name)
{
	CSE_ALifeMonsterAbstract e;
	prepare_commit(name, e);
	level.bReady = true;
	entities::g_online.insert(e.ID);
	entities::local_bodies.insert(e.ID);
	NET_Packet repeat = connect_spawn(e, true);
	// The identity gate refuses this repeat because the existing living body already owns the ID.
	{ spawn_commit::Receipt refused(repeat); }
	spawn_commit::frame();
	CHECK_EQ(alife.removes, 0u);
	CHECK_EQ(alife.adds, 0u);
	CHECK(entities::switch_reports.empty());
}
TEST(npc_mirror_existing_body_survives_repeat_coop_client) { check_mirror_existing_body_survives_repeat("coop_client"); }
TEST(npc_mirror_existing_body_survives_repeat_server_client) { check_mirror_existing_body_survives_repeat("server_client"); }

void check_mirror_does_not_revive_dead_record(const char* name)
{
	CSE_ALifeMonsterAbstract e;
	prepare_commit(name, e);
	level.bReady = true;
	entities::g_online.insert(e.ID);
	e.alive = false;
	entities::update_revives = true; // An earlier positive switch can contain living-state bytes.
	NET_Packet stale_update;
	entities::apply_switch(&e, true, {}, {}, 0, 0, &stale_update);
	spawn_commit::frame();
	CHECK(!e.alive);
	CHECK_EQ(alife.adds, 0u);
	CHECK(entities::switch_reports.empty());
}
TEST(npc_mirror_dead_record_stays_dead_coop_client) { check_mirror_does_not_revive_dead_record("coop_client"); }
TEST(npc_mirror_dead_record_stays_dead_server_client) { check_mirror_does_not_revive_dead_record("server_client"); }

void check_mirror_squad_member_retry(const char* name)
{
	for (bool left : {false, true})
	{
		CSE_ALifeOnlineOfflineGroup squad;
		CSE_ALifeMonsterAbstract first, last;
		prepare_squad(name, squad, first, last);
		level.bReady = true;
		entities::local_bodies.insert(first.ID);
		entities::g_online = {squad.ID, first.ID, last.ID};
		{ entities::ClientApply remote; alife.add_online(&last, false); }
		answer(last.ID, false);
		if (left) { squad.members.erase(last.ID); last.m_group_id = kNoId; }
		spawn_commit::frame();
		CHECK_EQ(alife.adds, 2u);
		CHECK_EQ(alife.removes, 1u);
		CHECK_EQ(alife.registry_removes.back(), left);
		CHECK_EQ(alife.registry_adds.back(), left);
		CHECK(squad.m_bOnline);
		CHECK_EQ(first.m_group_id, squad.ID);
		CHECK(entities::local_bodies.count(first.ID) != 0);
		CHECK_EQ(squad.members.count(last.ID), left ? size_t{0} : size_t{1});
		answer(last.ID, true);
		spawn_commit::frame();
		CHECK(entities::switch_reports.empty());
	}
}
TEST(npc_mirror_squad_member_retry_coop_client) { check_mirror_squad_member_retry("coop_client"); }
TEST(npc_mirror_squad_member_retry_server_client) { check_mirror_squad_member_retry("server_client"); }

void check_mirror_static_trader_retry(const char* name)
{
	CSE_ALifeTrader e;
	prepare_commit(name, e);
	level.bReady = true;
	entities::g_online.insert(e.ID);
	NET_Packet update;
	entities::apply_switch(&e, true, {}, {}, 0, 0, &update);
	REQUIRE(spawn_commit::pending(&e) != nullptr);
	answer(e.ID, false);
	spawn_commit::frame();
	answer(e.ID, true);
	spawn_commit::frame();
	CHECK(e.m_bOnline);
	CHECK(entities::local_bodies.count(e.ID) != 0);
	CHECK(entities::switch_reports.empty());
}
TEST(npc_mirror_static_trader_retry_coop_client) { check_mirror_static_trader_retry("coop_client"); }
TEST(npc_mirror_static_trader_retry_server_client) { check_mirror_static_trader_retry("server_client"); }

void hash_npc(CSE_ALifeDynamicObject& e, bool authority_online, u32 clock)
{
	mgr().clock = clock;
	reconcile::Row row;
	entities::row_of(&e, row);
	row.online = authority_online;
	Writer packet;
	reconcile::write(packet, reconcile::hash_bucket(coop::xfer::bucket_of(e.ID), {row}));
	Reader r(packet.ptr(), packet.size());
	entities::client_on_hash(kHostPeer, r);
}
void confirm_online(CSE_ALifeDynamicObject& e, bool online)
{
	if (online) entities::g_online.insert(e.ID); else entities::g_online.erase(e.ID);
	NET_Packet update;
	entities::apply_switch(&e, online, {}, {}, 0, 0, &update);
}
void check_roster_missing_static_trader(const char* name)
{
	CSE_ALifeTrader e;
	prepare_commit(name, e);
	level.bReady = true;
	entities::g_online.insert(e.ID);
	hash_npc(e, true, 0); // Flag-only digest matches, but the live trader has no local body and no snapshot stream.
	reconcile::Action ask;
	REQUIRE(entities::g_rc_repairs.pop(ask));
	CHECK_EQ(ask.id, e.ID);
	CHECK_EQ(ask.what, u8{reconcile::Switch});
	confirm_online(e, true);
	hash_npc(e, true, 1); // A matching digest while the local packet waits must preserve the repair backoff.
	CHECK(!entities::g_rc_repairs.pop(ask));
	for (u32 attempt = 0; attempt <= kRetries; ++attempt) { answer(e.ID, false); spawn_commit::frame(); }
	hash_npc(e, true, 2);
	CHECK(!entities::g_rc_repairs.pop(ask));
	hash_npc(e, true, reconcile::kRepairWaitMs);
	REQUIRE(entities::g_rc_repairs.pop(ask));
	confirm_online(e, true);
	answer(e.ID, true);
	spawn_commit::frame();
	hash_npc(e, true, reconcile::kRepairWaitMs + 1);
	CHECK(!entities::g_rc_repairs.pop(ask));
	CHECK_EQ(entities::g_rc_body_watch.repairing(), size_t{0});
	CHECK(entities::local_bodies.count(e.ID) != 0);
	CHECK(entities::switch_reports.empty());
}
TEST(npc_roster_missing_static_trader_coop_client) { check_roster_missing_static_trader("coop_client"); }
TEST(npc_roster_missing_static_trader_server_client) { check_roster_missing_static_trader("server_client"); }

void check_roster_offline_confirmation(const char* name)
{
	for (bool local_online : {false, true})
	{
		CSE_ALifeTrader e;
		prepare_commit(name, e);
		level.bReady = true;
		e.m_bOnline = local_online;
		entities::g_online.insert(e.ID); // A stale local vote must not disappear behind an offline/offline digest match.
		hash_npc(e, false, 0);
		if (local_online)
		{
			reconcile::Row offline;
			entities::row_of(&e, offline);
			offline.online = false;
			Writer packet;
			reconcile::write_roster(packet, coop::xfer::bucket_of(e.ID), {offline});
			Reader r(packet.ptr(), packet.size());
			entities::client_on_roster(kHostPeer, r); // A genuine flag mismatch uses the complete roster path first.
		}
		reconcile::Action ask;
		REQUIRE(entities::g_rc_repairs.pop(ask));
		CHECK_EQ(ask.what, u8{reconcile::Switch});
		confirm_online(e, false);
		CHECK(!entities::client_wants_online(e.ID));
		CHECK(!e.m_bOnline);
		CHECK_EQ(alife.adds, 0u);
		hash_npc(e, false, reconcile::kRepairWaitMs);
		CHECK(!entities::g_rc_repairs.pop(ask));
	}
}
TEST(npc_roster_offline_confirmation_coop_client) { check_roster_offline_confirmation("coop_client"); }
TEST(npc_roster_offline_confirmation_server_client) { check_roster_offline_confirmation("server_client"); }

void check_bound_group_missing_member_confirmation(const char* name)
{
	CSE_ALifeOnlineOfflineGroup group;
	CSE_ALifeMonsterAbstract first, last;
	prepare_squad(name, group, first, last);
	level.bReady = true;
	entities::local_bodies.insert(first.ID);
	entities::g_online.insert(group.ID);
	NET_Packet update;
	entities::apply_group_switch(group, true, {}, {}, 0, 0, update);
	CHECK_EQ(alife.adds, 1u);
	CHECK_EQ(alife.removes, 1u);
	CHECK(group.m_bOnline);
	CHECK_EQ(group.members.size(), size_t{2});
	CHECK_EQ(first.m_group_id, group.ID);
	CHECK_EQ(last.m_group_id, group.ID);
	CHECK(entities::local_bodies.count(first.ID) != 0);
	entities::apply_group_switch(group, true, {}, {}, 0, 0, update);
	CHECK_EQ(alife.adds, 1u); // Do not race an existing local packet for the missing member.
	answer(last.ID, true);
	spawn_commit::frame();
	CHECK(entities::switch_reports.empty());
}
TEST(npc_bound_group_missing_member_confirmation_coop_client) { check_bound_group_missing_member_confirmation("coop_client"); }
TEST(npc_bound_group_missing_member_confirmation_server_client) { check_bound_group_missing_member_confirmation("server_client"); }

void check_mirror_aggregate_has_no_body_attempt(const char* name)
{
	FixtureAggregate group;
	prepare_commit(name, group);
	level.bReady = true;
	entities::g_online.insert(group.ID);
	NET_Packet update;
	entities::apply_switch(&group, true, {}, {}, 0, 0, &update);
	CHECK_EQ(alife.adds, 0u);
	CHECK_EQ(alife.removes, 0u);
	CHECK(spawn_commit::g_pending.empty());
}
TEST(npc_mirror_aggregate_has_no_body_attempt_coop_client) { check_mirror_aggregate_has_no_body_attempt("coop_client"); }
TEST(npc_mirror_aggregate_has_no_body_attempt_server_client) { check_mirror_aggregate_has_no_body_attempt("server_client"); }

void check_roster_body_confirmation_backoff(const char* name)
{
	CSE_ALifeTrader e;
	prepare_commit(name, e);
	entities::g_online.insert(e.ID);
	reconcile::Action ask;
	const u32 wait = reconcile::kRepairWaitMs;
	for (u32 clock : {u32{0}, wait, 3 * wait})
	{
		hash_npc(e, true, clock);
		REQUIRE(entities::g_rc_repairs.pop(ask));
		CHECK_EQ(ask.what, u8{reconcile::Switch});
		hash_npc(e, true, clock + 1);
		CHECK(!entities::g_rc_repairs.pop(ask));
	}
	hash_npc(e, true, 6 * wait);
	CHECK(!entities::g_rc_repairs.pop(ask)); // The second retry waits four base intervals; digest matches never reset it.
	hash_npc(e, true, 7 * wait);
	CHECK(entities::g_rc_repairs.pop(ask));
	CHECK_EQ(alife.adds, 0u); // A roster discrepancy only asks; no local or world decision occurs in this handler.
}
TEST(npc_roster_body_confirmation_backoff_coop_client) { check_roster_body_confirmation_backoff("coop_client"); }
TEST(npc_roster_body_confirmation_backoff_server_client) { check_roster_body_confirmation_backoff("server_client"); }

void check_roster_body_confirmation_exclusions(const char* name)
{
	for (unsigned exclusion = 0; exclusion != 9; ++exclusion)
	{
		CSE_ALifeMonsterAbstract npc;
		CSE_ALifeCreatureActor player;
		CSE_ALifeOnlineOfflineGroup squad;
		FixtureAggregate aggregate;
		CSE_ALifeDynamicObject item;
		CSE_ALifeDynamicObject* e = &npc;
		if (exclusion == 1) e = &player;
		if (exclusion == 2) e = &squad;
		if (exclusion == 3) e = &aggregate;
		if (exclusion == 4) e = &item;
		prepare_commit(name, *e);
		entities::g_online.insert(e->ID);
		if (exclusion == 0) npc.alive = false;
		if (exclusion == 5) e->ID_Parent = kOldParent;
		if (exclusion == 6) requests::leases.insert(e->ID);
		if (exclusion == 7) writing::local.insert(e->ID);
		if (exclusion == 8) entities::local_bodies.insert(e->ID);
		hash_npc(*e, true, 0);
		hash_npc(*e, true, reconcile::kRepairWaitMs);
		reconcile::Action ask;
		CHECK(!entities::g_rc_repairs.pop(ask));
		CHECK_EQ(alife.adds, 0u);
	}
}
TEST(npc_roster_body_confirmation_exclusions_coop_client) { check_roster_body_confirmation_exclusions("coop_client"); }
TEST(npc_roster_body_confirmation_exclusions_server_client) { check_roster_body_confirmation_exclusions("server_client"); }

TEST(npc_roster_body_confirmation_does_not_change_authorities)
{
	for (const char* name : {"coop_host", "map_server", "world_server", "none"})
	{
		CSE_ALifeTrader e;
		prepare_commit(name, e);
		entities::g_online.insert(e.ID);
		hash_npc(e, true, 0);
		hash_npc(e, true, reconcile::kRepairWaitMs);
		reconcile::Action ask;
		CHECK(!entities::g_rc_repairs.pop(ask));
		CHECK_EQ(alife.adds, 0u);
	}
}

void roster_npc(u8 bucket, const std::vector<reconcile::Row>& rows)
{
	Writer packet;
	reconcile::write_roster(packet, bucket, rows);
	Reader r(packet.ptr(), packet.size());
	entities::client_on_roster(kHostPeer, r);
}
void check_body_confirmation_does_not_throttle_full_repair(const char* name)
{
	for (bool gone : {false, true})
	{
		CSE_ALifeTrader e;
		prepare_commit(name, e);
		entities::g_online.insert(e.ID);
		hash_npc(e, true, 0);
		reconcile::Action ask;
		REQUIRE(entities::g_rc_repairs.pop(ask)); // The lightweight confirmation was already sent.
		mgr().clock = 1;
		reconcile::Row host;
		entities::row_of(&e, host);
		host.kind ^= 1;
		roster_npc(coop::xfer::bucket_of(e.ID), gone ? std::vector<reconcile::Row>{} : std::vector<reconcile::Row>{host});
		REQUIRE(entities::g_rc_repairs.pop(ask));
		CHECK_EQ(ask.id, e.ID);
		CHECK((ask.what & (gone ? reconcile::Gone : reconcile::Replace)) != 0);
		CHECK(!entities::g_rc_repairs.pop(ask));
	}
}
TEST(npc_body_confirmation_preserves_full_repair_coop_client) { check_body_confirmation_does_not_throttle_full_repair("coop_client"); }
TEST(npc_body_confirmation_preserves_full_repair_server_client) { check_body_confirmation_does_not_throttle_full_repair("server_client"); }

void check_mixed_bucket_keeps_body_confirmation(const char* name)
{
	CSE_ALifeTrader npc;
	CSE_ALifeDynamicObject other;
	prepare_commit(name, npc);
	entities::g_online.insert(npc.ID);
	other.ID = npc.ID + coop::xfer::kBuckets;
	other.m_bOnline = true;
	alife.registered[other.ID] = &other;
	std::vector<reconcile::Row> host(2);
	entities::row_of(&npc, host[0]);
	entities::row_of(&other, host[1]);
	host[1].kind ^= 1;
	const u8 bucket = coop::xfer::bucket_of(npc.ID);
	Writer packet;
	reconcile::write(packet, reconcile::hash_bucket(bucket, host));
	Reader r(packet.ptr(), packet.size());
	entities::client_on_hash(kHostPeer, r);
	CHECK_EQ(entities::g_rc_repairs.size(), size_t{0}); // A differing digest first obtains the complete roster.
	entities::g_rc_repairs.clear();
	roster_npc(bucket, host);
	reconcile::Action ask;
	REQUIRE(entities::g_rc_repairs.pop(ask));
	CHECK_EQ(ask.id, other.ID);
	CHECK((ask.what & reconcile::Replace) != 0);
	REQUIRE(entities::g_rc_repairs.pop(ask));
	CHECK_EQ(ask.id, npc.ID);
	CHECK_EQ(ask.what, u8{reconcile::Switch}); // The unrelated mismatch must not hide this body's absence.
}
TEST(npc_mixed_bucket_keeps_body_confirmation_coop_client) { check_mixed_bucket_keeps_body_confirmation("coop_client"); }
TEST(npc_mixed_bucket_keeps_body_confirmation_server_client) { check_mixed_bucket_keeps_body_confirmation("server_client"); }

void check_body_confirmation_ignores_inventory_lookups(const char* name)
{
	CSE_ALifeDynamicObject item;
	prepare_commit(name, item);
	entities::g_online.insert(item.ID);
	hash_npc(item, true, 0);
	CHECK_EQ(writing::queries, 0u);
	CHECK_EQ(requests::lease_queries, 0u);
	CHECK(entities::g_rc_repairs.size() == 0);
}
TEST(npc_body_confirmation_skips_inventory_coop_client) { check_body_confirmation_ignores_inventory_lookups("coop_client"); }
TEST(npc_body_confirmation_skips_inventory_server_client) { check_body_confirmation_ignores_inventory_lookups("server_client"); }

TEST(npc_untracked_stock_spawn_keeps_connection_bytes)
{
	for (const char* name : {"none", "coop_host", "map_server"})
	{
		CSE_ALifeDynamicObject e, tracked;
		prepare_commit(name, e);
		if (mgr().active())
		{
			tracked.ID = kReleased;
			spawn_commit::SwitchScope scope(&tracked, true);
			server.initial_spawn(&tracked, nullptr);
		}
		server.sent.clear();
		server.initial_spawn(&e, nullptr);
		REQUIRE(server.sent.size() == 1);
		CHECK_EQ(server.sent.front().second.B.count, sizeof(u16));
		NET_Packet local = connect_spawn(e, true);
		CHECK_EQ(local.B.count, sizeof(u16));
		NET_Packet remote = connect_spawn(e, false);
		CHECK_EQ(remote.B.count, sizeof(u16));
	}
	spawn_commit::reset();
}
} // namespace npc_fixture

namespace t
{
std::vector<TestCase>& registry() { static std::vector<TestCase> cases; return cases; }
int& failures_in_test() { static int failures; return failures; }
void report_failure(const char* file, int line, const std::string& what)
{
	++failures_in_test();
	std::printf("  %s:%d: %s\n", file, line, what.c_str());
}
}

int main()
{
	unsigned passed = 0, failed = 0;
	for (const auto& test : t::registry())
	{
		std::printf("[RUN ] %s\n", test.name);
		t::failures_in_test() = 0;
		try { test.fn(); }
		catch (const t::Abort&) {}
		if (t::failures_in_test())
			++failed;
		else
			++passed;
	}
	std::printf("%u passed, %u failed\n", passed, failed);
	return failed ? 1 : 0;
}
