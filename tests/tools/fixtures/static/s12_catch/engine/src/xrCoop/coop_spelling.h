#pragma once

#include <cstdint>

namespace coop
{
struct Spelling
{
	std::uint16_t id;
	unsigned count;
	std::uint32_t mask;
};
}
