#include "stdafx.h"

namespace coop
{
// A zone with a static name: PROF_EVENT_DYNAMIC would build its description on every pass.
void frame_zone()
{
	PROF_EVENT("coop frame");
	run_frame();
}
}
