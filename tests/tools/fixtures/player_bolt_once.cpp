// A bolt that the deciding process makes by script in a player's character, followed end to end through the engine code to
// his machine: the stock script creates of alife_simulator_script.cpp (alife():create into an online parent, alife():register
// of a temporary object), the relay they hand their entity to (coop_events.cpp relayed_spawn and host_relay_local_spawn,
// xrCoop/coop_spawn.h relays_as_local), the wire (xrCoop/coop_wire.h) and his machine's apply of the EntityLocal
// (coop_events.cpp client_on_entity_local with the id swap of coop_join.h to_local). Two machines in one exe over stubs of the
// stock ALife and xrServer: the decider (the co-op host, or the map server of his map; the world server for a character it has
// no game object of) and his machine. CSE_ALifeItemBolt::can_save is false: CALifeSimulatorBase::create leaves a bolt out of
// the registry, CALifeSimulatorBase::spawn_item registers whatever it makes.
// Arguments: <coop|server> <scenario> <times each message arrives> <section>... (the items the scenario's script creates, in
// order). Scenarios: player (into his online character), register (alife():create(..., false) + alife():register into him),
// before_world (into his character while the decider has no game object of it: offline at the co-op host, at a map server for
// the world server), own (into the decider's own actor), npc (into an NPC). Exit 0 when his machine ends with the bolts the
// scenario gives him exactly once and the rest of the items took the registry's way; else stderr says what each machine did.
#include "coop_wire.h"

#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <map>
#include <set>
#include <string>
#include <vector>

using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using LPCSTR = const char*;
using string256 = char[256];
constexpr bool FALSE = false;
constexpr bool TRUE = true;
constexpr u16 M_SPAWN = 1;
constexpr u16 GE_DESTROY = 8;
#define VERIFY(value) do { if (!(value)) std::abort(); } while (0)
void Msg(const char*, ...) {}
namespace ALife { using _OBJECT_ID = u16; }
namespace GameGraph { using _GRAPH_ID = u16; }
struct Fvector { float x = 0, y = 0, z = 0; };
struct shared_str
{
	std::string v;
	shared_str(const char* s = "") : v(s) {}
	const char* c_str() const { return v.c_str(); }
};
int xr_strcmp(const shared_str& a, const char* b) { return std::strcmp(a.c_str(), b); }
u32 net_flags(bool) { return 1; }

// The stock NET_Packet as these paths use it: a byte buffer, little-endian u16, zero-terminated strings.
struct NET_Packet
{
	struct
	{
		u8 data[16384];
		u32 count = 0;
	} B;
	u32 r_pos = 0;
	void w_begin(u16 type)
	{
		B.count = 0;
		w_u16(type);
	}
	void w_u16(u16 v)
	{
		B.data[B.count++] = u8(v);
		B.data[B.count++] = u8(v >> 8);
	}
	void w_stringZ(LPCSTR s)
	{
		const size_t n = std::strlen(s) + 1;
		std::memcpy(B.data + B.count, s, n);
		B.count += u32(n);
	}
	void w_stringZ(const shared_str& s) { w_stringZ(s.c_str()); }
	u16 r_u16()
	{
		const u16 v = u16(B.data[r_pos] | (B.data[r_pos + 1] << 8));
		r_pos += 2;
		return v;
	}
	void r_begin(u16& type)
	{
		r_pos = 0;
		type = r_u16();
	}
	void r_stringZ_s(char* out)
	{
		std::strcpy(out, reinterpret_cast<const char*>(B.data + r_pos));
		r_pos += u32(std::strlen(out) + 1);
	}
};
struct ClientID { void set(u32) {} };

constexpr u16 kNoId = 65535;
// CSE_Abstract::Spawn_Write / Spawn_Read: M_SPAWN, the section, then the entity's fields (here its id and its holder)
struct CSE_Abstract
{
	virtual ~CSE_Abstract() = default;
	u16 ID = kNoId, ID_Parent = kNoId, ID_Phantom = kNoId;
	u32 RespawnTime = 0;
	shared_str s_name;
	void Spawn_Write(NET_Packet& p, bool)
	{
		p.w_begin(M_SPAWN);
		p.w_stringZ(s_name);
		p.w_u16(ID);
		p.w_u16(ID_Parent);
	}
	void Spawn_Read(NET_Packet& p)
	{
		u16 type;
		p.r_begin(type);
		char section[256];
		p.r_stringZ_s(section);
		s_name = shared_str(section);
		ID = p.r_u16();
		ID_Parent = p.r_u16();
	}
};
struct CSE_ALifeDynamicObject : CSE_Abstract
{
	bool m_bOnline = true;
};
CSE_Abstract* F_entity_Create(LPCSTR section)
{
	auto* e = new CSE_ALifeDynamicObject;
	e->s_name = shared_str(section);
	return e;
}
void F_entity_Destroy(CSE_Abstract* e) { delete e; }
bool saveable(const std::string& section) { return section != "bolt"; }

