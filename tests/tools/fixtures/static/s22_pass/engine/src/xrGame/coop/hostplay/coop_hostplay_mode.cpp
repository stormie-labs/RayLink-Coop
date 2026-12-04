#include "stdafx.h"
#include "xrCoop/coop_mode.h"

namespace coop
{
namespace hostplay
{
Layer& layer()
{
	static HostplayLayer l;
	return l;
}
}
}
