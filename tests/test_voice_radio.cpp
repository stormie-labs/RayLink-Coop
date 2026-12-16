// Anomaly Coop unit tests: the radios of the voice and the reach of a voice by its loudness (xrCoop/coop_voice_radio_rules.h),
// the room a voice is heard in (xrCoop/coop_voice_acoustic_rules.h), the place of a voice between the ears in the mixer, and the
// wire of the four radio messages of protocol 40 (golden bytes). The relay and the listener that use them run in
// tests/tools/test_voice_engine.py, each mode on its own.
#include "test_util.h"
#include "coop_protocol.h"
#include "coop_voice_acoustic_rules.h"
#include "coop_voice_rules.h"
#include "coop_world_gate.h"
#include "srv/coop_scope.h"
#include <cmath>
#include <vector>

using namespace coop;
namespace vr = coop::voice_radio;

namespace
{
bool near_to(float a, float b) { return std::abs(a - b) < 0.01f; }
vr::Radio radio(vr::Kind kind, uint16_t frequency, uint8_t interference = 0) { return {kind, frequency, 1, interference}; }
} // namespace

TEST(voice_radio_messages_are_numbered_after_the_id_lease_and_routed)
{
	static_assert(uint16_t(Msg::VoiceRadioState) == 0x017B && uint16_t(Msg::VoiceRadioSync) == 0x017C, "after IdLeaseKeep 0x017A");
	static_assert(uint16_t(Msg::VoiceRadioUp) == 0x017D && uint16_t(Msg::VoiceRadioDown) == 0x017E, "before DialogLock 0x0180");
	CHECK_EQ(msg_sender(Msg::VoiceRadioState), MsgSender::ClientOnly);
	CHECK_EQ(msg_sender(Msg::VoiceRadioSync), MsgSender::HostOnly);
	CHECK_EQ(msg_sender(Msg::VoiceRadioUp), MsgSender::TrunkOnly);
	CHECK_EQ(msg_sender(Msg::VoiceRadioDown), MsgSender::HostOnly);
	CHECK(scope_of(Msg::VoiceRadioState) == Scope::Map);
	CHECK(scope_of(Msg::VoiceRadioUp) == Scope::Trunk);
	for (Msg m : {Msg::VoiceRadioState, Msg::VoiceRadioSync, Msg::VoiceRadioUp, Msg::VoiceRadioDown})
		CHECK(wgate::need_of(m) == wgate::Need::Drop);
}

TEST(voice_radio_loudness_gives_the_reach)
{
	CHECK_EQ(vr::level(0.f, -30.f, -58.f), 0u);
	CHECK_EQ(vr::level(32768.f * std::pow(10.f, -60.f / 20.f), -30.f, -58.f), 0u); // below the floor: a whisper
	CHECK_EQ(vr::level(32768.f * std::pow(10.f, -30.f / 20.f), -30.f, -58.f), 128u); // the normal speech: the middle
	CHECK_EQ(vr::level(32767.f, -30.f, -58.f), 255u);
	const vr::Reach reach;
	CHECK(near_to(vr::range(0, reach), 3.f));
	CHECK(near_to(vr::range(128, reach), 25.f));
	CHECK(near_to(vr::range(255, reach), 100.f));
	CHECK(vr::range(96, reach) > 8.f && vr::range(96, reach) < 25.f);
	CHECK(near_to(vr::attenuation(1.f, 25.f), 1.f));
	CHECK(near_to(vr::attenuation(25.f, 25.f), 0.f));
	CHECK(vr::attenuation(13.f, 25.f) > 0.2f && vr::attenuation(13.f, 25.f) < 0.3f);
	CHECK_EQ(vr::attenuation(std::nanf(""), 25.f), 0.f);
	// rises fast, falls slowly
	CHECK(near_to(vr::smooth(0.f, 200.f), 50.f));
	CHECK(near_to(vr::smooth(200.f, 0.f), 188.f));
}

