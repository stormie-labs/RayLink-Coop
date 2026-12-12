#include "test_util.h"
#include "coop_voice_acoustic_rules.h"

#include <array>

TEST(voice_reverb_rejects_outdoor_environments)
{
	using namespace coop::voice_acoustic;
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

TEST(voice_reverb_resolves_the_stock_room_preset_with_a_generic_eax_id)
{
	using namespace coop::voice_acoustic;
	const auto room = environment_id(0, "room");
	CHECK_EQ(room, kEaxEnvironmentRoom);
	CHECK(parameters(room, 1.f, 0.28054f, 1.f).wet > 0.f);
	CHECK(!is_indoor_environment(environment_id(0, "mountains")));
	CHECK(!is_indoor_environment(environment_id(0, "default")));
	CHECK(!is_indoor_environment(environment_id(0, nullptr)));
	CHECK(!is_indoor_environment(environment_id(kEaxEnvironmentForest, "room")));
}

TEST(voice_reverb_environment_changes_are_confirmed_and_faded)
{
	using namespace coop::voice_acoustic;
	EnvironmentGate gate{true};
	CHECK_EQ(gate.update(false, true, 0), 0.f);
	CHECK_EQ(gate.update(true, true, 100), 0.f);
	CHECK_EQ(gate.update(true, true, 449), 0.f);
	const float entering = gate.update(true, true, 450);
	CHECK(entering > 0.f && entering < 1.f);
	const float indoor = gate.update(true, true, 500);
	CHECK(indoor > entering);
	gate.update(false, true, 500);
	const float before_exit = gate.update(false, true, 849);
	const float exiting = gate.update(false, true, 850);
	CHECK(before_exit > indoor);
	CHECK(exiting < before_exit);
}

TEST(voice_reverb_uses_the_current_room_for_the_first_short_phrase)
{
	using namespace coop::voice_acoustic;
	EnvironmentGate gate{true};
	CHECK_EQ(gate.update(true, false, 0), 0.f);
	CHECK_EQ(gate.update(true, true, 20), 1.f);
	CHECK_EQ(gate.update(true, true, 40), 1.f);
	CHECK_EQ(gate.update(false, true, 900), 0.f);
	CHECK_EQ(gate.update(true, true, 1800), 1.f);
}

TEST(voice_reverb_adds_diffuse_room_ambience_without_a_slapback)
{
	using namespace coop::voice_acoustic;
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
	using namespace coop::voice_acoustic;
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

TEST(voice_reverb_clears_delayed_audio_on_world_reset)
{
	using namespace coop::voice_acoustic;
	const Parameters corridor = parameters(kEaxEnvironmentStoneCorridor, 0.31623f, 0.21404f, 5.248f,
		0.8f, 0.8f, 0.8f, 0.8f, 0.1f, 0.015f, 0.05f);
	Processor processor;
	std::array<int32_t, kFrameSamples * 2> send{}, wet{};
	send[0] = send[1] = 10000;
	processor.process(send.data(), wet.data(), kFrameSamples, corridor);
	CHECK(processor.has_tail());
	processor.clear();
	processor.clear();
	CHECK(!processor.has_tail());
	wet.fill(1234);
	processor.process(nullptr, wet.data(), kFrameSamples, corridor);
	CHECK(std::all_of(wet.begin(), wet.end(), [](int32_t sample) { return sample == 0; }));
}

TEST(voice_reverb_uses_eax_spectral_and_diffusion_parameters)
{
	using namespace coop::voice_acoustic;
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

TEST(voice_reverb_profile_delays_move_the_diffuse_tail_without_changing_gain)
{
	using namespace coop::voice_acoustic;
	const Parameters small = parameters(kEaxEnvironmentRoom, 0.32f, 0.3f, 0.6f,
		0.8f, 0.8f, 0.8f, 0.8f, 0.1f, 0.002f, 0.003f);
	const Parameters large = parameters(kEaxEnvironmentRoom, 0.32f, 0.3f, 0.6f,
		0.8f, 0.8f, 0.8f, 0.8f, 0.1f, 0.016f, 0.023f);
	const auto onset = [](const Parameters& settings) {
		Processor processor;
		std::array<int32_t, kFrameSamples * 2> send{}, wet{};
		send[0] = send[1] = 16000;
		constexpr size_t blocks = 5;
		for (size_t block = 0; block < blocks; ++block)
		{
			processor.process(send.data(), wet.data(), kFrameSamples, settings);
			send.fill(0);
			for (size_t frame = 0; frame < kFrameSamples; ++frame)
				if (wet[frame * 2] != 0 || wet[frame * 2 + 1] != 0)
					return block * kFrameSamples + frame;
		}
		return blocks * kFrameSamples;
	};
	const size_t small_onset = onset(small);
	const size_t large_onset = onset(large);
	CHECK(small_onset < kFrameSamples);
	CHECK(large_onset >= small_onset + kSampleRate / 50);
	CHECK(large_onset < kFrameSamples * 3);
	CHECK_EQ(small.wet, large.wet);
}

TEST(voice_reverb_levels_shape_the_same_authored_sound_zone_differently)
{
	using namespace coop::voice_acoustic;
	const auto bathroom = [](std::string_view level) {
		return parameters(3, 0.31623f, 3.27341f, 1.49f, 0.8f, 0.8f, 0.8f, 0.8f,
			0.1f, 0.007f, 0.011f, acoustic_profile(level));
	};
	const auto x18 = bathroom("l04u_labx18");
	const auto x8 = bathroom("labx8");
	const auto agroprom = bathroom("l03u_agr_underground");
	const auto jupiter = bathroom("jupiter_underground");
	CHECK(agroprom.decay_seconds < x18.decay_seconds);
	CHECK(x18.decay_seconds < x8.decay_seconds);
	CHECK(x8.decay_seconds < jupiter.decay_seconds);
	CHECK(agroprom.predelay_samples < x18.predelay_samples);
	CHECK(x18.predelay_samples < x8.predelay_samples);
	CHECK(agroprom.damping < x18.damping);
	CHECK(x18.damping < x8.damping);
	CHECK(x8.crossfeed < agroprom.crossfeed);
	CHECK_EQ(acoustic_profile("custom_unlisted_map").gain, 1.f);
}

TEST(voice_reverb_outdoors_needs_a_nearby_surface_and_stays_subtle)
{
	using namespace coop::voice_acoustic;
	const auto& profile = acoustic_profile("l04_darkvalley");
	CHECK_EQ(outdoor_parameters(kOutdoorReflectionRange, profile).wet, 0.f);
	CHECK_EQ(outdoor_parameters(-1.f, profile).wet, 0.f);
	const auto near_wall = outdoor_parameters(2.f, profile);
	const auto farther_wall = outdoor_parameters(5.f, profile);
	CHECK(near_wall.wet > farther_wall.wet && farther_wall.wet > 0.f);
	CHECK(near_wall.wet < 0.1f);
	CHECK(near_wall.decay_seconds <= 0.26f);
	CHECK(near_wall.predelay_samples < farther_wall.predelay_samples);
}

TEST(voice_reverb_outdoor_surfaces_use_sound_transmission)
{
	using namespace coop::voice_acoustic;
	CHECK(outdoor_reflective_surface(false, 0.45f)); // stock brick
	CHECK(outdoor_reflective_surface(false, 0.60f)); // stock concrete
	CHECK(outdoor_reflective_surface(false, 0.30f)); // stock wooden boards
	CHECK(!outdoor_reflective_surface(true, 0.90f)); // stock bushes
	CHECK(!outdoor_reflective_surface(false, 1.f));
	CHECK(!outdoor_reflective_surface(true, 0.f));
}
