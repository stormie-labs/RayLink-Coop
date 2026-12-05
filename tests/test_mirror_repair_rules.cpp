#include "test_util.h"
#include "coop_mirror_repair_rules.h"
#include "srv/coop_mapserver_rules.h"

#include <algorithm>
#include <fstream>
#include <iterator>
#include <string>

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

// One question per copy, not per id: a body that went offline and came back, or another NPC under a reused id, is a new copy
// with no snapshot and no dialog of its own, and may be asked about in the same world.
TEST(mirror_repair_asks_again_for_another_copy_under_the_id)
{
	reconcile::Queue queue;
	Book book;
	book.world(7);
	const Identity first{7, 18, 300, "npc"};
	REQUIRE(book.enqueue(queue, 99, first));
	REQUIRE(book.sent(99, &first));
	CHECK(book.accept(99, first, first));
	CHECK(!book.enqueue(queue, 99, first)); // the same copy is asked once
	const Identity again{7, 18, 420, "npc"}; // offline and back: a new body under the id
	CHECK(book.enqueue(queue, 99, again));
	CHECK(!book.enqueue(queue, 99, again));
	CHECK(book.enqueue(queue, 99, {7, 25, 500, "other_npc"})); // the id went to another NPC
}

// A copy that went before its question did: the question goes about the copy that is here now.
TEST(mirror_repair_a_new_copy_replaces_the_question_about_the_old_one)
{
	reconcile::Queue queue;
	Book book;
	book.world(7);
	const Identity old_copy{7, 18, 300, "npc"};
	const Identity new_copy{7, 18, 301, "npc"};
	REQUIRE(book.enqueue(queue, 99, old_copy)); // queued, not sent yet
	CHECK(book.enqueue(queue, 99, new_copy));
	CHECK_EQ(queue.size(), size_t(1)); // still one entry for the id
	CHECK(book.sent(99, &new_copy));
	CHECK(book.accept(99, new_copy, new_copy));
}

TEST(mirror_repair_verdict_names_tell_the_triggers_apart)
{
	const Verdict all[] = {Verdict::Absent, Verdict::Dead, Verdict::Offline, Verdict::OnlineBody, Verdict::OnlineNobody};
	for (const Verdict a : all)
	{
		REQUIRE(verdict_name(a) != nullptr);
		CHECK(std::string(verdict_name(a)) != "?");
		for (const Verdict b : all)
			CHECK(a == b || std::string(verdict_name(a)) != verdict_name(b));
	}
	CHECK(std::string(verdict_name(Verdict(200))) == "?");
}

namespace
{
std::string roster_source()
{
	std::string path = __FILE__;
	path.resize(path.find_last_of("\\/") + 1);
	std::ifstream in(path + "../engine/src/xrGame/coop/coop_roster.cpp", std::ios::binary);
	std::string src((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
	src.erase(std::remove(src.begin(), src.end(), '\r'), src.end());
	return src;
}

std::string body_of(const std::string& src, const char* head)
{
	const size_t first = src.find(head);
	if (first == std::string::npos)
		return std::string();
	const size_t last = src.find("\n}\n", first);
	return src.substr(first, last == std::string::npos ? std::string::npos : last - first);
}
} // namespace

// The client asks about the copy that is here: its identity first, then whether that copy was asked about.
TEST(mirror_repair_probe_dedupes_by_the_copy_here)
{
	const std::string probe = body_of(roster_source(), "void client_probe_mirror(u16 id)");
	REQUIRE(!probe.empty());
	const size_t identity = probe.find("mirror_identity(id, generation, identity)");
	const size_t seen = probe.find("g_mirror_probes.seen(id_host, identity)");
	const size_t enqueue = probe.find("g_mirror_probes.enqueue(g_rc_repairs, id_host, identity)");
	CHECK(identity != std::string::npos && seen != std::string::npos && enqueue != std::string::npos);
	CHECK(identity < seen && seen < enqueue);
}

// One bounded line per accepted verdict, before the copy is changed: it names what the decider has of the NPC.
TEST(mirror_repair_verdict_is_named_in_the_log)
{
	const std::string dump = body_of(roster_source(), "void client_on_state_dump(PeerId, Reader& r)");
	REQUIRE(!dump.empty());
	const size_t accept = dump.find("g_mirror_probes.accept(reply.id, reply.identity, current)");
	const size_t gate = dump.find("if (log_allowed(g_rc_log))");
	const size_t line = dump.find("mirror_repair::verdict_name(reply.verdict)");
	const size_t act = dump.find("switch (reply.verdict)");
	CHECK(accept != std::string::npos && gate != std::string::npos && line != std::string::npos && act != std::string::npos);
	CHECK(accept < gate && gate < line && line < act);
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
