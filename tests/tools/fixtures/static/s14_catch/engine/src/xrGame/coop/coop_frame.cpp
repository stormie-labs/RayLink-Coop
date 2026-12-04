#include "stdafx.h"

namespace coop
{
void frame_zone(const char* name)
{
	PROF_EVENT_DYNAMIC(name);
	run_frame();
}
}
