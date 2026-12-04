#include "stdafx.h"
#include "coop_hud_text.h"

namespace coop
{
namespace survival
{
void draw_dead(char* key, const char* name)
{
	line(tr("st_coop_hud_dead", "YOU DIED").c_str(), kRed);
	const xr_string f = tr_format("st_coop_hud_reviving", "Reviving %s...", 's');
	feed("%s", name);
	toast("OK", kWhite);
	Msg("[coop] hud: drew the death screen of %s", name);
	xr_sprintf(key, "st_coop_%s", name);
}

void refuse_revive(char* why, const char* name)
{
	xr_sprintf(why, "the revive of %s is refused", name);
	Msg("! [coop] %s", why);
	line(key_text(why), kRed);
}
}
}
