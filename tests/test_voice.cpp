#include "test_util.h"
#include "coop_local_link.h"
#include "coop_world_gate.h"
#include "srv/coop_scope.h"
#include "coop_voice_rules.h"
#include "support/fake_mode.h"
#include <limits>

using namespace coop;
namespace
{
constexpr Msg voice_frame = static_cast<Msg>(0x0200);
constexpr Msg voice_audio = static_cast<Msg>(0x0201);
} // namespace
TEST(voice_coop_host_link_transports_synthetic_audio_in_both_directions)
{
	LocalLink link;
	link.set_gate(&link_enabled);
	t::Node host("voice-host", t::port(38410));
	host.cfg.mode = SessionMode::Coop;
	REQUIRE(host.host());
	host.s.attach_local(&link);
	int requests = 0, replies = 0;
	host.s.on(voice_frame,
			  [&](PeerId from, Reader& r)
			  {
				  CHECK_EQ(from, kHostPeer);
				  CHECK_EQ(r.u16(), 41u);
				  ++requests;
				  Writer w;
				  w.u16(41);
				  host.s.send(kHostPeer, Lane::Unreliable, voice_audio, w);
			  });
	link.on(voice_audio,
			[&](PeerId from, Reader& r)
			{
				CHECK_EQ(from, kHostPeer);
				CHECK_EQ(r.u16(), 41u);
				++replies;
			});
	Writer w;
	w.u16(41);
	CHECK(link.push_to_server(voice_frame, Lane::Unreliable, w));
	host.s.update(t::now_ms());
	host.s.update(t::now_ms());
	CHECK_EQ(requests, 1);
	CHECK_EQ(replies, 1);
	host.s.attach_local(nullptr);
}
TEST(voice_server_routes_frames_to_level_and_drops_during_world_hole)
{
	Scope scope = Scope::Core;
	CHECK(scope_row(voice_frame, scope));
	CHECK_EQ(scope, Scope::Map);
	CHECK(scope_row(voice_audio, scope));
	CHECK_EQ(scope, Scope::Map);
	CHECK_EQ(wgate::need_of(voice_frame), wgate::Need::Drop);
	CHECK_EQ(wgate::need_of(voice_audio), wgate::Need::Drop);
	CHECK_EQ(msg_sender(voice_frame), MsgSender::ClientOnly);
	CHECK_EQ(msg_sender(voice_audio), MsgSender::HostOnly);
}

TEST(voice_wire_exact_size_identity_and_finite_coordinates)
{
	voice::Frame frame;
	frame.map = 19;
	frame.sequence = 42;
	for (size_t i = 0; i < voice::kSamples; ++i)
	{
		frame.audio[i] = voice::encode_mulaw(int16_t(i * 40 - 6000));
	}
	Writer w;
	frame.write(w);
	CHECK_EQ(w.size(), 334u);
	for (size_t n = 0; n < w.size(); ++n)
	{
		Reader r(w.data().data(), n);
		voice::Frame got;
		CHECK(!got.read(r));
	}
	auto extra = w.data();
	extra.push_back(1);
	Reader trailing(extra.data(), extra.size());
	voice::Frame got;
	CHECK(!got.read(trailing));
	Reader r(w.data().data(), w.size());
	CHECK(got.read(r));
	CHECK_EQ(got.sequence, 42u);
	CHECK(got.audio == frame.audio);
	voice::Audio a;
	a.speaker = 6;
	a.frame = frame;
	a.pos[0] = 4;
	Writer audio;
	a.write(audio);
	CHECK_EQ(audio.size(), 353u);
	Reader ar(audio.data().data(), audio.size());
	voice::Audio back;
	CHECK(back.read(ar));
	CHECK_EQ(back.speaker, 6u);
	a.pos[0] = std::numeric_limits<float>::quiet_NaN();
	Writer nan;
	a.write(nan);
	Reader nr(nan.data().data(), nan.size());
	CHECK(!back.read(nr));
	a.pos[0] = 0;
	a.speaker = kNoId;
	Writer invalid;
	a.write(invalid);
	Reader ir(invalid.data().data(), invalid.size());
	CHECK(!back.read(ir));
}
TEST(voice_codec_g711_vectors_and_synthetic_signal)
{
	const int16_t pcm[] = {0, 1000, -1000, 32767, -32768};
	const uint8_t expected[] = {255, 206, 78, 128, 0};
	for (size_t i = 0; i < 5; ++i)
	{
		CHECK_EQ(voice::encode_mulaw(pcm[i]), expected[i]);
	}
	for (int sample = -32000; sample <= 32000; sample += 125)
	{
		const int error = int(voice::decode_mulaw(voice::encode_mulaw(int16_t(sample)))) - sample;
		CHECK(std::abs(error) < 1100);
	}
}

