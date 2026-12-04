#pragma once

#include <cstdint>

namespace coop
{
namespace lua_errors
{
constexpr uint64_t kLineEvery = 100;

// Is the `count`-th line of a kind (1 = the first) written?
constexpr bool line_allowed(uint64_t count, uint64_t burst) { return count <= burst || count % kLineEvery == 0; }

// The count of one kind of line and its budget.
class LogBudget
{
public:
	explicit constexpr LogBudget(uint64_t burst) : m_burst(burst) {}
	bool allow() { return line_allowed(++m_count, m_burst); }
	uint64_t count() const { return m_count; }

private:
	uint64_t m_burst;
	uint64_t m_count = 0;
};
}
}
