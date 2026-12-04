#include "stdafx.h"
#include "alife_simulator.h"

namespace coop
{
namespace router
{
bool writer_refuses(u16 id);
[[nodiscard]] bool writes_here(u16 id);
}
}

extern u32 g_coop_writes;

void CALifeSimulator__release(CALifeSimulator* self, u16 id)
{
	extern u32 g_coop_reads;
	if (coop::router::writer_refuses(id))
		return;
	++g_coop_writes;
	++g_coop_reads;
	self->release(id);
}
