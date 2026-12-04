#include "stdafx.h"

namespace coop
{
void think()
{
	if (mode().decides_world() || mode().leads_level())
		step(0);
	if (!mode().decides_world() && !mode().leads_level())
		return;
	if (mode().leads_level() || mode().decides_world())
		step(1);
	if (coop::mode().decides_world() || coop::mode().leads_level())
		step(2);
	if (!mode().leads_level() && !mode().decides_world())
		return;
	if (mode().decides_world() ||
	    mode().leads_level())
		step(3);
}
}
