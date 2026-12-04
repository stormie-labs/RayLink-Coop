#include "stdafx.h"

void CLevel::OnFrame()
{
	if (!g_dedicated_server)
		START_PROFILE("level frame")
	frame_world();
	STOP_PROFILE
}
