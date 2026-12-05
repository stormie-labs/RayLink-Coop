#include "stdafx.h"

namespace coop
{
namespace srv
{
// The world server keeps the list of map servers it started.
u32 map_servers_started(const Servers& s)
{
	return static_cast<u32>(s.size());
}
}
}
