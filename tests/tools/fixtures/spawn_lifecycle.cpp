// Stock and coop definitions are cut by native_slice. Only engine services and storage live here.
#include "support/fake_mode.h"
#include "coop_ids.h"
#include "coop_debug_rules.h"
#include <array>
#include <cstdlib>
#include <new>
#include "coop_object_identity.h"
#include "coop_spawn_commit_rules.h"
#include "coop_lua_errors.h"
#include "coop_transition.h"
#include "xrGame/coop/coop_export_trace.h"
#include <algorithm>
#include <atomic>
#include <cstdarg>
#include <cstdio>
#include <deque>
#include <functional>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <condition_variable>
#include <shared_mutex>
#include <chrono>

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
#include "xrGame/coop/coop_spawn_commit.h"
using shared_str = std::string;
#include "xrGame/coop/coop_profile_trace.h"
const char* operator*(const shared_str& text) { return text.c_str(); }
template<class T> using xr_vector = std::vector<T>;
template<class T, class U> T smart_cast(U* p) { return dynamic_cast<T>(p); }
namespace GameGraph { using _GRAPH_ID = unsigned; }
namespace ALife { using _OBJECT_ID = u16; using OBJECT_IT = std::vector<u16>::iterator; }
using ALife::_OBJECT_ID;
thread_local size_t allocations=0, comparisons=0;
void* operator new(size_t size)
{
	++allocations;
	if (void* p=std::malloc(size?size:1)) return p;
	throw std::bad_alloc();
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p,size_t) noexcept { std::free(p); }
template<> struct std::less<const CObject*>
{
	bool operator()(const CObject* a,const CObject* b) const noexcept
	{
		++comparisons;
		return std::less<const void*>{}(a,b);
	}
};
std::vector<std::string> logs;
thread_local std::function<void()> at_message;
void Msg(const char* fmt, ...)
{
	char text[2048];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(text, sizeof text, fmt, ap);
	va_end(ap);
	if (at_message) at_message();
	logs.emplace_back(text);
}
int errors = 0;
#define CHECK(x) do { if (!(x)) { ++errors; printf("%d failed: %s\n", __LINE__, #x); } } while (false)
#define IC inline
#define VERIFY(x) CHECK(x)
#define VERIFY2(x,y) CHECK(x)
#define THROW2(x,y) CHECK(x)
// NON_FATAL_VERIFY (build_config_defines.h): a VERIFY3 that fails is xrDebug::soft_fail, a log line of its own, and the code goes on.
int soft_fails=0;
std::function<void()> at_soft_fail; // what another thread does meanwhile
#define VERIFY3(x,y,z) do { if (!(x)) { ++soft_fails; if (at_soft_fail) at_soft_fail(); } } while (false)
// An R_ASSERT that fails: xrDebug's backend runs the crash handler (coop::on_crash), then the process ends; here it throws Crash.
struct Crash {};
int crashes=0;
size_t lines_at_crash=0;
[[noreturn]] void assertion_failed();
#define R_ASSERT2(x,y) CHECK(x)
#define R_ASSERT(x) do { if (!(x)) assertion_failed(); } while (false)
#define START_PROFILE(x)
#define STOP_PROFILE
#define XRGAME_EXPORTS
constexpr int TRUE=1, FALSE=0, M_SPAWN_UPDATE=1, M_UPDATE=2, M_CL_UPDATE=3, max_objects_size=1024;
unsigned GetCurrentProcessId() { return 13; }
thread_local std::function<void()> at_thread_id;
unsigned GetCurrentThreadId()
{
	static std::atomic<unsigned> ids{};
	thread_local unsigned id = ++ids;
	if (at_thread_id) std::exchange(at_thread_id,nullptr)();
	return id;
}
struct xrCriticalSection : std::recursive_mutex
{
	static inline thread_local int acquisitions=0;
	static inline thread_local std::function<void()> after_unlock;
	void lock() { std::recursive_mutex::lock(); ++acquisitions; }
	void unlock()
	{
		std::recursive_mutex::unlock();
		if (after_unlock) std::exchange(after_unlock,nullptr)();
	}
};
template<class K,class V> using xr_map=std::map<K,V>;

