#include "test_util.h"
#include "coop_voice_radio.h"

using namespace coop::voice_radio;
using coop::Reader;
using coop::Writer;

TEST(voice_radio_speech_range_and_release)
{
	CHECK(range(0) == 3.f);
	CHECK(range(255) == 100.f);
	CHECK(range(64) < range(128));
	CHECK(attenuation(25.f, 25.f) == 0.f);
	CHECK(attenuation(1.f, 25.f) == 1.f);
	CHECK(level(0.f, -30.f) == 0);
	CHECK(level(1040.f, -30.f) > level(330.f, -30.f));
	CHECK(std::abs(int(level(1040.f, -30.f)) - int(level(2080.f, -24.f))) <= 1);
	CHECK(smooth(0.f, 1.f) > 1.f - smooth(1.f, 0.f));
}

TEST(voice_radio_same_map)
{
	const Radio transmitter{Kind::Rf, 106, 1, 0};
	const Radio receiver{Kind::Walkie, 106, 9, 0};
	CHECK(paths(2, 25.f, true, transmitter, receiver) == (Acoustic | RadioPath));
	CHECK(paths(100, 25.f, true, transmitter, receiver) == RadioPath);
	CHECK(paths(300, 100.f, true, transmitter, receiver) == 0);
	CHECK(paths(2, 100.f, false, transmitter, receiver) == 0);
	CHECK(paths(2, 25.f, true, transmitter, {Kind::Rf, 105, 9, 0}) == Acoustic);
	CHECK(paths(2, 25.f, true, {}, receiver) == Acoustic);
	CHECK(distance_quality(50) == 1.f);
	CHECK(std::abs(distance_quality(290) - 0.1f) < 0.001f);
	CHECK(distance_quality(300) == 0.f);
}

TEST(voice_radio_cross_map)
{
	const Radio tx{Kind::Walkie, 106, 5, 200};
	const Radio rx{Kind::Walkie, 106, 27, 0};
	CHECK(paths(0, 100.f, false, tx, rx) == RadioPath);
	CHECK(paths(0, 100.f, false, tx, {Kind::Rf, 106, 8, 0}) == 0);
	CHECK(paths(0, 100.f, false, tx, {Kind::Walkie, 105, 8, 0}) == 0);
	CHECK(signal(1.f, tx, rx, false) < 1.f);
	CHECK(signal(1.f, {Kind::Rf, 106, 5, 200}, rx, true) < signal(1.f, tx, rx, true));
	CHECK(radio_gain(1.f, 1.f) < radio_gain(1.f, 0.f));
	CHECK(electro(50.f) == 0.f);
}

TEST(voice_radio_electro_attenuates_walkies_only_slightly_less_than_rf)
{
	CHECK(interference_gain(Kind::Rf, 255) == 0.f);
	CHECK(std::abs(interference_gain(Kind::Walkie, 255) - 0.2f) < 0.001f);
	CHECK(interference_gain(Kind::Walkie, 128) > interference_gain(Kind::Rf, 128));

	const Radio rf_tx{Kind::Rf, 106, 1, 128};
	const Radio walkie_tx{Kind::Walkie, 106, 1, 128};
	const Radio receiver{Kind::Walkie, 106, 2, 0};
	CHECK(signal(1.f, walkie_tx, receiver, true) > signal(1.f, rf_tx, receiver, true));
}

TEST(voice_radio_local_speaker_is_spatial_and_near_field)
{
	const LocalSpeaker left = local_speaker(-0.3f, 0.f, 1.f, 0.f, 0.5f);
	const LocalSpeaker right = local_speaker(0.3f, 0.f, 1.f, 0.f, 0.5f);
	CHECK(left.left > left.right);
	CHECK(right.right > right.left);
	CHECK(std::abs(left.left * left.left + left.right * left.right - 1.f) < 0.001f);
	CHECK(left.distance_gain == 1.f);
	CHECK(local_speaker(0.f, 0.f, 1.f, 0.f, 4.f).distance_gain >= 0.7f);
}

