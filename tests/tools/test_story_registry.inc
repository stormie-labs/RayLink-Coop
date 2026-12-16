#include "support/fake_mode.h"
#include <cstdio>
#include <string>
#include <array>
#include <algorithm>

using u32 = unsigned;
using u16 = unsigned short;
using string64 = char[64];
constexpr int TRUE = 1, M_SPAWN = 1, M_UPDATE = 2, OBJECT_CHUNK_DATA = 3;
#define R_ASSERT2(cond, msg) if (!(cond)) std::abort()
#define smart_cast static_cast
#define xr_strcmp strcmp
std::string events;
u32 observed = 0;
u16 expected_id = 0;
void Msg(const char*) {}
void Msg(const char*, unsigned) {}
void Msg(const char*, const char*) {}
void Msg(const char*, const char*, unsigned) {}
void Msg(const char*, const char* stage, unsigned id, unsigned, unsigned epoch)
{
	if (id != expected_id) std::abort();
	observed = epoch;
	events += stage;
}
namespace ALife { using OBJECT_VECTOR = std::vector<u16>; }
struct NET_Packet
{
	struct { u32 count = 0; char data[128]{}; } B;
	void w_begin(int type) { B.count = 2; B.data[0] = char(type); }
	void r_begin(u16& n) { n = B.data[0]; }
	void r_stringZ(char* out) { strcpy_s(out, 64, B.data + 2); }
};
struct IWriter
{
	std::vector<char> bytes;
	void w_u16(u16 n) { w(&n, 2); }
	void w_u32(u32 n) { w(&n, 4); }
	void w(void* p, u32 n)
	{
		auto* start = static_cast<char*>(p);
		if (position + n > bytes.size()) bytes.resize(position + n);
		std::copy(start, start + n, bytes.begin() + position);
		position += n;
	}
	u32 start = 0;
	void open_chunk(int tag) { w_u32(tag); start = tell(); w_u32(0); }
	void close_chunk()
	{
		const auto end = tell();
		seek(start);
		w_u32(end - start - 4);
		seek(end);
	}
	u32 position = 0;
	u32 tell() { return position; }
	void seek(u32 n) { position = n; }
	char* pointer() { return bytes.data(); }
};
using CMemoryWriter = IWriter;
struct IReader
{
	char* bytes;
	u32 end, pos = 0;
	IReader(char* p, u32 n) : bytes(p), end(n) {}
	u16 r_u16() { u16 v; r(&v,2); return v; }
	u32 r_u32() { u32 v; r(&v,4); return v; }
	bool find_chunk(int tag)
	{
		seek(0);
		while (pos + 8 <= end)
		{
			const u32 type = r_u32(), length = r_u32();
			if (length > end - pos) return false;
			if (type == u32(tag)) return true;
			advance(length);
		}
		return false;
	}
	void r(void* out, u32 n) { if (pos+n > end) std::abort(); memcpy(out, bytes + pos, n); pos += n; }
	void advance(u32 n) { pos += n; if (pos > end) std::abort(); }
	u32 tell() { return pos; }
	void seek(u32 n) { pos = n; }
	void skip_stringZ() { while (pos < end && bytes[pos++]) {} }
};
struct CSE_ALifeTraderAbstract { int m_rank = 0; };
struct CSE_ALifeDynamicObject : CSE_ALifeTraderAbstract
{
	// Unused client swap dependencies. The mode rows below have no player proxy.
	int o_Position{}, o_Angle{}, o_model{}, o_torso{}, m_tNodeID{}, m_tGraphID{}, m_holderID{}, m_dwMoney{};
	int m_community_index{}, m_reputation{}, m_character_name{}, m_character_name_str{}, mstate{}, m_active{};
	std::string m_ini_string;
	float get_health() { return 1.f; }
	void set_health(float) {}
	u16 ID = 65535, ID_Parent = 65535;
	std::string s_name = "mil_smart_terrain_7_7_freedom_leader_stalker";
	bool saveable = true, stale = false, restored = false;
	ALife::OBJECT_VECTOR children;
	bool can_save() { return saveable; }
	bool redundant() { return stale; }
	void Spawn_Write(NET_Packet& p, int)
	{
		p.w_begin(M_SPAWN);
		strcpy_s(p.B.data+2, 126, s_name.c_str());
		auto offset = 2 + s_name.size() + 1 + 1 + 2 + 24 + 2;
		memcpy(p.B.data+offset, &ID, 2);
		p.B.count = u32(offset + 2);
	}
	void UPDATE_Write(NET_Packet&) {}
	void Spawn_Read(NET_Packet& p)
	{
		if (p.B.count < 4 || p.B.data[0] != M_SPAWN) std::abort();
		memcpy(&ID, p.B.data + p.B.count - 2, 2);
	}
	void UPDATE_Read(NET_Packet&) { restored = true; }
};
using CSE_Abstract = CSE_ALifeDynamicObject;
CSE_Abstract restored;
CSE_Abstract* F_entity_Create(char* name)
{
	restored = {};
	restored.s_name = name;
	return &restored;
}
struct CALifeObjectRegistry
{
	using OBJECT_REGISTRY = std::map<int, CSE_Abstract*>;
	OBJECT_REGISTRY m_objects;
	OBJECT_REGISTRY& objects() { return m_objects; }
	CSE_Abstract* object(int id, bool) { return m_objects.at(id); }
	void add(CSE_Abstract* o) { m_objects[o->ID] = o; }
	void save(IWriter&, CSE_Abstract*, u32&);
	void save(IWriter&);
	CSE_Abstract* get_object(IReader&);
	void load(IReader&);
};
using CSE_ALifeCreatureActor = CSE_Abstract;
struct CSE_ALifeHumanStalker : CSE_Abstract {};
using CSE_ALifeItemTorch = CSE_Abstract;
using shared_str = std::string;
using string128 = char[128];
using CHARACTER_COMMUNITY_INDEX = int;
constexpr int NO_COMMUNITY_INDEX = -1, mcCrouch = 1, mcAccel = 2;
#define xr_sprintf sprintf_s
#define clampr std::clamp
namespace CHARACTER_COMMUNITY
{
shared_str IndexToId(int, shared_str, bool) { return {}; }
int IdToIndex(shared_str, int, bool) { return 0; }
}
void Msg(const char*, CSE_Abstract*, unsigned, CSE_Abstract*) {}
void Msg(const char*, unsigned, unsigned, unsigned) {}
namespace coop
{
bool host, map_side, client_side;
struct TestMode
{
	bool decides_world() { return host; }
	bool decides_here() { return host || map_side; }
};
namespace debug { TestMode mode() { return {}; } }
namespace join { using debug::mode; }
bool place_ghost(CALifeObjectRegistry&) { return map_side; }
namespace net { bool client() { return client_side; } }
std::string replacements;
namespace items { void host_world_replaced() { replacements += "items"; } }
struct Manager
{
	struct Exit { void complete() { replacements += "exit"; } } level_exit;
	Manager session() { return {}; }
	u32 world_epoch() { return 81; }
	void set_world_epoch(u32) {}
	void stop(const char*) { std::abort(); }
};
Manager mgr() { return {}; }
namespace debug
{
u32 g_story_lines;
bool on() { return true; }
void story_registry(CALifeObjectRegistry&, CMemoryWriter*, bool);
bool written(CMemoryWriter&, u16);
}
namespace join
{
struct Join
{
	u16 my_proxy = kNoId;
	bool swap_done{}, arrival_check{};
	std::string arrival_mark;
	u32 epoch = 70;
} g_join;
struct Load { bool load_world_pending; } g_load;
u32 host_world_epoch() { return g_join.epoch; }
u32 g_world_generation{}, g_mirror_generation{}, g_coop_diag_fail_swap{};
std::array<int, 1> g_completed_joins;
bool client_loading_world() { return client_side; }
namespace levels::wire { constexpr int kNoLevel = -1; }
void arrival_begin(const char*, int) {}
int level_id_of(int v) { return v; }
struct Arrival { bool active() { return false; } void apply(const char*, float, float) {} } g_arrival;
namespace arrival
{
float spawn_health(const char*, float h) { return h; }
constexpr float kMinSpawnHealth = 0.f;
bool placed_by_host(const char*) { return false; }
}
namespace players
{
bool condition_carry_health(u32, float&) { return false; }
bool condition_carry_extras(u32, u16&, u16&, CALifeObjectRegistry&) { return false; }
}
namespace world { void client_mark_host_avatar(u16) {} }
void save_alife_objects(CALifeObjectRegistry&, CMemoryWriter&);
void on_alife_objects_loaded(CALifeObjectRegistry&);
void on_world_created();
}
}
int main()
{
	using namespace coop::join;
	int failures = 0;
	for (const auto& c : t::mode_cases())
	for (bool pending : {false, true})
	{
		t::FakeMode mode(c);
		coop::host = mode.decides_world();
		coop::map_side = !coop::host && mode.leads_level();
		coop::client_side = coop::map_side || coop::has(c.answers.roles, coop::ProcessRole::Mirror);
		const bool active = coop::host || coop::map_side;
		g_join.epoch = 70;
		g_load.load_world_pending = pending;
		events.clear();
		observed = 0;
		CALifeObjectRegistry r;
		CSE_Abstract npc;
		npc.ID = expected_id = pending ? 317 : 42;
		r.add(&npc);
		IWriter w;
		auto save = [&] {
			w = {};
			w.open_chunk(11);
			w.w_u32(900);
			w.close_chunk();
			save_alife_objects(r, w);
		};
		npc.saveable = false;
		save();
		npc.saveable = true;
		npc.stale = true;
		save();
		npc.stale = false;
		npc.ID_Parent = 7;
		save();
		npc.ID_Parent = 65535;
		save();
		if (active && observed != (coop::host ? 70 : 81)) ++failures;
		auto wrong = w;
		wrong.bytes[wrong.start - sizeof(u32)] = 9; // last chunk has the wrong tag
		if (coop::debug::written(wrong, npc.ID) || coop::debug::written(w, npc.ID + 1)) ++failures;
		IReader reader(w.pointer(), w.tell());
		r.load(reader);
		observed = 0;
		coop::replacements.clear();
		const u32 generation = g_world_generation;
		g_completed_joins.fill(42);
		on_alife_objects_loaded(r);
		if (!coop::replacements.empty()) ++failures;
		on_world_created();
		if (coop::replacements != (active ? "exititems" : "exit")) ++failures;
		if (g_world_generation != generation + 1 || g_completed_joins[0] != 0) ++failures;
		if (g_join.epoch != (coop::host && !pending ? 71u : 70u)) ++failures;
		const u32 expected = !active ? 0 : coop::host ? host_world_epoch() : 81;
		std::printf("%s pending=%d [%s] id=%u epoch=%u expected=%u\n", c.name, pending, events.c_str(),
		    unsigned(restored.ID), observed, expected);
		if (reader.tell() != w.tell() || !restored.restored || r.m_objects.size() != 1 ||
		    r.m_objects[expected_id] != &restored || observed != expected ||
		    events != (active ? "cannot_saveredundantparentwrittenrestored" : "")) ++failures;
		// Mutating the ID in the serialized Spawn must change the restored key.
		IReader changed(w.pointer(), w.tell());
		if (!changed.find_chunk(OBJECT_CHUNK_DATA)) return 1;
		changed.advance(4);
		const u16 size = changed.r_u16(), substitute = 1234;
		memcpy(w.pointer() + changed.tell() + size - 2, &substitute, 2);
		r.load(changed);
		if (r.m_objects.count(expected_id) || r.m_objects[substitute] != &restored) ++failures;
	}
	return failures;
}
