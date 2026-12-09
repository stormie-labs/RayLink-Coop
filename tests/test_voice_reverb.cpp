#include "test_util.h"
#include "coop_voice_reverb.h"

#include <array>

TEST(voice_reverb_rejects_outdoor_environments)
{
	using namespace coop::voice_reverb;
	CHECK(!is_indoor_environment(kEaxEnvironmentForest));
	CHECK(!is_indoor_environment(kEaxEnvironmentCity));
	CHECK(!is_indoor_environment(kEaxEnvironmentAlley));
	CHECK(!is_indoor_environment(kEaxEnvironmentParkingLot));
	CHECK(is_indoor_environment(kEaxEnvironmentRoom));
	CHECK(is_indoor_environment(kEaxEnvironmentSewerPipe));

	const Parameters dry = parameters(kEaxEnvironmentForest, 0.3162f, 0.7682f, 1.49f);
	CHECK_EQ(dry.wet, 0.f);

	Processor processor;
	std::array<int32_t, kFrameSamples * 2> frame{};
	frame[0] = 1000;
	processor.process(frame.data(), kFrameSamples, dry);
	CHECK_EQ(frame[0], int32_t(1000));
	CHECK(!processor.has_tail());
}

TEST(voice_reverb_adds_diffuse_room_ambience_without_a_slapback)
{
	using namespace coop::voice_reverb;
	const Parameters room = parameters(kEaxEnvironmentRoom, 0.3162f, 0.2805f, 0.5f);
	CHECK(room.wet > 0.f && room.feedback > 0.f && room.feedback < 1.f);
	CHECK(room.wet < 0.12f);

	Processor processor;
	std::array<int32_t, kFrameSamples * 2> frame{};
	std::array<int64_t, 16> window_energy{};
	bool stereo_width = false;
	int32_t peak = 0;
	constexpr size_t window_samples = kSampleRate / 100;

	for (size_t block = 0; block < 80; ++block)
	{
		frame.fill(0);
		if (block == 0)
			frame[0] = frame[1] = 10000;
		processor.process(frame.data(), kFrameSamples, room);
		for (size_t i = 0; i < kFrameSamples; ++i)
		{
			const size_t sample = block * kFrameSamples + i;
			const int32_t left = frame[i * 2];
			const int32_t right = frame[i * 2 + 1];
			peak = std::max(peak, std::max(std::abs(left), std::abs(right)));
			if (sample >= window_samples && sample < window_samples * window_energy.size())
				window_energy[sample / window_samples] += std::abs(left) + std::abs(right);
			stereo_width = stereo_width || left != right;
		}
	}

	size_t active_windows = 0;
	for (size_t i = 1; i < window_energy.size(); ++i)
		active_windows += window_energy[i] != 0;
	CHECK(active_windows >= 8);
	CHECK(stereo_width);
	CHECK(peak <= 10000);
	CHECK(!processor.has_tail());
}