TEST(voice_radio_interference_damages_voice_without_static_overlay)
{
	Dsp clean_rf;
	Dsp noisy_rf;
	Dsp clean_walkie;
	Dsp noisy_walkie;
	Dsp silence;
	int rf_changes = 0;
	int walkie_changes = 0;
	for (int i = 0; i < 128; ++i)
	{
		const float clean_rf_voice = clean_rf.process(10000.f, Kind::Rf, 0.4f, 0.f, false);
		const float noisy_rf_voice = noisy_rf.process(10000.f, Kind::Rf, 0.4f, 1.f, false);
		const float clean_walkie_voice = clean_walkie.process(10000.f, Kind::Walkie, 0.4f, 0.f, false);
		const float noisy_walkie_voice = noisy_walkie.process(10000.f, Kind::Walkie, 0.4f, 1.f, false);
		rf_changes += clean_rf_voice != noisy_rf_voice;
		walkie_changes += clean_walkie_voice != noisy_walkie_voice;
	}

	CHECK(rf_changes > 0);
	CHECK(walkie_changes > 0);
	CHECK_EQ(silence.process(0.f, Kind::Rf, 0.f, 1.f, false), 0.f);
	CHECK_EQ(silence.process(0.f, Kind::Walkie, 0.f, 1.f, false), 0.f);
}

TEST(voice_radio_storm_hops_restore_the_latest_manual_frequency)
{
	HopState radio;
	REQUIRE(set_tuned(radio, 106));
	CHECK_EQ(radio.effective_frequency, uint16_t(106));
	REQUIRE(set_event(radio, Event::Emission, 1000, 7));
	CHECK_EQ(radio.next_hop_at, uint64_t(1000));
	CHECK(advance(radio, 1000));
	CHECK(radio.effective_frequency != 106);
	CHECK(radio.routing_revision != 0);
	const uint16_t first_hop = radio.effective_frequency;
	const uint64_t next_due = radio.next_hop_at;
	CHECK(!advance(radio, next_due - 1));
	CHECK(advance(radio, next_due));
	CHECK(radio.effective_frequency != first_hop);
	CHECK(radio.next_hop_at - next_due >= 350);
	CHECK(radio.next_hop_at - next_due <= 900);

	REQUIRE(set_tuned(radio, 145));
	CHECK_EQ(radio.tuned_frequency, uint16_t(145));
	CHECK(radio.effective_frequency != 145);
	REQUIRE(set_event(radio, Event::None, radio.next_hop_at, 7));
	CHECK_EQ(radio.effective_frequency, uint16_t(145));
	CHECK(!radio.hop_pending);
	const uint32_t previous_revision = radio.routing_revision;
	reset_device(radio);
	CHECK(radio.routing_revision != previous_revision);
	CHECK_EQ(radio.tuned_frequency, uint16_t(0));
	CHECK_EQ(radio.effective_frequency, uint16_t(0));
	CHECK_EQ(radio.event, Event::None);
}

TEST(voice_radio_storm_profiles_and_independent_device_hops)
{
	CHECK(strongest_event(true, false) == Event::Emission);
	CHECK(strongest_event(false, true) == Event::PsiStorm);
	CHECK(strongest_event(true, true) == Event::Emission);
	CHECK(hop_interval(Event::Emission).minimum_ms == 350);
	CHECK(hop_interval(Event::Emission).maximum_ms == 900);
	CHECK(hop_interval(Event::PsiStorm).minimum_ms == 600);
	CHECK(hop_interval(Event::PsiStorm).maximum_ms == 1400);

	HopState first, second;
	REQUIRE(set_tuned(first, 106));
	REQUIRE(set_tuned(second, 106));
	REQUIRE(set_event(first, Event::PsiStorm, 10, 123));
	REQUIRE(set_event(second, Event::PsiStorm, 10, 456));
	CHECK(advance(first, 10));
	CHECK(advance(second, 10));
	CHECK(first.effective_frequency != 106);
	CHECK(second.effective_frequency != 106);
	CHECK(first.effective_frequency != second.effective_frequency);
}

