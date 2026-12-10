#include "test_util.h"
#include "coop_local_link.h"
#include "coop_world_gate.h"
#include "srv/coop_scope.h"
#include "coop_voice_rules.h"
#include "support/fake_mode.h"
#include <cstdlib>
#include <cstring>
#include <limits>
#include <string>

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
	CHECK_EQ(w.size(), 329u); // map, sequence, the radio key, 320 samples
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
	a.reach = 28;
	Writer audio;
	a.write(audio);
	CHECK_EQ(audio.size(), 353u); // speaker, position, paths, reach, kind, quality, frequency, revision, the frame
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
		CHECK_EQ(mixer.enqueue(a, 0, 44, 1000, 1.f, true, false), voice::Drop::Echo); // no own echo
		CHECK_EQ(mixer.enqueue(a, 0, 44, 1000, 1.f, true, true), voice::Drop::None);	// explicit loopback
		voice::Stereo pcm{};
		CHECK(!mixer.mix(pcm, 1000)); // one frame waits for the prebuffer
		CHECK(mixer.mix(pcm, 1040));
		CHECK(pcm.left(0) > 9000);
		mixer.reset();
		CHECK_EQ(mixer.enqueue(a, 7, 45, 1000, 1.f, false, false), voice::Drop::OtherMap);
		CHECK_EQ(mixer.enqueue(a, kNoId, 44, 1000, 1.f, false, false), voice::Drop::NoCharacter);
		CHECK_EQ(mixer.enqueue(a, 7, 44, 1000, 0.f, false, false), voice::Drop::Silent);
		CHECK_EQ(mixer.enqueue(a, 7, 44, 1000, 1.f, false, false), voice::Drop::None);
		CHECK(mixer.speaking(7, 1000));
		CHECK(!mixer.speaking(7, 1300));
		CHECK_EQ(mixer.enqueue(a, 7, 44, 1001, 1.f, false, false), voice::Drop::Order); // duplicate
		a.frame.sequence = 0;
		CHECK_EQ(mixer.enqueue(a, 7, 44, 1002, 1.f, false, false), voice::Drop::Order);
		mixer.forget(7); // a mute: the stream and its queue go at once
		CHECK(!mixer.mix(pcm, 1002));
		CHECK(!mixer.speaking(7, 1002));
		for (uint32_t seq = 2; seq < 24; ++seq)
		{
			a.frame.sequence = seq;
			CHECK_EQ(mixer.enqueue(a, 7, 44, 1010, 1.f, false, false), voice::Drop::None);
		}
		CHECK_EQ(mixer.trimmed(), uint64_t(14 * voice::kSamples)); // 22 frames into a queue of 8: the oldest went, counted
		size_t mixed = 0;
		while (mixer.mix(pcm, 1010))
		{
			++mixed;
		}
		CHECK_EQ(mixed, 8u);
		a.frame.sequence = 50;
		CHECK_EQ(mixer.enqueue(a, 7, 44, 1010, 1.f, false, false), voice::Drop::None);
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
	CHECK_EQ(mixer.enqueue(a, 1, 1, 1000, 1.f, false, false), voice::Drop::None);
	a.speaker = 2;
	CHECK_EQ(mixer.enqueue(a, 2, 1, 1000, 1.f, false, false), voice::Drop::None);
	voice::Stereo pcm{};
	CHECK(mixer.mix(pcm, 1040));
	CHECK_EQ(pcm.left(0), 32767);
	a.frame.sequence = 0;
	CHECK_EQ(mixer.enqueue(a, 2, 1, 1041, 1.f, false, false), voice::Drop::None);
	a.frame.sequence = 0xffffffffu;
	CHECK_EQ(mixer.enqueue(a, 2, 1, 1042, 1.f, false, false), voice::Drop::Order);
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
	CHECK(voice::nearby(a, b, 28.f));
	CHECK(!voice::nearby(a, far, 28.f));
	CHECK(voice::nearby(a, far, 40.f));
	CHECK(!voice::nearby(a, nan, 28.f));
	CHECK(!voice::nearby(a, b, NAN));
	CHECK(!voice::nearby(a, b, 0.f));
	CHECK(std::abs(voice::gain_at(a, b, 100, 28.f) - 0.5f) < 0.001f);
	CHECK(std::abs(voice::gain_at(a, b, 100, 56.f) - 0.75f) < 0.001f);
	CHECK_EQ(voice::gain_at(a, b, 0, 28.f), 0.f);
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
				  audio.reach = 28; // a frame through the air carries its reach, or the listener refuses it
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

