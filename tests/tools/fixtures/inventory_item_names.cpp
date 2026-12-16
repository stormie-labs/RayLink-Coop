#include <cstring>
#include <atomic>
#include "support/fake_mode.h"
using u32 = unsigned;
#include <chrono>
#include <iostream>
#include <map>
#include <string>
#include <vector>
extern "C" {
#include "lua.h"
#include "lauxlib.h"
}
using u16 = unsigned short;
using LPCSTR = const char*;
#include "coop_lua.h"
namespace lua_api = coop::lua_api;
struct CGameObject { virtual ~CGameObject() = default; };
struct Item { u16 id; u16 object_id() const { return id; } };
using PIItem = Item*;
struct Inventory { std::vector<PIItem> m_all; };
struct CInventoryOwner : CGameObject { Inventory inv; Inventory& inventory() { return inv; } u16 ID() const { return 42; } };
template<class T> T smart_cast(CGameObject* value) { return dynamic_cast<T>(value); }
struct Entity {
	const char* name;
	LPCSTR name_replace() const { return name; }
};
struct Registry {
	std::map<u16, Entity> entries;
	Entity* object(u16 id, bool) { auto i = entries.find(id); return i == entries.end() ? nullptr : &i->second; }
};
struct Simulator { Registry registry; Registry& objects() { return registry; } } simulator;
struct Ai {
	bool available = true;
	Simulator* get_alife() { return available ? &simulator : nullptr; }
	Simulator& alife() { return simulator; }
} ai_state;
Ai& ai() { return ai_state; }
CInventoryOwner* g_actor = nullptr;
void* g_pGameLevel = nullptr;
CInventoryOwner* Actor() { return g_actor; }
struct Mode { bool human = true; bool actor_is_player() const { return human; } } current_mode;
Mode& mode() { return current_mode; }
// INVENTORY_QUERY

bool request(lua_State* L, double actor_id = 42, int ids = 1, int names = 2)
{
	lua_pushcfunction(L, lua_item_names);
	lua_pushnumber(L, actor_id);
	lua_pushvalue(L, ids);
	lua_pushvalue(L, names);
	if (lua_pcall(L, 3, 1, 0) != 0) return false;
	const bool result = lua_toboolean(L, -1) != 0;
	lua_pop(L, 1);
	return result;
}

