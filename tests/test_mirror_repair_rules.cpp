#include "test_util.h"
#include "coop_mirror_repair_rules.h"
#include "srv/coop_mapserver_rules.h"

using namespace coop;
using namespace coop::mirror_repair;

TEST(mirror_repair_verdict_table)
{
	for (bool present : {false, true})
		for (bool alive : {false, true})
			for (bool online : {false, true})
				for (bool body : {false, true})
				{
					const auto want = !present ? Verdict::Absent : !alive ? Verdict::Dead : !online ? Verdict::Offline :
						body ? Verdict::OnlineBody : Verdict::OnlineNobody;
					CHECK_EQ(decide({present, alive, online, body}), want);
				}
}

TEST(mirror_repair_coop_host_answers_for_its_body)
{
	const auto route = mapserver::route_incoming(Msg::StateDumpRequest, false, true, false);
	CHECK(route.here && !route.tunnel);
	CHECK_EQ(decide({true, true, true, true}), Verdict::OnlineBody);
}

TEST(mirror_repair_server_only_the_players_map_answers)
{
	const auto route = mapserver::route_incoming(Msg::StateDumpRequest, true, false, true);
	CHECK(!route.here && route.tunnel);
	CHECK_EQ(decide({true, true, true, false}), Verdict::OnlineNobody);
}

TEST(mirror_repair_dedupes_hints_and_shares_roster_pacing)
{
	reconcile::Queue queue;
	limits::Pacer pacer;
	Book book;
	const Identity stamp{7, 18, 300, "npc"};
	book.world(stamp.world);
	queue.push(99, reconcile::State);
	CHECK(book.enqueue(queue, 99, stamp));
	CHECK(!book.enqueue(queue, 99, stamp));
	CHECK_EQ(queue.size(), size_t(1));
	const auto pace = limits::client_pace(*limits::client_rule(Msg::StateDumpRequest));
	for (uint32_t i = 0; i < pace.burst; ++i)
	{
		REQUIRE(pacer.take(Msg::StateDumpRequest, 100));
	}
	reconcile::Action action;
	CHECK(!take_repair(queue, pacer, 100 + pace.interval_ms - 1, action));
	CHECK_EQ(queue.size(), size_t(1));
	REQUIRE(take_repair(queue, pacer, 100 + pace.interval_ms, action));
	CHECK_EQ(action.id, 99);
	CHECK_EQ(action.what, kProbe | reconcile::State);
	REQUIRE(book.sent(99, &stamp));
	CHECK(book.accept(99, stamp, stamp));
	CHECK(!book.enqueue(queue, 99, stamp));
	book.world(8);
	CHECK(book.enqueue(queue, 99, {8, 18, 300, "npc"}));
}

TEST(mirror_repair_ignores_replaced_mirrors_and_duplicate_replies)
{
	reconcile::Queue queue;
	Book book;
	const Identity stamp{7, 18, 300, "npc"};
	book.world(7);
	REQUIRE(book.enqueue(queue, 99, stamp));
	CHECK(!book.accept(99, stamp, stamp)); // no request sent yet
	REQUIRE(book.sent(99, &stamp));
	CHECK(!book.accept(99, stamp, {7, 18, 301, "npc"}));
	CHECK(!book.accept(99, stamp, {7, 19, 300, "npc"}));
	CHECK(!book.accept(99, stamp, {7, 18, 300, "other_npc"}));
	CHECK(!book.accept(99, stamp, {8, 18, 300, "npc"}));
	CHECK(!book.accept(100, stamp, stamp));
	CHECK(book.accept(99, stamp, stamp));
	CHECK(!book.accept(99, stamp, stamp));
}

TEST(mirror_repair_never_sends_a_probe_for_a_replaced_queued_mirror)
{
	reconcile::Queue queue;
	Book book;
	book.world(7);
	REQUIRE(book.enqueue(queue, 99, {7, 18, 300, "npc"}));
	const Identity replacement{7, 18, 301, "npc"};
	CHECK(!book.sent(99, &replacement));
	CHECK(!book.accept(99, replacement, replacement));
}

TEST(mirror_repair_wire_round_trip_and_bounds)
{
	const Identity stamp{0x01020304, 0x1234, 0x05060708, "npc"};
	Writer request;
	CHECK((Probe{0x4321, kProbe, stamp}).write(request));
	const std::vector<uint8_t> ask{0x21, 0x43, 0x80, 4, 3, 2, 1, 0x34, 0x12, 8, 7, 6, 5, 3, 'n', 'p', 'c'};
	CHECK(request.data() == ask);
	Reader input(request.ptr(), request.size());
	Probe probe;
	REQUIRE(probe.read(input));
	CHECK_EQ(probe.id, 0x4321);
	CHECK_EQ(probe.what, kProbe);
	CHECK(probe.identity == stamp);

	Writer answer;
	CHECK((Reply{probe.id, probe.identity, Verdict::OnlineNobody}).write(answer));
	const std::vector<uint8_t> said{0x21, 0x43, 4, 3, 2, 1, 0x34, 0x12, 8, 7, 6, 5, 3, 'n', 'p', 'c', 4};
	CHECK(answer.data() == said);
	Reader in(answer.ptr(), answer.size());
	Reply reply;
	REQUIRE(reply.read(in));
	CHECK_EQ(reply.id, probe.id);
	CHECK(reply.identity == stamp);
	CHECK_EQ(reply.verdict, Verdict::OnlineNobody);
	for (size_t n = 0; n < answer.size(); ++n)
	{
		Reader short_reply(answer.ptr(), n);
		CHECK(!reply.read(short_reply));
	}
	auto malformed = said;
	malformed[16] = 255;
	Reader bad(malformed.data(), malformed.size());
	CHECK(!reply.read(bad));
}

TEST(online_set_complete_wire_round_trip_and_bounds)
{
	OnlineSetCompleteMsg message{0x01020304, 0x1234, {0x4321, 0x5678}};
	Writer out;
	REQUIRE(message.write(out));
	const std::vector<uint8_t> expected{4, 3, 2, 1, 0x34, 0x12, 2, 0, 0, 0, 0x21, 0x43, 0x78, 0x56};
	CHECK(out.data() == expected);
	OnlineSetCompleteMsg decoded;
	Reader in(out.ptr(), out.size());
	REQUIRE(decoded.read(in));
	CHECK_EQ(decoded.epoch, message.epoch);
	CHECK_EQ(decoded.level, message.level);
	CHECK(decoded.ids == message.ids);
	for (size_t n = 0; n < out.size(); ++n)
	{
		Reader truncated(out.ptr(), n);
		CHECK(!decoded.read(truncated));
	}
	auto bad = expected;
	bad[9] = 255;
	Reader bad_count(bad.data(), bad.size());
	CHECK(!decoded.read(bad_count));
	bad = expected;
	bad.push_back(0);
	Reader trailing(bad.data(), bad.size());
	CHECK(!decoded.read(trailing));
	message.ids.clear();
	Writer empty;
	REQUIRE(message.write(empty));
	Reader none(empty.ptr(), empty.size());
	REQUIRE(decoded.read(none));
	CHECK(decoded.ids.empty());
}
