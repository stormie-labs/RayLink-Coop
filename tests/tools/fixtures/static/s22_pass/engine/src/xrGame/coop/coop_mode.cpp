#include "stdafx.h"
#include "xrCoop/coop_mode.h"

namespace coop
{
namespace srv
{
Layer& layer(); // srv/coop_srv_mode.cpp
} // namespace srv
namespace hostplay
{
Layer& layer(); // hostplay/coop_hostplay_mode.cpp
} // namespace hostplay

Layer& layer_of(bool server)
{
	return server ? srv::layer() : hostplay::layer();
}
}
