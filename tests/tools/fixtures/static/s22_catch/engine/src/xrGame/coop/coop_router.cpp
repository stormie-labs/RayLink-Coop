#include "stdafx.h"
#include "coop_router.h"

u32 g_coop_writes = 0;
u32 g_coop_reads = 0;

namespace coop
{
namespace router
{
bool writes_here(u16 id);

bool writer_refuses(u16 id)
{
	return id != 0 && !writes_here(id);
}

bool writes_here(u16 id)
{
	return id < 100;
}
}
}
