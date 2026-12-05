#include "stdafx.h"
#include "coop_s11_used.h"

namespace coop
{
// The engine asks the script for its value and keeps the rule the tests check too.
int s11_value(lua_State* L)
{
	luafn::call_named(L, "coop_s11_live", "from_engine", nullptr, push, 0, read, error);
	return s11u::used_rule(2);
}
}
