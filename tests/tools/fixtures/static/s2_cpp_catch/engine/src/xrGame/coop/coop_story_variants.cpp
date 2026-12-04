#include "stdafx.h"

namespace coop
{
namespace variants
{
constexpr u16 kNoId = 0xffffu;
constexpr u16 kNoId(0xffff);
const ALife::_OBJECT_ID kNoId =
	0xffff;
constexpr auto kNoId = u16(-1);

bool budget_reversed(u32& n) { return n % 100 == 0 || ++n <= 20; }
bool budget_less(u32 n) { return n < 21 || n % 100 == 0; }
bool budget_parenthesised(u32 n) { return (n <= 20) || (n % 100 == 0); }
bool budget_not(u32 n) { return n <= 20 || !(n % 100); }
bool budget_zero_first(u32 n) { return n <= 20 || 0 == n % 100; }
bool budget_every(u32 n) { return n <= 20 || n % lua_errors::kLineEvery == 0; }
bool budget_unsigned(u32 n) { return n <= 20 || n % 100u == 0; }
bool budget_element(u32* n, int i) { return n[i] <= 8 || n[i] % 100 == 0; }

CGameObject* lookup_auto(u16 id)
{
	if (!g_pGameLevel)
		return nullptr;
	auto o = smart_cast<CGameObject*>(Level().Objects.net_Find(id));
	return o && !o->getDestroy() ? o : nullptr;
}

CObject* lookup_const(u16 id)
{
	if (!g_pGameLevel)
	{
		return nullptr;
	}
	CObject* const o = g_pGameLevel->Objects.net_Find(id);
	if (o == nullptr || o->getDestroy())
		return nullptr;
	return o;
}

CObject* lookup_two_ifs(u16 id)
{
	if (!g_pGameLevel)
		return nullptr;
	CObject* o = Level().Objects.net_Find(id);
	if (!o)
		return nullptr;
	if (o->getDestroy())
		return nullptr;
	return o;
}

CObject* lookup_parenthesised(u16 id)
{
	if (!g_pGameLevel)
		return nullptr;
	CObject* o = Level().Objects.net_Find(id);
	return (o && !o->getDestroy()) ? o : nullptr;
}

inline u64 clock_now() noexcept { return mgr().now_ms(); }
u64 manager_now() { return Manager::get().now_ms(); }
}
}
