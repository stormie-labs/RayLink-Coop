#include "test_util.h"
#include "coop_voice_reverb.h"

#include <array>

TEST(voice_reverb_stays_dry_without_an_environment)
{
	using namespace coop::voice_reverb;
	const Parameters dry = parameters(false, 0.6f, 0.8f, 1.5f);
	CHECK_EQ(dry.wet, 0.f);

	Processor processor;
	std::array<int32_t, kFrameSamples * 2> frame{};
	frame[0] = 1000;
	processor.process(frame.data(), kFrameSamples, dry);
	CHECK_EQ(frame[0], int32_t(1000));
	CHECK(!processor.has_tail());
}

TEST(voice_reverb_adds_a_decaying_room_echo)
{
	using namespace coop::voice_reverb;
	const Parameters room = parameters(true, 0.6f, 0.8f, 1.5f);
	CHECK(room.wet > 0.f && room.feedback > 0.f && room.feedback < 1.f);

	Processor processor;
	std::array<int32_t, kFrameSamples * 2> frame{};
	frame[0] = 10000;
	processor.process(frame.data(), kFrameSamples, room);
	CHECK(processor.has_tail());

	for (int block = 0; block < 3; ++block)
	{
		frame.fill(0);
		processor.process(frame.data(), kFrameSamples, room);
	}
	CHECK(frame[240 * 2] > 0);

	for (int block = 0; block < 100 && processor.has_tail(); ++block)
	{
		frame.fill(0);
		processor.process(frame.data(), kFrameSamples, room);
	}
	CHECK(!processor.has_tail());
}
