#include "stdafx.h"

namespace coop
{
namespace story
{
constexpr u16 kNoId = 0xffff;

u64 now_ms() { return mgr().now_ms(); }

bool unset(u16 id) { return id == 0xffff; }

u32 name_hash(const char* s)
{
	u32 h = 2166136261u;
	for (; *s; ++s)
		h = (h ^ u8(*s)) * 16777619u;
	return h;
}

CGameObject* find_go(u16 id)
{
	if (id == kNoId || !g_pGameLevel)
		return nullptr;
	CGameObject* go = smart_cast<CGameObject*>(Level().Objects.net_Find(id));
	return go && !go->getDestroy() ? go : nullptr;
}

u32 g_lines = 0;
bool log_allowed() { return ++g_lines <= 20 || (g_lines % 100) == 0; }
}
}
