#include "stdafx.h"
#include <atomic>

namespace coop
{
namespace router
{
std::atomic<int> g_writer_gate{0};
static std::atomic<int> g_flips{0};
}
}