TEST(voice_radio_levels_range_and_delivery)
{
	namespace rf = voice_radio;
	const rf::Radio walkie{rf::Kind::Walkie, 106, 1};
	const rf::Radio stock{rf::Kind::Rf, 106, 2};
	const rf::Radio antenna{rf::Kind::Rf, 106, 3, 0, 0, rf::RfTier::Antenna};
	CHECK_EQ(rf::paths(120.f, 25.f, true, walkie, stock), 0);
	CHECK_EQ(rf::paths(120.f, 25.f, true, walkie, antenna), rf::RadioPath);
	CHECK_EQ(rf::paths(120.f, 25.f, true, antenna, walkie), 0);
	CHECK_EQ(rf::paths(0.f, 25.f, false, walkie, walkie), rf::RadioPath);
	CHECK_EQ(rf::range(rf::quantize(rf::speech_level(-53, -66, -53, -33, -17))), 8.f);
	CHECK_EQ(rf::range(rf::quantize(rf::speech_level(-17, -66, -53, -33, -17))), 100.f);
	CHECK(rf::occluded_range(25.f, 0.15f) < rf::occluded_range(25.f, 1.f));

	voice::Audio audio;
	audio.speaker = 7;
	audio.frame.paths = rf::RadioPath;
	audio.frame.radio_revision = 3;
	audio.kind = rf::Kind::Walkie;
	audio.quality = 150;
	audio.radiation = 200;
	audio.frequency = 106;
	Writer packet;
	audio.write(packet);
	Reader reader(packet.data().data(), packet.size());
	voice::Audio delivered;
	REQUIRE(delivered.read(reader));
	CHECK_EQ(delivered.radiation, 200u);
	CHECK_EQ(delivered.frame.radio_revision, 3u);
	CHECK_EQ(delivered.frequency, 106u);
}
TEST(voice_capture_privacy_gate_all_process_kinds)
{
	for (const auto& c : t::mode_cases())
	{
		t::FakeMode m(c);
		const bool player = m.actor_is_player() && std::string(c.name) != "none";
		CHECK_EQ(voice::capture_allowed(true, false, true, player, true, false, true), player);
		CHECK(!voice::capture_allowed(false, false, true, player, true, false, true));
		CHECK(!voice::capture_allowed(true, true, true, player, true, false, true));
		CHECK(!voice::capture_allowed(true, false, false, player, true, false, true));
		CHECK(!voice::capture_allowed(true, false, true, player, false, true, true));
		CHECK(!voice::capture_allowed(true, false, true, player, true, false, false));
		CHECK_EQ(voice::capture_allowed(true, false, true, player, true, true, false), player);
	}
}
TEST(voice_mixer_same_playback_for_host_guest_and_server_clients)
{
	for (const char* role : {"coop_host", "coop_client", "server_client"})
	{
		t::FakeMode m(t::mode_case(role));
		REQUIRE(m.actor_is_player());
		voice::Mixer mixer;
		voice::Audio a;
		a.speaker = 5;
		a.frame.map = 44;
		a.frame.sequence = 1;
		a.frame.audio.fill(voice::encode_mulaw(10000));
		CHECK(!mixer.enqueue(a, 0, 44, 1000, 1.f, true, false)); // no own echo
		CHECK(mixer.enqueue(a, 0, 44, 1000, 1.f, true, true));	 // explicit loopback
		voice::Pcm pcm{};
		CHECK(mixer.mix(pcm, 1000));
		CHECK(pcm[0] > 9000);
		mixer.reset();
		CHECK(!mixer.enqueue(a, 7, 45, 1000, 1.f, false, false)); // another map
		CHECK(mixer.enqueue(a, 7, 44, 1000, 1.f, false, false));
		CHECK(mixer.speaking(7, 1000));
		CHECK(!mixer.speaking(7, 1300));
		CHECK(!mixer.enqueue(a, 7, 44, 1001, 1.f, false, false)); // duplicate
		a.frame.sequence = 0;
		CHECK(!mixer.enqueue(a, 7, 44, 1002, 1.f, false, false));
		mixer.mute(7, true);
		CHECK(!mixer.mix(pcm, 1002));
		CHECK(!mixer.speaking(7, 1002));
		CHECK(!mixer.enqueue(a, 7, 44, 1003, 1.f, false, false));
		mixer.mute(7, false);
		for (uint32_t seq = 2; seq < 24; ++seq)
		{
			a.frame.sequence = seq;
			CHECK(mixer.enqueue(a, 7, 44, 1010, 1.f, false, false));
		}
		size_t mixed = 0;
		while (mixer.mix(pcm, 1010))
		{
			++mixed;
		}
		CHECK_EQ(mixed, 8u);
		a.frame.sequence = 50;
		CHECK(mixer.enqueue(a, 7, 44, 1010, 1.f, false, false));
		mixer.expire(3000);
		CHECK(!mixer.mix(pcm, 3000));
	}
}
TEST(voice_mixer_saturates_sum_and_accepts_sequence_wrap)
{
	voice::Mixer mixer;
	voice::Audio a;
	a.frame.map = 1;
	a.frame.sequence = 0xffffffffu;
	a.frame.audio.fill(voice::encode_mulaw(30000));
	a.speaker = 1;
	CHECK(mixer.enqueue(a, 1, 1, 1000, 1.f, false, false));
	a.speaker = 2;
	CHECK(mixer.enqueue(a, 2, 1, 1000, 1.f, false, false));
	voice::Pcm pcm{};
	CHECK(mixer.mix(pcm, 1000));
	CHECK_EQ(pcm[0], 32767);
	a.frame.sequence = 0;
	CHECK(mixer.enqueue(a, 2, 1, 1001, 1.f, false, false));
	a.frame.sequence = 0xffffffffu;
	CHECK(!mixer.enqueue(a, 2, 1, 1002, 1.f, false, false));
}
TEST(voice_mixer_keeps_dry_playback_and_uses_each_queued_frame_send)
{
	voice::Mixer mixer;
	voice::Audio a;
	a.speaker = 1;
	a.frame.map = 7;
	a.frame.sequence = 1;
	const auto byte = voice::encode_mulaw(4000);
	const int16_t pcm = voice::decode_mulaw(byte);
	a.frame.audio.fill(byte);
	REQUIRE(mixer.enqueue(a, 1, 7, 1000, 1.f, false, false, 0.5f));
	a.frame.sequence = 2;
	REQUIRE(mixer.enqueue(a, 1, 7, 1020, 1.f, false, false, 0.f));
	a.speaker = 2;
	a.frame.sequence = 1;
	REQUIRE(mixer.enqueue(a, 2, 7, 1020, 1.f, false, false));

	voice::Pcm dry;
	voice::ReverbSend reverb;
	REQUIRE(mixer.mix(dry, 1020, &reverb));
	CHECK_EQ(dry[0], pcm * 2);
	CHECK_EQ(reverb[0], pcm / 2);
	REQUIRE(mixer.mix(dry, 1040, &reverb));
	CHECK_EQ(dry[0], pcm);
	CHECK_EQ(reverb[0], 0);
	CHECK(!mixer.mix(dry, 1060, &reverb));
	CHECK_EQ(reverb[0], 0);
}

