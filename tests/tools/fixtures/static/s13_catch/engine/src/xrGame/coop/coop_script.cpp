#include "stdafx.h"

namespace coop
{
namespace script
{
int lua_traceback(lua_State* L)
{
	lua_getglobal(L, "debug");
	lua_getfield(L, -1, "traceback");
	lua_pushvalue(L, 1);
	lua_pushinteger(L, 2);
	lua_call(L, 2, 1);
	return 1;
}

bool run_chunk(lua_State* L, const char* text, size_t size)
{
	if (luaL_loadbuffer(L, text, size, "coop") != 0)
		return false;
	return lua_pcall(L, 0, 0, 0) == 0;
}

bool run_text(lua_State* L, const char* text)
{
	if (luaL_loadstring(L, text) != 0)
		return false;
	return luaL_dostring(L, text) == 0;
}
}
}