// One machine of the session: the answers of its process kind (xrCoop/coop_mode.h through decides_here, the manager's session),
// its xrServer entities and its ALife registry.
struct Machine
{
	bool active = true, decides_here = false, holder_online_elsewhere = false;
	u16 my_proxy = kNoId; // a player's machine: his character's id in the decider's numbering (coop_join.h my_proxy)
	std::map<u16, CSE_Abstract*> server;
	std::map<u16, CSE_ALifeDynamicObject*> registry;
	int entity_spawns = 0; // coop_entities host_on_entity_registered (host_records) -> EntitySpawn
	u16 next_id = 900;
};
Machine g_decider, g_his;
Machine* g_here = &g_decider;
// What the decider put on the wire for the other machines (EntityLocal payloads).
std::vector<std::vector<u8>> g_wire;

void register_object(CSE_ALifeDynamicObject* e)
{
	g_here->registry[e->ID] = e;
	if (g_here->active && g_here->decides_here)
		++g_here->entity_spawns;
}

struct Objects
{
	CSE_ALifeDynamicObject* object(u16 id, bool) const
	{
		const auto it = g_here->registry.find(id);
		return it == g_here->registry.end() ? nullptr : it->second;
	}
};
struct Alife
{
	Objects o;
	Objects& objects() { return o; }
};
Alife g_alife;
struct Ai
{
	Alife* get_alife() { return &g_alife; }
	Alife& alife() { return g_alife; }
};
Ai g_ai;
Ai& ai() { return g_ai; }

// xrServer::Process_spawn of a machine: the section, then the entity; the ALife takes what it can save
// (game_sv_Single::OnCreate -> CALifeSimulatorBase::create). The id the packet carries stays (E->ID = PerformIDgen(E->ID)).
CSE_Abstract* process_spawn(NET_Packet& p)
{
	char section[256];
	p.r_stringZ_s(section);
	auto* e = static_cast<CSE_ALifeDynamicObject*>(F_entity_Create(section));
	e->Spawn_Read(p);
	if (e->ID == kNoId)
		e->ID = g_here->next_id++;
	g_here->server[e->ID] = e;
	if (saveable(section))
		register_object(e);
	return e;
}

struct FakeServer
{
	void FreeID(u16, u32) {}
	CSE_Abstract* Process_spawn(NET_Packet& p, ClientID) { return process_spawn(p); }
	CSE_Abstract* ID_to_entity(u16 id) const
	{
		const auto it = g_here->server.find(id);
		return it == g_here->server.end() ? nullptr : it->second;
	}
	bool IsFreeID(u16 id) const { return !g_here->server.count(id) && !g_here->registry.count(id); }
};
FakeServer g_server;
struct FakeLevel
{
	FakeServer* Server = &g_server;
	// CLevel::Send of a M_SPAWN: the local server makes it at once (the stock path of a spawn this machine sends itself)
	void Send(NET_Packet& p, u32)
	{
		u16 type;
		p.r_begin(type);
		if (type == M_SPAWN)
			process_spawn(p);
	}
};
FakeLevel g_level;
FakeLevel& Level() { return g_level; }
void* g_pGameLevel = &g_level;

struct CALifeSimulator
{
	FakeServer& server() { return g_server; }
	// CALifeSimulatorBase::spawn_item: registered whatever its class when `registration` holds; online nowhere yet
	CSE_Abstract* spawn_item(LPCSTR section, const Fvector&, u32, GameGraph::_GRAPH_ID, u16 parent, bool registration = true)
	{
		auto* e = new CSE_ALifeDynamicObject;
		e->s_name = shared_str(section);
		e->ID = g_here->next_id++;
		e->ID_Parent = parent;
		if (registration)
			register_object(e);
		return e;
	}
	void release(CSE_Abstract*, bool) {}
};

struct CGameObject
{
	static void u_EventGen(NET_Packet&, u16, u16) {}
	static void u_EventSend(NET_Packet&) {}
};
struct xrCriticalSection {};
struct xrCriticalSectionGuard
{
	explicit xrCriticalSectionGuard(xrCriticalSection&) {}
};

