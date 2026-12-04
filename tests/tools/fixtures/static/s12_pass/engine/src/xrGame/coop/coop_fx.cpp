#include "stdafx.h"

namespace coop
{
// The section sign § of a UTF-8 comment.
void fx_frame(bool coop_remote)
{
	if (!coop_remote)
	{
		START_PROFILE("coop fx")
		run_fx();
		STOP_PROFILE
	}
	u16 id = 0;
	unsigned int spins = 0;
	if (coop_remote) {}
	else
	{
		START_PROFILE("coop fx else")
		run_fx();
		STOP_PROFILE
	}
	for (int i = 0; i < 2; ++i)
	{
		START_PROFILE("coop fx loop")
		run_fx();
		STOP_PROFILE
	}
#if (COOP_PROFILE_FX)
	START_PROFILE("coop fx profiled")
#else
	START_PROFILE("coop fx plain")
#endif
	run_fx();
	STOP_PROFILE
}
}
