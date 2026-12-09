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