namespace coop
{
using PeerId = u16;
enum class Msg : u8
{
	EntityLocal = 1
};
struct Manager
{
	bool active() const { return g_here->active; }
};
Manager& mgr()
{
	static Manager m;
	return m;
}
struct Mode
{
	bool decides_here() const { return g_here->decides_here; }
	bool online_elsewhere(u16) const { return g_here->holder_online_elsewhere; }
};
Mode& mode()
{
	static Mode m;
	return m;
}
namespace calls
{
enum class Gate : u8 { Run, Request, Refuse };
enum class Target : u8 { Object, NewResident, NewUnit, NewOfSection };
bool own_spawn(bool, bool own) { return own; }
} // namespace calls
namespace writer
{
enum class WriteOp : u8 { Create, Release, Info };
}
namespace callgate
{
bool is_own(u16) { return true; }
} // namespace callgate
namespace world
{
// coop_world.cpp server_entity (the ALife's, then the xrServer's), is_player_character (section coop_player_avatar)
CSE_Abstract* server_entity(u16 id)
{
	const auto it = g_here->registry.find(id);
	if (it != g_here->registry.end())
		return it->second;
	const auto online = g_here->server.find(id);
	return online == g_here->server.end() ? nullptr : online->second;
}
bool is_player_character(const CSE_Abstract* e) { return e && e->s_name.v == "coop_player_avatar"; }
CGameObject* object_here(u16) { return nullptr; }
} // namespace world
namespace net
{
void host_broadcast(Msg type, const Writer& payload)
{
	if (type == Msg::EntityLocal)
		g_wire.push_back(payload.data());
}
} // namespace net
namespace entities
{
struct ClientApply {};
} // namespace entities
namespace spawn
{
// RELAYS_AS_LOCAL
} // namespace spawn
namespace join
{
u16 my_proxy() { return g_here->my_proxy; }
// TO_LOCAL
// TO_HOST
} // namespace join
namespace events
{
struct Counters
{
	u64 dropped_before_live = 0, local_destroys = 0, local_errors = 0, local_spawns = 0, local_spawn_sent = 0;
} g_c;
xrCriticalSection g_lock;
std::set<u16> g_local_relayed;
bool dropped_before_live(Msg, u64&) { return false; } // his machine is live in this world
void client_forget(u16) {}
void client_launch_copy(u16, Reader&) {}
// coop_events.cpp root_of: the topmost holder (kNoId for none)
u16 root_of(u16 id)
{
	u16 cur = id;
	for (int depth = 0; depth < 8 && cur != kNoId; ++depth)
	{
		CSE_Abstract* e = world::server_entity(cur);
		if (!e)
			return depth == 0 ? kNoId : cur;
		if (e->ID_Parent == kNoId)
			return cur;
		cur = e->ID_Parent;
	}
	return cur;
}
// HOST_RELAY_LOCAL_SPAWN
// RELAYED_SPAWN
// CLIENT_ON_ENTITY_LOCAL
} // namespace events
namespace requests
{
CSE_Abstract* lua_create(LPCSTR, const Fvector&, u32, u16, u16, bool, int = -1) { return nullptr; }
CSE_Abstract* lua_register_spawn(CSE_Abstract* object)
{
	F_entity_Destroy(object);
	return nullptr;
}
bool before_clone_register(CSE_Abstract*) { return true; }
bool after_clone_register(u16, bool) { return true; }
} // namespace requests
} // namespace coop

// The gates of a script create on the decider (alife_simulator_script.cpp coop_spawn_gate, coop_create_gate): its own creates run
// the stock code, the writer gate refuses nothing here.
static coop::calls::Gate coop_spawn_gate(const char*, bool, const Fvector*, LPCSTR) { return coop::calls::Gate::Run; }
static coop::calls::Gate coop_create_gate(CALifeSimulator*, const char* call, bool own, const Fvector& position, LPCSTR section,
	ALife::_OBJECT_ID, coop::calls::Target, GameGraph::_GRAPH_ID)
{
	return coop_spawn_gate(call, own, &position, section);
}
static bool coop_writer_refuses(const char*, coop::writer::WriteOp, ALife::_OBJECT_ID, LPCSTR, coop::calls::Target,
	GameGraph::_GRAPH_ID)
{
	return false;
}
static coop::calls::Target coop_new_root_kind(CSE_Abstract*) { return coop::calls::Target::NewResident; }
static GameGraph::_GRAPH_ID coop_vertex_of(CSE_Abstract*) { return 0; }
static void coop_discard(CALifeSimulator*, CSE_Abstract* object) { F_entity_Destroy(object); }

// STOCK_CREATES

