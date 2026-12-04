#include "stdafx.h"

namespace coop
{
void sweep()
{
	for (u32 i = 0, n = Level().Objects.o_count(); i < n; ++i)
		step(i);
	for (u32 i = 0, n = g_pGameLevel->Objects.o_count(); i < n; ++i)
		step(i);
	auto& objects = Level().Objects;
	for (u32 i = 0, n = objects.o_count(); i < n; ++i)
		step(i);
	CObjectList* list = &g_pGameLevel->Objects;
	for (u32 i = 0, n = list->o_count(); i < n; ++i)
		step(i);
}
}