using xrCriticalSectionGuard = std::lock_guard<xrCriticalSection>;
struct xrCriticalSectionTryGuard
{
	xrCriticalSection& section;
	bool owned;
	explicit xrCriticalSectionTryGuard(xrCriticalSection& s) : section(s), owned(s.try_lock()) {}
	~xrCriticalSectionTryGuard() { if (owned) section.unlock(); }
	bool owns_lock() const { return owned; }
};
const t::ModeCase* current;
enum class Phase { ReceivingWorld, LoadingWorld, Live };
const char* phase_name(Phase) { return "phase"; }
struct Manager
{
	int stops=0;
	Phase now=Phase::ReceivingWorld;
	u64 clock=42;
	void stop(const char*) { ++stops; }
	void set_phase(Phase p) { now=p; }
	Phase phase() const { return now; }
	bool is_live_client() const { return now==Phase::Live; }
	bool active() const { return current->answers.roles != 0; }
	u64 now_ms() const { return clock; }
} manager;
auto& mgr() { return manager; }
namespace coop
{
namespace vehicles { bool seated=false; bool local_seat_attached() { return seated; } }
using ::mgr;
Mode& mode()
{
	static NoneMode off;
	static t::FakeMode live(*current);
	return mgr().active() ? static_cast<Mode&>(live) : static_cast<Mode&>(off);
}
bool is_mirror() { return has(current->answers.roles, ProcessRole::Mirror); }
namespace join
{
int g_mirror_generation = 0, g_world_generation = 1;
bool loading=false; bool client_loading_world() { return loading; }
u16 to_host(u16 id) { return id; }
#include "join.inc"
}
}
namespace coop::debug {
bool enabled=true;
constexpr u64 kLogBurst=10;
struct Stats { int bad=0, stale=0, states_in=0; };
#include "debug_state.inc"
int applies=0, callbacks=0;
void apply_own_actor(const StateMsg&) { ++applies; }
void fire_changed(bool,Source) { ++callbacks; }
void take_back_own_flags() {}
u8 actor_flags() { return 0; }
void set_actor_flags(u8,bool) {}
std::string flag_words(u8) { return ""; }
#include "debug.inc"
void deliver(bool value,u32 serial,std::vector<FlagRow> rows={})
{
	StateMsg state;
	state.serial=serial;
	state.on=value;
	state.source=value?Source::LaunchKey:Source::Off;
	if (value) state.rows=std::move(rows);
	Writer w;
	write_state(w,state);
	Reader r(w.ptr(),w.size());
	client_on_state(kHostPeer,r);
}
void configure(bool value)
{
	reset();
	enabled=value;
	if (keeps_debug_flags())
	{
		if (value) g_server.switch_on(Source::LaunchKey);
		server_changed();
	}
	else if (mgr().active()) deliver(value,1);
	logs.clear();
}
}
struct Pos { u32 node=2; float distance_to(Pos) const { return 0; } };
using Fvector=Pos;
struct Vertex { u32 level_vertex_id() { return 1; } Pos level_point() { return {}; } int level_id() { return 1; } };
struct NET_Packet
{
	struct { int count; } B{};
	void w_begin(int) { B.count = 2; }
	std::vector<shared_str> strings;
	void w_stringZ(const shared_str& s) { strings.push_back(s); }
	size_t next_string=0;
	void r_stringZ(shared_str& s) { s=strings.at(next_string++); }
	unsigned r_u32() { return 1; }
	void r_u32(int&) {} void r_s32(int&) {} void r_u8(u8& x) { x=1; }
	void write_start() {} void read_start() {}
	void w_u16(int) { B.count+=2; } void w_u32(int) { B.count+=4; } void w_u8(int) {} void w_s32(int) {}
	void w_float(float) { ++B.count; } void w_vec3(Pos) {} void w(void*, size_t) {}
};
int net_flags(int, int=0) { return 0; }
struct CSE_ALifeTraderAbstract;
struct CALifeSwitchManager;
struct CSE_Abstract
{
	virtual ~CSE_Abstract() = default;
	u16 ID_Parent=0xffff, ID=7, m_tSpawnID=1;
	u16 m_wVersion=125;
	shared_str s_name="npc";
	int m_tClassID=1;
	bool m_bALifeControl=true;
	const char* name_replace() const { return "body"; }
	CSE_ALifeTraderAbstract* trader=nullptr;
	static inline int probes=0;
	auto* cast_trader_abstract() { ++probes; return trader; }
	struct { bool is(int) { return false; } void or(int) {} void and(int) {} } s_flags;
};
struct CSE_ALifeSchedulable { bool need_update(void*) { return true; } };
struct CSE_ALifeDynamicObject : CSE_Abstract, CSE_ALifeSchedulable
{
	u32 m_tGraphID=1, m_tNodeID=2, m_fDistance=3;
	Pos o_Position;
	bool m_bOnline=true, uses=true;
	std::vector<u16> children;
	bool used_ai_locations() { return uses; }
	void clear_client_data() {}
	bool can_save() { return true; }
	bool synchronize_location();
	void switch_offline() { CHECK(false); }
	CSE_Abstract* base() { return this; }
	void attach(CSE_ALifeDynamicObject* child, bool, bool) { children.push_back(child->ID); }
	CALifeSwitchManager& alife();
	void add_offline(const std::vector<u16>&, bool);
	void add_online(bool);
};
using Body = CSE_ALifeDynamicObject;
using CSE_ALifeInventoryItem = Body;
struct CSE_ALifeGroupAbstract : Body {};
struct CSE_ALifeCreatureAbstract : Body { bool g_Alive() const { return true; } };
struct CSE_ALifeTrader : Body {};
struct CSE_ALifeMonsterAbstract : CSE_ALifeCreatureAbstract { u16 m_group_id=10; };
struct CSE_ALifeOnlineOfflineGroup : Body
{
	using MEMBER = CSE_ALifeMonsterAbstract;
	using MEMBERS = std::map<u16,MEMBER*>;
	MEMBERS m_members;
	const MEMBERS& squad_members() const { return m_members; }
	MEMBER* member(u16, bool);
	void switch_online();
	void switch_offline();
};
struct Registry
{
	using _REGISTRY = std::map<u16,Body*>;
	using _const_iterator = _REGISTRY::const_iterator;
	_REGISTRY rows;
	static inline int scans=0;
	auto& objects() const { ++scans; return rows; }
	void add(u16 id, CSE_ALifeSchedulable* e) { CHECK(rows.emplace(id, static_cast<Body*>(e)).second); }
	using _iterator = _REGISTRY::iterator;
	using _key_type = u16;
	_REGISTRY& m_objects=rows;
	_iterator m_next_iterator=rows.end();
	void update_next();
	void remove(const u16&,bool=false);
};
using CSSafeMapIterator = Registry;
#include "iterator.inc"
struct CALifeObjectRegistry : Registry
{
	using OBJECT_REGISTRY = _REGISTRY;
	Body* object(const u16&, bool=false) const;
};
struct CALifeLevelRegistry : Registry
{
	using inherited = Registry;
	Body* object(const u16&, bool) const;
	void add(Body* e) { inherited::add(e->ID,e); }
	void remove(Body*, bool=false);
	int level_id() { return 1; }
};
struct CALifeScheduleRegistry : Registry
{
	using inherited = Registry;
	CSE_ALifeSchedulable* object(const u16&, bool) const;
	void add(Body*);
	void remove(Body*, bool=false);
};
#include "lookup.inc"
#include "level.inc"
#include "scheduled.inc"
#include "scheduler.inc"
struct CALifeGraphRegistry
{
	struct CGraphPointInfo
	{
		Registry entries;
		Registry& objects() { return entries; }
		const Registry& objects() const { return entries; }
	};
	std::vector<CGraphPointInfo> m_objects{3};
	std::vector<Body*> m_temp;
	CALifeLevelRegistry local, *m_level=&local;
	Body actor_body;
	Body* actor() { return &actor_body; }
	auto& objects() const { return m_objects; }
	auto& level() { return local; }
	bool level_exists() { return m_level!=nullptr; }
	void change(Body*,u32,u32);
	void add(Body*,u32,bool=true);
	void remove(Body*,u32,bool=true);
	void attach(CSE_Abstract&,Body*,u32,bool=true,bool=true);
};
struct ClientID { void set(u32) {} u32 value() { return 0; } };
struct xrServer
{
	xrServer* game=this;
	ClientID ID;
	xrServer* GetServerClient() { return nullptr; }
	CSE_Abstract* get_entity_from_eid(u16);
	void Perform_destroy(Body* b,int) { b->children.clear(); }
	std::function<void(u16)> recycling;
	u16 PerformIDgen(u16 id) { if (recycling) recycling(id); return id; }
	void entity_Destroy(CSE_Abstract*) {}
	void Process_spawn(NET_Packet&,ClientID,int,CSE_Abstract*) {}
};
struct CSpecificCharacterRegistry {};
bool busy = false;
struct CharacterRegistry
{
	template<class T> auto& get() { return *this; }
	int probes=0;
	int* object(shared_str id,bool) { ++probes; static int count; return busy && id=="4" ? &count : nullptr; }
} registry_stub;
struct CALifeSwitchManager
{
	std::vector<u16> m_saved_chidren;
	CALifeObjectRegistry db;
	CALifeScheduleRegistry sch;
	CALifeGraphRegistry gr;
	xrServer srv;
	auto& registry() { return registry_stub; }
	auto& graph() { return gr; }
	auto& objects() { return db; }
	auto& scheduled() { return sch; }
	auto& server() { return srv; }
	void release(Body*) { CHECK(false); }
	void remove_online(Body*,bool);
	void add_online(Body*,bool);
} sim;
auto& alife_rw() { return sim; }
CALifeSwitchManager& Body::alife() { return sim; }
CSE_Abstract* xrServer::get_entity_from_eid(u16 id) { return sim.db.object(id,true); }
struct AI
{
	struct LevelGraph
	{
		bool valid_vertex_id(u32 node) { return node<10; }
		bool valid_vertex_position(Pos p) { return p.node<10; }
		bool inside(u32 node,Pos p) { return node==p.node; }
		u32 vertex(u32 node) { return node; }
		u32 vertex(u32,Pos p) { return p.node; }
	} graph;
	struct Cross
	{
		u32 node;
		Cross vertex(u32 n) { return {n}; }
		u32 game_vertex_id() { return node<4?1:2; }
		float distance() { return float(node*2); }
	} cross;
	auto& level_graph() { return graph; }
	auto& cross_table() { return cross; }
	AI& game_graph() { return *this; }
	bool valid_vertex_id(u32 v) { return v<3; }
	Vertex* vertex(u32) { static Vertex v; return &v; }
	auto* get_alife() { return &sim; }
	auto& alife() { return sim; }
} space;
auto& ai() { return space; }
struct { bool isDebug() { return false; } } Core;
#include "graph.inc"
#include "location.inc"
#include "children.inc"
void Body::add_offline(const std::vector<u16>& ids, bool update) { add_offline_impl(this,ids,update); }
void Body::add_online(bool update) { add_online_impl(this,update); }

struct CSE_ALifeTraderAbstract
{
	CSE_Abstract entity;
	CSE_ALifeTraderAbstract() { entity.trader=this; }
	CSE_Abstract* base() { return &entity; }
	int m_dwMoney=0, m_community_index=0, m_rank=0, m_reputation=0;
	bool m_deadbody_can_take=true, m_deadbody_closed=false;
	struct { int get() { return 1; } void assign(unsigned) {} } m_trader_flags;
	shared_str m_character_name;
	struct SpecificId : shared_str
	{
		using shared_str::operator=;
		// Old saves assign NULL to the engine's nullable shared string.
		void operator=(int value) { CHECK(value==0); clear(); }
	} m_SpecificCharacter;
	shared_str m_sCharacterProfile="guard", m_character_name_str;
	std::vector<shared_str> m_DefaultCharacters, m_CheckedCharacters;
	auto character_profile() { return m_sCharacterProfile; }
	void set_specific_character(shared_str id) { m_SpecificCharacter=id; }
	shared_str specific_character();
	void STATE_Write(NET_Packet&);
	void STATE_Read(NET_Packet&,u16);
};
template<class T> void load_data(T&,NET_Packet&) {}
shared_str TranslateName(const char* name) { return name; }
size_t xr_strlen(const shared_str& s) { return s.size(); }
void save_data(shared_str,NET_Packet&) {}
constexpr int NO_RANK=-1, NO_REPUTATION=-1;
#include "limits.inc"
int rank_delta=10, reputation_delta=10;
constexpr int eGameIDSingle=1;
int game_id=eGameIDSingle;
int GameID() { return game_id; }
int _abs(int x) { return std::abs(x); }
struct { int calls=0; int randI(size_t n) { CHECK(n>0); ++calls; return 0; } } Random;
int loads=0, candidate_loads=0;
bool fallback=false;
struct CCharacterInfo
{
	shared_str m_CharacterId, m_SpecificCharacterId, m_Class="guard";
	int m_Rank=0, m_Reputation=0;
	void Load(shared_str) { ++loads; }
	static shared_str IndexToId(int i) { return std::to_string(i); }
	auto* data() { return this; }
	void SetCommunity(int) {} void SetRank(int) {} void SetReputation(int) {}
	void InitSpecificCharacter(shared_str new_id) { R_ASSERT(new_id.size()); m_SpecificCharacterId=new_id; } // character_info.cpp
	void Init(CSE_ALifeTraderAbstract*);
};
struct CSpecificCharacter
{
	static int GetMaxIndex() { return 4; }
	static shared_str IndexToId(int i) { return std::to_string(i); }
	bool m_bNoRandom=false, m_bDefaultForCommunity=false;
	std::array<shared_str,1> m_Classes;
	int i=0;
	void Load(shared_str id)
	{
		++candidate_loads;
		i=std::stoi(id);
		m_bNoRandom=i==0;
		m_bDefaultForCommunity=fallback && i==2;
		m_Classes[0]=i==1?"other":"guard";
	}
	auto* data() { return this; }
	int Rank() { return i==2?rank_delta:0; }
	int Reputation() { return i==3?reputation_delta:0; }
};
struct net_update
{
	int dwTimeStamp=0;
	Pos p_pos;
	float o_model=0;
	struct { float yaw=0,pitch=0,roll=0; } o_torso;
};
struct CObject
{
	unsigned CLS_ID=1;
	shared_str section="npc";
	u16 id=7;
	int writes=0;
	std::function<void()> binder, destroy;
	bool success=true;
	void net_Destroy() { if (destroy) destroy(); }
	virtual ~CObject() = default;
	virtual void net_Export(NET_Packet&) { ++writes; }
	virtual int net_Spawn(CSE_Abstract*) { if (binder) binder(); return success; }
	bool getDestroy() { return false; }
	bool net_Relevant() { return true; }
	u16 ID() const { return id; }
	auto cNameSect() const { return section; }
	shared_str cName() const { return "npc"; }
};
struct CAI_Stalker;
struct CGameObject : CObject { void On_B_NotCurrentEntity() {} virtual CAI_Stalker* cast_stalker() { return nullptr; } };
struct CAI_Stalker : CGameObject
{
	std::deque<net_update> NET;
	CAI_Stalker* cast_stalker() override { return this; }
	bool Local() { return true; }
	int GetfHealth() { return 1; }
	int g_Team() { return 0; } int g_Squad() { return 0; } int g_Group() { return 0; }
	CAI_Stalker& ai_location() { return *this; }
	u32 game_vertex_id() { return 1; }
	Pos Position() { return {}; }
	shared_str m_sStartDialog;
	void net_Export(NET_Packet&) override;
};
constexpr int M_SPAWN_OBJECT_LOCAL=1, M_SPAWN_OBJECT_ASPLAYER=2, M_SPAWN_OBJECT_PHANTOM=4,
	GE_OWNERSHIP_TAKE=5, NETFLAG_MINIMIZEUPDATES=6;