namespace
{
constexpr u16 kCharacter = 2367; // his character in the decider's numbering
constexpr u16 kNpc = 3000;

CSE_ALifeDynamicObject* add(Machine& m, u16 id, LPCSTR section, bool online)
{
	auto* e = new CSE_ALifeDynamicObject;
	e->ID = id;
	e->s_name = shared_str(section);
	e->m_bOnline = online;
	m.registry[id] = e;
	if (online)
		m.server[id] = e;
	return e;
}

// The bolts his machine holds, by holder (local numbering).
std::map<u16, int> bolts_of(const Machine& m)
{
	std::map<u16, int> out;
	for (const auto& it : m.server)
		if (it.second->s_name.v == "bolt")
			++out[it.second->ID_Parent];
	return out;
}
} // namespace

int main(int argc, char** argv)
{
	if (argc < 5)
		return 2;
	const std::string game = argv[1], scenario = argv[2];
	const int times = std::atoi(argv[3]);
	std::vector<std::string> sections(argv + 4, argv + argc);
	if ((game != "coop" && game != "server") || times < 1)
		return 2;
	const bool before_world = scenario == "before_world";
	if (!before_world && scenario != "player" && scenario != "register" && scenario != "own" && scenario != "npc")
		return 2;

	// The decider: the co-op host, or the map server of his map; a create for a character it has no game object of is the co-op
	// host's with the character offline, or the world server's while a map server has him online
	g_decider.decides_here = true;
	g_decider.holder_online_elsewhere = before_world && game == "server";
	add(g_decider, 0, game == "coop" ? "actor" : "actor_service", true); // the decider's own actor
	add(g_decider, kCharacter, "coop_player_avatar", !(before_world && game == "coop"));
	add(g_decider, kNpc, "stalker", true);
	// His machine: his character is his actor there (local 0); the decider's actor is the copy under his character's id
	g_his.my_proxy = kCharacter;
	add(g_his, 0, "actor", true);
	add(g_his, kCharacter, game == "coop" ? "actor" : "actor_service", true);
	add(g_his, kNpc, "stalker", true);

	const u16 holder = scenario == "own" ? 0 : scenario == "npc" ? kNpc : kCharacter;
	CALifeSimulator sim;
	const Fvector at;
	g_here = &g_decider;
	int made = 0;
	for (const std::string& section : sections)
	{
		CSE_Abstract* e = nullptr;
		if (scenario == "register")
		{
			// alife():create(section, pos, lv, gv, parent, false), then alife():register(se)
			auto* temp = new CSE_ALifeDynamicObject;
			temp->s_name = shared_str(section.c_str());
			temp->ID = g_decider.next_id++;
			temp->ID_Parent = holder;
			e = reprocess_spawn(&sim, temp);
		}
		else
			e = CALifeSimulator__spawn_item2(&sim, section.c_str(), at, 0, 0, holder);
		made += e != nullptr;
	}

	// His machine takes every EntityLocal the decider sent, `times` times each (a repeat on the reliable lane)
	g_here = &g_his;
	for (int round = 0; round < times; ++round)
		for (const std::vector<u8>& payload : g_wire)
		{
			coop::Reader r(payload.data(), payload.size());
			coop::events::client_on_entity_local(0, r);
		}

	int bolts = 0, saveables = 0;
	for (const std::string& section : sections)
		(section == "bolt" ? bolts : saveables) += 1;
	// what the scenario gives his machine: a bolt in his character (his actor there) with EntityLocal, once; everything his
	// decider's ALife saves goes the registry's way (EntitySpawn), and so does every item of a create the decider makes
	// without a game object of his character (spawn_item registers it)
	const bool to_him = scenario == "player" || scenario == "register";
	const int want_local = to_him ? bolts : 0;
	const int want_spawns = before_world ? int(sections.size()) : saveables;
	const std::map<u16, int> his = bolts_of(g_his);
	const int his_bolts = his.count(0) ? his.at(0) : 0;
	int elsewhere = 0;
	for (const auto& it : his)
		if (it.first != 0)
			elsewhere += it.second;
	const bool ok = made == int(sections.size()) && int(g_wire.size()) == want_local && his_bolts == want_local && !elsewhere &&
	    g_decider.entity_spawns == want_spawns && coop::events::g_c.local_errors == 0;
	if (!ok)
	{
		std::cerr << game << " " << scenario << " x" << times << ": decider made " << made << " of " << sections.size()
		          << ", EntityLocal " << g_wire.size() << " (want " << want_local << "), EntitySpawn " << g_decider.entity_spawns
		          << " (want " << want_spawns << "); his machine: bolts in his actor " << his_bolts << " (want " << want_local
		          << "), bolts in other holders " << elsewhere << ", apply errors " << coop::events::g_c.local_errors << "\n";
		return 4;
	}
	return 0;
}
