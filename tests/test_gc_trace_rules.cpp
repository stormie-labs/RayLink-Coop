// Anomaly Coop unit tests: the Lua GC record of the frame probe (coop_gc_trace_rules.h). Every measured lua_gc step of either
// path folds into one frame sample: the first longest call is the peak, the last call and every completed cycle stay visible,
// thread cycles and QPC time stay apart, and a call or counter nobody measured is unknown rather than zero. The parallel loop's
// own condition, read after each call, tells why it stopped. Both modes run the same collector.
#include "test_util.h"

#include "coop_gc_trace_rules.h"

using namespace coop::gc_trace;

namespace
{
Call call(Path path, uint64_t start, uint64_t end, int result = 0, int64_t budget = 75, int64_t cycles = 100)
{
	Call c;
	c.path = path;
	c.budget = budget;
	c.limit = path == Parallel ? 25 : kUnknown;
	c.tid = 7;
	c.start = start;
	c.end = end;
	c.cycles = cycles;
	c.result = result;
	return c;
}

Loop loop(bool rendering, int64_t count, int64_t limit)
{
	Loop l;
	l.rendering = rendering;
	l.count = count;
	l.limit = limit;
	return l;
}

void add_parallel(Sample& s, uint64_t start, uint64_t end, int result, const Loop& l)
{
	Call c = call(Parallel, start, end, result);
	c.limit = l.limit;
	add(s, c, decide(Parallel, result, &l));
}
}

TEST(gc_trace_an_empty_sample_is_unknown_not_zero_cost)
{
	const Sample s;
	CHECK_EQ(s.steps, 0ull);
	CHECK_EQ(s.path, int32_t(NoPath));
	CHECK(s.stop == Stop::None);
	CHECK_EQ(s.budget, kUnknown);
	CHECK_EQ(s.call_limit, kUnknown);
	CHECK_EQ(s.steps_cycles, kUnknown);
	CHECK_EQ(s.peak_cycles, kUnknown);
	CHECK_EQ(s.heap_begin, kUnknown);
	CHECK_EQ(s.heap_end, kUnknown);
	CHECK_EQ(s.cycle_bytes, kUnknown);
}

TEST(gc_trace_the_first_longest_call_is_the_peak_and_the_last_stays_separate)
{
	Sample s;
	add_parallel(s, 100, 150, 0, loop(true, 1, 25));
	add_parallel(s, 200, 300, 0, loop(true, 2, 25));
	add_parallel(s, 400, 500, 0, loop(true, 3, 25)); // as long as the peak: the first one keeps it
	add_parallel(s, 600, 620, 0, loop(true, 4, 25));
	CHECK_EQ(s.steps, 4ull);
	CHECK_EQ(s.ticks, 270ull);
	CHECK_EQ(s.longest, 100ull);
	CHECK_EQ(s.peak_step, 2ull);
	CHECK_EQ(s.peak_start, 200ull);
	CHECK_EQ(s.peak_end, 300ull);
	CHECK_EQ(s.last_start, 600ull);
	CHECK_EQ(s.last_end, 620ull);
	CHECK_EQ(s.steps_cycles, 400ll);
	CHECK_EQ(s.peak_cycles, 100ll);
	CHECK_EQ(s.path, int32_t(Parallel));
	CHECK_EQ(s.budget, 75ll);
	CHECK_EQ(s.call_limit, 25ll);
	CHECK_EQ(s.completed, 0ull);
	CHECK_EQ(s.cycle_start, 0ull);
}

TEST(gc_trace_equal_calls_keep_the_first_as_the_peak)
{
	Sample s;
	add_parallel(s, 10, 20, 0, loop(true, 1, 25));
	add_parallel(s, 30, 40, 0, loop(true, 2, 25));
	CHECK_EQ(s.peak_step, 1ull);
	CHECK_EQ(s.peak_start, 10ull);
}

TEST(gc_trace_the_parallel_loop_stops_on_completion_limit_or_render_end)
{
	// Completion breaks the loop whatever the condition says.
	auto d = decide(Parallel, 1, nullptr);
	CHECK(d.stop == Stop::Completed && d.last);
	const Loop running = loop(true, 3, 25);
	d = decide(Parallel, 1, &running);
	CHECK(d.stop == Stop::Completed && d.last);
	// The limit decides alone: reached, the loop stops even when rendering also ended.
	for (int64_t limit : {25, 10, 5})
	{
		const Loop at_limit = loop(true, limit, limit);
		d = decide(Parallel, 0, &at_limit);
		CHECK(d.stop == Stop::Limit && d.last);
		const Loop both = loop(false, limit, limit);
		d = decide(Parallel, 0, &both);
		CHECK(d.stop == Stop::Limit && d.last);
	}
	const Loop ended = loop(false, 3, 25);
	d = decide(Parallel, 0, &ended);
	CHECK(d.stop == Stop::RenderEnd && d.last);
	// Still rendering: the loop goes on, unless its own check finds rendering ended; the reason is already right then.
	d = decide(Parallel, 0, &running);
	CHECK(d.stop == Stop::RenderEnd && !d.last);
	// A parallel call that did not report its loop cannot say why the loop stopped.
	d = decide(Parallel, 0, nullptr);
	CHECK(d.stop == Stop::None && !d.last);
	// The regular path makes one call per frame, finished cycle or not.
	d = decide(Regular, 0, nullptr);
	CHECK(d.stop == Stop::Single && d.last);
	d = decide(Regular, 1, nullptr);
	CHECK(d.stop == Stop::Single && d.last);
}

