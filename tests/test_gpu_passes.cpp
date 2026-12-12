// Anomaly Coop unit tests: the GPU part of the performance overlay (coop_gpu_passes_rules.h, Layers/xrRender/coop/gpu_report.h,
// xrEngine/coop/coop_perf_overlay.cpp). perf_overlay 2 shows the frame's GPU time, the video memory and the slowest passes.
// The DX11 renderer times the marks its passes carry: marks nest, and only the children of the outermost marks (or outermost
// marks without children) count as passes, so the same work is never counted twice. Results come back a few frames late,
// through a ring of frame slots; a slot the GPU did not answer in time is given up and counted. The overlay runs in every
// process with a window, in either mode, with the same numbers: nothing here depends on a session.
#include "test_util.h"

#include "coop_gpu_passes_rules.h"

#include <string>

using namespace coop::gpu_passes;

TEST(gpu_passes_narrow_names)
{
	char out[kNameSize];
	narrow(L"DEFER_SUN", out);
	CHECK_EQ(std::string(out), std::string("DEFER_SUN"));
	narrow(L"a\x00e9z", out);
	CHECK_EQ(std::string(out), std::string("a?z"));
	narrow(nullptr, out);
	CHECK_EQ(std::string(out), std::string());
	narrow(L"a_name_longer_than_thirty_one_characters_for_sure", out);
	CHECK_EQ(std::string(out).size(), size_t(kNameSize - 1));
}

TEST(gpu_passes_ticks_to_microseconds)
{
	CHECK(ticks_us(1000, 2000, 1000000) == 1000.0);
	CHECK(ticks_us(0, 27000, 27000000) == 1000.0);
	CHECK(ticks_us(2000, 1000, 1000000) < 0); // out of order
	CHECK(ticks_us(1000, 2000, 0) < 0); // a disjoint frame has no frequency
}

TEST(gpu_passes_which_marks_are_passes)
{
	static_assert(shown_as_pass(1, false) && shown_as_pass(1, true), "a child of an outermost mark");
	static_assert(shown_as_pass(0, false), "an outermost mark alone");
	static_assert(!shown_as_pass(0, true), "an outermost mark that holds others");
	static_assert(!shown_as_pass(2, false), "a grandchild is inside a shown pass");
}

TEST(gpu_passes_marks_nest_and_take_two_timestamps)
{
	FrameMarks m;
	CHECK_EQ(m.begin(L"scene"), 0);
	CHECK_EQ(m.begin(L"sun"), 2);
	CHECK_EQ(m.end(), 3);
	CHECK_EQ(m.begin(L"lights"), 4);
	CHECK_EQ(m.end(), 5);
	CHECK_EQ(m.end(), 1);
	CHECK_EQ(m.begin(L"bloom"), 6);
	CHECK_EQ(m.end(), 7);
	REQUIRE(m.count() == 4);
	CHECK_EQ(m.open(), 0u);
	CHECK(m.mark(0).has_child && m.mark(0).depth == 0 && m.mark(0).closed);
	CHECK(!m.mark(1).has_child && m.mark(1).depth == 1);
	CHECK(!m.mark(3).has_child && m.mark(3).depth == 0);
	CHECK_EQ(m.end(), -1); // an end without a begin
	m.clear();
	CHECK_EQ(m.count(), 0u);
	CHECK_EQ(m.begin(L"again"), 0);
}

TEST(gpu_passes_marks_skip_past_the_limits_with_their_ends)
{
	FrameMarks m;
	for (uint32_t i = 0; i < kMaxDepth; ++i)
		CHECK(m.begin(L"deep") >= 0);
	CHECK_EQ(m.begin(L"too deep"), -1);
	CHECK_EQ(m.end(), -1); // the end of the skipped mark
	CHECK_EQ(m.end(), int(2 * (kMaxDepth - 1) + 1)); // the innermost timed mark
	for (uint32_t i = 1; i < kMaxDepth; ++i)
		CHECK(m.end() >= 0);
	CHECK_EQ(m.open(), 0u);
	CHECK_EQ(m.skipped(), 1u);

	m.clear();
	for (uint32_t i = 0; i < kMaxMarks; ++i)
	{
		CHECK(m.begin(L"flat") >= 0);
		CHECK(m.end() >= 0);
	}
	CHECK_EQ(m.begin(L"full"), -1);
	CHECK_EQ(m.begin(L"child of full"), -1);
	CHECK_EQ(m.end(), -1);
	CHECK_EQ(m.end(), -1);
	CHECK_EQ(m.skipped(), 2u);
	CHECK_EQ(m.count(), kMaxMarks);
}

