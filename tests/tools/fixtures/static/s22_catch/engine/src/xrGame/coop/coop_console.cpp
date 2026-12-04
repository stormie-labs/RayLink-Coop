#include "stdafx.h"
#include "xrCoop/coop_mode.h"

namespace coop
{
namespace srv
{
Layer& layer();
}

void register_layers_console()
{
	srv::layer().register_console();
}
}