TEST(voice_radio_paths_by_kind_frequency_map_and_distance)
{
	const vr::Radio walkie = radio(vr::Kind::Walkie, 77), rf = radio(vr::Kind::Rf, 77), other = radio(vr::Kind::Walkie, 78), none;
	CHECK_EQ(vr::paths(10.f, 25.f, true, none, none, 300.f), uint8_t(vr::Acoustic));
	CHECK_EQ(vr::paths(30.f, 25.f, true, none, walkie, 300.f), 0u);
	CHECK_EQ(vr::paths(1000.f, 25.f, false, walkie, walkie, 300.f), uint8_t(vr::RadioPath)); // a walkie reaches every map
	CHECK_EQ(vr::paths(10.f, 25.f, true, walkie, walkie, 300.f), uint8_t(vr::Acoustic | vr::RadioPath));
	CHECK_EQ(vr::paths(1000.f, 25.f, false, walkie, rf, 300.f), 0u); // an Rf set: its own map only
	CHECK_EQ(vr::paths(299.f, 25.f, true, walkie, rf, 300.f), uint8_t(vr::RadioPath));
	CHECK_EQ(vr::paths(301.f, 25.f, true, rf, rf, 300.f), 0u);
	CHECK_EQ(vr::paths(100.f, 25.f, true, walkie, other, 300.f), 0u);
	CHECK(near_to(vr::signal(100.f, walkie, rf, true, 300.f), 0.85f));
	CHECK(near_to(vr::signal(5000.f, walkie, walkie, false, 300.f), 1.f));
	CHECK(near_to(vr::signal(0.f, radio(vr::Kind::Walkie, 77, 255), walkie, true, 300.f), 0.2f)); // a storm of sparks
	CHECK(near_to(vr::distance_quality(200.f, 600.f), 0.85f)); // the file's rf_range stretches the curve
	CHECK(near_to(vr::electro(5.f, 50.f), 0.9f));
	CHECK(near_to(vr::electro(50.f, 50.f), 0.f));
	CHECK(near_to(vr::radio_gain(1.f, 0.f), 1.f));
	CHECK(near_to(vr::radio_gain(1.f, 1.f), 0.1f)); // heard through the air as well: the set is ducked
}

TEST(voice_radio_emission_hops_and_returns_to_the_chosen_frequency)
{
	vr::HopState s;
	CHECK(vr::set_tuned(s, 77));
	CHECK(!vr::set_tuned(s, 77)); // the same word twice is one action
	CHECK(!vr::set_tuned(s, 0));
	const uint32_t routed = s.routing_revision;
	CHECK_EQ(s.effective_frequency, 77u);
	CHECK(vr::set_event(s, vr::Event::Emission, 1000, 12345));
	CHECK(!vr::set_event(s, vr::Event::Emission, 1000, 12345));
	CHECK(s.routing_revision != routed);
	uint64_t now = 1000;
	int hops = 0;
	for (int i = 0; i < 50; ++i)
	{
		const uint16_t before = s.effective_frequency;
		if (vr::advance(s, now))
		{
			++hops;
			CHECK(s.effective_frequency != before);
			CHECK(vr::frequency_valid(s.effective_frequency));
			CHECK(s.next_hop_at >= now + 350 && s.next_hop_at <= now + 900);
		}
		now += 1000;
	}
	CHECK_EQ(hops, 50);
	CHECK(vr::set_tuned(s, 88)); // the dial moves during the storm: the hop goes on
	CHECK(s.effective_frequency != 88 || s.tuned_frequency == 88);
	CHECK(vr::set_event(s, vr::Event::None, now, 0));
	CHECK_EQ(s.effective_frequency, 88u);
	CHECK(!vr::advance(s, now + 10000));
	const uint32_t r = s.routing_revision;
	vr::reset_device(s);
	CHECK_EQ(s.tuned_frequency, 0u);
	CHECK(s.routing_revision != r && s.routing_revision != 0);
	CHECK(vr::strongest_event(true, true) == vr::Event::Emission);
	CHECK(vr::strongest_event(false, true) == vr::Event::PsiStorm);
	CHECK_EQ(vr::combine_interference(0, vr::Event::None), 0u);
	CHECK(vr::combine_interference(0, vr::Event::PsiStorm) > vr::combine_interference(0, vr::Event::Emission));
}

TEST(voice_radio_reporter_repeats_a_change_until_confirmed_then_beats)
{
	vr::TuningReporter rep;
	CHECK(!rep.due(0, 0));
	CHECK(rep.due(1, 0));
	rep.sent(1, 0);
	CHECK(!rep.due(1, 100));
	CHECK(rep.due(1, 125)); // not confirmed: again
	rep.acknowledge(1, 130);
	CHECK(!rep.due(1, 500));
	CHECK(rep.due(1, 880)); // the heartbeat
	CHECK(rep.due(2, 131)); // a change: at once
	rep.invalidate();
	CHECK(rep.due(1, 0));
}