TEST(voice_prebuffer_starts_on_two_frames_or_after_the_wait_then_plays_on)
{
	voice::Mixer mixer;
	voice::Audio a;
	a.speaker = 9;
	a.frame.map = 3;
	a.frame.audio.fill(voice::encode_mulaw(6000));
	voice::Stereo pcm{};
	a.frame.sequence = 1;
	CHECK_EQ(mixer.enqueue(a, 9, 3, 1000, 1.f, false, false), voice::Drop::None);
	CHECK(!mixer.mix(pcm, 1010));
	a.frame.sequence = 2;
	CHECK_EQ(mixer.enqueue(a, 9, 3, 1015, 1.f, false, false), voice::Drop::None);
	CHECK(mixer.mix(pcm, 1015)); // two frames: it starts
	CHECK(mixer.mix(pcm, 1016));
	CHECK(!mixer.mix(pcm, 1017)); // dry
	a.frame.sequence = 3;
	CHECK_EQ(mixer.enqueue(a, 9, 3, 1030, 1.f, false, false), voice::Drop::None);
	CHECK(mixer.mix(pcm, 1030)); // a playing stream takes each frame at once
	// The settings move the start: three frames, no wait
	voice::Mixer slow;
	slow.configure(3, 500);
	for (uint32_t seq = 1; seq <= 2; ++seq)
	{
		a.frame.sequence = seq;
		CHECK_EQ(slow.enqueue(a, 9, 3, 2000, 1.f, false, false), voice::Drop::None);
	}
	CHECK(!slow.mix(pcm, 2100));
	a.frame.sequence = 3;
	CHECK_EQ(slow.enqueue(a, 9, 3, 2100, 1.f, false, false), voice::Drop::None);
	CHECK(slow.mix(pcm, 2100));
	// A stream that went idle starts over: its order and its prebuffer
	a.frame.sequence = 1;
	CHECK_EQ(slow.enqueue(a, 9, 3, 2100 + voice::kStreamIdleMs + 1, 1.f, false, false), voice::Drop::None);
}
TEST(voice_world_change_clears_the_order_of_every_stream_at_once)
{
	// The co-op host keeps running through a level change while the client's voice starts its numbering again: the order
	// of his old stream must not refuse the new one however soon he speaks (clear_audio at the change of the world).
	voice::Mixer mixer;
	voice::WorldWatch world;
	CHECK(!world.changed(4, 9)); // the first look only learns the world
	CHECK(!world.changed(4, 9));
	voice::Audio a;
	a.speaker = 12;
	a.frame.map = 5;
	a.frame.audio.fill(voice::encode_mulaw(6000));
	for (uint32_t seq = 1; seq <= 30; ++seq)
	{
		a.frame.sequence = seq;
		CHECK_EQ(mixer.enqueue(a, 12, 5, 1000 + seq * 20, 1.f, false, false), voice::Drop::None);
	}
	a.frame.sequence = 1;
	CHECK_EQ(mixer.enqueue(a, 12, 5, 1700, 1.f, false, false), voice::Drop::Order); // the same world: a late frame
	CHECK(world.changed(5, 9)); // a new epoch (the server's player moved, the session's world moved on)
	CHECK(!world.changed(5, 9));
	CHECK(world.changed(5, 10)); // a new simulator (the host's level change, a load)
	mixer.clear_audio();
	CHECK_EQ(mixer.enqueue(a, 12, 5, 1720, 1.f, false, false), voice::Drop::None);
	world.clear();
	CHECK(!world.changed(1, 1)); // after the session's end it learns the next world again
}
TEST(voice_refusals_are_counted_by_reason_and_described)
{
	voice::Drops drops;
	drops.add(voice::Drop::None);
	drops.add(voice::Drop::None);
	drops.add(voice::Drop::SpeakerAway);
	drops.add(voice::Drop::Order);
	drops.add(voice::Drop::Order);
	drops.add(voice::Drop::Count); // no reason: not counted anywhere
	CHECK_EQ(drops.passed(), 2u);
	CHECK_EQ(drops.refused(), 3u);
	CHECK_EQ(drops.of(voice::Drop::Order), 2u);
	char text[128];
	drops.describe(text, sizeof(text));
	CHECK_EQ(std::string(text), std::string(" speaker_away=1 order=2"));
	const voice::Drops before = drops;
	drops.add(voice::Drop::Order);
	const voice::Drops delta = drops.since(before);
	CHECK_EQ(delta.of(voice::Drop::Order), 1u);
	CHECK_EQ(delta.refused(), 1u);
	char tiny[8];
	drops.describe(tiny, sizeof(tiny));
	CHECK(std::strlen(tiny) < sizeof(tiny));
	for (int d = 0; d < int(voice::Drop::Count); ++d)
	{
		const std::string name = voice::drop_name(voice::Drop(d));
		CHECK(!name.empty() && name != "?");
		for (int e = 0; e < d; ++e)
			CHECK(name != voice::drop_name(voice::Drop(e)));
	}
	drops.clear();
	CHECK_EQ(drops.refused() + drops.passed(), 0u);
}
TEST(voice_settings_take_values_inside_their_bounds_only)
{
	voice::Settings s;
	CHECK_EQ(s.radius, 28.f);
	CHECK_EQ(s.position_fresh_ms, 500u);
	CHECK(s.set("radius", 60));
	CHECK_EQ(s.radius, 60.f);
	CHECK(!s.set("radius", 0.5));
	CHECK(!s.set("radius", 1000));
	CHECK(!s.set("radius", NAN));
	CHECK_EQ(s.radius, 60.f);
	CHECK(!s.set("position_fresh_ms", 0));
	CHECK(s.set("prebuffer_wait_ms", 0));
	CHECK(!s.set("prebuffer_frames", 0));
	CHECK(!s.set("prebuffer_frames", double(voice::kMaxQueuedSamples / voice::kSamples + 1)));
	CHECK(!s.set("trace_interval_ms", 10));
	CHECK(!s.set(nullptr, 1));
	CHECK(!s.set("radio_range", 300));
}
TEST(voice_choices_are_kept_by_the_speakers_peer_and_bounded)
{
	voice::Choices choices;
	CHECK(!choices.muted(5));
	CHECK_EQ(choices.volume(5), voice::Choices::kDefaultVolume);
	CHECK(!choices.mute(kInvalidPeer, true)); // no player: no choice
	CHECK(choices.mute(5, true));
	CHECK(choices.set_volume(6, 150));
	CHECK(choices.set_volume(7, 999)); // held at the top
	CHECK_EQ(choices.volume(7), voice::Choices::kMaxVolume);
	CHECK(choices.muted(5));
	CHECK_EQ(choices.volume(6), 150u);
	CHECK_EQ(choices.size(), 3u);
	CHECK(choices.set_volume(6, voice::Choices::kDefaultVolume)); // back at the default: no entry
	CHECK(choices.mute(7, false));
	CHECK(choices.set_volume(7, 100));
	CHECK_EQ(choices.size(), 1u);
	choices.forget(5); // he left the session
	CHECK(!choices.muted(5));
	for (PeerId peer = 100; peer < 100 + kMaxPeerSlots; ++peer)
	{
		CHECK(choices.mute(peer, true));
	}
	CHECK(!choices.mute(100 + kMaxPeerSlots, true)); // the table is full
	CHECK(choices.mute(100, false)); // a change of one in it still goes
	choices.clear();
	CHECK_EQ(choices.size(), 0u);
}
TEST(voice_capture_gain_scales_and_holds_inside_sixteen_bits)
{
	voice::Pcm pcm{};
	pcm[0] = 1000;
	pcm[1] = -20000;
	pcm[2] = 30000;
	voice::apply_gain(pcm, 100, 100); // unity: unchanged
	CHECK_EQ(pcm[0], int16_t(1000));
	voice::apply_gain(pcm, 100, 200);
	CHECK_EQ(pcm[0], int16_t(2000));
	CHECK_EQ(pcm[1], int16_t(-32768));
	CHECK_EQ(pcm[2], int16_t(32767));
	voice::apply_gain(pcm, 0, 200);
	CHECK_EQ(pcm[0], int16_t(0));
}
TEST(voice_decimator_keeps_the_voice_band_and_drops_what_is_above_it)
{
	voice::Decimator d;
	std::vector<float> in(voice::kDenoiseCapture, 8000.f); // steady level: passes whole
	voice::Pcm out{};
	d.run(in.data(), out);
	d.run(in.data(), out);
	CHECK(out[voice::kSamples - 1] > 7900 && out[voice::kSamples - 1] < 8100);
	d.reset();
	for (size_t i = 0; i < in.size(); ++i)
	{
		in[i] = (i % 2) ? 8000.f : -8000.f; // 24 kHz: above the band of a 16 kHz frame
	}
	d.run(in.data(), out);
	d.run(in.data(), out);
	int peak = 0;
	for (int16_t v : out)
	{
		peak = std::max(peak, std::abs(int(v)));
	}
	CHECK(peak < 400);
	in.assign(in.size(), 1e9f); // far beyond 16 bits: held at the edge
	d.reset();
	d.run(in.data(), out);
	CHECK_EQ(out[voice::kSamples - 1], int16_t(32767));
}
