// Anomaly Coop unit tests: frame pacing smoothing (xrEngine/frame_pacing.h, xrEngine/coop/coop_frame_pacing.cpp). With
// frame_pacing_smooth 1 a frame that is ready early waits until the interval most recent frames need has passed, so 10 ms and
// 20 ms frames stop alternating; a slow frame goes on at once, a gap starts over, and nothing holds the game below 20 frames a
// second. The setting is off by default, and off it changes nothing. It is the player's own and works the same in either mode;
// a server's process has no window and never paces.
#include "test_util.h"

#include "../engine/src/xrEngine/frame_pacing.h"

using frame_pacing::Smoother;

namespace
{
// One frame of `work_us` after the previous release; returns the hold and releases the frame after it.
uint64_t frame(Smoother& s, uint64_t& clock, uint64_t work_us)
{
	clock += work_us;
	const uint64_t hold = s.arrive(clock);
	clock += hold;
	s.released(clock);
	return hold;
}
} // namespace

TEST(frame_pacing_holds_nothing_before_it_knows_the_frames)
{
	Smoother s;
	CHECK_EQ(s.arrive(1000), uint64_t(0)); // no release yet
	uint64_t clock = 1000;
	s.released(clock);
	for (uint32_t i = 1; i < frame_pacing::kMinSamples; ++i)
		CHECK_EQ(frame(s, clock, i % 2 ? 10000 : 20000), uint64_t(0));
	CHECK_EQ(s.count(), frame_pacing::kMinSamples - 1);
}

TEST(frame_pacing_evens_out_alternating_frames)
{
	Smoother s;
	uint64_t clock = 0;
	s.released(clock);
	for (uint32_t i = 0; i < frame_pacing::kSamples; ++i)
		frame(s, clock, i % 2 ? 10000 : 20000);
	CHECK_EQ(s.target(), uint64_t(20000));
	CHECK_EQ(frame(s, clock, 10000), uint64_t(10000)); // an early frame waits for the interval
	CHECK_EQ(frame(s, clock, 20000), uint64_t(0));
	CHECK_EQ(frame(s, clock, 40000), uint64_t(0)); // a slow frame goes on at once
	CHECK_EQ(s.target(), uint64_t(20000)); // the holds never feed back into the interval
}

TEST(frame_pacing_gap_starts_over)
{
	Smoother s;
	uint64_t clock = 0;
	s.released(clock);
	for (uint32_t i = 0; i < frame_pacing::kSamples; ++i)
		frame(s, clock, 10000);
	CHECK_EQ(frame(s, clock, frame_pacing::kGapUs), uint64_t(0));
	CHECK_EQ(s.count(), 0u);
	CHECK_EQ(frame(s, clock, 5000), uint64_t(0)); // released again, counting anew
	CHECK_EQ(s.count(), 1u);
}

TEST(frame_pacing_never_holds_below_twenty_frames_a_second)
{
	static_assert(frame_pacing::kMaxTargetUs == 50000, "20 frames a second");
	Smoother s;
	uint64_t clock = 0;
	s.released(clock);
	for (uint32_t i = 0; i < frame_pacing::kSamples; ++i)
		frame(s, clock, i % 4 ? 60000 : 30000);
	CHECK(s.target() > frame_pacing::kMaxTargetUs);
	CHECK_EQ(frame(s, clock, 30000), uint64_t(0));
	s.clear();
	CHECK_EQ(s.arrive(clock + 1000), uint64_t(0));
	CHECK_EQ(s.target(), uint64_t(0));
}
