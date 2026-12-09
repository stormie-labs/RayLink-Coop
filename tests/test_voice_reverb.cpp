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
	std::array<int32_t, kFrameSamples * 2> send{};
	std::array<int32_t, kFrameSamples * 2> wet{};
	send[0] = 1000;
	processor.process(send.data(), wet.data(), kFrameSamples, dry);
	CHECK_EQ(send[0], int32_t(1000));
	CHECK_EQ(wet[0], int32_t(0));
	CHECK(!processor.has_tail());
}

TEST(voice_reverb_environment_changes_are_confirmed_and_faded)
{
	using namespace coop::voice_reverb;
	EnvironmentGate gate;
	CHECK_EQ(gate.update(true, true, 0), 0.f);
	CHECK_EQ(gate.update(true, true, 349), 0.f);
	const float entering = gate.update(true, true, 350);
	CHECK(entering > 0.f && entering < 1.f);
	const float indoor = gate.update(true, true, 400);
	CHECK(indoor > entering);
	gate.update(false, true, 400);
	const float before_exit = gate.update(false, true, 749);
	const float exiting = gate.update(false, true, 750);
	CHECK(before_exit > indoor);
	CHECK(exiting < before_exit);
}

TEST(voice_reverb_adds_diffuse_room_ambience_without_a_slapback)
{
	using namespace coop::voice_reverb;
	const Parameters room = parameters(kEaxEnvironmentRoom, 0.3162f, 0.2805f, 0.5f,
		0.65f, 0.7f, 0.8f, 0.85f, 0.12f, 0.01f, 0.02f);
	CHECK(room.wet > 0.f && room.feedback > 0.f && room.feedback < 1.f);
	CHECK(room.wet < 0.12f);
	CHECK(room.damping > 0.f && room.damping < 1.f);
	CHECK(room.diffusion > 0.f && room.diffusion <= 1.f);
	CHECK(room.density > 0.f && room.density <= 1.f);

	Processor processor;
	std::array<int32_t, kFrameSamples * 2> send{};
	std::array<int32_t, kFrameSamples * 2> wet{};
	std::array<int64_t, 16> window_energy{};
	bool stereo_width = false;
	int32_t peak = 0;
	constexpr size_t window_samples = kSampleRate / 100;

	for (size_t block = 0; block < 80; ++block)
	{
		send.fill(0);
		wet.fill(0);
		if (block == 0)
			send[0] = send[1] = 10000;
		processor.process(send.data(), wet.data(), kFrameSamples, room);
		if (block == 0)
			CHECK_EQ(send[0], int32_t(10000));
		for (size_t i = 0; i < kFrameSamples; ++i)
		{
			const size_t sample = block * kFrameSamples + i;
			const int32_t left = wet[i * 2];
			const int32_t right = wet[i * 2 + 1];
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

TEST(voice_reverb_stops_sending_but_drains_its_tail)
{
	using namespace coop::voice_reverb;
	const Parameters room = parameters(kEaxEnvironmentRoom, 0.3162f, 0.2805f, 0.5f);
	const Parameters dry{};
	Processor processor;
	std::array<int32_t, kFrameSamples * 2> send{};
	std::array<int32_t, kFrameSamples * 2> wet{};
	send[0] = send[1] = 10000;
	processor.process(send.data(), wet.data(), kFrameSamples, room);
	CHECK(processor.has_tail());

	send.fill(0);
	processor.process(send.data(), wet.data(), kFrameSamples, dry);
	CHECK(processor.has_tail());
	for (int block = 0; block < 100 && processor.has_tail(); ++block)
	{
		wet.fill(0);
		processor.process(send.data(), wet.data(), kFrameSamples, dry);
	}
	CHECK(!processor.has_tail());
}

TEST(voice_reverb_uses_eax_spectral_and_diffusion_parameters)
{
	using namespace coop::voice_reverb;
	const Parameters dark = parameters(kEaxEnvironmentRoom, 0.4f, 0.3f, 0.5f,
		0.2f, 0.4f, 0.5f, 0.3f, 0.1f, 0.01f, 0.02f);
	const Parameters bright = parameters(kEaxEnvironmentRoom, 0.4f, 0.3f, 0.5f,
		0.9f, 1.4f, 0.9f, 0.9f, 0.2f, 0.03f, 0.04f);
	CHECK(dark.wet > 0.f);
	CHECK(bright.wet > dark.wet);
	CHECK(dark.damping < bright.damping);
	CHECK(dark.diffusion < bright.diffusion);
	CHECK(dark.density < bright.density);
}