TEST(gc_trace_a_later_call_overwrites_a_provisional_stop)
{
	Sample s;
	add_parallel(s, 10, 20, 0, loop(true, 1, 3));
	CHECK(s.stop == Stop::RenderEnd);
	add_parallel(s, 30, 40, 0, loop(true, 2, 3));
	add_parallel(s, 50, 60, 0, loop(true, 3, 3));
	CHECK(s.stop == Stop::Limit);
	CHECK_EQ(s.call_limit, 3ll);
}

TEST(gc_trace_a_completed_cycle_shares_the_last_heap_read)
{
	Sample s;
	add_parallel(s, 10, 20, 0, loop(true, 1, 25));
	add_parallel(s, 30, 70, 1, loop(true, 2, 25));
	close(s, 123456, true);
	CHECK(s.stop == Stop::Completed);
	CHECK_EQ(s.completed, 1ull);
	CHECK_EQ(s.cycle_start, 30ull);
	CHECK_EQ(s.cycle_end, 70ull);
	CHECK_EQ(s.cycle_bytes, 123456ll);
	CHECK_EQ(s.heap_end, 123456ll);
	// A heap read after a call that finished nothing leaves the cycle unknown.
	Sample r;
	add(r, call(Regular, 5, 9, 0, 718), decide(Regular, 0, nullptr));
	close(r, 1000, false);
	CHECK_EQ(r.heap_end, 1000ll);
	CHECK_EQ(r.cycle_bytes, kUnknown);
	CHECK(r.stop == Stop::Single);
	CHECK_EQ(r.call_limit, kUnknown);
	CHECK_EQ(r.budget, 718ll);
}

TEST(gc_trace_mixed_last_call_without_close_has_no_final_heap)
{
	Sample s;
	add(s, call(Regular, 10, 20, 1, 718), decide(Regular, 1, nullptr));
	close(s, 1500, true);
	CHECK_EQ(s.heap_end, 1500ll);
	add_parallel(s, 30, 40, 0, loop(true, 1, 25));
	CHECK_EQ(s.path, int32_t(Mixed));
	CHECK_EQ(s.heap_end, kUnknown);
	CHECK_EQ(s.cycle_bytes, 1500ll);
}

TEST(gc_trace_mixed_paths_and_budgets_are_marked_not_hidden)
{
	Sample s;
	add(s, call(Regular, 10, 20, 0, 718), decide(Regular, 0, nullptr));
	const Loop l = loop(true, 1, 25);
	add_parallel(s, 30, 40, 0, l);
	CHECK_EQ(s.path, int32_t(Mixed));
	CHECK_EQ(s.budget, kUnknown);
	CHECK_EQ(s.steps, 2ull);
	// An unreported budget is unknown too, even when it is the only one.
	Sample u;
	Call unreported = call(Parallel, 1, 2, 0, kUnknown);
	unreported.limit = kUnknown;
	add(u, unreported, decide(Parallel, 0, nullptr));
	CHECK_EQ(u.budget, kUnknown);
	CHECK_EQ(u.call_limit, kUnknown);
}

TEST(gc_trace_a_failed_cycle_count_makes_the_sum_unknown_for_good)
{
	CHECK_EQ(cycles_between(true, 1000, true, 1600), 600ll);
	CHECK_EQ(cycles_between(true, 1000, true, 1000), 0ll); // a measured zero
	CHECK_EQ(cycles_between(false, 1000, true, 1600), kUnknown);
	CHECK_EQ(cycles_between(true, 1000, false, 1600), kUnknown);
	CHECK_EQ(cycles_between(true, 1600, true, 1000), kUnknown);
	Sample s;
	add(s, call(Parallel, 10, 50, 0, 75, kUnknown), decide(Parallel, 0, nullptr)); // the longest call lost its count
	add(s, call(Parallel, 60, 70, 0, 75, 40), decide(Parallel, 0, nullptr));
	CHECK_EQ(s.steps_cycles, kUnknown);
	CHECK_EQ(s.peak_cycles, kUnknown);
	add(s, call(Parallel, 80, 90, 0, 75, 40), decide(Parallel, 0, nullptr));
	CHECK_EQ(s.steps_cycles, kUnknown);
	Sample t;
	add(t, call(Parallel, 10, 50, 0, 75, 900), decide(Parallel, 0, nullptr));
	add(t, call(Parallel, 60, 70, 0, 75, kUnknown), decide(Parallel, 0, nullptr));
	CHECK_EQ(t.steps_cycles, kUnknown);
	CHECK_EQ(t.peak_cycles, 900ll); // the peak itself was counted
}

TEST(gc_trace_keeps_64_bit_values)
{
	const uint64_t base = (uint64_t(1) << 62) + 12345;
	const int64_t big = (int64_t(1) << 40) + 7;
	Sample s;
	add(s, call(Parallel, base, base + (uint64_t(1) << 33), 1, 75, big), decide(Parallel, 1, nullptr));
	close(s, int64_t(1) << 35, true);
	CHECK_EQ(s.peak_start, base);
	CHECK_EQ(s.longest, uint64_t(1) << 33);
	CHECK_EQ(s.steps_cycles, big);
	CHECK_EQ(s.cycle_bytes, int64_t(1) << 35);
	CHECK_EQ(cycles_between(true, base, true, base + (uint64_t(1) << 50)), int64_t(1) << 50);
	CHECK_EQ(cycles_between(true, 0, true, UINT64_MAX), kUnknown); // beyond int64
}