struct { void set(int,bool) {} } psNET_Flags;
namespace coop::remote { void on_net_spawn(CObject*) {} }
struct CountedStalker : CAI_Stalker
{
	void net_Export(NET_Packet& p) override { ++writes; CAI_Stalker::net_Export(p); }
};
struct CLevel
{
	void g_sv_Spawn(CSE_Abstract*, coop::spawn_commit::Receipt* = nullptr);
	bool IsDemoPlayStarted() { return false; }
	CObject* CurrentEntity() { return nullptr; }
	void SetControlEntity(CObject*) {} void SetEntity(CObject*) {} void SetDemoSpectator(CObject*) {}
	void cl_Process_Event(u16,int,NET_Packet&) {}
	CLevel& client_spawn_manager() { return *this; }
	void clear(u16) {} void callback(CObject*) {}
	CLevel& Game() { return *this; }
	void OnSpawn(CObject*) {}
	struct
	{
		CObject *writer=nullptr, *registered=nullptr;
		int chunks=0;
		CObject* next=nullptr;
		CObject* Create(const char*) { return next; }
		void Destroy(CObject* o) { CHECK(o==next); registered=nullptr; }
		CObject* net_Find(u16 id) { return registered && registered->ID()==id?registered:nullptr; }
		u32 net_Export(NET_Packet* p,u32 start,int,bool (*gate)(CObject*))
		{
			if (!start && writer && (!gate || gate(writer))) { ++chunks; writer->net_Export(*p); }
			return 1;
		}
	} Objects;
	struct Local { CSE_Abstract* e=nullptr; auto* ID_to_entity(u16) { return e; } } local, *Server=&local;
	bool game=true;
	CObject* control=nullptr;
	shared_str name() { return "level"; }
	auto* CurrentControlEntity() { return control; }
	bool client=false;
	bool OnClient() { return client; } bool OnServer() { return !client; } bool net_HasBandwidth() { return true; }
	std::function<void()> on_send;
	int sends=0;
	void Send(NET_Packet&,int) { ++sends; if (on_send) on_send(); }
	void Flush_Send_Buffer() {}
	struct Transfer { void update_transfer() {} void stop_obsolete_receivers() {} } *m_file_transfer=nullptr;
	void ClientSend();
} level;
auto* g_pGameLevel=&level;
auto& Level() { return level; }
struct Stats { struct { int depth=0; void Begin() { ++depth; } void End() { --depth; } } TEST3; } stats;
struct { int dwFrame=1; Stats* Statistic=&stats; bool Paused() { return false; } void Pause(int,int,int,const char*) {} } Device;
namespace coop::world {
bool is_player_character(const Body*) { return false; }
#include "world.inc"
}
namespace coop::entities {
void client_set_initial_online(const xr_vector<u16>&) {}
struct ClientApply {};
bool client_applying() { return false; }
bool client_wants_online(u16) { return true; }
int offline=0;
void host_on_switch(Body*,bool online) { if (!online) ++offline; }
void children_follow_body(Body*) {}
}
namespace coop::spawn_commit {
constexpr u64 kMaxWaitMs=30000;
u64 g_token=0;
}
#include "group.inc"
#include "switch.inc"
namespace coop::spawn_commit {
#include "records.inc"
std::map<u16, Pending> g_pending;
std::map<u16, Held> g_held;
std::map<u16, std::pair<const Body*,u16>> g_mirror_spent;
unsigned g_held_full=0;
#include "commit.inc"
#include "diagnostics.inc"
}
namespace coop::events::export_source {
#include "source.inc"
}
namespace coop::remote {
std::set<u16> g_puppets;
#include "remote.inc"
}
namespace coop::spawn_commit {
#include "spawn.inc"
#include "session.inc"
}
using string16=char[16];
void CLSID2TEXT(unsigned,string16&) {}
namespace coop::debug {
#include "stale.inc"
}
namespace coop::events {
struct Resettable { void reset() {} void clear() {} };
Resettable g_parent_changes,g_deaths,g_local_destroyed,g_local_relayed,g_last_holder,g_drop_positions,
	g_visuals,g_parent_targets,g_death_targets,g_death_asked,g_spawn_wait,g_event_wait,g_parent_wait;
identity::OncePerId g_spawn_once;
constexpr u32 kLogBurst=1;
lua_errors::LogBudget g_log{kLogBurst},g_spawn_wait_log{kLogBurst};
bool g_vehicle_note=false;
identity::OncePerId g_update_once, g_export_once;
xrCriticalSection g_lock;
std::vector<u16> g_update_resync;
#include "counters.inc"
IdentityCounters g_ic;
#include "event_reset.inc"
#include "events.inc"
}
#include "make.inc"
#include "stalker.inc"
#include "send.inc"
using SCharacterProfile=CCharacterInfo;
#include "xrGame/coop/coop_profile_candidates.h"
#include "trader.inc"
#include "init.inc"
namespace coop::join {
using string_path=std::string;
string_path g_last_saved_game;
constexpr int M_SAVE_GAME=5;
void xr_strcpy(string_path& a,const string_path& b) { a=b; }
void on_blocking_work() {}
namespace syncapi { struct SavingForJoin {}; }
struct { void file_delete(string_path) {} } FS;
void save_path(string_path&,const char*,const char*) {}
bool read_file(string_path,std::vector<u8>& out) { out.push_back(1); return true; }
#include "save.inc"
using string256=char[256];
using DWORD=u32;
constexpr int ERROR_FILE_NOT_FOUND=2, ERROR_PATH_NOT_FOUND=3;
using ::Phase;
using ::phase_name;
const char* kClientSaveName="world";
template<class T> T _min(T a,T b) { return std::min(a,b); }
void client_cache_path(string_path&,const char*) {}
bool write_file(const string_path&,const u8*,u32) { return true; }
bool DeleteFileA(const string_path&) { return true; }
DWORD GetLastError() { return 0; }
void client_char_closed(const char*) {}
struct { u16 my_proxy=0; bool swap_done=false,load_issued=false; } g_join;
struct Commands
{
	std::function<void()> start;
	void Execute(const char* cmd) { if (std::strncmp(cmd,"start ",6)==0) start(); }
} commands;
auto* Console=&commands;
#define xr_sprintf std::sprintf
#include "load.inc"
#undef xr_sprintf
#include "blob.inc"
#include "prepared.inc"
enum : u32 { BlobWorldSave=1, BlobPreparedSave=2 };
struct MoveMsg {};
struct
{
	transition::SeatHold save_hold, move_hold;
	std::vector<u8> seated_save;
	transition::LoadScreen screen;
	bool move_held=false;
	MoveMsg held_move;
} g_load;
void move_out(const MoveMsg&,u64) {}
namespace travel { void stop(const char*) {} }
#include "arrival.inc"
// The world save of each sender: 0 a player's join (host_send_save), 1 a map server's (serve_bridge), 2 the group's load.
std::vector<u8> snapshot(int route)
{
	std::vector<u8> engine_part={3,4}, script_part={5};
	if (route==2) return prepared_blob(7,engine_part,script_part);
	if (route==1)
	{
#include "bridge.inc"
		return blob;
	}
	CSE_Abstract player;
	auto* proxy=&player;
	xr_vector<u16> online={1,2};
#include "player.inc"
	return blob;
}
}
namespace coop {
std::atomic<bool> g_crashed{false};
struct { void seal() {} } g_world_hold;
std::atomic<void(*)()> g_next_crash_handler{nullptr};
#include "crash.inc"
}
void assertion_failed()
{
	++crashes;
	coop::on_crash();
	lines_at_crash=logs.size();
	throw Crash{};
}

