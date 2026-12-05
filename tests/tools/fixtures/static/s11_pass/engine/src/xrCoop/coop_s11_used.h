#pragma once

namespace coop
{
namespace s11u
{
// The engine and the tests both call this rule.
inline int used_rule(int v)
{
	return v * 2;
}

// Nothing calls this one: S11 names only what the tests alone call.
inline int never_called()
{
	return 0;
}
}
}
