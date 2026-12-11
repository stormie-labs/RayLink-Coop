// Anomaly Coop unit tests: the numbers of the performance overlay (coop_frame_stats_rules.h, xrEngine/coop/coop_perf_overlay.cpp).
// The overlay keeps the latest frame intervals in a fixed ring and summarises the last five seconds of them with the definitions
// of the frame series tools: mean = window / frames, "1% low" = the reciprocal mean of the slowest ceil(N/100) intervals,
// percentiles by nearest rank, a spike = twice the median or more. A second without a drawn frame (a load, a minimised window)
// starts a new window instead of showing as one giant frame. The overlay is drawn by every process with a window, in either
// mode, with the same numbers: nothing here depends on a session.
#include "test_util.h"

#include "coop_frame_stats_rules.h"

#include <cstring>
#include <vector>

using namespace coop::frame_stats;

namespace
{
std::vector<uint32_t> g_scratch(kCapacity);

Summary of(const Ring& ring, uint64_t window_us = kWindowUs)
{
	return summarize(ring, g_scratch.data(), window_us);
}

bool has(const Lines& lines, const char* text)
{
	for (uint32_t i = 0; i < lines.count; ++i)
		if (std::strstr(lines.text[i], text))
			return true;
	return false;
}
} // namespace

TEST(frame_stats_ring_keeps_the_newest_intervals_and_wraps)
{
	Ring ring;
	CHECK_EQ(ring.size(), 0u);
	for (uint32_t i = 1; i <= kCapacity + 5; ++i)
		REQUIRE(ring.push(i));
	CHECK_EQ(ring.size(), kCapacity);
	CHECK_EQ(ring.newest(0), kCapacity + 5);
	CHECK_EQ(ring.newest(kCapacity - 1), 6u); // the five oldest were overwritten
}

TEST(frame_stats_a_gap_of_a_second_empties_the_ring_and_is_no_frame)
{
	Ring ring;
	ring.push(16000);
	ring.push(17000);
	CHECK(!ring.push(kGapUs));
	CHECK_EQ(ring.size(), 0u);
	CHECK(ring.push(kGapUs - 1)); // just under a second is a (very slow) frame
	CHECK_EQ(ring.size(), 1u);
}

TEST(frame_stats_an_empty_ring_summarises_to_nothing)
{
	Ring ring;
	const Summary s = of(ring);
	CHECK_EQ(s.frames, 0u);
	CHECK_EQ(s.span_us, uint64_t(0));
	CHECK(per_second(s.frames, s.span_us) == 0.0);
}

TEST(frame_stats_a_steady_rate_gives_its_fps_and_no_spikes)
{
	Ring ring;
	for (int i = 0; i < 600; ++i)
		ring.push(10000); // 100 fps
	const Summary s = of(ring);
	CHECK_EQ(s.frames, 500u); // five seconds of it, not all 600
	CHECK_EQ(s.span_us, uint64_t(5000000));
	CHECK_EQ(s.mean_us, 10000u);
	CHECK_EQ(s.p50_us, 10000u);
	CHECK_EQ(s.p99_us, 10000u);
	CHECK_EQ(s.max_us, 10000u);
	CHECK_EQ(s.low1_us, 10000u);
	CHECK_EQ(s.spikes, 0u);
	CHECK(per_second(s.frames, s.span_us) == 100.0);
}

TEST(frame_stats_one_percent_low_is_the_mean_of_the_slowest_hundredth)
{
	Ring ring;
	// 200 frames: 197 of 10 ms and three of 40, 30 and 20 ms; ceil(200/100) = 2 slowest: 40 and 30 -> 35 ms
	for (int i = 0; i < 197; ++i)
		ring.push(10000);
	ring.push(40000);
	ring.push(30000);
	ring.push(20000);
	const Summary s = of(ring);
	CHECK_EQ(s.frames, 200u);
	CHECK_EQ(s.low1_us, 35000u);
	CHECK_EQ(s.max_us, 40000u);
	CHECK_EQ(s.p50_us, 10000u);
	CHECK_EQ(s.p99_us, 20000u); // nearest rank: the 198th of 200 sorted, the first above the 197 of 10 ms
	CHECK_EQ(s.spikes, 3u);     // 20, 30 and 40 ms are each at least twice the 10 ms median
}

TEST(frame_stats_the_window_takes_at_least_the_newest_frame)
{
	Ring ring;
	ring.push(10000);
	ring.push(900000); // one frame longer than a short window
	const Summary s = of(ring, 100000);
	CHECK_EQ(s.frames, 1u);
	CHECK_EQ(s.max_us, 900000u);
}

TEST(frame_stats_the_summary_leaves_the_ring_in_order)
{
	Ring ring;
	ring.push(30000);
	ring.push(10000);
	ring.push(20000);
	of(ring);
	CHECK_EQ(ring.newest(0), 20000u);
	CHECK_EQ(ring.newest(1), 10000u);
	CHECK_EQ(ring.newest(2), 30000u);
}

TEST(frame_stats_the_text_is_rewritten_four_times_a_second)
{
	CHECK(refresh_due(0, 0, true)); // the first draw always writes
	CHECK(!refresh_due(kRefreshUs - 1, 0, false));
	CHECK(refresh_due(kRefreshUs, 0, false));
	CHECK(refresh_due(5, 10, false)); // a clock read out of order writes again instead of waiting forever
}

TEST(frame_stats_compact_text_is_one_line_of_fps_frame_time_and_low)
{
	Ring ring;
	for (int i = 0; i < 300; ++i)
		ring.push(10000);
	const Lines lines = describe(of(ring), 1, 0);
	REQUIRE(lines.count == 1);
	CHECK(has(lines, "FPS 100"));
	CHECK(has(lines, "10.0 ms"));
	CHECK(has(lines, "1% 100"));
}

TEST(frame_stats_detailed_text_adds_percentiles_spikes_and_memory)
{
	Ring ring;
	for (int i = 0; i < 197; ++i)
		ring.push(10000);
	ring.push(40000);
	ring.push(30000);
	ring.push(20000);
	const Lines lines = describe(of(ring), 2, 4096);
	CHECK_EQ(lines.count, 4u);
	CHECK(has(lines, "p99 20.0"));
	CHECK(has(lines, "max 40.0"));
	CHECK(has(lines, "spikes 3"));
	CHECK(has(lines, "RAM 4096 MB"));
	CHECK_EQ(describe(of(ring), 2, 0).count, 3u); // memory unknown: no line
}

TEST(frame_stats_no_frames_yet_shows_a_dash_and_off_shows_nothing)
{
	Ring ring;
	const Lines lines = describe(of(ring), 2, 0);
	REQUIRE(lines.count == 1);
	CHECK(has(lines, "FPS -"));
	CHECK_EQ(describe(of(ring), 0, 0).count, 0u);
}

TEST(frame_stats_settings_are_clamped)
{
	static_assert(detail_of(-1) == 0 && detail_of(1) == 1 && detail_of(3) == 2, "perf_overlay is 0..2");
	static_assert(corner_of(7) == Corner::BottomRight && corner_of(-2) == Corner::TopLeft && corner_of(1) == Corner::TopRight,
		"perf_overlay_pos is 0..3");
}
