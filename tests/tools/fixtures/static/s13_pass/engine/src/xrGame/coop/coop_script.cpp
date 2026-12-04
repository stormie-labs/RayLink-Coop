#include "stdafx.h"
#include "xrCoop/coop_lua_fn.h"

namespace coop
{
namespace script
{
// The rank budget of a story step: the Lua side answers through the shared bridge.
bool call_rank(lua_State* L, int ref, int& rank)
{
	const luafn::Fail f = luafn::call(L, ref, &luafn::traceback, 0, 1, rank);
	return f == luafn::Fail::None;
}
}
}
