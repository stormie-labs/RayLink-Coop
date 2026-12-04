#include "stdafx.h"
#include "alife_simulator.h"
#include "coop/coop_router.h"

extern u32 g_stock_releases;

void CALifeSimulator__release(CALifeSimulator* self, u16 id)
{
	if (coop::router::writer_refuses(id))
		return;
	++g_stock_releases;
	self->release(id);
}