TEST(voice_radio_wire_golden_bytes_and_refusals)
{
	vr::Tuning t;
	t.device = 0x1234;
	t.frequency = 77;
	t.revision = 5;
	Writer w;
	t.write(w);
	const std::vector<uint8_t> tuning_bytes = {0x34, 0x12, 0x4D, 0x00, 0x05, 0x00, 0x00, 0x00};
	CHECK(w.data() == tuning_bytes);
	{
		Reader r(w.data().data(), w.size());
		vr::Tuning back;
		CHECK(back.read(r));
		CHECK_EQ(back.frequency, 77u);
	}
	for (const vr::Tuning bad : {vr::Tuning{0x1234, 0, 5}, vr::Tuning{0x1234, 77, 0}, vr::Tuning{kNoId, 77, 5}, vr::Tuning{0x1234, 1000, 5}})
	{
		Writer b;
		bad.write(b);
		Reader r(b.data().data(), b.size());
		vr::Tuning back;
		CHECK(!back.read(r));
	}
	vr::TuningSync s;
	s.device = 0x0102;
	s.tuned_frequency = 77;
	s.effective_frequency = 500;
	s.intent_revision = 3;
	s.routing_revision = 9;
	s.event_epoch = 2;
	s.event = vr::Event::PsiStorm;
	Writer sw;
	s.write(sw);
	const std::vector<uint8_t> sync_bytes = {0x02, 0x01, 0x4D, 0x00, 0xF4, 0x01, 0x03, 0x00, 0x00, 0x00,
	                                         0x09, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x02};
	CHECK(sw.data() == sync_bytes);
	{
		Reader r(sw.data().data(), sw.size());
		vr::TuningSync back;
		CHECK(back.read(r));
		CHECK(back.event == vr::Event::PsiStorm);
	}
	voice::Walkie k;
	k.peer = 3;
	k.speaker = 0x0A0B;
	k.frequency = 77;
	k.interference = 9;
	k.speech = 128;
	k.sequence = 0x01020304;
	k.audio.fill(0xFF);
	Writer kw;
	k.write(kw);
	CHECK_EQ(kw.size(), 334u);
	const std::vector<uint8_t> walkie_head = {0x03, 0x00, 0x00, 0x00, 0x0B, 0x0A, 0x4D, 0x00, 0x09, 0x80, 0x04, 0x03, 0x02, 0x01};
	CHECK(std::vector<uint8_t>(kw.data().begin(), kw.data().begin() + 14) == walkie_head);
	{
		Reader r(kw.data().data(), kw.size());
		voice::Walkie back;
		CHECK(back.read(r));
		CHECK_EQ(back.sequence, 0x01020304u);
	}
	k.peer = kMaxPeerSlots; // no such seat
	Writer bad;
	k.write(bad);
	Reader br(bad.data().data(), bad.size());
	voice::Walkie back;
	CHECK(!back.read(br));
}

TEST(voice_radio_an_older_word_is_told_on_the_circle_of_revisions)
{
	CHECK(vr::older_revision(4, 5));
	CHECK(!vr::older_revision(5, 5)); // the same word again: a heartbeat
	CHECK(!vr::older_revision(6, 5));
	uint32_t r = 0xFFFFFFFFu;
	vr::bump_revision(r); // skips 0
	CHECK_EQ(r, 1u);
	CHECK(vr::older_revision(0xFFFFFFFFu, r));
	CHECK(!vr::older_revision(r, 0xFFFFFFFFu));
}

