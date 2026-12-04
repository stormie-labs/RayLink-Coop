#pragma once

namespace coop
{
namespace s11
{
// Only the tests call this rule.
inline int tested_only(int v)
{
	return v + 1;
}
}
}
