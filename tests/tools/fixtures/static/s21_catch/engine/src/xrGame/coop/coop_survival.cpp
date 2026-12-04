#include "stdafx.h"

namespace coop
{
namespace
{
class CCC_CoopHurtMe : public IConsole_Command
{
public:
	CCC_CoopHurtMe(LPCSTR N) : IConsole_Command(N) { bEmptyArgsHandled = true; }
	void Execute(LPCSTR) override { hurt_local_actor(); }
	void Info(TInfo& I) override { xr_strcpy(I, "test: drop my health by half"); }
};

class CCC_CoopWoundMe : public IConsole_Command
{
public:
	CCC_CoopWoundMe(LPCSTR N) : IConsole_Command(N) { bEmptyArgsHandled = true; }
	void Execute(LPCSTR) override { wound_local_actor(); }
};
} // namespace

void register_survival_console()
{
	CMD1(CCC_CoopHurtMe, "coop_hurt_me");
	Console->AddCommand(xr_new<CCC_CoopWoundMe>("coop_wound_me"));
	CMD1(CCC_CoopStatus, "coop_status");
}
}
