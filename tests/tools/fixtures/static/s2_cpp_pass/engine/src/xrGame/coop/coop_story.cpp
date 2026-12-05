#include "stdafx.h"
#include "coop_world.h"
#include "xrCoop/coop_hash.h"
#include "xrCoop/coop_ids.h"
#include "xrCoop/coop_lua_errors.h"

namespace coop
{
namespace story
{
using coop::kNoId;
constexpr u16 kNoBag = kNoId; // a domain alias of the shared mark

u64 Manager::now_ms() const { return GetTickCount64(); }

u16 low_half(u32 h) { return u16(h & 0xffff); }

lua_errors::LogBudget g_log{20}; // the module's log lines: the first 20, then every 100th

void on_drop(u16 id)
{
	const u32 tag = fnv1a32("story");
	CInventoryItem* item = smart_cast<CInventoryItem*>(world::object_here(id));
	if (!item && g_log.allow())
		Msg("[coop] story: item %u of %u is gone (#%u)", u32(id), tag, u32(g_log.count()));
}

bool every_hundredth(u32 n) { return n <= 8 && n % 100 == 0; }
bool two_counters(u32 a, u32 b) { return a <= 20 || b % 100 == 0; }
static constexpr u16 kNoTarget = coop::kNoId;

CObject* shown(u16 id)
{
	CObject* o = Level().Objects.net_Find(id);
	if (!o)
		return nullptr;
	o->setVisible(true);
	return o;
}
}
}
