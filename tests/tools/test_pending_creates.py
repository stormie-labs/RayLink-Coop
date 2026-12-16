"""Exercise the Lua snapshot of this mirror's pending inventory creates."""

import subprocess

from native_slice import ROOT, build, code


def test_pending_creates(module_work):
    coop = ROOT / "engine/src/xrGame/coop"
    function = code(coop, "int lua_pending_creates(")
    binding = code(coop, "void register_inventory_lua(lua_State* L)\n")
    assert '{"pending_creates", &lua_pending_creates}' in binding
    assert "lua_api::fill(L, nullptr, fns)" in binding
    assert "requests::register_inventory_lua(L)" in code(coop, "void register_module_tables(lua_State* L)\n")
    source = r"""
#include <cassert>
#include <map>
#include <vector>
using u16 = unsigned short;
template<class T> using xr_vector = std::vector<T>;
using lua_Number = double;
static bool ready = false, locked = false;
static int g_out_lock = 0;
static std::map<u16, int> g_spec_actions;
struct xrCriticalSectionGuard {
    xrCriticalSectionGuard(int&) { assert(!locked); locked = true; }
    ~xrCriticalSectionGuard() { locked = false; }
};
bool lease_world_ready() { return ready; }
void lease_sync_world_locked() { assert(locked); }
struct lua_State { std::vector<int> ids; bool pushed = false; };
void lua_newtable(lua_State* L) { assert(!locked); L->ids.clear(); }
void lua_pushboolean(lua_State* L, int n) { assert(!locked && n); L->pushed = true; }
void lua_rawseti(lua_State* L, int table, int id) {
    assert(!locked && table == -2 && L->pushed);
    L->ids.push_back(id);
    L->pushed = false;
}
""" + function + r"""
int main() {
    lua_State l;
    g_spec_actions[77] = 1;
    g_spec_actions[65432] = 2;
    assert(lua_pending_creates(&l) == 1 && l.ids.empty());
    ready = true;
    assert(lua_pending_creates(&l) == 1);
    assert(l.ids.size() == 2 && l.ids[0] == 77 && l.ids[1] == 65432);
    g_spec_actions.erase(77);
    assert(lua_pending_creates(&l) == 1 && l.ids.size() == 1 && l.ids.front() == 65432);
    g_spec_actions.clear();
    assert(lua_pending_creates(&l) == 1 && l.ids.empty());
}
"""
    src = module_work / "pending.cpp"
    src.write_text(source, encoding="utf-8")
    runner = build(module_work, "cl /nologo /EHsc /std:c++17", [src], module_work / "pending.exe")
    subprocess.run([runner], check=True, timeout=30)
