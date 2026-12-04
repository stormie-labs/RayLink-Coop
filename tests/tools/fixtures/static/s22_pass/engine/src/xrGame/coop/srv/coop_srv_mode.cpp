#include "stdafx.h"
#include "xrCoop/coop_mode.h"

namespace coop
{
namespace srv
{
Layer& layer()
{
	static ServerLayer l;
	return l;
}
}
}
