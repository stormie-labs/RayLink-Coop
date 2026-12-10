#include "test_util.h"

#include "../engine/src/xrEngine/scheduler_backoff_policy.h"

#include <limits>

using scheduler_backoff::State;
using scheduler_backoff::adjust_interval;

TEST(scheduler_backoff_waits_for_repeated_slow_callbacks)
{
	State state;

	CHECK_EQ(adjust_interval(state, true, 3500, 100, 30, 1000), 100u);
	CHECK_EQ(state.consecutive_slow, 1u);
	CHECK_EQ(adjust_interval(state, true, 3500, 100, 30, 1000), 325u);
	CHECK_EQ(state.consecutive_slow, 2u);
}

TEST(scheduler_backoff_stays_inside_schedule_bounds)
{
	State state;
	std::uint32_t interval = 100;
	for (std::uint32_t sample = 0; sample < 100; ++sample)
	{
		interval = adjust_interval(state, true, 3500, 100, 30, 1000);
		CHECK(interval >= 30);
		CHECK(interval <= 1000);
	}
	CHECK_EQ(interval, 1000u);
}

TEST(scheduler_backoff_resets_after_fast_or_disabled_samples)
{
	State state;
	adjust_interval(state, true, 3500, 100, 30, 1000);
	const std::uint32_t backed_off = adjust_interval(state, true, 3500, 100, 30, 1000);
	CHECK(backed_off > 100);

	CHECK_EQ(adjust_interval(state, true, 2999, 100, 30, 1000), 100u);
	CHECK_EQ(state.consecutive_slow, 0u);
	CHECK_EQ(state.backoff_interval_ms, 0u);

	adjust_interval(state, true, 3500, 100, 30, 1000);
	CHECK_EQ(adjust_interval(state, false, 3500, 100, 30, 1000), 100u);
	CHECK_EQ(state.consecutive_slow, 0u);
}

TEST(scheduler_backoff_leaves_fixed_or_invalid_ranges_unchanged)
{
	State state;
	CHECK_EQ(adjust_interval(state, true, 5000, 20, 20, 20), 20u);
	CHECK_EQ(adjust_interval(state, true, 5000, 50, 100, 40), 50u);
	CHECK_EQ(state.backoff_interval_ms, 0u);
}

TEST(scheduler_backoff_handles_maximum_interval_without_overflow)
{
	State state;
	const std::uint32_t maximum = std::numeric_limits<std::uint32_t>::max();

	CHECK_EQ(adjust_interval(state, true, 3500, 1, 0, maximum), 1u);
	const std::uint32_t backed_off = adjust_interval(state, true, 3500, 1, 0, maximum);
	CHECK(backed_off > 1u);
	CHECK(backed_off <= maximum);
}
