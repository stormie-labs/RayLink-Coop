#include "stdafx.h"

namespace coop
{
namespace survival
{
void draw_revive(char* buf, const char* name, u32 pct)
{
	xr_sprintf(buf, "Reviving %s... %u%%", name, pct);
	line(buf, kWhite);
	toast("Press F to revive", kYellow);
}
}
}
