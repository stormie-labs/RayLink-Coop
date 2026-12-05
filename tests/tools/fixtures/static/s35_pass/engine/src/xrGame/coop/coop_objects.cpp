#include "stdafx.h"

namespace coop
{
// Level().Objects.o_count() in a comment is no walk.
const char* kWhy = "Level().Objects.o_count()";

void sweep(const CSE_ALifeItemWeapon* w, ALife::OBJECT_VECTOR& objects)
{
	const u16 ammo = get_available_ammo_count(w, objects);
	for (u16 id : registry::ids())
		step(id, ammo);
}
}
