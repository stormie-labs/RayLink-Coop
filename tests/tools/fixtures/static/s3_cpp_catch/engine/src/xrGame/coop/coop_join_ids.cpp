#include "stdafx.h"
#include "coop_join.h"

namespace coop
{
namespace join
{
u16 to_host_id(u16 id) { return join::to_host(id); }

u16 same_id(u16 id) { return id; }

bool writer_refuses(u16 id, u32 cat)
{
	return router::writer_refuses(id, cat);
}

// Converts an id for the wire (the bridge reads the host's numbering).
u16 wire_id(u16 id) { return to_host(id); }

bool l_is_host() { return mgr().is_host(); }

bool compares_mapless() { return mode().leads_level(); }

void forget(u16 id) { join::forget(id); }

void Ledger::drop(u16 id, u32 cat)
{
	router::drop(id, cat);
}
}
}