bool check(bool good, const char* what) {
	if (!good) std::cerr << "FAILED " << what << '\n';
	return good;
}
int id_at(lua_State* L, int i) {
	lua_rawgeti(L, 1, i);
	const int id = int(lua_tointeger(L, -1));
	lua_pop(L, 1);
	return id;
}
bool name_at(lua_State* L, int i, const char* value) {
	lua_rawgeti(L, 2, i);
	const char* got = lua_tostring(L, -1);
	const bool equal = value ? got && std::strcmp(got, value) == 0 : lua_isboolean(L, -1) && !lua_toboolean(L, -1);
	lua_pop(L, 1);
	return equal;
}
int main() {
	lua_State* L = luaL_newstate();
	if (!L) return 2;
	lua_newtable(L);
	lua_newtable(L);
	CInventoryOwner owner;
	g_actor = &owner;
	g_pGameLevel = &owner;
	Item a{800}, b{801}, c{802};
	owner.inv.m_all = {&a, &b, &c};
	simulator.registry.entries = {{800, {"native800"}}, {801, {""}}};
	bool ok = check(request(L), "first read succeeds");
	ok &= check(lua_gettop(L) == 2 && lua_objlen(L, 1) == 3 && lua_objlen(L, 2) == 3, "stack and dense arrays");
	ok &= check(id_at(L, 1) == 800 && id_at(L, 3) == 802, "inventory order is retained");
	ok &= check(name_at(L, 1, "native800") && name_at(L, 2, "") && name_at(L, 3, nullptr),
		"server names, empty string and missing entity are distinct");
	auto generation = [L](double id)
	{
		lua_pushcfunction(L, l_object_generation);
		lua_pushnumber(L, id);
		lua_call(L, 1, 1);
		const double value = lua_isnumber(L, -1) ? lua_tonumber(L, -1) : -1;
		lua_pop(L, 1);
		return value;
	};
	for (const auto& row : t::mode_cases())
	{
		const t::FakeMode process(row);
		current_mode.human = process.actor_is_player();
		if (!current_mode.human)
		{
			ok &= check(generation(42) < 0, "no local player");
			continue;
		}
		object_generation(42, true);
		const double first = generation(42);
		object_generation(43, true);
		ok &= check(first > 0 && generation(42) == first, "another spawn keeps the token");
		object_generation(42, true);
		ok &= check(generation(42) > first, "same-frame reuse changes only the spawned slot");
		const double second = generation(42);
		invalidate_object_generation(42);
		ok &= check(generation(42) != second, "destroy invalidates before Lua sees a different wrapper");
	}
	ok &= check(generation(42.5) < 0 && generation(65535) < 0, "invalid generation request");
	current_mode.human = false;
	ok &= check(generation(42) < 0, "no local player");
	current_mode.human = true;
	auto current = [L](double id, const char* expected)
	{
		lua_pushcfunction(L, lua_current_name);
		lua_pushnumber(L, id);
		lua_call(L, 1, 1);
		const char* name = lua_tostring(L, -1);
		const bool matches = expected ? name && std::strcmp(name, expected) == 0 : lua_isnil(L, -1);
		lua_pop(L, 1);
		return matches;
	};
	ok &= check(current(800, "native800") && current(801, "") && current(802, nullptr), "current names distinguish missing");
	ok &= check(current(800.5, nullptr) && current(65535, nullptr), "reject invalid entity ids");
	simulator.registry.entries[800].name = "renamed800";
	ok &= check(current(800, "renamed800"), "read a same-frame rename after the bulk snapshot");
	ok &= check(request(L) && name_at(L, 1, "renamed800"), "name edits need no inventory change");
	owner.inv.m_all = {&c, &a};
	ok &= check(request(L) && id_at(L, 1) == 802 && id_at(L, 2) == 800
		&& lua_objlen(L, 1) == 2 && lua_objlen(L, 2) == 2, "same-frame replacement and tail trim");
	owner.inv.m_all = {&b};
	ok &= check(request(L) && id_at(L, 1) == 801 && lua_objlen(L, 1) == 1,
		"second edit in the same frame is observed");
	ai_state.available = false;
	ok &= check(request(L) && name_at(L, 1, nullptr), "inventory outside ALife keeps its ids");
	owner.inv.m_all.clear();
	ok &= check(request(L) && lua_objlen(L, 1) == 0 && lua_objlen(L, 2) == 0,
		"clear removes all tail entries");
	ok &= check(!request(L, 41) && lua_gettop(L) == 2, "another actor id is refused");
	ok &= check(!request(L, 42.5) && !request(L, 65535) && !request(L, -1), "malformed actor ids are refused");
	ok &= check(!request(L, 42, 1, 1) && lua_gettop(L) == 2, "aliased arrays are rejected");
	current_mode.human = false;
	ok &= check(!request(L), "server ghosts cannot read an inventory");
	current_mode.human = true;
	g_pGameLevel = nullptr;
	ok &= check(!request(L), "no level is refused");
	g_pGameLevel = &owner;
	g_actor = nullptr;
	ok &= check(!request(L), "no actor is refused");
	g_actor = &owner;
	lua_pushinteger(L, 7);
	ok &= check(!request(L, 42, 1, 3) && lua_gettop(L) == 3, "non-table rejected without stack leak");
	lua_pop(L, 1);
	ai_state.available = true;
	std::vector<Item> items(1000);
	std::vector<std::string> entity_names;
	entity_names.reserve(items.size());
	for (size_t i = 0; i < items.size(); ++i)
	{
		items[i].id = u16(1000 + i);
		entity_names.push_back("item_distinct_" + std::to_string(i));
		owner.inv.m_all.push_back(&items[i]);
		simulator.registry.entries[items[i].id].name = entity_names.back().c_str();
	}
	const auto start = std::chrono::steady_clock::now();
	for (int i = 0; i < 1000; ++i)
		ok &= request(L);
	const double us = std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - start).count() / 1000.0;
	std::cout << "native inventory snapshot N=1000: " << us << " us/call\n";
	ok &= check(lua_objlen(L, 1) == 1000 && lua_objlen(L, 2) == 1000, "large snapshot keeps every item");
	lua_close(L);
	return ok ? 0 : 1;
}