#pragma once

namespace coop
{
namespace luafn
{
// The message handler of every protected call: the message with the Lua stack under it.
inline int traceback(lua_State* L)
{
	lua_getglobal(L, "debug");
	lua_getfield(L, -1, "traceback");
	lua_pushvalue(L, 1);
	lua_call(L, 1, 1);
	return 1;
}

inline Fail call(lua_State* L, int ref, int (*handler)(lua_State*), int args, int results, int& out)
{
	lua_pushcfunction(L, handler);
	lua_rawgeti(L, LUA_REGISTRYINDEX, ref);
	if (lua_pcall(L, args, results, -2 - args) != 0)
		return Fail::Raised;
	out = int(lua_tointeger(L, -1));
	return Fail::None;
}
}
}
