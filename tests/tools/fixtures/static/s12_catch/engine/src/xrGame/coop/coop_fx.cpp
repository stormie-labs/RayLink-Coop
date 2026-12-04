#include "stdafx.h"

namespace coop
{
void fx_frame(bool coop_remote)
{
	if (!coop_remote)
		START_PROFILE("coop fx")
	run_fx();
	STOP_PROFILE
	if (coop_remote) {}
	else
		START_PROFILE("coop fx else")
	run_fx();
	STOP_PROFILE
	for (int i = 0; i < 2; ++i)
		START_PROFILE("coop fx loop")
	run_fx();
	STOP_PROFILE
}
}
