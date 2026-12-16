// Test harness for the xrGame definitions inserted by test_s6_npc_paths.py.
// ALife storage and logging are local. Routing, queue writes, and the spawn handler come from production.
#include "test_util.h"
#include "support/fake_mode.h"
#include "srv/coop_grant_rules.h"
#include "srv/coop_levels_journal.h"
#include "srv/coop_levels_keeper.h"
#include "srv/coop_levels_wire.h"
#include "srv/coop_levels_accept.h"
#include "srv/coop_restore_queue.h"
#include "coop_mirror.h"
#include "coop_entity_lifetime.h"
#include "coop_reconcile.h"
#include "coop_spawn_commit_rules.h"
#include "coop_mirror_repair_rules.h"

#include <algorithm>
#include <cstdarg>
#include <deque>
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

// One book per process: the map server's, and the world's while a test runs the world's side (npc_fixture::AtWorld).
coop::lifetime::Book* g_book_now = nullptr;
coop::lifetime::Book& coop::lifetime::book() { static Book state; return g_book_now ? *g_book_now : state; }

namespace coop::debug { inline bool on() { return true; } }
namespace npc_fixture
{
namespace lifetime = coop::lifetime;
namespace debug { bool on() { return true; } }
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
using s32 = int32_t;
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
constexpr u16 M_UPDATE = 0x10, M_EVENT = 0x11, GE_DESTROY = 0x12;
#define VERIFY(value) CHECK(value)

struct Fvector
{
	float x = 0.f, y = 0.f, z = 0.f;
	Fvector& set(float x_, float, float) { x = x_; return *this; }
	float distance_to(const Fvector& pos) const { return x >= pos.x ? x - pos.x : pos.x - x; }
};

struct NET_Packet
{
	struct { u8 data[NET_PacketSizeLimit]; u16 count; } B{};
	u32 r_pos = 0;
	template <typename T> void write(T value) { std::memcpy(B.data + B.count, &value, sizeof(value)); B.count += sizeof(value); }
	void w_u64(u64 value) { write(value); }
	void w_u32(u32 value) { write(value); }
	void w_u16(u16 value) { write(value); }
	void w_begin(u16 type) { B.count = 0; w_u16(type); }
	void r_begin(u16& type) { type = 0; }
	// the section an entity wrote after its id (CSE_Abstract::wire_section), "fixture" for one that names none
	void r_stringZ(string64& section)
	{
		const bool named = B.count > sizeof(u16) + 1 && B.data[sizeof(u16)] != 0;
		std::snprintf(section, sizeof(string64), "%s", named ? reinterpret_cast<const char*>(B.data + sizeof(u16)) : "fixture");
	}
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
	std::string wire_section; // written after the id: the section a copy reads back (NET_Packet::r_stringZ)
	void Spawn_Write(NET_Packet& packet, bool)
	{
		packet.B.count = 0;
		packet.w_u16(ID);
		for (const char c : wire_section)
			packet.write(c);
		if (!wire_section.empty())
			packet.write('\0');
		packet.B.count = std::max<u16>(packet.B.count, spawn_size);
	}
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
	struct CSE_ALifeMonsterAbstract* cast_monster_abstract();
	struct CSE_ALifeTraderAbstract* cast_trader_abstract();
};
struct CSE_ALifeCreatureAbstract : CSE_ALifeDynamicObject
{
	bool alive = true;
	bool g_Alive() const { return alive; }
};
struct CSE_ALifeItemBolt : CSE_ALifeDynamicObject {};
struct CSE_ALifeHumanAbstract : CSE_ALifeCreatureAbstract {};
struct CSE_ALifeCreatureActor : CSE_ALifeCreatureAbstract {};
struct CSE_ALifeMonsterAbstract : CSE_ALifeCreatureAbstract { u16 m_group_id = kNoId; };
struct CSE_ALifeTrader : CSE_ALifeDynamicObject {};
struct CSE_ALifeTraderAbstract
{
	virtual ~CSE_ALifeTraderAbstract() = default;
	s32 m_community_index = 0, m_rank = 0, m_reputation = 0;
};
struct CSE_ALifeCreaturePhantom : CSE_ALifeCreatureAbstract {};
CSE_ALifeMonsterAbstract* CSE_ALifeDynamicObject::cast_monster_abstract() { return dynamic_cast<CSE_ALifeMonsterAbstract*>(this); }
CSE_ALifeTraderAbstract* CSE_ALifeDynamicObject::cast_trader_abstract() { return dynamic_cast<CSE_ALifeTraderAbstract*>(this); }
struct CSE_ALifeGroupAbstract { virtual ~CSE_ALifeGroupAbstract() = default; };
struct FixtureAggregate : CSE_ALifeMonsterAbstract, CSE_ALifeGroupAbstract {};
struct CSE_ALifeOnlineOfflineGroup : CSE_ALifeDynamicObject
{
	std::map<u16, CSE_ALifeMonsterAbstract*> members;
	unsigned binds = 0;
	bool coop_join_member(u16) { ++binds; return true; }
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
struct CObject
{
	bool getDestroy() const { return false; }
	Fvector Position() const { return {}; }
};
struct CGameObject : CObject { std::string section = "fixture"; const std::string& cNameSect() const { return section; } };
struct FixtureObjects { CGameObject* net_Find(u16 id); };
struct FixtureLevel
{
	bool bReady = false;
	xrServer* Server = &server;
	FixtureObjects Objects;
	std::vector<NET_Packet> events; // what the game's event chain was sent (an online object's GE_DESTROY)
	u32 timeServer() const { return 0; }
	void Send(const NET_Packet& packet, u32) { events.push_back(packet); }
};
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
	std::set<u16> held_ids; // ids our generator has taken with no entity under them (a lease, an entity between its steps)
	bool IsFreeID(u16 id) { return held_ids.count(id) == 0; }
	unsigned releases = 0;
	void release(CSE_ALifeDynamicObject* e, bool); // defined below the entity hooks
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
using coop::levels::restores;
using coop::levels::kIdBlockSize;
namespace wire = npc_fixture::wire;
constexpr u32 kWithHolderLines = 8;
struct State
{
	// PRODUCTION_UP_RECORD
	std::vector<Up> up;
	bool flushing = false, ids_out = false;
	struct Holder
	{
		u32 gen(u16) const { return 0; }
		bool authors(u16) const { return false; }
		int destroyed(u16, u64, const std::vector<u8>&) { return 0; }
		int spawned(u16, const std::vector<u8>&, u64) { return 0; }
		void forget(u16) {}
	} local;
	Holder* holder = &local;
	struct { u32 last_seq() const { return 7; } } batch;
	struct { bool accept(const wire::LevelJournalAckMsg&) { return true; } } flight;
	journal::done::Waits done_waits;
	coop::levels::IdPool ids;
	u64 ids_check_next = 0;
	u32 journal_acked = 0, id_blocks_in = 0, journal_refusals = 0, repairs_none = 0, repairs_released = 0, repairs_fetched = 0;
	u32 parents_departed = 0, destroys_departed = 0, parents_unchanged = 0;
	std::set<journal::ParentNet::Key> departed;
	journal::HeldMemory memory;
	std::set<u16> quiet;
	journal::ReleasesUnderWay releasing;
	u32 parents_unregistered = 0;
	u32 destroys_with_holder = 0;
	xrCriticalSection lock;
} g;
using JournalSender = State;
auto& outbox = g;
auto& leaseState = g;
// The fixture has one numbering and no keeper generation.
journal::ObjectHead head_of(u16 local_id)
{
	journal::ObjectHead h;
	h.id = local_id;
	h.birth = alife.registered.count(local_id) ? lifetime::book().live(local_id) : 0;
	return h;
}
journal::ObjectHead head_before_move(u16 item, const journal::ParentBefore&) { return head_of(item); }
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
	virtual void level_entity_up(EntityUp, u16, u16, u16 = kNoId) = 0;
	virtual void level_restored(const lifetime::Restore&, bool, u16) = 0;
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
bool write_initial(Writer&, const CSE_Abstract*) { return true; }
void host_send_state(PeerId, u16) {}
}
namespace syncapi { void on_entity_destroyed(u16) {} }
struct CGameObject;
namespace world
{
bool is_player_proxy(u16 id) { return id == kOldParent; }
bool is_player_character(const CSE_Abstract* e) { return smart_cast<const CSE_ALifeCreatureActor*>(e) != nullptr; }
CGameObject* object_here(u16 id); // a body of entities::local_bodies; defined below them
CSE_Abstract* server_entity(u16 id) { return server.ID_to_entity(id); }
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
namespace spawn_diagnostics { void restart_logs() {} void flush_selections() {} }
bool restore_member(CSE_ALifeDynamicObject*) { return false; }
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
std::vector<std::pair<Msg, std::vector<u8>>> upward; // what this process asked its world (StateDumpRequest)
void client_send(coop::Msg type, const Writer& w) { upward.emplace_back(type, w.data()); }
std::vector<std::pair<Msg, std::vector<u8>>> outbound;
void host_send(PeerId, Msg type, const Writer& w, Lane = Lane::Reliable) { outbound.emplace_back(type, w.data()); }
}
namespace requests
{
std::set<u16> leases;
unsigned lease_queries = 0;
bool client_lease_waiting(u16 id) { ++lease_queries; return leases.count(id) != 0; }
void client_host_has_none(u16) {}
bool read_clone_initial(Reader&, u16, std::vector<u8>&) { return true; }
bool write_clone_initial(Writer&, const CSE_ALifeDynamicObject*) { return true; }
bool stage_clone_initial(CSE_ALifeDynamicObject*, const std::vector<u8>&, bool = false) { return true; }
bool clone_activate(u16) { return true; }
void clone_finish(u16, bool) {}
}

namespace events
{
bool client_parent_pending(u16) { return false; }
std::vector<u16> forgotten;
void client_forget(u16 id) { forgotten.push_back(id); }
void host_send_parent(PeerId, CSE_ALifeDynamicObject*) {}
void host_send_death(PeerId, CSE_ALifeDynamicObject*) {}
}

namespace entities
{
enum class HostEventKind { Registered, Released };
struct HostEvent { HostEventKind kind; u16 id; bool online; bool applied = false; u64 birth = 0; };
std::vector<HostEvent> g_host_events;
// PRODUCTION_ENTITY_HOOKS

bool spawn_group = false;
CSE_ALifeDynamicObject normal_spawn;
CSE_ALifeOnlineOfflineGroup group_spawn;
// A test of a whole answer makes an entity per spawn, of the section the spawn names (`made`); the others reuse one.
bool fresh_entities = false;
std::deque<CSE_ALifeDynamicObject> made;
CSE_Abstract* F_entity_Create(const char* section)
{
	if (!fresh_entities)
		return spawn_group ? &group_spawn : &normal_spawn;
	CSE_ALifeDynamicObject& e = made.emplace_back();
	e.s_name = e.wire_section = section;
	return &e;
}
bool update_revives = false;
void apply_update(CSE_ALifeDynamicObject* e, const NET_Packet&)
{
	if (auto* creature = smart_cast<CSE_ALifeCreatureAbstract*>(e); update_revives && creature) creature->alive = true;
}
void place_offline(CSE_ALifeDynamicObject*, const Fvector&, const Fvector&, u32, u16) {}
void write_switch(Writer& w, CSE_ALifeDynamicObject* e, bool) { w.u16(e->ID); }
u64 g_host_switches = 0;
void bring_child_online(CSE_ALifeDynamicObject* e) { alife.switch_online(e); }
// every fixture spawn is new here: nothing is replaced, every clone state is empty
std::set<u16> local_bodies;
std::vector<std::pair<u16, bool>> switch_reports;
std::vector<u16> body_children; // holders whose committed body took the children that came meanwhile
void host_on_switch(CSE_ALifeDynamicObject* e, bool online) { switch_reports.emplace_back(e->ID, online); }
u32 children_follow_body(CSE_ALifeDynamicObject* holder) { body_children.push_back(holder->ID); return 0; }
void client_remove(u16 id); // the production one, below the spawn handler
void client_forget_mirror_probe(u16) {}
void leave_group(CSE_ALifeDynamicObject*) {}
void disband(CSE_ALifeOnlineOfflineGroup&) {}
u64 g_client_releases = 0;
unsigned completion_checks = 0;
void squads_made_whole(const CSE_ALifeDynamicObject*) { ++completion_checks; }
bool mirror_log_allowed() { return false; }
bool log_allowed(unsigned&) { return false; }
struct { void add(u16, unsigned) {} void done(u16) {} } g_id_retry;
std::set<u16> g_refetched, g_online;
std::map<u16, unsigned> g_tracks;
void drop_dead_unbound(CSE_ALifeOnlineOfflineGroup&) {}
bool client_wants_online(u16 id) { return g_online.count(id) != 0; }
unsigned g_missing, g_mirror_stale, g_mirror_log_info, g_mirror_online_now, g_mirror_with_holder, g_mirror_broken_holder,
    g_client_spawns, g_stale_spawns, g_replaced;
unsigned g_mirror_log = 0;
u64 g_spawns_other_birth = 0, g_stale_destroys = 0;
lifetime::Branch g_branch;

// PRODUCTION_SPAWN
// PRODUCTION_DESTROY

// The fixture has only the stored header fields; the production hash handler decides when and how to reconcile them.
int g_coop_reconcile = 1;
reconcile::Watch g_rc_watch;
reconcile::Watch g_rc_body_watch;
reconcile::Queue g_rc_repairs;
struct
{
	u64 compared = 0, differed = 0, rosters_asked = 0, rosters_in = 0, repairs_in = 0, repairs_gone = 0, asks_malformed = 0;
} g_rc;
namespace mirror_repair = coop::mirror_repair;
void host_answer_mirror_probe(PeerId, const Reader&) { CHECK(false); }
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
// PRODUCTION_ITEM_REQUESTS
// PRODUCTION_HOST_ANSWER
}

// A stock release: what the object holds goes first, then the object, and the server's release hook runs for each.
void FixtureAlife::release(CSE_ALifeDynamicObject* e, bool)
{
	++releases;
	for (const u16 child : xr_vector<u16>(e->children))
		if (CSE_ALifeDynamicObject* c = object(child, true))
			release(c, true);
	registered.erase(e->ID);
	entities::host_on_entity_released(e->ID);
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

void receive_spawn(u8 word, u16 graph, u64 birth, const lifetime::Restore* restore = nullptr)
{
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
	packet.u64(birth);
	lifetime::Ticket ticket;
	if (restore)
	{
		ticket.kind = lifetime::Ticket::Restoring;
		ticket.restore = *restore;
	}
	ticket.write(packet);
	Reader r(packet.ptr(), packet.size());
	entities::client_on_spawn(kHostPeer, r);
	CHECK(r.ok());
	CHECK_EQ(r.remaining(), size_t{0});
}

void check_spawn(u8 word, mirror::Placement expected, bool group = false, u16 graph = kNoId)
{
	alife = {};
	entities::g_online.clear();
	entities::normal_spawn = {};
	entities::group_spawn = {};
	entities::spawn_group = group;
	receive_spawn(word, graph, 10001);
	const auto* spawned = alife.object(kSpawn, true);
	REQUIRE(spawned != nullptr);
	CHECK_EQ(entities::g_online.count(kSpawn) == 1, expected != mirror::Placement::Offline);
	CHECK_EQ(spawned->m_bOnline, expected == mirror::Placement::OnlineNow);
	CHECK_EQ(alife.switches, expected == mirror::Placement::OnlineNow ? 1u : 0u);
}

void check_refused_destroy(unsigned reuse)
{
	process("map_server", true);
	check_spawn(0, mirror::Placement::Offline);
	auto& book = lifetime::book();
	const auto original = book.get(kSpawn, 71);
	levels::g.up.clear();
	entities::host_on_entity_released(kSpawn);
	alife.registered.erase(kSpawn);
	REQUIRE(levels::g.up.size() == 1);
	const auto& fact = levels::g.up.front();
	Writer body;
	levels::journal::write_destroy(body, fact.a, fact.release.birth, fact.release.order);
	levels::journal::Entry row;
	REQUIRE(levels::journal::object_entry(fact.op, fact.head, body, row));
	const auto refusal = levels::journal::refusal_of(row, 7, levels::journal::Refused);
	Writer bytes;
	REQUIRE(levels::journal::acks_of(7, {refusal}).front().write(bytes));
	CSE_ALifeDynamicObject other;
	auto replace = [&] {
		other.ID = kSpawn;
		other.m_tGraphID = 19;
		other.m_bOnline = true;
		alife.registered[kSpawn] = &other;
		entities::host_on_entity_registered(&other);
	};
	if (reuse == 1)
		replace();
	Reader wire_in(bytes.ptr(), bytes.size());
	wire::LevelJournalAckMsg ack;
	REQUIRE(ack.read(wire_in) && ack.refusals.size() == 1);
	const auto& f = ack.refusals.front();
	Writer request;
	const bool sent = levels::restores().request(book, request, kSpawn, {f.id, f.birth, f.order, f.seq}, 0);
	CHECK_EQ(sent, reuse != 1);
	if (sent)
	{
		Reader input(request.ptr(), request.size());
		REQUIRE(input.u16() == kSpawn && input.u8() == 0);
		lifetime::Restore tag;
		REQUIRE(tag.read(input));
		if (reuse == 2)
			replace();
		const auto reads = writing::queries;
		receive_spawn(0, 3, original.birth, &tag);
		CHECK_EQ(writing::queries, reads); // no Repeat/Replace, including for the same section
	}
	if (reuse)
	{
		CHECK(alife.object(kSpawn, true) == &other && other.m_tGraphID == 19 && other.m_bOnline);
		CHECK(!book.matches(kSpawn, original.birth, 0));
	}
	else
		CHECK(alife.object(kSpawn, true) && book.matches(kSpawn, original.birth, 71));
}

TEST(npc_restore_reused_before_ack) { check_refused_destroy(1); }
TEST(npc_restore_reused_before_response) { check_refused_destroy(2); }
TEST(npc_restore_empty_slot) { check_refused_destroy(0); }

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

void check_prefetch_owner(const char* role)
{
	CSE_ALifeHumanAbstract owner;
	prepare_commit(role, owner);
	CSE_ALifeItemBolt item;
	item.ID = kItem;
	item.ID_Parent = owner.ID;
	server.entities[kItem] = &item;
	CHECK(spawn_commit::prefetch_with_owner(owner.ID, item.ID));
	CHECK(!spawn_commit::prefetch_with_owner(kNoId, item.ID));
	CHECK(!spawn_commit::prefetch_with_owner(owner.ID, owner.ID));
	entities::local_bodies.insert(owner.ID);
	CHECK(!spawn_commit::prefetch_with_owner(owner.ID, item.ID));
	entities::local_bodies.clear();
	item.ID_Parent = kNoId;
	CHECK(!spawn_commit::prefetch_with_owner(owner.ID, item.ID));
	item.ID_Parent = owner.ID;
	CSE_ALifeCreatureActor actor;
	server.entities[owner.ID] = &actor;
	CHECK(!spawn_commit::prefetch_with_owner(owner.ID, item.ID));
	server.entities.clear();
	alife.registered.clear();
}
TEST(npc_prefetch_parent_coop_host) { check_prefetch_owner("coop_host"); }
TEST(npc_prefetch_parent_coop_client) { check_prefetch_owner("coop_client"); }
TEST(npc_prefetch_parent_map_server) { check_prefetch_owner("map_server"); }
TEST(npc_prefetch_parent_server_client) { check_prefetch_owner("server_client"); }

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

void check_saved_corpse(const char* name, bool dead_at_spawn)
{
	CSE_ALifeMonsterAbstract e;
	prepare_commit(name, e);
	level.bReady = true;
	entities::g_online.insert(e.ID);
	e.alive = !dead_at_spawn;
	NET_Packet packet = connect_spawn(e, true);
	REQUIRE(spawn_commit::ticket(packet).token != 0);
	e.alive = false;
	// A frame can run before the queued connection packet reaches the object factory.
	spawn_commit::frame();
	{
		spawn_commit::Receipt receipt(packet);
		CHECK_EQ(receipt.stale(), !dead_at_spawn);
		if (!receipt.stale())
		{
			entities::local_bodies.insert(e.ID);
			receipt.succeed();
		}
	}
	spawn_commit::frame();
	CHECK(!e.alive);
	CHECK_EQ(entities::local_bodies.count(e.ID), size_t(dead_at_spawn));
	CHECK(!spawn_commit::pending(&e));
	CHECK_EQ(alife.adds, 0u);
	CHECK(entities::switch_reports.empty());
}
TEST(npc_mirror_saved_corpse_coop_client) { check_saved_corpse("coop_client", true); }
TEST(npc_mirror_saved_corpse_server_client) { check_saved_corpse("server_client", true); }
TEST(npc_mirror_death_after_packet_coop_client) { check_saved_corpse("coop_client", false); }
TEST(npc_mirror_death_after_packet_server_client) { check_saved_corpse("server_client", false); }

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
// ---------------------------------------------------------------- incarnations: the world's answer acts on the copy its request named
// A map server reuses ids. Its request names the incarnation it is about; the world's EntityDestroy echoes it and the spawns of its
// answer carry a ticket naming both incarnations. The handlers on both ends are the engine's (host_on_entity_request, send_subtree,
// client_on_destroy, client_remove, client_on_spawn); the fixture keeps one ALife and one book per process.

FixtureAlife world_alife;
lifetime::Book world_book;

// The deciding process's side of a request: its ALife, its book and its mode while the object lives; the asker's are put aside.
struct AtWorld
{
	std::string back;
	AtWorld(const char* world, const char* asker) : back(asker)
	{
		std::swap(alife, world_alife);
		::g_book_now = &world_book;
		mode().answers.emplace(t::mode_case(world));
	}
	~AtWorld()
	{
		std::swap(alife, world_alife);
		::g_book_now = nullptr;
		mode().answers.emplace(t::mode_case(back.c_str()));
	}
};

constexpr u16 kRoot = kSpawn, kHeld = kItem;

// An object with the item it holds, registered in `where`, its births from `book`.
struct Copy
{
	CSE_ALifeDynamicObject root, item;
	u64 root_birth = 0, item_birth = 0;
};

void place(FixtureAlife& where, lifetime::Book& book, Copy& c, const char* section)
{
	c.root.ID = kRoot;
	c.root.s_name = c.root.wire_section = section;
	c.root.m_tGraphID = 3;
	c.root.children = {kHeld};
	c.item.ID = kHeld;
	c.item.ID_Parent = kRoot;
	c.item.s_name = c.item.wire_section = "medkit";
	c.item.m_tGraphID = 3;
	where.registered[kRoot] = &c.root;
	where.registered[kHeld] = &c.item;
	c.root_birth = book.get(kRoot).birth;
	c.item_birth = book.get(kHeld).birth;
}

void start_answers(const char* asker)
{
	process(asker, true);
	world_alife = {};
	server.entities.clear(); // no game entity outside the ALife holds an id here
	static const u8 none = 0;
	const auto nothing = [](u16) { return false; };
	lifetime::book().load(3, Reader(&none, 0), nothing); // the map's numbering of births
	lifetime::book().reset_operations();
	world_book.load(0x00f0, Reader(&none, 0), nothing); // the world's
	entities::fresh_entities = true;
	entities::made.clear();
	net::outbound.clear();
	net::upward.clear();
	level.events.clear();
	levels::g.up.clear();
	writing::local.clear();
	entities::g_stale_destroys = entities::g_spawns_other_birth = 0;
	levels::restores() = {};
	entities::g_rc = {};
	g_log.clear();
	mgr().clock = 0;
}

void end_answers()
{
	entities::fresh_entities = false;
	alife = {};
	world_alife = {};
	entities::made.clear();
}

std::vector<u8> ask(u16 id, u8 what, u64 birth)
{
	Writer w;
	w.u16(id);
	w.u8(what);
	w.u64(birth);
	return w.data();
}

// The world answers the request; what it sends waits in net::outbound for deliver().
void world_answers(const std::vector<u8>& request, const char* world = "world_server", const char* asker = "map_server")
{
	AtWorld at(world, asker);
	Reader r(request.data(), request.size());
	entities::host_on_entity_request(PeerId{2}, r);
}

namespace item_requests
{
struct Rebuild { u16 host_id; std::vector<u16> children; };
// PRODUCTION_REBUILD_REQUEST

using Parent = levels::wire::LevelFlushMsg::Parent;
struct { u32 dwFrame = 1; } Device;
struct
{
	bool pending = false;
	u32 take(u32, std::vector<Parent>* checks)
	{
		if (!pending)
			return 0;
		pending = false;
		checks->emplace_back().item = kRoot;
		return 1;
	}
} g_flushes;
bool move_parent_matches(const Parent&) { return false; }
// PRODUCTION_FLUSH_REQUEST

void check_rebuild(const char* client, const char* owner)
{
	start_answers(client);
	Copy source;
	place(world_alife, world_book, source, "bag");
	client_ask_rebuild({kRoot, {kHeld}});
	REQUIRE(net::upward.size() == 2);
	const auto& request = net::upward.front().second;
	CHECK(request == ask(kRoot, reconcile::Spawn | reconcile::Gone | reconcile::Died, 0));
	world_answers(request, owner, client);
	CHECK_EQ(entities::g_rc.asks_malformed, u64(0));
	CHECK(!net::outbound.empty());
	world_answers(net::upward.back().second, owner, client);
	CHECK_EQ(entities::g_rc.asks_malformed, u64(0));
	end_answers();
}

TEST(item_rebuild_coop) { check_rebuild("coop_client", "coop_host"); }
TEST(item_rebuild_server) { check_rebuild("server_client", "world_server"); }
TEST(item_flush_repairs_the_local_copy)
{
	start_answers("map_server");
	Copy local, source;
	place(alife, lifetime::book(), local, "bag");
	place(world_alife, world_book, source, "bag");
	g_flushes.pending = true;
	CHECK_EQ(next_move_flush(), u32(0));
	REQUIRE(net::upward.size() == 1);
	const auto& request = net::upward.front().second;
	CHECK(request == ask(kRoot, reconcile::Replace, local.root_birth));
	world_answers(request);
	CHECK_EQ(entities::g_rc.asks_malformed, u64(0));
	CHECK(!net::outbound.empty());
	end_answers();
}
}

void deliver_one(Msg type, const std::vector<u8>& bytes)
{
	Reader r(bytes.data(), bytes.size());
	if (type == Msg::EntityDestroy)
		entities::client_on_destroy(kHostPeer, r);
	else if (type == Msg::EntitySpawn)
		entities::client_on_spawn(kHostPeer, r);
}

// The first `count` messages of the answer reach the asker, in order.
void deliver(size_t count = size_t(-1))
{
	for (; count && !net::outbound.empty(); --count)
	{
		const auto message = net::outbound.front();
		net::outbound.erase(net::outbound.begin());
		deliver_one(message.first, message.second);
	}
}

// The asker made an object of its own under the id (a local spawn: its hook names a new incarnation).
void reuse(CSE_ALifeDynamicObject& b, const char* section)
{
	if (CSE_ALifeDynamicObject* old = alife.object(kRoot, true))
		alife.release(old, true);
	b.ID = kRoot;
	b.s_name = b.wire_section = section;
	b.m_tGraphID = 19;
	alife.registered[kRoot] = &b;
	entities::host_on_entity_registered(&b);
	writing::local.insert(kRoot);
}

// An EntitySpawn's birth and ticket: the rest of its layout as write_spawn writes it here (no clone or item state).
bool spawn_tail(const std::vector<u8>& bytes, u16& id, u64& birth, lifetime::Ticket& ticket)
{
	Reader r(bytes.data(), bytes.size());
	id = r.u16();
	r.u16();
	r.u8();
	float skipped[3];
	r.vec3(skipped);
	r.vec3(skipped);
	r.u32();
	r.u16();
	r.skip(r.u16());
	r.skip(r.u16());
	birth = r.u64();
	return r.ok() && ticket.read(r) && r.remaining() == 0;
}

// The map server: the world's Replace answer (Destroy, the root's spawn, the held item's spawn) after the copy it named was
// replaced here by another incarnation: after the request (1), between the Destroy and the spawns (2), or not at all (0). Both
// sections: the same one as the world's object, another one; the named copy written here (a refused change) or not (the roster).
void check_replace(int when, bool same_section)
{
	for (const bool written : {false, true})
	{
		start_answers("map_server");
		Copy a, w;
		place(alife, lifetime::book(), a, "stalker_a");
		place(world_alife, world_book, w, same_section ? "stalker_a" : "stalker_w");
		if (written)
			writing::local.insert(kRoot);
		const char* section_b = same_section ? "stalker_a" : "stalker_b";
		CSE_ALifeDynamicObject b;
		if (when == 1)
			reuse(b, section_b);
		world_answers(ask(kRoot, reconcile::Replace, a.root_birth));
		REQUIRE(net::outbound.size() == 3);
		CHECK(net::outbound[0].first == Msg::EntityDestroy);
		u16 node_id = 0;
		u64 node_birth = 0;
		lifetime::Ticket node;
		REQUIRE(spawn_tail(net::outbound[2].second, node_id, node_birth, node));
		CHECK(node.kind == lifetime::Ticket::Replacing && node.replace.replaced == a.root_birth);
		CHECK(node.owner.id == kRoot && node.owner.birth == w.root_birth);
		deliver(1);
		if (when == 2)
			reuse(b, section_b);
		deliver();
		if (when == 0)
		{
			// the copy the request named is gone; the world's object stands under the id, with what it holds under it
			CSE_ALifeDynamicObject* root = alife.object(kRoot, true);
			REQUIRE(root && root != &a.root);
			CHECK_EQ(root->s_name, w.root.s_name);
			CHECK(lifetime::book().matches(kRoot, w.root_birth, 0));
			CSE_ALifeDynamicObject* held = alife.object(kHeld, true);
			REQUIRE(held && held != &a.item);
			CHECK_EQ(held->ID_Parent, kRoot);
			CHECK(lifetime::book().matches(kHeld, w.item_birth, 0));
			CHECK_EQ(entities::g_stale_destroys + entities::g_spawns_other_birth, u64(0));
		}
		else
		{
			// another incarnation holds the id: it stands as it was, and nothing of the answer lands under it
			CHECK(alife.object(kRoot, true) == &b);
			CHECK_EQ(b.m_tGraphID, u16(19));
			CHECK_EQ(b.s_name, std::string(section_b));
			CHECK(alife.object(kHeld, true) == nullptr);
			CHECK(entities::made.empty());
			CHECK_EQ(entities::g_stale_destroys, u64(when == 1 ? 1 : 0));
			CHECK_EQ(entities::g_spawns_other_birth, u64(2));
		}
		end_answers();
	}
}

TEST(npc_map_replace_takes_the_named_copy_same_section) { check_replace(0, true); }
TEST(npc_map_replace_takes_the_named_copy_other_section) { check_replace(0, false); }
TEST(npc_map_replace_after_reuse_before_answer_same_section) { check_replace(1, true); }
TEST(npc_map_replace_after_reuse_before_answer_other_section) { check_replace(1, false); }
TEST(npc_map_replace_after_reuse_between_destroy_and_spawn_same_section) { check_replace(2, true); }
TEST(npc_map_replace_after_reuse_between_destroy_and_spawn_other_section) { check_replace(2, false); }

// The world server: a Replace names the asker's copy; the Destroy echoes it, every spawn of the answer carries its own birth
// and the ticket {root, the world's root birth, the copy replaced}.
TEST(npc_world_replace_answer_names_both_incarnations)
{
	start_answers("map_server");
	Copy w;
	place(world_alife, world_book, w, "stalker_w");
	constexpr u64 asked = 0x0003000000000042ull;
	world_answers(ask(kRoot, reconcile::Replace, asked));
	REQUIRE(net::outbound.size() == 3);
	{
		REQUIRE(net::outbound[0].first == Msg::EntityDestroy);
		const auto& bytes = net::outbound[0].second;
		Reader r(bytes.data(), bytes.size());
		CHECK_EQ(r.u16(), kRoot);
		CHECK_EQ(r.u64(), asked);
		CHECK(r.ok() && r.remaining() == 0);
	}
	for (size_t i = 1; i < 3; ++i)
	{
		REQUIRE(net::outbound[i].first == Msg::EntitySpawn);
		u16 id = 0;
		u64 birth = 0;
		lifetime::Ticket ticket;
		REQUIRE(spawn_tail(net::outbound[i].second, id, birth, ticket));
		CHECK_EQ(id, i == 1 ? kRoot : kHeld);
		CHECK_EQ(birth, i == 1 ? w.root_birth : w.item_birth);
		CHECK(ticket.kind == lifetime::Ticket::Replacing);
		CHECK_EQ(ticket.replace.root, kRoot);
		CHECK_EQ(ticket.replace.root_birth, w.root_birth);
		CHECK_EQ(ticket.replace.replaced, asked);
	}
	end_answers();
}

// The world server: a removal that does not name the asker's copy (cut short, or longer than its layout) is answered with nothing.
TEST(npc_world_refuses_a_removal_without_its_copy)
{
	start_answers("map_server"); // the world has no object under the id: a removal named is a Destroy (above)
	constexpr u64 asked = 0x0003000000000042ull;
	for (const u8 what : {u8(reconcile::Replace), u8(reconcile::Gone)})
	{
		net::outbound.clear();
		Writer cut; // a removal without the copy it is about
		cut.u16(kRoot);
		cut.u8(what);
		world_answers(cut.data());
		CHECK(net::outbound.empty());
		Writer longer;
		longer.bytes(ask(kRoot, what, asked).data(), 11);
		longer.u8(0);
		world_answers(longer.data());
		CHECK(net::outbound.empty());
	}
	CHECK_EQ(entities::g_rc.asks_malformed, u64(4));
	end_answers();
}

// The world server: a Gone for an id it has no object under answers with a Destroy that names the asker's copy.
TEST(npc_world_gone_answer_names_the_copy)
{
	start_answers("map_server");
	constexpr u64 asked = 0x0003000000000042ull;
	world_answers(ask(kRoot, reconcile::Gone, asked));
	REQUIRE(net::outbound.size() == 1);
	CHECK(net::outbound[0].first == Msg::EntityDestroy);
	Writer expected;
	expected.u16(kRoot);
	expected.u64(asked);
	CHECK(net::outbound[0].second == expected.data());
	end_answers();
}

// The map server: a Gone's answer removes the copy the request named; another incarnation under the id since stays.
void check_gone(bool reused)
{
	start_answers("map_server");
	Copy a;
	place(alife, lifetime::book(), a, "stalker_a");
	world_answers(ask(kRoot, reconcile::Gone, a.root_birth));
	CSE_ALifeDynamicObject b;
	if (reused)
		reuse(b, "stalker_a");
	deliver();
	if (reused)
		CHECK(alife.object(kRoot, true) == &b && b.m_tGraphID == 19);
	else
		CHECK(alife.object(kRoot, true) == nullptr && alife.object(kHeld, true) == nullptr);
	CHECK_EQ(entities::g_stale_destroys, u64(reused ? 1 : 0));
	end_answers();
}

TEST(npc_map_gone_takes_the_named_copy) { check_gone(false); }
TEST(npc_map_gone_after_reuse_keeps_the_new_one) { check_gone(true); }

// The map server: no EntityDestroy without the incarnation it is about takes a copy here (a short one, birth 0, another birth).
TEST(npc_map_destroy_without_its_incarnation_is_stale)
{
	start_answers("map_server");
	Copy a;
	place(alife, lifetime::book(), a, "stalker_a");
	Writer bare;
	bare.u16(kRoot);
	deliver_one(Msg::EntityDestroy, bare.data());
	for (const u64 birth : {u64(0), a.root_birth + 1})
	{
		Writer other;
		other.u16(kRoot);
		other.u64(birth);
		deliver_one(Msg::EntityDestroy, other.data());
	}
	CHECK(alife.object(kRoot, true) == &a.root && alife.object(kHeld, true) == &a.item);
	CHECK_EQ(entities::g_stale_destroys, u64(2)); // the short one is no EntityDestroy at all
	Writer named;
	named.u16(kRoot);
	named.u64(a.root_birth);
	deliver_one(Msg::EntityDestroy, named.data());
	CHECK(alife.object(kRoot, true) == nullptr && alife.object(kHeld, true) == nullptr);
	end_answers();
}

// Coop: a client copy takes its host's word as before. A Destroy takes the copy whatever birth it names, a Replace answer
// lands, and a spawn of another kind replaces the copy, of the same kind repeats.
TEST(npc_coop_client_takes_the_host_word_as_before)
{
	for (const bool other_kind : {false, true})
	{
		start_answers("coop_client");
		Copy a, w;
		place(alife, lifetime::book(), a, "stalker_a");
		place(world_alife, world_book, w, other_kind ? "stalker_w" : "stalker_a");
		world_answers(ask(kRoot, reconcile::Replace, a.root_birth + 7), "coop_host", "coop_client");
		REQUIRE(net::outbound.size() == 3);
		deliver();
		CSE_ALifeDynamicObject* root = alife.object(kRoot, true);
		REQUIRE(root && root != &a.root);
		CHECK_EQ(root->s_name, w.root.s_name);
		CSE_ALifeDynamicObject* held = alife.object(kHeld, true);
		CHECK(held && held != &a.item && held->ID_Parent == kRoot);
		CHECK_EQ(entities::g_stale_destroys + entities::g_spawns_other_birth, u64(0));
		// the host's own spawn of the id, without a ticket: by kind, as before
		Copy c;
		alife.registered.erase(kRoot);
		alife.registered.erase(kHeld);
		place(alife, lifetime::book(), c, "stalker_a");
		entities::made.clear();
		Writer spawn; // a repair that asks for the spawn alone: no ticket in its answer
		spawn.u16(kRoot);
		spawn.u8(reconcile::Spawn);
		world_answers(spawn.data(), "coop_host", "coop_client");
		REQUIRE(net::outbound.size() == 2);
		deliver();
		CHECK_EQ(alife.object(kRoot, true) == &c.root, !other_kind);
		CHECK_EQ(entities::made.empty(), !other_kind);
		end_answers();
	}
}

namespace items
{
u8 level_facts_source(u16) { return 0; }
bool level_item_state(u16, std::string&, std::vector<u8>&) { return false; }
}
namespace entities
{
bool write_entity(Writer& w, CSE_ALifeDynamicObject* e) { w.u16(e->ID); w.u16(e->ID_Parent); return true; }
}
namespace levels
{
namespace lua_errors { bool line_allowed(u32, u32) { return false; } }
constexpr u32 kLogBurst = 8, kDepartedMax = 4096;
std::vector<journal::Entry> sent;
bool journal_object(u8 op, const journal::ObjectHead& h, const Writer& w)
{
	journal::Entry row;
	REQUIRE(journal::object_entry(op, h, w, row));
	sent.push_back(row);
	return true;
}
template<class T> bool journal_body(u8 op, const T& body, u16)
{
	journal::Entry row;
	REQUIRE(journal::body_entry(op, body, row));
	sent.push_back(std::move(row));
	return true;
}
void journal_refused_locally(u8, u16) { CHECK(false); }
void watch_loot(u16, u64, u16 = kNoId) {}
std::vector<u8> state_of(CSE_ALifeDynamicObject*) { return {}; }
bool transfers(CSE_ALifeDynamicObject*) { return false; }
void send_up(int) { CHECK(false); }
unsigned left_calls = 0;
void client_adopt_left(u16, u16, u64) { ++left_calls; }
void subtree_of(CSE_ALifeDynamicObject* e, std::vector<u16>& out) { out.push_back(e->ID); }
u32 held_gen_of(const CSE_ALifeDynamicObject*) { return 0; }
// PRODUCTION_JOURNAL

void refuse_copy(u8 op, u64 birth)
{
	wire::LevelJournalAckMsg::Refusal row{7, op, kRoot, journal::NotWriter, birth, 0};
	Writer packet;
	REQUIRE(journal::acks_of(7, {row}).front().write(packet));
	Reader r(packet.ptr(), packet.size());
	client_on_journal_ack(kHostPeer, r);
}
}

TEST(npc_short_id_grant_rechecks_the_pool_immediately)
{
	start_answers("map_server");
	auto& state = levels::leaseState;
	state.ids.reset(40000, 1024);
	for (u16 count : {u16(levels::kIdBlockSize), u16(19)})
	{
		state.ids_check_next = 2000;
		state.ids_out = true;
		Writer packet;
		u16 first = count == 19 ? 31000 : 32000;
		REQUIRE(levels::journal::acks_of(7, {}, {{first, count}}).front().write(packet));
		Reader r(packet.ptr(), packet.size());
		levels::client_on_journal_ack(kHostPeer, r);
		CHECK(state.ids.owns(first));
		CHECK(!state.ids_out);
		CHECK_EQ(state.ids_check_next, count == 19 ? 0u : 2000u);
	}
	state.ids.reset(0, 0);
	end_answers();
}

TEST(npc_ack_release_and_fetch_use_the_refused_birth)
{
	start_answers("map_server");
	Copy a;
	place(alife, lifetime::book(), a, "stalker_a");
	using H = wire::LevelEntityHead;
	levels::refuse_copy(H::Spawn, a.root_birth + 1);
	levels::refuse_copy(H::Died, a.root_birth + 1);
	CHECK(alife.object(kRoot, true) == &a.root);
	CHECK(net::upward.empty());
	levels::refuse_copy(H::Died, a.root_birth);
	REQUIRE(net::upward.size() == 1);
	CHECK(net::upward.front().second == ask(kRoot, reconcile::Replace, a.root_birth));
	levels::refuse_copy(H::Spawn, a.root_birth);
	CHECK(!alife.object(kRoot, true));
	end_answers();
}

TEST(npc_flush_left_does_not_transfer_a_replacement)
{
	start_answers("map_server");
	Copy a;
	place(alife, lifetime::book(), a, "stalker_a");
	for (bool reused : {false, true})
	{
		levels::left_calls = 0;
		levels::journal::ObjectHead h{kNoId, 0, 0, a.root_birth + unsigned(reused)};
		h.owner = kHeld;
		h.owner_birth = lifetime::book().get(kHeld).birth;
		levels::g.up.push_back({wire::LevelEntityHead::Left, kHeld, kRoot, h, {}});
		levels::client_flush_up();
		CHECK_EQ(levels::left_calls, unsigned(!reused));
	}
	end_answers();
}

TEST(npc_flush_death_follows_spawn_despite_an_old_left)
{
	start_answers("map_server");
	using H = wire::LevelEntityHead;
	CSE_ALifeMonsterAbstract member;
	member.ID = kRoot;
	alife.registered[kRoot] = &member;
	levels::journal::ObjectHead old{kNoId, 0, 0, lifetime::book().get(kRoot).birth};
	old.owner = kHeld;
	old.owner_birth = 77;
	levels::g.up.push_back({H::Left, kHeld, kRoot, old, {}});
	lifetime::book().erase(kRoot);
	const auto birth = lifetime::book().get(kRoot).birth;
	levels::up_spawned(kRoot);
	levels::up_died(kRoot, kNoId);
	levels::sent.clear();
	levels::client_flush_up();
	REQUIRE(levels::sent.size() == 3);
	CHECK(levels::sent[0].op == H::Left);
	CHECK(levels::sent[1].op == H::Spawn);
	CHECK(levels::sent[2].op == H::Died);
	levels::journal::ObjectHead head;
	REQUIRE(levels::journal::object_of(levels::sent[2], head));
	CHECK(head.birth == birth && head.owner == kNoId && !head.owner_birth);
	end_answers();
}

TEST(npc_map_repeat_checks_squad_completion_only_once)
{
	start_answers("map_server");
	entities::completion_checks = 0;
	receive_spawn(0, 3, 17);
	REQUIRE(entities::completion_checks == 1);
	receive_spawn(0, 3, 17);
	CHECK_EQ(entities::completion_checks, 1u);
	CHECK_EQ(entities::made.size(), size_t(1));
	end_answers();
}

TEST(npc_flush_spawn_destroy_spawn_died)
{
	start_answers("map_server");
	levels::sent.clear();
	CSE_ALifeDynamicObject e;
	e.ID = kRoot;
	alife.registered[kRoot] = &e;
	levels::up_spawned(kRoot);
	levels::xfer_on_released(kRoot);
	lifetime::book().erase(kRoot);
	const auto birth = lifetime::book().get(kRoot).birth;
	levels::up_spawned(kRoot);
	levels::up_died(kRoot, kNoId);
	levels::client_flush_up();
	REQUIRE(levels::sent.size() == 2);
	CHECK(levels::sent[0].op == wire::LevelEntityHead::Spawn);
	CHECK(levels::sent[1].op == wire::LevelEntityHead::Died);
	for (const auto& entry : levels::sent)
	{
		levels::journal::ObjectHead head;
		CHECK(levels::journal::object_of(entry, head) && head.birth == birth);
	}
	end_answers();
}

namespace world_case
{
namespace accept = coop::levels::accept;
namespace writer = coop::writer;
namespace journal = coop::levels::journal;
using LevelId = u16;
enum class Origin { Journal };
enum class ApplyVerdict { Applied, Refused };
constexpr PeerId sender{257};
struct { bool is_host() const { return true; } } host;
auto& mgr() { return host; }
bool world_up() { return true; }
struct { writer::Writer writer_of(const writer::RootFacts&) { return writer::other(sender); } } decision;
auto& mode() { return decision; }
namespace mapserver { u16 level_of_bridge(PeerId) { return 3; } PeerId bridge_of(u16) { return sender; } }
namespace join { u16 proxy_of_peer(PeerId) { return 1; } bool host_rejoin_peer(PeerId, const char*) { return false; } }
u16 level_of_player(PeerId) { return 3; }
void host_player_moves(PeerId, u16) {}
void host_send_map_now() {}
struct EchoOf { explicit EchoOf(u16) {} };
struct { unsigned repeats = 0; } g_accept;
unsigned effects = 0;
CSE_ALifeDynamicObject* object_of(u16 id) { return alife.object(id, true); }
struct RootSeen { writer::RootFacts facts{writer::RootKind::Resident, 10, 3}; writer::Writer writer = coop::writer::other(sender); bool ghost = false; };
RootSeen root_seen(u16) { return {}; }
u32 host_fence_of(PeerId, u16) { return writer::kNoFence; }
struct Seen { u16 crc = 0; bool move = false; u16 to = kNoId; bool gens = false; u32 gen_here = 0, gen_sent = 0; };
bool same_as(const CSE_ALifeDynamicObject*, const RootSeen&, const journal::ObjectHead&, PeerId, u32&) { return true; }
u16 crc_of(const CSE_ALifeDynamicObject*) { return 9; }
ApplyVerdict refuse(PeerId, u8, u16, u8 code, u8& why, const char* = nullptr, Seen = {}) { why = code; return ApplyVerdict::Refused; }
ApplyVerdict refused_by(PeerId p, u8 op, u16 id, accept::Verdict v, u8& why, Seen = {}) { return refuse(p, op, id, v.why, why); }
ApplyVerdict applied(u8) { return ApplyVerdict::Applied; }
ApplyVerdict apply_money(PeerId, u16, const journal::Entry&, u8&) { return ApplyVerdict::Refused; }
void set_info(u16, const std::string&, bool) { ++effects; }
void host_member_joined(PeerId, u16) { ++effects; }
bool leave_squad(PeerId, CSE_ALifeOnlineOfflineGroup&, CSE_ALifeMonsterAbstract&, Origin) { ++effects; return true; }
bool host_id_is_senders(PeerId, u16) { return true; }
u16 level_of_vertex(u16) { return 3; }
struct xrServer { bool IsFreeID(u16) { return true; } bool ID_to_entity(u16) { return false; } void FreeID(u16, u32) { ++effects; } };
struct { xrServer s; xrServer& server() { return s; } } simulator;
auto& alife_rw() { return simulator; }
struct { u32 TimerAsync() { return 0; } } Device;
namespace entities { void host_spawn_from_leader(Reader&) { ++effects; } }
void host_bind_squads(u16) {}
bool online_at_server(u16) { return false; }
bool release_here(CSE_ALifeDynamicObject*, const char*&) { ++effects; return true; }
void host_apply_death(u16, u16, const std::vector<u8>&) { ++effects; }
namespace events { void host_on_death(u16, u16) {} void host_on_parent_changed(u16, u16, u16) {} }
bool _valid(Fvector) { return true; }
ApplyVerdict parent_unchanged(PeerId, u16, u16, bool) { return ApplyVerdict::Applied; }
void host_apply_parent(u16 item, u16 parent, Fvector)
{
	++effects;
	const auto it = alife.registered.find(item);
	if (it != alife.registered.end())
		it->second->ID_Parent = parent; // the world's move: the entry's holder stands afterwards
}
accept::BodyDecision host_take_body(PeerId, u16, Reader&, const accept::Facts&) { return {}; }
namespace items
{
template<class... A> bool host_take_level_state(A&&...) { return false; }
template<class... A> bool host_take_item_facts(A&&...) { return false; }
}
namespace checkpoints::sources { void host_tent_up(u16, u16) {} }
namespace survival { void host_stash_over(u16, bool) {} }
template<class... A> bool host_apply_logic(A&&...) { return false; }
// PRODUCTION_WORLD_APPLY

TEST(npc_world_checks_each_journal_incarnation)
{
	start_answers("world_server");
	using H = wire::LevelEntityHead;
	CSE_ALifeOnlineOfflineGroup squad;
	CSE_ALifeMonsterAbstract member;
	squad.ID = kHeld;
	member.ID = kRoot;
	alife.registered = {{kHeld, &squad}, {kRoot, &member}};
	lifetime::book().adopt(kHeld, 22);
	lifetime::book().adopt(kRoot, 11);
	for (u8 op : {H::Joined, H::Left, H::Info, H::Died, H::Parent, H::Spawn, H::Destroy})
		for (unsigned stale : {0u, 1u, 2u, 3u, 4u, 5u})
		{
			if (stale == 2 && (op == H::Info || op == H::Destroy))
				continue;
			if (stale == 3 && op != H::Died && op != H::Parent && op != H::Destroy)
				continue;
			if ((stale == 4 && op != H::Spawn) || (stale == 5 && op != H::Parent))
				continue;
			member.ID_Parent = stale == 3 ? kNewParent : stale == 5 ? kHeld : kNoId;
			lifetime::book().adopt(kNewParent, 33);
			const u64 birth = stale == 1 ? 12 : 11;
			const u64 related = stale == 2 ? 23 : 22;
			journal::Entry row;
			if (op == H::Joined || op == H::Left)
			{
				journal::MemberBody b{kHeld, kRoot, birth, related};
				REQUIRE(journal::body_entry(op, b, row));
			}
			else if (op == H::Info)
				REQUIRE(journal::body_entry(op, journal::InfoBody{kRoot, 1, "story", birth}, row));
			else
			{
				Writer w;
				if (op == H::Destroy)
					journal::write_destroy(w, kRoot, birth, 0);
				else
				{
					w.u16(kRoot);
					w.u16(kHeld);
					const float pos[3] = {};
					if (op == H::Parent) w.vec3(pos);
					if (op == H::Spawn)
					{
						w.u8(0); w.vec3(pos); w.vec3(pos); w.u32(0); w.u16(3);
						w.u64(stale == 4 ? 12 : birth);
						lifetime::Ticket node;
						node.owner = {kHeld, related};
						node.write(w);
					}
				}
				journal::ObjectHead head{kRoot, 9, 0, birth};
				if (stale == 3) { head.owner = kNewParent; head.owner_birth = 34; }
				if (op == H::Spawn) { head.owner = kHeld; head.owner_birth = related; }
				if (op == H::Parent || op == H::Died) head.other_birth = related;
				REQUIRE(journal::object_entry(op, head, w, row));
			}
			effects = squad.binds = g_accept.repeats = 0;
			u8 why = 0;
			const auto result = apply_entry(sender, row, why, 7, Origin::Journal);
			CHECK_EQ(result == ApplyVerdict::Applied, stale == 0 || stale == 5);
			CHECK_EQ(effects, unsigned(stale == 0 && op != H::Spawn));
			CHECK_EQ(squad.binds, unsigned(stale == 0 && op == H::Joined));
			CHECK_EQ(g_accept.repeats, unsigned(stale == 0 && op == H::Spawn));
		}
	end_answers();
}
}

// Deliver the world's real pre-order answer with one slot reused on this map.
void occupied_branch(u16 occupied)
{
	start_answers("map_server");
	Copy w;
	place(world_alife, world_book, w, "stalker_w");
	CSE_ALifeDynamicObject leaf, foreign;
	leaf.ID = kVictim;
	leaf.ID_Parent = kHeld;
	leaf.s_name = leaf.wire_section = "food";
	w.item.children = {kVictim};
	world_alife.registered[kVictim] = &leaf;
	foreign.ID = occupied;
	foreign.s_name = foreign.wire_section = "other";
	alife.registered[occupied] = &foreign;
	const auto pinned = lifetime::book().get(occupied).birth;
	world_answers(ask(kRoot, reconcile::Replace, 77));
	REQUIRE(net::outbound.size() == 4);
	deliver();
	CHECK(alife.object(occupied, true) == &foreign);
	CHECK(lifetime::book().matches(occupied, pinned, 0));
	CHECK(foreign.children.empty());
	CHECK_EQ(alife.registered.count(kHeld), size_t(occupied != kRoot));
	CHECK_EQ(alife.registered.count(kVictim), size_t(occupied == kVictim));
	CHECK_EQ(entities::made.size(), size_t(occupied == kRoot ? 0 : occupied == kHeld ? 1 : 2));
	end_answers();
}

TEST(npc_tree_parent_reused_between_packets)
{
	start_answers("map_server");
	Copy w;
	place(world_alife, world_book, w, "stalker_w");
	CSE_ALifeDynamicObject leaf, foreign;
	leaf.ID = kVictim;
	leaf.ID_Parent = kHeld;
	leaf.s_name = leaf.wire_section = "food";
	w.item.children = {kVictim};
	world_alife.registered[kVictim] = &leaf;
	world_answers(ask(kRoot, reconcile::Replace, 77));
	REQUIRE(net::outbound.size() == 4);
	deliver(3);
	REQUIRE(alife.object(kHeld, true));
	foreign.ID = kHeld;
	alife.registered[kHeld] = &foreign;
	lifetime::book().erase(kHeld);
	lifetime::book().get(kHeld);
	deliver();
	CHECK(!alife.object(kVictim, true));
	CHECK(foreign.children.empty());
	end_answers();
}

TEST(npc_tree_rejected_branch_stays_closed_below_a_matching_node)
{
	start_answers("map_server");
	Copy w;
	place(world_alife, world_book, w, "stalker_w");
	CSE_ALifeDynamicObject foreign, existing, leaf;
	foreign.ID = kHeld;
	existing.ID = kVictim;
	existing.ID_Parent = kHeld;
	leaf.ID = kKiller;
	leaf.ID_Parent = kVictim;
	w.item.children = {kVictim};
	existing.children = {kKiller};
	world_alife.registered[kVictim] = &existing;
	world_alife.registered[kKiller] = &leaf;
	alife.registered[kHeld] = &foreign;
	alife.registered[kVictim] = &existing;
	lifetime::book().get(kHeld);
	lifetime::book().adopt(kVictim, world_book.get(kVictim).birth);
	world_answers(ask(kRoot, reconcile::Replace, 77));
	REQUIRE(net::outbound.size() == 5);
	deliver();
	CHECK(!alife.object(kKiller, true));
	CHECK_EQ(entities::made.size(), size_t(1));
	end_answers();
}

TEST(npc_tree_reused_root) { occupied_branch(kRoot); }
TEST(npc_tree_reused_parent) { occupied_branch(kHeld); }
TEST(npc_tree_reused_leaf) { occupied_branch(kVictim); }

// The map server: a restore whose id is held for a moment is asked again with the same ticket, and ends: restored once the id
// is free, given up after its tries. Its line names the outcome after it happened.
void held_restore(lifetime::Restore& tag, Writer& request)
{
	auto& book = lifetime::book();
	const auto original = book.get(kSpawn, 71);
	book.erase(kSpawn);
	REQUIRE(levels::restores().request(book, request, kSpawn, {kSpawn, original.birth, 71, 7}, 0));
	Reader input(request.ptr(), request.size());
	REQUIRE(input.u16() == kSpawn && input.u8() == 0 && tag.read(input));
	alife.held_ids = {kSpawn};
}

TEST(npc_restore_retries_a_held_id_with_its_ticket)
{
	start_answers("map_server");
	entities::fresh_entities = false;
	lifetime::Restore tag;
	Writer request;
	held_restore(tag, request);
	receive_spawn(0, 3, tag.birth, &tag);
	CHECK(alife.object(kSpawn, true) == nullptr);
	CHECK_EQ(levels::restores().size(), size_t(1));
	levels::retry_restores(999);
	CHECK(net::upward.empty());
	levels::retry_restores(1000);
	REQUIRE(net::upward.size() == 1);
	CHECK(net::upward.front().second == request.data());
	alife.held_ids.clear();
	receive_spawn(0, 3, tag.birth, &tag);
	CHECK(alife.object(kSpawn, true) != nullptr);
	CHECK(lifetime::book().matches(kSpawn, tag.birth, 71));
	CHECK_EQ(levels::restores().size(), size_t(0));
	CHECK_EQ(levels::restores().done, u64(1));
	CHECK_EQ(log_lines_with("restored"), size_t(1));
	end_answers();
}

TEST(npc_restore_no_reply_after_retry)
{
	start_answers("map_server");
	entities::fresh_entities = false;
	lifetime::Restore tag;
	Writer request;
	held_restore(tag, request);
	receive_spawn(0, 3, tag.birth, &tag);
	for (unsigned i = 1; i <= 8; ++i)
		levels::retry_restores(1000 * i);
	CHECK_EQ(net::upward.size(), size_t(5));
	for (const auto& packet : net::upward)
		CHECK(packet.second == request.data());
	CHECK_EQ(log_lines_with("gave up"), size_t(1));
	CHECK_EQ(levels::restores().size(), size_t(0));
	CHECK(!lifetime::book().pending(kSpawn, tag));
	end_answers();
}

TEST(npc_restore_child_completes_the_root_after_retry)
{
	start_answers("map_server");
	Copy w;
	place(world_alife, world_book, w, "stalker_w");
	auto& book = lifetime::book();
	book.adopt(kRoot, w.root_birth);
	book.erase(kRoot);
	levels::refuse_copy(wire::LevelEntityHead::Destroy, w.root_birth);
	REQUIRE(net::upward.size() == 1);
	alife.held_ids.insert(kHeld);
	world_answers(net::upward.front().second);
	deliver();
	REQUIRE(alife.object(kRoot, true) != nullptr);
	CHECK(!alife.object(kHeld, true));
	CHECK_EQ(levels::restores().size(), size_t(1));
	CHECK_EQ(levels::restores().done, u64(0));
	levels::retry_restores(1000);
	REQUIRE(net::upward.size() == 2);
	alife.held_ids.clear();
	world_answers(net::upward.back().second);
	deliver();
	CHECK(book.matches(kHeld, w.item_birth, 0));
	CHECK_EQ(levels::restores().size(), size_t(0));
	CHECK_EQ(levels::restores().done, u64(1));
	CHECK_EQ(log_lines_with("restored"), size_t(1));
	levels::retry_restores(2000);
	CHECK_EQ(net::upward.size(), size_t(2));
	end_answers();
}

TEST(npc_restore_gives_up_and_says_so)
{
	start_answers("map_server");
	entities::fresh_entities = false;
	lifetime::Restore tag;
	Writer request;
	held_restore(tag, request);
	for (u32 attempt = 0; attempt < 6; ++attempt)
	{
		mgr().clock = attempt * 1000;
		receive_spawn(0, 3, tag.birth, &tag);
		levels::retry_restores(mgr().clock + 1000);
	}
	CHECK(alife.object(kSpawn, true) == nullptr);
	CHECK_EQ(levels::restores().given_up, u64(1));
	CHECK_EQ(log_lines_with("gave up"), size_t(1));
	CHECK_EQ(log_lines_with("restored"), size_t(0));
	CHECK(!lifetime::book().pending(kSpawn, tag));
	end_answers();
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
