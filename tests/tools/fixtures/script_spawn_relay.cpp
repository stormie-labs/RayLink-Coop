// The script creates of alife_simulator_script.cpp that end in xrServer::Process_spawn (alife():create into an online parent,
// alife():register of a temporary object), cut out of the engine with the relay they hand their entity to
// (coop_events.cpp relayed_spawn, xrCoop/coop_spawn.h relays_as_local) and run over stubs of the stock ALife:
// Process_spawn registers an entity the ALife can save, as CALifeSimulatorBase::create does, and leaves a bolt out
// (CSE_ALifeItemBolt::can_save is false); CALifeSimulatorBase::spawn_item registers what it makes whatever its class.
// A registered entity reaches the other machines with the registry's EntitySpawn, an unregistered one with EntityLocal when a
// player's character holds it.
// Arguments: <process kind> <bolt|weapon> <create|register> <player|player_item|own|npc>. Exit 0 when the item reaches the
// other machines the way the rule of the kind says; else the line on stderr names what happened.
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <map>
#include <string>

using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using LPCSTR = const char*;
constexpr u16 kNoId = 65535;
constexpr u16 M_SPAWN = 1;
constexpr bool FALSE = false;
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
struct NET_Packet
{
	std::string section;
	u16 id = kNoId, parent = kNoId;
	void w_begin(u16) {}
	void w_stringZ(LPCSTR s) { section = s; }
	void w_stringZ(const shared_str& s) { section = s.v; }
	void r_begin(u16& type) { type = M_SPAWN; }
};
struct ClientID { void set(u32) {} };
struct CSE_Abstract
{
	virtual ~CSE_Abstract() = default;
	u16 ID = kNoId, ID_Parent = kNoId;
	shared_str s_name;
	void Spawn_Write(NET_Packet& p, bool) { p.id = ID; p.parent = ID_Parent; p.section = s_name.v; }
};
struct CSE_ALifeDynamicObject : CSE_Abstract
{
	bool m_bOnline = true;
};

// What the process did with the new item: the registry's EntitySpawn, an EntityLocal, the request path of a client.
int g_entity_spawns = 0, g_local_spawns = 0, g_requests = 0;
std::map<u16, CSE_ALifeDynamicObject*> g_registry; // the ALife's objects
u16 g_next_id = 900;

bool saveable(const std::string& section) { return section != "bolt"; }

// the answers of one process kind (xrCoop/coop_mode.h ModeAnswers through decides_here, the manager's session)
struct Kind
{
	const char* name;
	bool active, decides_here, mirror, holder_online_elsewhere;
};
const Kind kKinds[] = {
	{"coop_host", true, true, false, false},
	{"coop_client", true, false, true, false},
	{"world_server", true, true, false, true}, // a character stands on a map a map server leads
	{"map_server", true, true, false, false},
	{"server_client", true, false, true, false},
	{"none", false, false, false, false},
};
const Kind* g_kind = &kKinds[0];

void register_object(CSE_ALifeDynamicObject* e)
{
	g_registry[e->ID] = e;
	if (g_kind->active && g_kind->decides_here)
		++g_entity_spawns; // coop_entities host_on_entity_registered (host_records) -> EntitySpawn
}

void F_entity_Destroy(CSE_Abstract* e) { delete e; }