namespace sc = coop::spawn_commit;
bool logged(std::string s)
{
	return std::any_of(logs.begin(), logs.end(), [&](auto& line) { return line.find(s)!=std::string::npos; });
}
bool thread_field()
{
	const auto field=" tid="+std::to_string(GetCurrentThreadId())+" ";
	return logged(field);
}
// A load reads an NPC (CSE_ALifeTraderAbstract::STATE_Read): an empty profile soft-fails its VERIFY3 there, the load goes on.
void read_npc(CSE_ALifeTraderAbstract& trader, const char* profile="guard")
{
	NET_Packet packet;
	packet.strings={"",profile};
	trader.m_SpecificCharacter.clear();
	trader.STATE_Read(packet,0);
	CHECK(packet.next_string==2);
}
// CCharacterInfo::Init of an NPC: an empty profile soft-fails the VERIFY3, then InitSpecificCharacter's R_ASSERT crashes.
bool init_crashes(CSE_ALifeTraderAbstract& trader)
{
	const int crashed=crashes;
	try
	{
		CCharacterInfo info;
		info.Init(&trader);
	}
	catch (const Crash&)
	{
		CHECK(crashes==crashed+1 && lines_at_crash==logs.size());
		return true;
	}
	return false;
}
std::string last_empty(const char* fields)
{
	for (const auto& line:logs)
		if (line.find("the last empty one of the crashing thread")!=std::string::npos && line.find(fields)!=std::string::npos) return line;
	return "";
}
void mirrors()
{
	CHECK(logged(coop::is_mirror()?" role_mirror=1":" role_mirror=0"));
	CHECK(logged(coop::join::world_is_mirror()?" world_mirror=1":" world_mirror=0"));
}
void disconnect()
{
	CSE_Abstract entity;
	CGameObject live, stale;
	level.local.e=&entity;
	level.Objects.registered=&live;
	const bool mirror=current->has_level_side || coop::is_mirror();
	coop::join::g_mirror_generation=mirror?1:0;
	auto check=[&](bool filter)
	{
		auto send=[&](CObject& writer, bool expected)
		{
			level.Objects.writer=&writer;
			writer.writes=0;
			level.ClientSend();
			CHECK(writer.writes==int(expected));
		};
		send(live,true);
		send(stale,!filter);
		entity.m_tClassID=2;
		send(live,!filter);
		entity.m_tClassID=1;
		entity.s_name="other";
		send(live,!filter);
		entity.s_name="npc";
		level.local.e=nullptr;
		send(live,true);
		level.local.e=&entity;
	};
	CHECK(coop::events::client_update_mismatch(&entity,1,3)==mirror);
	check(mgr().active());
	if (mgr().active()) mirrors();
	coop::events::reset();
	logs.clear();
	current=&t::mode_case("none");
	CHECK(coop::events::client_update_mismatch(&entity,1,3)==mirror);
	check(mirror);
	if (mirror) mirrors();
	++coop::join::g_world_generation;
	CHECK(!coop::events::client_update_mismatch(&entity,1,3));
	check(false);
}
void mixed(const std::string& kind)
{
	CSE_ALifeOnlineOfflineGroup group;
	CSE_ALifeMonsterAbstract failed, good, foreign;
	Body child;
	CGameObject present;
	group.ID=10; failed.ID=6; foreign.ID=good.ID=present.id=7; child.ID=8;
	level.Objects.registered=&present;
	failed.m_bOnline=false;
	group.m_members={{6,&failed},{7,&good}};
	sim.db.rows={{10,&group},{6,&failed},{7,&good},{8,&child}};
	good.children={8};
	auto& point=sim.gr.m_objects[1].entries.rows;
	auto& local=sim.gr.local.rows;
	auto& scheduled=sim.sch.rows;
	local[10]=&group;
	if (!mgr().active()) { CHECK(!sc::restore_member(&good)); return; }
	CHECK(!sc::restore_member(&foreign));
	if (kind!="scheduler")
	{
		local[6]=point[6]=scheduled[6]=&failed;
		point[7]=local[7]=&good;
	}
	if (kind=="graph") failed.uses=good.uses=false;
	scheduled[7]=&good;
	sim.srv.recycling=[&](u16 id) {
		CHECK(!sc::pending(id));
		CHECK(!local.count(id) || local.at(id)==&foreign);
		CHECK(!scheduled.count(id) || scheduled.at(id)==&foreign);
		CHECK(!point.count(id) || point.at(id)==&foreign);
	};
	auto rollback=[&] {
		sc::finish_squad(group);
		CHECK(sc::g_pending.empty());
		CHECK(!group.m_bOnline && !failed.m_bOnline && !good.m_bOnline);
		CHECK(local.at(10)==&group && point.at(10)==&group && scheduled.at(10)==&group);
		CHECK(good.children==std::vector<u16>{8} && !child.m_bOnline);
		CHECK(!point.count(8) && !scheduled.count(8) && !local.count(8));
	};
	rollback();
	for (int id : {6,7}) { CHECK(!local.count(id)); CHECK(!point.count(id)); CHECK(!scheduled.count(id)); }
	CHECK(coop::entities::offline==1);
	point[7]=local[7]=scheduled[7]=&foreign;
	rollback();
	CHECK(coop::entities::offline==1);
	group.switch_online();
	// The successful switch was published before another attempt failed.
	if (auto* p=sc::pending(&group)) CHECK(p->ready);
	sc::forget(group.ID);
	for (auto& m:group.m_members) sc::forget(m.first);
	CHECK(group.m_bOnline && good.m_bOnline && failed.m_bOnline && child.m_bOnline);
	CHECK(!scheduled.count(10) && !point.count(10) && local.at(10)==&group);
	sc::g_pending[6]={&failed,{1,sc::Result::Failed},0,false,true};
	sc::g_pending[6].spawn_id=failed.m_tSpawnID;
	sc::g_pending[6].retries=sc::kMemberRetries;
	rollback();
	CHECK(local.at(7)==&foreign && point.at(7)==&foreign && scheduled.at(7)==&foreign);
	CHECK(coop::entities::offline==2);
}
void session()
{
	using namespace coop::events;
	CGameObject stale;
	CSE_Abstract entity;
	level.local.e=&entity;
	CHECK(!client_export_allowed(&stale));
	CHECK(g_ic.exports_unregistered==1);
	g_ic.events_held=2;
	reset();
	CHECK(g_ic.exports_unregistered==0 && g_ic.events_held==0);
	CHECK(!client_export_allowed(&stale));
	CHECK(g_ic.exports_unregistered==1);
}
void location(bool across)
{
	CSE_ALifeOnlineOfflineGroup group;
	CSE_ALifeMonsterAbstract leader;
	group.ID=10;
	leader.m_bOnline=false;
	group.m_members[7]=&leader;
	sim.db.rows={{7,&leader},{10,&group}};
	sim.gr.local.rows[10]=&group;
	const u32 node=across?4:3, graph=across?2:1;
	leader.o_Position.node=node;
	if (!mgr().active() && across)
		sim.gr.add(&leader,1);
	group.switch_offline();
	for (Body* b : std::vector<Body*>{&group,&leader})
	{
		CHECK(b->m_tGraphID==graph);
		// Outside a session stock graph.change snaps to the game vertex's level node.
		const u32 expected=across && !mgr().active()?1:node;
		CHECK(b->m_tNodeID==expected);
		CHECK(b->m_fDistance==expected*2);
		CHECK(b->o_Position.node==node);
	}
	CHECK(sim.gr.m_objects[graph].entries.rows[10]==&group);
	CHECK(sim.sch.rows[10]==&group && sim.gr.local.rows[10]==&group);
	if (mgr().active())
	{
		CHECK(!sim.sch.rows.count(7) && !sim.gr.local.rows.count(7));
		for (auto& point:sim.gr.m_objects) CHECK(!point.entries.rows.count(7));
	}
}
void authority()
{
	CSE_ALifeOnlineOfflineGroup group;
	CSE_ALifeMonsterAbstract leader;
	group.ID=10;
	group.m_members[7]=&leader;
	sim.db.rows={{7,&leader},{10,&group}};
	sim.gr.local.rows[10]=&group;
	{
		sc::SwitchScope attempt(&leader,false);
		if (mgr().active()) CHECK(sc::pending(&leader) && !sc::pending(&leader)->ready);
	}
	if (!mgr().active()) { CHECK(sc::g_pending.empty()); return; }
	auto* p=sc::pending(&leader);
	CHECK(p && p->ready && p->mirror==coop::is_mirror());
	if (!p) return;
	p->retries=sc::kMemberRetries;
	sc::frame();
	CHECK(sc::g_pending.empty());
	CHECK(group.m_bOnline==coop::is_mirror());
	CHECK(leader.m_bOnline==coop::is_mirror());
	CHECK(coop::entities::offline==int(!coop::is_mirror()));
	CHECK(sc::g_mirror_spent.count(7)==int(coop::is_mirror()));
	sc::frame();
	CHECK(coop::entities::offline==int(!coop::is_mirror()));
}
bool spawn_body(CObject* object, CSE_Abstract* entity)
{
	sc::BodySpawn scope;
	return scope.run(object,entity);
}
void mass()
{
	using Clock=std::chrono::steady_clock;
	CSE_Abstract record;
	std::vector<CAI_Stalker> actors(96);
	CGameObject other;
	auto start=Clock::now();
	for (int i=0;i<4096;++i) CHECK(spawn_body(&actors[i%actors.size()],&record));
	auto bulk=Clock::now();
	for (size_t i=0;i<actors.size();++i)
		actors[i].binder=[&,i] {
			if (i+1<actors.size()) { CHECK(spawn_body(&actors[i+1],&record)); return; }
			auto lookup=[&] {
				xrCriticalSection::acquisitions=0;
				auto begin=Clock::now();
				for (int n=0;n<8192;++n)
				{
					CHECK(sc::spawn_diagnostics::owner(&other)==0);
					CHECK(bool(sc::spawn_diagnostics::owner(&actors[n%actors.size()]))==mgr().active());
				}
				printf("lookup_us=%lld ",std::chrono::duration_cast<std::chrono::microseconds>(Clock::now()-begin).count());
				CHECK(xrCriticalSection::acquisitions==(mgr().active()?16384:0));
			};
			lookup();
			std::thread worker(lookup);
			worker.join();
		};
	CHECK(spawn_body(&actors.front(),&record));
	for (auto& actor:actors) CHECK(!sc::spawn_diagnostics::owner(&actor));
	printf("bulk_us=%lld nested_us=%lld\n",std::chrono::duration_cast<std::chrono::microseconds>(bulk-start).count(),
	    std::chrono::duration_cast<std::chrono::microseconds>(Clock::now()-bulk).count());
}
void spawn(bool assertion, bool reject)
{
	CountedStalker npc, nested;
	CSE_Abstract record;
	level.Objects.registered=&npc;
	auto send=[&](bool direct, bool deferred)
	{
		level.Objects.writer=direct?nullptr:&npc;
		level.control=direct?&npc:nullptr;
		level.Objects.chunks=0;
		level.client=direct;
		npc.writes=level.sends=0;
		bool threw=false;
		try { level.ClientSend(); } catch (const Crash&) { threw=true; }
		CHECK(threw==(npc.NET.empty() && !deferred));
		CHECK(npc.writes==int(!deferred));
		CHECK(level.sends==int(!deferred && !npc.NET.empty()));
		CHECK(stats.TEST3.depth==0);
		if (!direct) CHECK(level.Objects.chunks==int(!deferred));
	};
	if (assertion)
	{
		for (bool direct : {true,false})
		{
			logs.clear();
			for (int i=0;i<12;++i) send(direct,false);
			CHECK(logs.size()==12 && logged("spawn_tid=0") && thread_field() && logged("pid=13"));
			mirrors();
			CHECK(logged(direct?"source=control":"source=objects"));
		}
		return;
	}
	nested.binder=[&] {
		// Request a save from a binder. Its send boundary can re-enter both export routes.
		bool entered=false;
		level.on_send=[&] {
			if (entered) return;
			entered=true;
			send(true,mgr().active());
			send(false,mgr().active());
			std::thread worker([&] { send(false,mgr().active()); send(true,mgr().active()); });
			worker.join();
		};
		std::vector<u8> engine, script;
		CHECK(coop::join::world_save("nested",engine,script));
		level.on_send={};
		CHECK(entered);
	};
	auto both=[&](bool deferred) { send(true,deferred); send(false,deferred); };
	auto worker=[&](bool deferred) { std::thread thread(both,deferred); thread.join(); };
	int destroyed=0;
	npc.success=!reject;
	npc.destroy=[&] {
		++destroyed;
		CHECK(level.Objects.registered==&npc);
		both(mgr().active());
		worker(mgr().active());
		npc.NET.emplace_back();
		both(mgr().active());
		worker(mgr().active());
	};
	npc.binder=[&] {
		CHECK(spawn_body(&nested,&record));
		if (reject) return;
		send(false,mgr().active());
		npc.NET.emplace_back();
		both(false);
		worker(mgr().active());
	};
	level.Objects.next=&npc;
	level.g_sv_Spawn(&record);
	CHECK(destroyed==int(reject));
	CHECK(!sc::spawn_diagnostics::owner(&npc));
	if (reject) CHECK(level.Objects.registered==nullptr);
	level.Objects.registered=&npc;
	both(false);
	worker(false);
	npc.NET.clear();
	send(false,false);
}
void selection(bool sender)
{
	CSE_ALifeTraderAbstract trader;
	if (sender)
	{
		NET_Packet p;
		Body record;
		record.trader=&trader;
		sim.db.rows[record.ID]=&record;
		level.on_send=[&] {
			if (coop::debug::enabled && current->answers.decides_world)
				CHECK(logged("source=world_save") && logged("profile=guard") && logged("id=7") && thread_field());
			else CHECK(logs.empty());
			trader.STATE_Write(p);
		};
		std::vector<u8> engine,script;
		CHECK(coop::join::world_save("join",engine,script));
		CHECK(p.strings==std::vector<shared_str>({"","guard"}));
		CHECK(loads==0 && Random.calls==0);
		CGameObject level_body;
		logs.clear();
		spawn_body(&level_body,trader.base());
		if (coop::debug::enabled && mgr().active())
			CHECK(logged("source=spawn_body") && logged("pid=13") && thread_field() && logged("mode="));
		else CHECK(logs.empty());
		if (!coop::debug::enabled) CHECK(Registry::scans==0 && CSE_Abstract::probes==0);
		return;
	}
	busy=true;
	const int soft=soft_fails;
	CHECK(init_crashes(trader));
	CHECK(soft_fails==soft+1 && loads==2 && Random.calls==0);
	CHECK(candidate_loads==5 && registry_stub.probes==1);
	if (mgr().active())
		for (auto key : {"source=Init","class=guard","reason=no_candidates","no_random=1","class_miss=1",
		    "rank=1","reputation=1","busy=1","defaults=0"," tid=1 ","pid=13","mode="}) CHECK(logged(key) && !last_empty(key).empty());
	else CHECK(logs.empty());
	logs.clear();
	game_id=2;
	CHECK(init_crashes(trader));
	CHECK(soft_fails==soft+1 && loads==3 && Random.calls==0);
	CHECK(candidate_loads==5 && registry_stub.probes==1);
	if (mgr().active()) CHECK(!last_empty("source=Init id=7 profile=guard class=<not_loaded> reason=game_type").empty());
	else CHECK(logs.empty());
	game_id=eGameIDSingle;
	logs.clear();
	fallback=true;
	CCharacterInfo info;
	info.Init(&trader);
	sc::frame();
	CHECK(info.m_SpecificCharacterId=="2" && loads==5 && Random.calls==1);
	CHECK(trader.m_DefaultCharacters==std::vector<shared_str>{"2"});
	CHECK(trader.m_CheckedCharacters.empty());
	if (mgr().active()) CHECK(logged("reason=fallback") && logged("defaults=1") && logged("rank=1"));
	else CHECK(logs.empty());
	logs.clear();
	trader.m_SpecificCharacter.clear();
	busy=false;
	info.Init(&trader);
	sc::frame();
	CHECK(info.m_SpecificCharacterId=="4" && loads==7 && Random.calls==2);
	CHECK(candidate_loads==15 && registry_stub.probes==3);
	CHECK(trader.m_CheckedCharacters==std::vector<shared_str>{"4"});
	CHECK(trader.m_DefaultCharacters==std::vector<shared_str>{"2"});
	if (mgr().active()) CHECK(logged("reason=candidates") && logged("candidates=1") && logged("busy=0"));
	else CHECK(logs.empty());
	coop::debug::configure(false);
	trader.m_SpecificCharacter.clear();
	logs.clear();
	busy=true;
	fallback=false;
	const int locks=xrCriticalSection::acquisitions;
	CHECK(init_crashes(trader)); // the debug is off: the crash says nothing of profiles
	CHECK(xrCriticalSection::acquisitions==locks);
	CHECK(loads==9 && Random.calls==2 && logs.empty());
	CHECK(candidate_loads==20 && registry_stub.probes==4);
	coop::debug::configure(true);
	NET_Packet packet;
	packet.strings={"","watchman"};
	const int soft_read=soft_fails;
	trader.STATE_Read(packet,0);
	CHECK(packet.next_string==2 && candidate_loads==25 && registry_stub.probes==5 && loads==10 && Random.calls==2);
	CHECK(trader.m_SpecificCharacter.empty() && soft_fails==soft_read+1 && logs.empty());
	sc::frame();
	if (mgr().active()) CHECK(logged("source=STATE_Read") && logged("profile=watchman") && logged("class=guard")
		&& logged("reason=no_candidates") && logged("id=7") && logged("busy=1"));
	else CHECK(logs.empty());
	logs.clear();
	game_id=2;
	trader.m_DefaultCharacters={"old"};
	trader.m_CheckedCharacters={"previous"};
	packet.next_string=0;
	trader.STATE_Read(packet,0);
	sc::frame();
	CHECK(trader.m_DefaultCharacters==std::vector<shared_str>{"old"});
	CHECK(trader.m_CheckedCharacters==std::vector<shared_str>{"previous"});
	if (mgr().active()) CHECK(logged("source=STATE_Read") && logged("reason=game_type")
		&& logged("class=<not_loaded>") && logged("candidates=0") && logged("defaults=0"));
	else CHECK(logs.empty());
	logs.clear();
	game_id=eGameIDSingle;
	packet.strings={"cached","watchman"};
	packet.next_string=0;
	trader.STATE_Read(packet,0);
	CHECK(trader.m_SpecificCharacter=="cached" && loads==10 && candidate_loads==25 && Random.calls==2);
	CHECK(logs.empty());
}
void budget()
{
	CSE_ALifeTraderAbstract trader;
	CAI_Stalker npc;
	CSE_ALifeOnlineOfflineGroup group;
	CSE_ALifeMonsterAbstract member;
	group.ID=10;
	group.m_members[7]=&member;
	sim.db.rows[10]=&group;
	if (!mgr().active()) { spawn_body(&npc,trader.base()); CHECK(logs.empty()); return; }
	for (int kind=0;kind<5;++kind)
	{
		auto one=[&] {
			if (kind==0) sc::check_profile(trader.base());
			if (kind==1) { sim.sch.rows[7]=&member; CHECK(sc::restore_member(&member)); CHECK(sim.sch.rows.empty()); }
			if (kind==2) CHECK(sc::export_pending(&npc));
			if (kind==3) { busy=true; fallback=false; read_npc(trader); }
			if (kind==4)
			{
				busy=true;
				fallback=true;
				trader.m_SpecificCharacter.clear();
				CCharacterInfo info;
				info.Init(&trader);
			}
		};
		npc.binder=[&] {
			sc::reset();
			logs.clear();
			for (int i=0;i<100;++i) one();
			sc::frame();
			CHECK(logs.size()==21 && logged("#100") && logged("suppressed="));
			sc::reset();
			logs.clear();
			one();
			sc::frame();
			CHECK(logs.size()==1 && logged("#1 "));
		};
		spawn_body(&npc,trader.base());
	}
}
// The tail of a world save as client_load_world reads it: the server's debug after the two parts, and nothing after it.
bool saved_state(const std::vector<u8>& blob, coop::debug::StateMsg& out)
{
	coop::Reader r(blob.data(),blob.size());
	r.u16();
	const u32 online=r.u32();
	for (u32 i=0;i<online && r.ok();++i) r.u16();
	r.skip(r.u32());
	r.skip(r.u32());
	return coop::debug::read_state(r,out) && r.remaining()==0;
}
size_t tail_size(const std::vector<u8>& blob)
{
	coop::debug::StateMsg state;
	CHECK(saved_state(blob,state));
	coop::Writer w;
	coop::debug::write_state(w,state);
	return w.size();
}
// A world save carries the server's debug. A loading player's machine and map server run their log diagnostics on it before the load
// reads the first object (no message comes meanwhile: a fresh save drops the join queue); the game's view of the debug (on, flags,
// anyone_has), the actor's flags and the callback change only at a DebugState, as they do with no state in the save.
void first_load()
{
	using namespace coop;
	const std::string name=current->name;
	const bool writer=mgr().active() && current->answers.decides_world;
	const bool receiver=mgr().active() && !current->answers.decides_world;
	constexpr PeerId peer=3;
	constexpr u8 bits=debug::kFlagGod | debug::kFlagInvisible;
	const std::vector<debug::FlagRow> rows={{peer,bits}};
	// The saves each mode writes or loads: a guest's join and the group's load; a server's players, its map servers.
	std::vector<int> routes={0,1,2};
	if (name=="coop_host" || name=="coop_client") routes={0,2};
	else if (name=="map_server") routes={1};
	else if (name=="server_client") routes={0};
	auto game_view=[&](bool on, u8 flags, int at) {
		const bool same=debug::on()==on && debug::flags(peer)==flags && debug::anyone_has(debug::kFlagInvisible)==bool(flags & debug::kFlagInvisible);
		if (!same) printf("game view at %d: on=%d flags=%u, expected on=%d flags=%u\n",at,int(debug::on()),unsigned(debug::flags(peer)),int(on),unsigned(flags));
		CHECK(same);
	};
	for (bool value:{false,true})
		for (int route:routes)
		{
			const u32 serial=value?3:2;
			debug::reset();
			if (writer)
			{
				debug::g_server.switch_on(debug::Source::LaunchKey);
				if (value) CHECK(debug::g_server.set_flags(peer,bits)==debug::ServerState::FlagsResult::Changed);
				else debug::g_server.switch_off();
			}
			else if (receiver) debug::deliver(value,serial,rows); // what its world server sent before: the same state goes with the save
			std::vector<u8> blob=join::snapshot(route);
			debug::StateMsg saved;
			CHECK(saved_state(blob,saved));
			CHECK(saved.on==(value && mgr().active()) && saved.flags_of(peer)==(value && mgr().active() ? bits:0));
			CHECK(saved.rows.size()==size_t(value && mgr().active()));
			if (writer)
			{
				CHECK(saved.serial==debug::g_server.serial());
				// A change while he loads: its DebugState waits in his join queue, which a fresh save for him drops; that save has it.
				if (value) debug::g_server.set_flags(peer,debug::kFlagAmmo);
				else debug::g_server.switch_on(debug::Source::Console);
				CHECK(saved_state(join::snapshot(route),saved));
				CHECK(saved.serial==debug::g_server.serial() && saved.on && saved.flags_of(peer)==(value?debug::kFlagAmmo:0));
			}
			if (!receiver) continue;
			CHECK(saved.serial==serial);
			// What comes after the load: its join's DebugState (the same serial), a change queued meanwhile (newer), an older one, a
			// DebugState that came before the save (a group's load: a change the host sent after this machine's reset), or none: the
			// join ends first (a stop, a SessionReset) and the next session starts with nothing of this save.
			enum Next { Same, Newer, Older, Before, Dropped };
			for (Next next:{Same,Newer,Older,Before,Dropped})
				for (bool group:{false,true})
				{
					if (group)
					{
						// A group's load: the old world had the state on this machine; its reset keeps the actor's flags only.
						debug::reset();
						debug::deliver(value,serial,rows);
						game_view(value,value?bits:0,__LINE__);
						debug::keep_own_flags_through_next_reset();
					}
					debug::reset(); // the join's reset (SessionReset, a group's load) or a fresh map server: nothing heard of this world
					game_view(false,0,__LINE__);
					if (next==Before) debug::deliver(!value,serial+1);
					const bool before_on=next==Before && !value;
					const int applied=debug::applies, notified=debug::callbacks, stops=mgr().stops, soft=soft_fails;
					int starts=0;
					join::commands.start=[&] {
						++starts;
						game_view(before_on,0,__LINE__);
						CHECK(debug::diagnostics_on()==(next==Before ? before_on : value));
						CHECK(applied==debug::applies && notified==debug::callbacks);
						busy=true;
						CSE_ALifeTraderAbstract trader;
						logs.clear();
						read_npc(trader,"watchman");
						CHECK(soft_fails==soft+1 && logs.empty());
						CHECK(init_crashes(trader));
						const bool diagnosed=next==Before ? before_on : value;
						CHECK(logged("source=STATE_Read")==diagnosed && logged("reason=no_candidates")==diagnosed);
						CHECK(!last_empty("source=Init id=7 profile=watchman").empty()==diagnosed);
						CHECK(Random.calls==0);
					};
					mgr().set_phase(Phase::ReceivingWorld);
					join::client_load_world(blob);
					CHECK(starts==1 && mgr().stops==stops);
					const int base_applies=debug::applies, base_callbacks=debug::callbacks;
					if (next==Same)
					{
						debug::deliver(value,serial,rows);
						game_view(value,value?bits:0,__LINE__);
						CHECK(debug::applies==base_applies+1 && debug::callbacks==base_callbacks+1);
						debug::deliver(value,serial,rows); // the same DebugState again: one action
					}
					else if (next==Newer)
					{
						debug::deliver(!value,serial+1);
						game_view(!value,0,__LINE__);
						CHECK(debug::applies==base_applies+1 && debug::diagnostics_on()==!value);
						debug::deliver(!value,serial+1); // the join's own DebugState after the queued one
					}
					else if (next==Older)
					{
						debug::deliver(!value,serial-1); // taken as with no state in the save: the first after a reset
						game_view(!value,0,__LINE__);
						CHECK(debug::applies==base_applies+1 && debug::diagnostics_on()==value && debug::g_world_save.any);
						debug::deliver(value,serial,rows);
						game_view(value,value?bits:0,__LINE__);
						CHECK(debug::applies==base_applies+2);
					}
					else if (next==Dropped)
					{
						debug::reset();
						game_view(false,0,__LINE__);
						CHECK(!debug::diagnostics_on());
						sc::reset();
						continue;
					}
					else
					{
						CHECK(!debug::g_world_save.any && debug::diagnostics_on()==before_on);
						debug::deliver(value,serial,rows); // older than the one it has: dropped
						game_view(before_on,0,__LINE__);
					}
					const int applies_after=debug::applies, callbacks_after=debug::callbacks;
					CHECK(!debug::g_world_save.any && debug::diagnostics_on()==debug::on());
					debug::deliver(value,serial,rows);
					CHECK(debug::applies==applies_after && debug::callbacks==callbacks_after);
					sc::reset();
				}
			// A save whose tail does not read, or that has more after it, is no world: nothing is cached or loads.
			const size_t tail=tail_size(blob);
			int starts=0;
			join::commands.start=[&] { ++starts; };
			const int stops=mgr().stops;
			std::vector<u8> bad=blob;
			bad[bad.size()-tail]=2;
			join::client_load_world(bad);
			bad=blob;
			bad.pop_back();
			join::client_load_world(bad);
			bad.assign(blob.begin(),blob.end()-tail);
			join::client_load_world(bad);
			bad=blob;
			bad.push_back(0);
			join::client_load_world(bad);
			CHECK(starts==0 && mgr().stops==stops+4);
		}
}
// A player's machine still in a car when the group's save comes: the save waits for the detach (on_blob_complete), then loads
// (client_seat_holds) with the same first-load rule.
void seated_load()
{
	using namespace coop;
	const bool receiver=mgr().active() && !current->answers.decides_world;
	for (bool value:{false,true})
	{
		debug::reset();
		if (receiver) debug::deliver(value,5,{{3,debug::kFlagGod}});
		std::vector<u8> save=join::snapshot(2);
		debug::reset();
		int starts=0;
		join::commands.start=[&] {
			++starts;
			CHECK(!debug::on() && debug::flags(3)==0);
			CHECK(debug::diagnostics_on()==value);
			busy=true;
			CSE_ALifeTraderAbstract trader;
			logs.clear();
			CHECK(init_crashes(trader));
			CHECK(!last_empty("source=Init").empty()==value);
		};
		join::g_join.load_issued=false;
		mgr().set_phase(Phase::ReceivingWorld);
		join::g_load.screen.stage=transition::Load::Waiting;
		vehicles::seated=true;
		mgr().clock=1000;
		std::vector<u8> data=save;
		join::on_blob_complete(kHostPeer,0,join::BlobPreparedSave,data);
		CHECK(starts==0 && join::g_load.seated_save.empty()==!receiver);
		mgr().clock=1500;
		join::client_seat_holds(mgr().now_ms());
		CHECK(starts==0);
		vehicles::seated=false;
		join::client_seat_holds(mgr().now_ms());
		CHECK(starts==int(receiver) && join::g_load.seated_save.empty());
		if (receiver)
		{
			debug::deliver(value,5,{{3,debug::kFlagGod}});
			CHECK(debug::on()==value && debug::flags(3)==(value?debug::kFlagGod:0) && debug::diagnostics_on()==value);
		}
		join::g_load.screen.stage=transition::Load::None;
		mgr().clock=42;
		sc::reset();
	}
}
void thresholds()
{
	for (bool rank:{true,false})
		for (int delta:{9,10,11,-9,-10,-11})
		{
			rank_delta=rank?delta:11;
			reputation_delta=rank?11:delta;
			CSE_ALifeTraderAbstract trader;
			fallback=true;
			const int rolls=Random.calls;
			CCharacterInfo info;
			info.Init(&trader);
			std::vector<shared_str> expected;
			if (std::abs(delta)==9) expected.push_back(rank?"2":"3");
			expected.push_back("4");
			CHECK(trader.m_CheckedCharacters==expected);
			CHECK(trader.m_DefaultCharacters==std::vector<shared_str>{"2"});
			CHECK(info.m_SpecificCharacterId==expected.front() && Random.calls==rolls+1);
		}
}
void profile_cost(bool measure)
{
	for (bool empty_first:{false,true})
	{
		sc::reset();
		logs.clear();
		CSE_ALifeTraderAbstract trader;
		trader.m_DefaultCharacters.reserve(5);
		trader.m_CheckedCharacters.reserve(5);
		NET_Packet packet;
		packet.strings={"","guard"};
		// An empty profile comes from a load's STATE_Read (an Init of one crashes), a found one from Init.
		auto run=[&](bool empty,int count)
		{
			busy=empty;
			fallback=!empty;
			size_t cost=0;
			for (int i=0;i<count;++i)
			{
				trader.m_SpecificCharacter.clear();
				packet.next_string=0;
				CCharacterInfo info;
				const size_t before=allocations;
				if (empty) trader.STATE_Read(packet,0);
				else info.Init(&trader);
				cost+=allocations-before;
				CHECK(trader.m_SpecificCharacter.empty()==empty);
			}
			if (measure)
			{
				printf("empty=%d count=%d allocations=%zu logs=%zu\n",int(empty),count,cost,logs.size());
				CHECK(cost==0 && logs.empty());
			}
		};
		run(empty_first,measure?100:20);
		run(!empty_first,measure?100:1);
		sc::frame();
		if (!mgr().active()) { CHECK(logs.empty()); continue; }
		CHECK(logs.size()==(measure?42:21));
		for (auto reason:{"reason=candidates","reason=no_candidates"})
		{
			auto has=[&](const char* number) {
				return std::any_of(logs.begin(),logs.end(),[&](const auto& line) {
					return line.find(reason)!=std::string::npos && line.find(number)!=std::string::npos;
				});
			};
			CHECK(has("#1 suppressed=0 "));
			if (measure) CHECK(has("#100 suppressed=79 "));
		}
		logs.clear();
		sc::frame();
		CHECK(logs.empty());
	}
}
// The crash after a long load, which runs no frame: the empty selection #`crash_at` is the Init whose R_ASSERT crashes, of an NPC
// (id 4242) other than the ones read before it (id 100). The line budget may have let it out of the store; the crash prints it anyway.
// After `ok` found profiles, the store of selection lines is full: it says how many it overwrote and keeps the newest.
void crash_after(u64 crash_at, int ok)
{
	CSE_ALifeTraderAbstract read, crashing;
	read.base()->ID=100;
	crashing.base()->ID=4242;
	crashing.m_sCharacterProfile="sniper";
	busy=false;
	fallback=true;
	for (int i=0;i<ok;++i)
	{
		read.m_SpecificCharacter.clear();
		CCharacterInfo info;
		info.Init(&read);
	}
	busy=true;
	fallback=false;
	for (u64 i=1;i<crash_at;++i) read_npc(read);
	CHECK(logs.empty());
	const int soft=soft_fails;
	CHECK(init_crashes(crashing));
	CHECK(soft_fails==soft+1);
	if (!mgr().active()) { CHECK(logs.empty()); return; }
	const std::string number="#"+std::to_string(crash_at)+" ";
	const std::string last=last_empty((number+"suppressed=").c_str());
	CHECK(last.find(" id=4242 ")!=std::string::npos && last.find("source=Init")!=std::string::npos);
	CHECK(last.find("profile=sniper")!=std::string::npos && last.find("reason=no_candidates")!=std::string::npos);
	CHECK(last.find(" busy=1 ")!=std::string::npos && last.find(" tid="+std::to_string(GetCurrentThreadId())+" ")!=std::string::npos);
	const bool kept=coop::lua_errors::line_allowed(crash_at,sc::kDiagnosticBurst); // the budget's own say on the store
	u64 allowed=u64(kept);
	for (u64 n=1;n<crash_at;++n) allowed+=coop::lua_errors::line_allowed(n,sc::kDiagnosticBurst);
	for (int n=1;n<=ok;++n) allowed+=coop::lua_errors::line_allowed(u64(n),sc::kDiagnosticBurst);
	CHECK(logs.size()==std::min<u64>(allowed,64)+u64(allowed>64)+1);
	auto line=[](const std::string& number,const char* reason) {
		return std::count_if(logs.begin(),logs.end(),[&](const std::string& l) {
			return l.rfind("[coop] profile selection #",0)==0 && l.find(number)!=std::string::npos && l.find(reason)!=std::string::npos;
		});
	};
	CHECK(line(number,"id=4242")==int(kept));
	if (ok)
	{
		// 45 lines of each outcome (the first 20 and every hundredth of 2500) and the crash's: 64 kept, the oldest went
		CHECK(logged("26 older line(s) overwritten"));
		CHECK(line("#2500 suppressed=2455 ","source=STATE_Read id=100 profile=guard class=guard reason=no_candidates")==1);
		CHECK(line("#1 suppressed=0 ","reason=candidates")==0);
		CHECK(line("#2500 suppressed=2455 ","reason=candidates")==1);
	}
	logs.clear();
	sc::frame();
	CHECK(logs.empty());
}
// A reset says what waits in the store (a level's end: no frame since the last lines) and keeps nothing of the old session: neither
// the store, nor the budgets, nor a thread's last empty selection.
void ring_reset()
{
	CSE_ALifeTraderAbstract trader;
	busy=true;
	fallback=false;
	for (int i=0;i<3;++i) read_npc(trader);
	CHECK(logs.empty());
	sc::reset();
	if (mgr().active()) CHECK(logs.size()==3 && logged("#3 suppressed=0 ") && logged("source=STATE_Read"));
	else CHECK(logs.empty());
	logs.clear();
	sc::frame();
	CHECK(logs.empty());
	trader.base()->ID=55;
	CHECK(init_crashes(trader)); // the first of the new session, and its own cell
	if (mgr().active()) CHECK(logs.size()==2 && !last_empty("#1 suppressed=0 ").empty() && !last_empty(" id=55 ").empty());
	else CHECK(logs.empty());
	logs.clear();
	sc::reset();
	logs.clear();
	coop::on_crash(); // a crash in the next session, before any selection: nothing of the old one
	CHECK(logs.empty());
}
// Another thread selects while the game thread flushes and resets: every line is whole, says its own thread, and none stays behind.
void ring_race()
{
	std::atomic<bool> stop{false};
	std::atomic<int> made{0};
	std::thread worker([&] {
		CSE_ALifeTraderAbstract trader;
		trader.base()->ID=77;
		while (!stop.load())
		{
			trader.m_SpecificCharacter.clear();
			coop::spawn_commit::spawn_diagnostics::resolve_profile(trader,"STATE_Read");
			++made;
		}
	});
	for (int i=0;i<200 || made.load()<5000;++i)
	{
		sc::frame();
		if (i%10==0) sc::reset();
	}
	stop.store(true);
	worker.join();
	sc::reset();
	CHECK(made.load()>0);
	for (const auto& line:logs)
		if (line.rfind("[coop] profile selection #",0)==0)
			CHECK(line.find(" id=77 profile=guard ")!=std::string::npos && line.find(" tid=1 ")==std::string::npos);
	if (!mgr().active()) CHECK(logs.empty());
	logs.clear();
	sc::frame();
	CHECK(logs.empty());
}
// The store cannot help at these numbers. Only the decision made before VERIFY3 can explain the failing Init.
void crash_permission()
{
	CSE_ALifeTraderAbstract trader;
	trader.base()->ID=4242;
	busy=true;
	fallback=false;
	for (int n:{21,2501})
	{
		sc::reset();
		coop::debug::configure(true);
		for (int i=1;i<n;++i) read_npc(trader);
		sc::frame();
		logs.clear();
		at_soft_fail=[] { coop::debug::configure(false); };
		CHECK(init_crashes(trader));
		at_soft_fail=nullptr;
		if (mgr().active())
		{
			const auto number="#"+std::to_string(n)+" ";
			CHECK(logs.size()==1 && last_empty(number.c_str()).find("source=Init id=4242 ")!=std::string::npos);
		}
		else CHECK(logs.empty());
	}
}
// Turning diagnostics back on at the next VERIFY3 cannot make the previous choice current again.
void crash_next()
{
	CSE_ALifeTraderAbstract trader;
	busy=true;
	fallback=false;
	read_npc(trader);
	sc::frame();
	coop::debug::configure(false);
	at_soft_fail=[] { coop::debug::configure(true); };
	CHECK(init_crashes(trader));
	at_soft_fail=nullptr;
	CHECK(logs.empty());
}
// Request a reset as fill_line records the writer. It runs immediately if the store is free, otherwise at unlock.
void crash_reset()
{
	CSE_ALifeTraderAbstract trader;
	busy=true;
	fallback=false;
	if (mgr().active()) at_thread_id=[] {
		bool available=false;
		std::thread probe([&] {
			xrCriticalSectionTryGuard guard(sc::spawn_diagnostics::lock);
			available=guard.owns_lock();
		});
		probe.join();
		if (available) sc::reset();
		else xrCriticalSection::after_unlock=[] { sc::reset(); };
	};
	at_soft_fail=[] {
		if (mgr().active()) CHECK(logs.size()==1 && logged("source=Init"));
		else CHECK(logs.empty());
		logs.clear();
	};
	CHECK(init_crashes(trader));
	at_soft_fail=nullptr;
	CHECK(!at_thread_id && !xrCriticalSection::after_unlock);
	CHECK(logs.empty());
}
// A second handler can enter while Msg prints the first batch. Its two new lines must not overwrite the first batch.
void crash_output()
{
	CSE_ALifeTraderAbstract trader;
	busy=true;
	fallback=false;
	read_npc(trader,"first");
	trader.base()->ID=4242;
	bool entered=false;
	at_soft_fail=[&] {
		at_message=[&] {
			if (entered) return;
			entered=true;
			std::thread other([] {
				{
					xrCriticalSectionTryGuard probe(sc::spawn_diagnostics::lock);
					CHECK(probe.owns_lock());
					if (!probe.owns_lock()) return;
				}
				CSE_ALifeTraderAbstract second;
				read_npc(second,"other");
				read_npc(second,"other");
				coop::on_crash();
			});
			other.join();
		};
	};
	CHECK(init_crashes(trader));
	at_soft_fail=nullptr;
	at_message=nullptr;
	CHECK(entered==mgr().active());
	if (mgr().active()) CHECK(logged("[coop] profile selection #2 suppressed=0 ") && logged("source=Init id=4242 "));
	else CHECK(logs.empty());
}
// The crash comes while another thread holds the store's lock (taken between the empty selection and its R_ASSERT): the store stays
// unlogged, the crashing thread's last empty selection is still said.
void held_lock()
{
	CSE_ALifeTraderAbstract trader;
	trader.base()->ID=4242;
	busy=true;
	fallback=false;
	std::mutex m;
	std::condition_variable cv;
	bool held=false, release=false;
	std::thread holder;
	at_soft_fail=[&] {
		holder=std::thread([&] {
			sc::spawn_diagnostics::lock.lock();
			{ std::lock_guard<std::mutex> g(m); held=true; }
			cv.notify_all();
			std::unique_lock<std::mutex> g(m);
			cv.wait(g,[&] { return release; });
			sc::spawn_diagnostics::lock.unlock();
		});
		std::unique_lock<std::mutex> g(m);
		cv.wait(g,[&] { return held; });
	};
	CHECK(init_crashes(trader));
	at_soft_fail=nullptr;
	if (mgr().active())
	{
		CHECK(logs.size()==2 && logged("the waiting lines stay unlogged, another thread holds their lock"));
		CHECK(!last_empty("#1 suppressed=0 ").empty() && !last_empty(" id=4242 ").empty() && !last_empty("source=Init").empty());
	}
	else CHECK(logs.empty());
	{ std::lock_guard<std::mutex> g(m); release=true; }
	cv.notify_all();
	if (holder.joinable()) holder.join();
	logs.clear();
	sc::frame(); // the lines the crash could not take are still there
	if (mgr().active()) CHECK(logs.size()==1 && logged("[coop] profile selection #1 ") && logged(" id=4242 "));
	else CHECK(logs.empty());
}
void index_cost()
{
	for (size_t count:{16,256,4096})
	{
		std::vector<CObject> pool(count+1);
		auto& index=sc::spawn_diagnostics::bodies;
		for (size_t i=0;i<count;++i) index.open(&pool[i],7);
		sc::spawn_diagnostics::spawning.store(true);
		size_t worst=0, limit=2;
		for (size_t n=count;n;n>>=1) limit+=2;
		for (size_t i=1;i<=count;++i)
		{
			comparisons=0;
			CHECK(sc::spawn_diagnostics::owner(&pool[i])==(i<count?7:0));
			worst=std::max(worst,comparisons);
		}
		printf("depth=%zu worst=%zu limit=%zu\n",count,worst,limit);
		CHECK(worst>0 && worst<=limit);
		for (size_t i=0;i<count;++i) index.close(&pool[i]);
		sc::spawn_diagnostics::spawning.store(false);
	}
}
void reused()
{
	CSE_ALifeTraderAbstract trader;
	trader.m_CheckedCharacters={"previous"};
	trader.m_DefaultCharacters={"old"};
	game_id=2;
	CHECK(init_crashes(trader));
	CGameObject object;
	spawn_body(&object,trader.base());
	sc::frame();
	if (mgr().active()) CHECK(logged("source=spawn_body") && !logged("candidates=1") && !logged("defaults=1"));
	else CHECK(logs.empty());
}
int main(int argc,char** argv)
{
	if (argc!=3) return 2;
	current=&t::mode_case(argv[1]);
	CHECK(std::string(current->name)==argv[1]);
	const std::string test=argv[2];
	CHECK(Device.Statistic!=nullptr);
	coop::debug::configure(true);
	GetCurrentThreadId();
	coop::join::g_mirror_generation=coop::is_mirror() || current->has_level_side ? 1:0;
	if (test=="first_load") first_load();
	else if (test=="thresholds") thresholds();
	else if (test=="independent" || test=="allocations") profile_cost(test=="allocations");
	else if (test=="index") index_cost();
	else if (test=="overflow") crash_after(2501,2500);
	else if (test=="cause") { crash_after(21,0); sc::reset(); logs.clear(); crash_after(2501,0); }
	else if (test=="ring_reset") ring_reset();
	else if (test=="ring_race") ring_race();
	else if (test=="crash_permission") crash_permission();
	else if (test=="crash_next") crash_next();
	else if (test=="crash_reset") crash_reset();
	else if (test=="crash_output") crash_output();
	else if (test=="held_lock") held_lock();
	else if (test=="seated_load") seated_load();
	else if (test=="reused") reused();
	else if (test=="disconnect") disconnect();
	else if (test=="spawn" || test=="assertion" || test=="reject") spawn(test=="assertion",test=="reject");
	else if (test=="within" || test=="across") location(test=="across");
	else if (test=="session") session();
	else if (test=="authority") authority();
	else if (test=="mass") mass();
	else if (test=="quiet") { coop::debug::configure(false); selection(true); }
	else if (test=="selection" || test=="sender") selection(test=="sender");
	else if (test=="budget") budget();
	else if (test=="mixed" || test=="scheduler" || test=="graph") mixed(test);
	else return 2;
	if (errors) for (size_t i=0;i<logs.size() && i<(getenv("SPAWN_LOGS")?logs.size():3);++i) puts(logs[i].c_str());
	return errors?1:0;
}