// The relay writes a frame once and rewrites only the route of each next group of listeners: the bytes are those the Audio of that
// route writes itself, the layout is pinned by its first bytes.
TEST(voice_audio_route_rewritten_in_place_is_the_bytes_of_its_own_write)
{
	voice::Audio a;
	a.speaker = 0x0A0B;
	a.pos[0] = 1.f;
	a.pos[1] = -2.f;
	a.pos[2] = 0.5f;
	a.reach = 25;
	a.frame.map = 0x01020304;
	a.frame.sequence = 9;
	for (size_t i = 0; i < voice::kSamples; ++i)
	{
		a.frame.audio[i] = uint8_t(i * 7);
	}
	a.set_route({vr::Acoustic | vr::RadioPath, vr::Kind::Rf, 200, 77, 0x11223344});
	Writer w;
	a.write(w);
	const std::vector<uint8_t> head = {0x0B, 0x0A, 0x00, 0x00, 0x80, 0x3F, 0x00, 0x00, 0x00, 0xC0, 0x00, 0x00, 0x00, 0x3F,
	                                   0x03, 0x19, 0x01, 0xC8, 0x4D, 0x00, 0x44, 0x33, 0x22, 0x11, 0x04, 0x03, 0x02, 0x01};
	CHECK(std::vector<uint8_t>(w.data().begin(), w.data().begin() + head.size()) == head);
	const voice::Route routes[] = {{vr::Acoustic, vr::Kind::None, 0, 0, 0},
	                               {vr::Acoustic | vr::Legacy, vr::Kind::None, 0, 0, 0},
	                               {vr::RadioPath, vr::Kind::Walkie, 255, 999, 1},
	                               {vr::Acoustic | vr::RadioPath, vr::Kind::Rf, 1, 1, 0xFFFFFFFFu}};
	for (const voice::Route& route : routes)
	{
		a.set_route(route);
		CHECK(a.route() == route);
		a.rewrite_route(w, 0);
		Writer own;
		a.write(own);
		CHECK(w.data() == own.data());
	}
}

TEST(voice_fanout_groups_the_listeners_of_a_frame_by_route_in_fixed_room)
{
	voice::Fanout f;
	const voice::Route air{vr::Acoustic, vr::Kind::None, 0, 0, 0};
	const voice::Route radio{vr::RadioPath, vr::Kind::Walkie, 255, 77, 3};
	CHECK(f.add(air, 2));
	CHECK(f.add(radio, 3));
	CHECK(f.add(air, 4));
	CHECK_EQ(f.size(), size_t(2));
	CHECK(f.route(0) == air); // in the order of their first listener
	CHECK(f.route(1) == radio);
	CHECK(f.has(0, 2) && f.has(0, 4) && !f.has(0, 3));
	CHECK(f.has(1, 3) && !f.has(1, 2));
	f.clear();
	CHECK_EQ(f.size(), size_t(0));
	for (PeerId p = 0; p < kMaxPeerSlots; ++p)
	{
		CHECK(f.add(air, p));
	}
	CHECK(!f.add(air, kMaxPeerSlots)); // a seat more than there are: refused, the caller counts it
	f.clear();
	for (uint32_t i = 0; i < kMaxPeerSlots; ++i)
	{
		CHECK(f.add({vr::RadioPath, vr::Kind::Walkie, 255, uint16_t(1 + i), 1}, PeerId(i)));
	}
	CHECK(!f.add({vr::RadioPath, vr::Kind::Walkie, 255, 500, 1}, 0));
	CHECK_EQ(f.size(), size_t(kMaxPeerSlots));
}

TEST(voice_audio_paths_carry_a_radio_only_when_they_say_so)
{
	voice::Audio a;
	a.speaker = 5;
	a.reach = 25;
	const auto reads = [](const voice::Audio& x)
	{
		Writer w;
		x.write(w);
		Reader r(w.data().data(), w.size());
		voice::Audio back;
		return back.read(r);
	};
	CHECK(reads(a));
	a.kind = vr::Kind::Walkie; // a radio on a frame that came through the air only
	CHECK(!reads(a));
	a.paths = vr::Acoustic | vr::RadioPath;
	a.quality = 200;
	a.frequency = 77;
	a.revision = 4;
	CHECK(reads(a));
	a.quality = 0;
	CHECK(!reads(a));
	a.quality = 200;
	a.paths = vr::RadioPath;
	a.reach = 0;
	a.pos[0] = std::nanf(""); // by radio alone: no place
	CHECK(reads(a));
	a.paths = vr::RadioPath | vr::Legacy;
	CHECK(!reads(a));
	a.paths = 8;
	CHECK(!reads(a));
	voice::Frame f;
	f.talk = 2;
	Writer fw;
	f.write(fw);
	Reader fr(fw.data().data(), fw.size());
	CHECK(!f.read(fr));
}

