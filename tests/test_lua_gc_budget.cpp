#include "test_util.h"

#include "coop_lua_gc_budget.h"

using coop::lua_gc_budget::Controller;

TEST(lua_gc_budget_starts_at_a_bounded_opt_in_slice)
{
	Controller budget;
	CHECK_EQ(budget.slice_us(), coop::lua_gc_budget::kInitialSliceUs);
	CHECK(budget.slice_us() >= coop::lua_gc_budget::kMinSliceUs);
	CHECK(budget.slice_us() <= coop::lua_gc_budget::kMaxSliceUs);
}

TEST(lua_gc_budget_increases_when_debt_pressure_rises)
{
	Controller budget;
	budget.observe(0, 100, 2000, 0);
	const int before = budget.slice_us();
	budget.observe(0, 125, 2000, 0);
	CHECK(budget.slice_us() > before);
}

TEST(lua_gc_budget_increases_when_userdata_pressure_grows)
{
	Controller budget;
	budget.observe(0, 0, 4096, 100);
	const int before = budget.slice_us();
	budget.observe(0, 0, 4096, 125);
	CHECK(budget.slice_us() > before);
}

TEST(lua_gc_budget_increases_when_userdata_is_a_large_heap_fraction)
{
	Controller budget;
	budget.observe(0, 0, 4096, 1024);
	CHECK(budget.slice_us() > coop::lua_gc_budget::kInitialSliceUs);
}

TEST(lua_gc_budget_reduces_slice_after_a_large_indivisible_overrun)
{
	Controller budget;
	const int before = budget.slice_us();
	budget.observe(before * 2, 0, 2000, 0);
	CHECK(budget.slice_us() < before);
}

TEST(lua_gc_budget_stays_within_limits_under_sustained_pressure_and_idle)
{
	Controller budget;
	for (int i = 0; i < 100; ++i)
	{
		budget.observe(0, 1000, 4000, 0);
		CHECK(budget.slice_us() <= coop::lua_gc_budget::kMaxSliceUs);
	}
	CHECK_EQ(budget.slice_us(), coop::lua_gc_budget::kMaxSliceUs);

	for (int i = 0; i < 100; ++i)
	{
		budget.observe(0, 0, 4000, 0);
		CHECK(budget.slice_us() >= coop::lua_gc_budget::kMinSliceUs);
	}
	CHECK_EQ(budget.slice_us(), coop::lua_gc_budget::kMinSliceUs);
}

TEST(lua_gc_budget_reset_restores_the_initial_experimental_target)
{
	Controller budget;
	budget.observe(0, 1000, 4000, 0);
	budget.reset();
	CHECK_EQ(budget.slice_us(), coop::lua_gc_budget::kInitialSliceUs);
	budget.observe(0, 0, 4000, 0);
	CHECK(budget.slice_us() < coop::lua_gc_budget::kInitialSliceUs);
}