struct Objects
{
	CSE_ALifeDynamicObject* object(u16 id, bool) const
	{
		const auto it = g_registry.find(id);
		return it == g_registry.end() ? nullptr : it->second;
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

struct FakeServer
{
	void FreeID(u16, u32) {}
	// xrServer::Process_spawn with game_sv_Single::OnCreate: the ALife takes what it can save (CALifeSimulatorBase::create)
	CSE_Abstract* Process_spawn(NET_Packet& p, ClientID)
	{
		auto* e = new CSE_ALifeDynamicObject;
		e->s_name = shared_str(p.section.c_str());
		e->ID = p.id == kNoId ? g_next_id++ : p.id;
		e->ID_Parent = p.parent;
		if (saveable(p.section))
			register_object(e);
		return e;
	}
};
struct CALifeSimulator
{
	FakeServer s;
	FakeServer& server() { return s; }
	// CALifeSimulatorBase::spawn_item: registered whatever its class when `registration` holds
	CSE_Abstract* spawn_item(LPCSTR section, const Fvector&, u32, GameGraph::_GRAPH_ID, u16 parent, bool registration = true)
	{
		auto* e = new CSE_ALifeDynamicObject;
		e->s_name = shared_str(section);
		e->ID = g_next_id++;
		e->ID_Parent = parent;
		if (registration)
			register_object(e);
		return e;
	}
	void release(CSE_Abstract*, bool) {}
};

namespace coop
{
struct Manager
{
	bool active() const { return g_kind->active; }
};
Manager& mgr()
{
	static Manager m;
	return m;
}
struct Mode
{
	bool decides_here() const { return g_kind->decides_here; }
	bool online_elsewhere(u16) const { return g_kind->holder_online_elsewhere; }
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
bool is_own(u16) { return true; } // into a player's own character
} // namespace callgate
namespace world
{
// coop_world.cpp server_entity, is_player_character (section coop_player_avatar)
CSE_Abstract* server_entity(u16 id)
{
	const auto it = g_registry.find(id);
	return it == g_registry.end() ? nullptr : it->second;
}
bool is_player_character(const CSE_Abstract* e) { return e && e->s_name.v == "coop_player_avatar"; }
} // namespace world
namespace events
{
// coop_events.cpp host_relay_local_spawn: the deciding process announces it
void host_relay_local_spawn(CSE_Abstract* e)
{
	if (e && mode().decides_here())
		++g_local_spawns;
}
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
} // namespace events
namespace spawn
{
// RELAYS_AS_LOCAL
} // namespace spawn
namespace events
{
// RELAYED_SPAWN
} // namespace events
namespace requests
{
CSE_Abstract* lua_create(LPCSTR, const Fvector&, u32, u16, u16, bool, int = -1)
{
	++g_requests; // a client asks the decider with a leased id or the request path
	return nullptr;
}
CSE_Abstract* lua_register_spawn(CSE_Abstract* object)
{
	++g_requests; // the temporary object goes to the decider; the request path owns it
	F_entity_Destroy(object);
	return nullptr;
}
bool before_clone_register(CSE_Abstract*) { return true; }
bool after_clone_register(u16, bool) { return true; } // no clone stands under the id
} // namespace requests
} // namespace coop

// The gates of a script create on this process (alife_simulator_script.cpp coop_spawn_gate, coop_create_gate): a client's own
// create takes the request path, every other process runs the stock code; the writer gate refuses nothing here.
static coop::calls::Gate coop_spawn_gate(const char*, bool, const Fvector*, LPCSTR)
{
	return g_kind->mirror ? coop::calls::Gate::Request : coop::calls::Gate::Run;
}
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

int main(int argc, char** argv)
{
	if (argc != 5)
		return 2;
	for (const Kind& k : kKinds)
		if (std::strcmp(k.name, argv[1]) == 0)
			g_kind = &k;
	if (std::strcmp(g_kind->name, argv[1]) != 0)
		return 2;
	const std::string section = argv[2];
	const bool via_register = std::strcmp(argv[3], "register") == 0;
	// who holds it: a player's character (another machine plays it), this process's own actor, an NPC; the item goes into the
	// holder itself, or into an item the player carries
	const std::string holder = argv[4];
	const bool in_item = holder == "player_item";
	const bool by_player = holder == "player" || in_item;
	if (!by_player && holder != "own" && holder != "npc")
		return 2;

	CALifeSimulator sim;
	auto* character = new CSE_ALifeDynamicObject; // online here (on the world server: a player's character at a map server)
	character->ID = holder == "own" ? 0 : 2367;
	character->s_name = shared_str(by_player ? "coop_player_avatar" : holder == "own" ? "actor" : "stalker");
	g_registry[character->ID] = character;
	CSE_ALifeDynamicObject* parent = character;
	if (in_item)
	{
		parent = new CSE_ALifeDynamicObject; // a grenade he carries: the new item's holder, his character its root
		parent->ID = 2400;
		parent->ID_Parent = character->ID;
		parent->s_name = shared_str("grenade_f1");
		g_registry[parent->ID] = parent;
	}
	const int spawns_before = g_entity_spawns;
	const Fvector at;

	CSE_Abstract* made = nullptr;
	if (via_register)
	{
		// alife():create(section, pos, lv, gv, parent, false), then alife():register(se): the temporary object takes its id now
		auto* temp = new CSE_ALifeDynamicObject;
		temp->s_name = shared_str(section.c_str());
		temp->ID = g_next_id++;
		temp->ID_Parent = parent->ID;
		made = reprocess_spawn(&sim, temp);
	}
	else
		made = CALifeSimulator__spawn_item2(&sim, section.c_str(), at, 0, 0, parent->ID);

	const int spawns = g_entity_spawns - spawns_before;
	// the way the rule of the kind says: a client asks; single player has nobody to tell; the world server makes a bolt for a
	// character at a map server through spawn_item, which registers it; every other decider: the registry's EntitySpawn for an
	// entity its ALife saves, EntityLocal for one it does not when a player's character holds it, nothing for one its own actor
	// or an NPC holds (no other machine needs it)
	const char* want = "none";
	if (g_kind->mirror)
		want = "request";
	else if (!g_kind->active)
		want = "none";
	else if (saveable(section) || g_kind->holder_online_elsewhere)
		want = "spawn";
	else
		want = by_player ? "local" : "none";
	const char* got = g_requests ? "request" : (spawns && !g_local_spawns) ? "spawn" : (!spawns && g_local_spawns == 1) ? "local" :
	    (!spawns && !g_local_spawns) ? "none" : "both";
	if (std::strcmp(want, got) != 0 || (!g_kind->mirror && !made))
	{
		std::cerr << g_kind->name << " " << section << " " << argv[3] << " " << holder << ": the item reaches the other machines by '"
		          << got
		          << "' (EntitySpawn " << spawns << ", EntityLocal " << g_local_spawns << ", requests " << g_requests
		          << "), expected '" << want << "'\n";
		return 4;
	}
	return 0;
}