TEST(voice_mixer_places_a_voice_between_the_ears_and_colours_a_radio)
{
	voice::Mixer mixer;
	voice::Audio a;
	a.speaker = 3;
	a.frame.map = 1;
	a.frame.sequence = 1;
	a.frame.audio.fill(voice::encode_mulaw(8000));
	voice::Shape right;
	right.right = 1.f;
	right.send = 0.5f;
	CHECK_EQ(mixer.enqueue(a, 3, 1, 1000, right, false, false), voice::Drop::None);
	voice::Stereo out;
	CHECK(mixer.mix(out, 1040));
	CHECK_EQ(out.left(100), 0);
	CHECK(out.right(100) > 7000);
	CHECK(out.send[200] > 3000);
	for (size_t i = 0; i < voice::kSamples; ++i)
		a.frame.audio[i] = voice::encode_mulaw(int16_t((i % 16) < 8 ? 8000 : -8000)); // a tone in the voice band: a set passes it
	voice::Shape set;
	set.kind = vr::Kind::Walkie;
	set.radio = 1.f;
	set.radio_quality = 1.f;
	a.speaker = 4;
	CHECK_EQ(mixer.enqueue(a, 4, 1, 2000, set, false, false), voice::Drop::None);
	CHECK(mixer.mix(out, 2040));
	CHECK(out.left(200) != 0 && out.left(200) == out.right(200)); // the set in the hands: the middle
	CHECK_EQ(mixer.enqueue(a, 5, 1, 2000, voice::Shape(), false, false), voice::Drop::Silent);
}

TEST(voice_room_echoes_indoors_only_and_its_tail_ends)
{
	namespace va = coop::voice_acoustic;
	CHECK_EQ(va::parameters(va::kEaxEnvironmentForest, 1.f, 1.f, 1.f).wet, 0.f);
	const va::Parameters room = va::parameters(va::kEaxEnvironmentRoom, 1.f, 0.3f, 0.8f);
	CHECK(room.wet > 0.f && room.wet <= 0.22f);
	CHECK(room.feedback > 0.f && room.feedback < 1.f);
	va::EnvironmentGate gate;
	CHECK_EQ(gate.update(true, true, 0), 0.f);
	CHECK_EQ(gate.update(true, true, 300), 0.f); // not confirmed yet
	gate.update(true, true, 400);
	CHECK(gate.update(true, true, 1100) > 0.9f);
	va::Processor p;
	std::vector<int32_t> send(voice::kSamples * 2, 8000), wet(voice::kSamples * 2, 0);
	p.process(send.data(), wet.data(), voice::kSamples, room);
	CHECK(p.has_tail());
	std::fill(send.begin(), send.end(), 0);
	int frames = 0;
	while (p.has_tail() && frames < 200)
	{
		p.process(send.data(), wet.data(), voice::kSamples, room);
		++frames;
	}
	CHECK(!p.has_tail());
	CHECK(frames <= 2 * int(voice_acoustic::kSampleRate) / int(voice::kSamples) + 1);
}

TEST(voice_settings_of_the_radios_and_the_reach_keep_their_bounds)
{
	voice::Settings s;
	CHECK(s.immersive);
	CHECK(!s.set("immersive", 2));
	CHECK(s.set("immersive", 0));
	CHECK(!s.immersive);
	CHECK(!s.set("reach_shout", 300)); // a reach is one byte of metres on the wire
	CHECK(s.set("reach_shout", 150));
	CHECK_EQ(s.reach.shout, 150.f);
	CHECK(!s.set("speech_floor_db", -20));
	CHECK(s.set("rf_range", 600));
	CHECK(!s.set("electro_range", 0));
	CHECK(s.set("mouth_height", 1.7));
}