TEST(voice_vad_silence_hysteresis_hangover_and_noise_cap)
{
	voice::Vad vad;
	voice::Pcm p{};
	CHECK(!vad.accepts(p, 1, 0)); // zero threshold cannot open on digital silence
	p.fill(700);
	CHECK(vad.accepts(p, 100, 650));
	p.fill(400);
	CHECK(vad.accepts(p, 200, 650));
	p.fill(0);
	CHECK(vad.accepts(p, 300, 650));
	CHECK(!vad.accepts(p, 501, 650));
	vad.reset();
	p.fill(1000);
	CHECK(vad.accepts(p, 1000, 650));
	for (uint64_t now = 1100; now < 31000; now += 100)
	{
		CHECK(vad.accepts(p, now, 650));
	}
	CHECK(!vad.accepts(p, 31000, 650));
	CHECK(!vad.accepts(p, 32000, 650));
	p.fill(0);
	CHECK(!vad.accepts(p, 32100, 650));
	p.fill(1000);
	CHECK(vad.accepts(p, 32200, 650));
}
TEST(voice_proximity_rejects_nonfinite_and_zero_gain)
{
	const float a[] = {0, 0, 0}, b[] = {14, 0, 0}, far[] = {28, 0, 0}, nan[] = {NAN, 0, 0};
	CHECK(voice::nearby(a, b));
	CHECK(!voice::nearby(a, far));
	CHECK(!voice::nearby(a, nan));
	CHECK(std::abs(voice::gain_at(a, b, 100) - 0.5f) < 0.001f);
	CHECK_EQ(voice::gain_at(a, b, 0), 0.f);
}
TEST(voice_coop_remote_and_local_clients_receive_identical_synthetic_audio)
{
	const uint16_t port = t::port(38411);
	t::Node host("voice-host", port), guest("voice-guest", port);
	LocalLink link;
	link.set_gate(&link_enabled);
	host.cfg.mode = SessionMode::Coop;
	REQUIRE(host.host());
	host.s.attach_local(&link);
	REQUIRE(t::join(host, guest, port));
	std::vector<uint32_t> local_sequences, remote_sequences;
	auto receiver = [&](std::vector<uint32_t>& heard, Reader& r)
	{
		voice::Audio audio;
		REQUIRE(audio.read(r));
		CHECK(audio.frame.audio[20] == voice::encode_mulaw(9000));
		heard.push_back(audio.frame.sequence);
	};
	link.on(Msg::VoiceAudio,
			[&](PeerId from, Reader& r)
			{
				CHECK_EQ(from, kHostPeer);
				receiver(local_sequences, r);
			});
	guest.s.on(Msg::VoiceAudio,
			   [&](PeerId from, Reader& r)
			   {
				   CHECK_EQ(from, kHostPeer);
				   receiver(remote_sequences, r);
			   });
	host.s.on(Msg::VoiceFrame,
			  [&](PeerId from, Reader& r)
			  {
				  voice::Audio audio;
				  REQUIRE(audio.frame.read(r));
				  audio.speaker = from == kHostPeer ? 0 : 7;
				  Writer payload;
				  audio.write(payload);
				  host.s.send(kHostPeer, Lane::Unreliable, Msg::VoiceAudio, payload);
				  host.s.send(guest.welcome.slot, Lane::Unreliable, Msg::VoiceAudio, payload);
			  });
	voice::Frame frame;
	frame.map = 42;
	frame.sequence = 11;
	frame.audio.fill(voice::encode_mulaw(9000));
	Writer local;
	frame.write(local);
	REQUIRE(link.push_to_server(Msg::VoiceFrame, Lane::Unreliable, local));
	REQUIRE(t::pump_until({&host.s, &guest.s}, 3000,
						  [&] { return local_sequences.size() == 1 && remote_sequences.size() == 1; }));
	frame.sequence = 12;
	Writer remote;
	frame.write(remote);
	guest.s.send(kHostPeer, Lane::Unreliable, Msg::VoiceFrame, remote);
	REQUIRE(t::pump_until({&host.s, &guest.s}, 3000,
						  [&] { return local_sequences.size() == 2 && remote_sequences.size() == 2; }));
	CHECK(local_sequences == remote_sequences);
	CHECK_EQ(local_sequences[0], 11u);
	CHECK_EQ(local_sequences[1], 12u);
	t::pump_for({&host.s, &guest.s}, 50);
	CHECK_EQ(local_sequences.size(), 2u);
	CHECK_EQ(remote_sequences.size(), 2u);
	host.s.attach_local(nullptr);
}
