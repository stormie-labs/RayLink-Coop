#pragma once

namespace coop
{
namespace world_server
{
// The launcher's port follows this header; the tests pin it.
inline int port_candidates(int preferred)
{
	return preferred;
}
}
}