TEST(voice_radio_calibration_and_analog_range)
{
	namespace rf = coop::voice_radio;
	const rf::Radio walkie{rf::Kind::Walkie, 106, 1};
	const rf::Radio stock{rf::Kind::Rf, 106, 2, 0, 90.f};
	const rf::Radio antenna{rf::Kind::Rf, 106, 3, 0, 160.f};
	CHECK_EQ(rf::paths(120.f, 25.f, true, walkie, stock, 300.f), 0);
	CHECK_EQ(rf::paths(120.f, 25.f, true, walkie, antenna, 300.f), rf::RadioPath);
	CHECK_EQ(rf::paths(120.f, 25.f, true, antenna, walkie, 300.f), 0);
	CHECK_EQ(rf::paths(120.f, 25.f, true, stock, antenna, 300.f), 0);
	CHECK_EQ(rf::paths(120.f, 25.f, true, walkie, antenna, 110.f), 0);
	CHECK_EQ(rf::paths(120.f, 25.f, false, walkie, antenna, 300.f), 0);
	CHECK_EQ(rf::range(rf::quantize(rf::speech_level(-53, -66, -53, -33, -17)), {}), 8.f);
	CHECK_EQ(rf::range(rf::quantize(rf::speech_level(-17, -66, -53, -33, -17)), {}), 100.f);
	CHECK(!rf::calibration_valid(-66, -53, -51, -17));
	CHECK(rf::occluded_range(25.f, 0.15f) < rf::occluded_range(25.f, 1.f));
	CHECK_EQ(rf::radiation_hiss(255, 0.f), 0.f);
	CHECK_EQ(rf::radiation_level(0.05f), 255u);
	CHECK_EQ(rf::radiation_level(-1.f), 0u);
}

TEST(voice_mixer_keeps_dry_playback_and_uses_each_queued_frame_send)
{
	using namespace coop::voice;
	Mixer mixer;
	mixer.configure(1, 0);
	Audio a;
	a.speaker = 1;
	a.frame.map = 7;
	a.frame.sequence = 1;
	const auto byte = encode_mulaw(4000);
	const int16_t pcm = decode_mulaw(byte);
	a.frame.audio.fill(byte);
	Shape shape{1.f};
	shape.send = 0.5f;
	CHECK_EQ(mixer.enqueue(a, 1, 7, 1000, shape, false, false), Drop::None);
	a.frame.sequence = 2;
	CHECK_EQ(mixer.enqueue(a, 1, 7, 1020, 1.f, false, false), Drop::None);
	a.speaker = 2;
	a.frame.sequence = 1;
	CHECK_EQ(mixer.enqueue(a, 2, 7, 1020, 1.f, false, false), Drop::None);
	Stereo out;
	REQUIRE(mixer.mix(out, 1020));
	CHECK_EQ(out.left(0), pcm * 2);
	CHECK_EQ(out.send[0], pcm / 2);
	REQUIRE(mixer.mix(out, 1040));
	CHECK_EQ(out.left(0), pcm);
	CHECK_EQ(out.send.back(), 0);
	CHECK(!mixer.mix(out, 1060));
	CHECK_EQ(out.send[0], 0);
}

TEST(voice_radio_radiation_fades_at_both_edges_without_losing_a_frame)
{
	using namespace coop::voice;
	for (const auto kind : {vr::Kind::Walkie, vr::Kind::Rf})
	{
		Mixer mixer;
		mixer.configure(1, 0);
		Audio a;
		a.speaker = 1;
		a.frame.map = 7;
		a.frame.audio.fill(encode_mulaw(0));
		Shape shape;
		shape.kind = kind;
		shape.radio = 1.f;
		Stereo out;
		for (unsigned frame = 0; frame < 5; ++frame)
		{
			a.frame.sequence = frame + 1;
			const auto now = 1000 + frame * 20;
			const bool inside = frame == 1 || frame == 2;
			shape.radio_hiss = vr::radiation_hiss(inside ? 255 : 0, 1.f);
			REQUIRE(mixer.enqueue(a, 1, 7, now, shape, false, false) == Drop::None);
			REQUIRE(mixer.mix(out, now));

			// Compare summed amplitudes at the edges, not individual samples of the noise generator.
			int first = 0, last = 0;
			constexpr size_t window = kSamples / 4;
			for (size_t i = 0; i < window; ++i)
			{
				first += std::abs(int(out.left(i)));
				last += std::abs(int(out.left(kSamples - window + i)));
			}
			if (frame == 0 || frame == 4)
				CHECK(first == 0 && last == 0);
			else if (frame == 1)
				CHECK(first > 0 && last > 3 * first);
			else if (frame == 2)
				CHECK(first > 0 && last > 0);
			else
				CHECK(last > 0 && first > 3 * last);
		}
	}
}