TEST(gpu_passes_slots_in_flight)
{
	Slots s;
	const uint32_t a = s.open(10);
	CHECK_EQ(a, uint32_t(10 % kSlots));
	CHECK(s.state(a) == Slots::State::Recording);
	s.close(a);
	CHECK(s.state(a) == Slots::State::Closed);
	CHECK_EQ(s.frame(a), uint64_t(10));
	s.read(a);
	CHECK(s.state(a) == Slots::State::Free);
	CHECK_EQ(s.dropped(), 0u);

	s.close(s.open(20));
	CHECK_EQ(s.open(20 + kSlots), uint32_t(20 % kSlots)); // its turn again, never read: given up
	CHECK_EQ(s.dropped(), 1u);
	s.close(3);
	CHECK(s.state(3) == Slots::State::Free); // a free slot does not close
	s.clear();
	CHECK_EQ(s.dropped(), 0u);
}

TEST(gpu_passes_tally_means_per_frame_slowest_first)
{
	Tally t;
	Report r;
	t.report(r);
	CHECK_EQ(r.frames, 0u);
	CHECK(r.frame_us < 0);

	t.add("sun", 2000);
	t.add("lights", 1000);
	t.frame(4000);
	t.add("sun", 4000);
	t.add("bloom", 1000);
	t.add("skipped", -1); // an unanswered pair adds nothing
	t.frame(6000);
	t.report(r);
	CHECK_EQ(r.frames, 2u);
	CHECK(r.frame_us == 5000.0);
	REQUIRE(r.passes == 3);
	CHECK_EQ(std::string(r.pass[0].name), std::string("sun"));
	CHECK(r.pass[0].us == 3000.0);
	CHECK_EQ(std::string(r.pass[1].name), std::string("bloom")); // equal times by name
	CHECK_EQ(std::string(r.pass[2].name), std::string("lights"));
	CHECK(r.pass[2].us == 500.0);
	t.clear();
	CHECK_EQ(t.frames(), 0u);
}

TEST(gpu_passes_tally_folds_past_the_limit_into_other)
{
	Tally t;
	char name[16];
	for (uint32_t i = 0; i < kMaxPasses + 5; ++i)
	{
		std::snprintf(name, sizeof(name), "p%u", i);
		t.add(name, 10);
	}
	t.frame(0);
	Report r;
	t.report(r);
	REQUIRE(r.passes == kMaxPasses);
	bool other = false;
	for (uint32_t i = 0; i < r.passes; ++i)
		if (std::string(r.pass[i].name) == "other")
			other = r.pass[i].us == 60.0;
	CHECK(other);
	CHECK(r.frame_us == 0.0);
}

TEST(gpu_passes_overlay_lines)
{
	Report r;
	Lines l = describe(r);
	REQUIRE(l.count == 1);
	CHECK_EQ(std::string(l.text[0]), std::string("GPU -"));

	r.vram_used = uint64_t(3000) << 20;
	r.vram_budget = uint64_t(7800) << 20;
	l = describe(r);
	CHECK_EQ(std::string(l.text[0]), std::string("GPU -  VRAM 3000 / 7800 MB"));

	r.frames = 10;
	r.frame_us = 9340;
	r.passes = 6;
	for (uint32_t i = 0; i < r.passes; ++i)
	{
		std::snprintf(r.pass[i].name, kNameSize, "pass%u", i);
		r.pass[i].us = 2000.0 - 100.0 * i;
	}
	l = describe(r);
	REQUIRE(l.count == 1 + kShown);
	CHECK_EQ(std::string(l.text[0]), std::string("GPU 9.3 ms  VRAM 3000 / 7800 MB"));
	CHECK_EQ(std::string(l.text[1]), std::string("  pass0 2.00 ms"));
	CHECK_EQ(std::string(l.text[kShown]), std::string("  pass3 1.70 ms"));
}