TEST(voice_radio_state_reporter_retries_latest_state_and_heartbeats_after_ack)
{
	TuningReporter reporter;
	CHECK(reporter.due(1, 100));
	reporter.sent(1, 100);
	CHECK(!reporter.due(1, 224));
	CHECK(reporter.due(2, 225));
	reporter.sent(2, 225);
	CHECK(!reporter.due(2, 349));
	reporter.acknowledge(2, 350);
	CHECK(!reporter.due(2, 1099));
	CHECK(reporter.due(2, 1100));
	reporter.invalidate();
	CHECK(reporter.due(3, 0));
}

TEST(voice_radio_tuning_snapshot_has_a_stable_wire_shape)
{
	TuningSync sync;
	sync.device = 0x0102;
	sync.tuned_frequency = 106;
	sync.effective_frequency = 307;
	sync.intent_revision = 0x04050607;
	sync.routing_revision = 0x08090a0b;
	sync.event_epoch = 0x0c0d0e0f;
	sync.event = Event::PsiStorm;
	Writer packet;
	sync.write(packet);
	const std::vector<uint8_t> expected = {0x02, 0x01, 0x6a, 0x00, 0x33, 0x01, 0x07, 0x06, 0x05, 0x04,
		0x0b, 0x0a, 0x09, 0x08, 0x0f, 0x0e, 0x0d, 0x0c, 0x02};
	CHECK(packet.data() == expected);
	Reader reader(packet.data().data(), packet.data().size());
	TuningSync decoded;
	REQUIRE(decoded.read(reader));
	CHECK_EQ(decoded.tuned_frequency, uint16_t(106));
	CHECK_EQ(decoded.effective_frequency, uint16_t(307));
	CHECK_EQ(decoded.intent_revision, uint32_t(0x04050607));
	CHECK_EQ(decoded.routing_revision, uint32_t(0x08090a0b));
	CHECK(decoded.event == Event::PsiStorm);

	std::vector<uint8_t> invalid_data = packet.data();
	invalid_data.back() = 0xff;
	Reader invalid(invalid_data.data(), invalid_data.size());
	CHECK(!decoded.read(invalid));
}

TEST(voice_radio_wire_keeps_one_copy_of_audio_and_validates_paths)
{
	Input tx;
	tx.paths = Acoustic | RadioPath;
	tx.sequence = 45;
	tx.speech = 170;
	tx.revision = 5;
	tx.samples.fill(138);
	Writer request;
	tx.write(request);
	Reader reader(request.data().data(), request.data().size());
	Input received;
	REQUIRE(received.read(reader));
	CHECK(received.samples == tx.samples);
	CHECK_EQ(received.revision, 5u);
	tx.paths = RadioPath;
	Writer forged;
	tx.write(forged);
	Reader invalid(forged.data().data(), forged.data().size());
	CHECK(!received.read(invalid));

	Output relay;
	relay.speaker = 1;
	relay.sequence = 45;
	relay.paths = Acoustic | RadioPath;
	relay.kind = Kind::Walkie;
	relay.frequency = 106;
	relay.revision = 27;
	relay.quality = 200;
	relay.samples = tx.samples;
	Writer packet;
	relay.write(packet);
	Reader delivered(packet.data().data(), packet.data().size());
	Output decoded;
	REQUIRE(decoded.read(delivered));
	CHECK(decoded.samples == tx.samples);
	CHECK_EQ(decoded.revision, 27u);
	CHECK_EQ(packet.data().size(), 28 + kFrameSamples);
	Reader truncated(packet.data().data(), packet.data().size() - 1);
	CHECK(!decoded.read(truncated));
}
