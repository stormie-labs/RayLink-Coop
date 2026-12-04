#pragma once

namespace coop
{
namespace s11b
{
// Only the tests call this twin: its namesake's use is not its own.
inline int twin_rule(int v)
{
	return v + 3;
}
}
}
