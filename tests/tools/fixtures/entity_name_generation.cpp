// The production name generation over the production writers of a name by id: CSE_Abstract::set_name_replace and
// CALifeObjectRegistry::add / remove are cut from the engine, so are the inventory query and coop.name_generation. Run
// once per process kind (argv[1], a name of MODE_CASES): the snapshot answers where that kind's actor_is_player() says
// it has a player's actor, and the generation moves in every kind.
#include "support/fake_mode.h"
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>
extern "C" {
#include "lua.h"
#include "lauxlib.h"
}
using u16 = unsigned short;
using u64 = unsigned long long;
using LPCSTR = const char*;
using LPSTR = char*;
#define IC inline
#define THROW2(cond, what) do { if (!(cond)) throw std::runtime_error(what); } while (0)
char* xr_strdup(const char* s) { return s ? _strdup(s) : nullptr; }
#define xr_free(p) do { std::free(p); (p) = nullptr; } while (0)
#include "coop_entity_names.h"
#include "coop_lua.h"
struct CSE_Abstract
{
	LPSTR s_name_replace = nullptr;
	u16 ID = 0;
	virtual ~CSE_Abstract() { xr_free(s_name_replace); }
	LPCSTR name_replace() const { return s_name_replace; }
	// SET_NAME_REPLACE
};
using CSE_ALifeDynamicObject = CSE_Abstract;
namespace ALife
{
using _OBJECT_ID = u16;
}
class CALifeObjectRegistry
{
public:
	typedef std::map<ALife::_OBJECT_ID, CSE_ALifeDynamicObject*> OBJECT_REGISTRY;

protected:
	OBJECT_REGISTRY m_objects;

public:
	IC void add(CSE_ALifeDynamicObject* object);
	IC void remove(const ALife::_OBJECT_ID& id, bool no_assert = false);
	CSE_ALifeDynamicObject* object(const ALife::_OBJECT_ID& id, bool) const
	{
		auto i = m_objects.find(id);
		return i == m_objects.end() ? nullptr : i->second;
	}
	IC const OBJECT_REGISTRY& objects() const { return m_objects; }
};
// REGISTRY_ADD
// REGISTRY_REMOVE
struct CGameObject { virtual ~CGameObject() = default; };
struct Item { u16 id; u16 object_id() const { return id; } };
using PIItem = Item*;
struct Inventory { std::vector<PIItem> m_all; };
struct CInventoryOwner : CGameObject { Inventory inv; Inventory& inventory() { return inv; } u16 ID() const { return 42; } };
struct Simulator { CALifeObjectRegistry registry; CALifeObjectRegistry& objects() { return registry; } } simulator;
struct Ai { Simulator* get_alife() { return &simulator; } } ai_state;
Ai& ai() { return ai_state; }
CInventoryOwner* g_actor = nullptr;
void* g_pGameLevel = nullptr;
CInventoryOwner* Actor() { return g_actor; }
namespace coop
{
t::FakeMode* current_mode = nullptr;
Mode& mode() { return *current_mode; }
namespace inventory_query
{
// INVENTORY_QUERY
}
}
using namespace coop::inventory_query;

bool check(bool good, const char* what)
{
	if (!good) std::cerr << "FAILED " << what << '\n';
	return good;
}
double generation(lua_State* L)
{
	lua_pushcfunction(L, lua_name_generation);
	lua_call(L, 0, 1);
	const double n = lua_tonumber(L, -1);
	lua_pop(L, 1);
	return n;
}
// The names of the inventory now, as the walk's snapshot reads them (false: no entity at the id); refused: the query
// answered false and wrote nothing.
std::vector<std::string> snapshot(lua_State* L, bool* refused = nullptr)
{
	lua_newtable(L);
	lua_newtable(L);
	lua_pushcfunction(L, lua_item_names);
	lua_pushnumber(L, 42);
	lua_pushvalue(L, -4);
	lua_pushvalue(L, -4);
	lua_call(L, 3, 1);
	if (refused) *refused = !lua_toboolean(L, -1);
	lua_pop(L, 1);
	std::vector<std::string> names;
	for (int i = 1; i <= int(lua_objlen(L, -2)); ++i)
	{
		lua_rawgeti(L, -1, i);
		names.push_back(lua_isstring(L, -1) ? lua_tostring(L, -1) : "<none>");
		lua_pop(L, 1);
	}
	lua_pop(L, 2);
	return names;
}
CSE_Abstract* entity(u16 id, const char* name)
{
	auto* e = new CSE_Abstract;
	e->ID = id;
	e->set_name_replace(name);
	return e;
}

int main(int argc, char** argv)
{
	if (argc != 2) return 2;
	const t::ModeCase& kind = t::mode_case(argv[1]);
	if (std::strcmp(kind.name, argv[1])) return 2;
	t::FakeMode answers(kind);
	coop::current_mode = &answers;
	lua_State* L = luaL_newstate();
	if (!L) return 2;
	CInventoryOwner owner;
	g_actor = &owner;
	g_pGameLevel = &owner;
	Item a{800}, b{801}, c{802};
	owner.inv.m_all = {&a, &b, &c};
	auto& registry = simulator.objects();
	registry.add(entity(800, "wpn_a800"));
	registry.add(entity(801, "wpn_b801"));
	bool ok = true;
	const bool player = coop::mode().actor_is_player();
	bool refused = false;
	const auto first = snapshot(L, &refused);
	ok &= check(refused == !player, "the snapshot answers exactly where this process's actor is a player");
	ok &= check(player ? first == std::vector<std::string>{"wpn_a800", "wpn_b801", "<none>"} : first.empty(),
		"the snapshot's names, none where it refused");
	std::cout << "actor_is_player=" << player << " snapshot=" << !refused << '\n';

	// Each event that changes a name by id moves the generation by one, on its own: the entities a step adds are named
	// before the generation is read, so only the step's own writer can move it.
	static CSE_Abstract* const appearing = entity(802, "wpn_c802");
	static CSE_Abstract* const replacing = entity(800, "wpn_d800");
	struct Step { const char* what; void (*run)(); };
	const Step steps[] = {
		{"a rename with no release (set_name_replace)", [] { simulator.objects().object(801, true)->set_name_replace("renamed801"); }},
		{"an entity appears at an id that had none (registry add)", [] { simulator.objects().add(appearing); }},
		{"the entity leaves its id (registry remove)", [] { simulator.objects().remove(800); }},
		{"a new entity takes the id (registry add)", [] { simulator.objects().add(replacing); }},
	};
	CSE_Abstract* const left = registry.object(800, true);
	for (const Step& step : steps)
	{
		const double before = generation(L);
		const auto names = snapshot(L);
		ok &= check(generation(L) == before && snapshot(L) == names, "reads alone leave the generation and the names");
		step.run();
		ok &= check(player ? snapshot(L) != names : snapshot(L).empty(), step.what);
		ok &= check(generation(L) == before + 1, step.what);
	}
	delete left;
	lua_close(L);
	return ok ? 0 : 1;
}
