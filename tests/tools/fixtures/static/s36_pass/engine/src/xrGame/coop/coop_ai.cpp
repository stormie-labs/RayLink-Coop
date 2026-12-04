#include "stdafx.h"

namespace coop
{
// mode().decides_world() || mode().leads_level() spelled in a comment
const char* kWhy = "mode().decides_world() || mode().leads_level()";

void think()
{
	if (mode().decides_here())
		step(0);
	if (mode().decides_world() && mode().leads_level())
		step(1);
	if (!mode().decides_world() || !mode().leads_level())
		step(2);
	if (mode().decides_world() || mode().is_client())
		step(3);
}
}
