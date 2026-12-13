// A client's rebuild of an item from the host's copy (xrCoop/coop_rebuild_rules.h): every item ends with the copy, the host's
// word that it has none, or the world's end; none is dropped on a count, and the money its purchase held is let go only then.
// Both modes: the item is the client's, its copy the host's (Coop) or its map server's through the world (Server) — the same
// ordered lane carries the balance and then the copy in either.
#include "test_util.h"

#include "coop_rebuild_rules.h"

#include <map>
#include <set>
#include <vector>

using namespace coop;

namespace
{
struct Acts
{
	std::vector<std::pair<uint16_t, rebuild::Act>> all;
	std::map<uint16_t, uint32_t> done; // id -> hold let go
	size_t count(rebuild::Act a) const
	{
		size_t n = 0;
		for (const auto& x : all)
			n += x.second == a;
		return n;
	}
};

void step(rebuild::Book& b, uint64_t now, const std::set<uint16_t>& here, Acts& acts)
{
	b.step(now, [&](uint16_t id) { return here.count(id) != 0; }, [&](uint16_t id, rebuild::Act a, uint32_t hold) {
		acts.all.push_back({id, a});
		if (a == rebuild::Act::Done)
			acts.done[id] = hold;
	});
}
} // namespace

TEST(rebuild_ends_with_the_copy_and_lets_go_of_its_hold_then)
{
	rebuild::Book b;
	Acts acts;
	std::set<uint16_t> here = {17};
	REQUIRE(b.add(17, 5));
	CHECK(!b.add(17, 5)); // once
	step(b, 1000, here, acts);
	CHECK(acts.count(rebuild::Act::Destroy) == 1 && b.find(17)->stage == rebuild::Stage::Destroying);
	here.erase(17); // the local destroy went through
	step(b, 1100, here, acts);
	CHECK(acts.count(rebuild::Act::Ask) == 1 && b.find(17)->stage == rebuild::Stage::Asking);
	step(b, 1200, here, acts);
	CHECK(acts.count(rebuild::Act::Ask) == 1 && acts.done.empty()); // asked, waiting
	here.insert(17); // the host's copy
	step(b, 1300, here, acts);
	CHECK(acts.done.count(17) && acts.done[17] == 5 && b.empty());
}

TEST(rebuild_past_its_tries_stays_unfinished_until_the_next_departure_attempt)
{
	rebuild::Book b;
	Acts acts;
	std::set<uint16_t> here;
	REQUIRE(b.add(17, 5));
	step(b, 0, {17}, acts); // destroy
	step(b, 10, here, acts); // ask 1
	uint64_t now = 10;
	for (int i = 0; i < 4; ++i)
	{
		now += rebuild::kAskMs + 1;
		step(b, now, here, acts);
	}
	CHECK(acts.count(rebuild::Act::Ask) == rebuild::kTries);
	CHECK(!b.empty() && b.paused() == 1 && acts.done.empty()); // never dropped: the departure still waits for it
	now += 100000;
	step(b, now, here, acts);
	CHECK(acts.count(rebuild::Act::Ask) == rebuild::kTries); // paused asks nothing on its own
	b.resume(); // the next departure attempt
	step(b, now + 1, here, acts);
	CHECK(acts.count(rebuild::Act::Ask) == rebuild::kTries + 1 && b.paused() == 0);
	// the copy may come while it is paused, too
	for (int i = 0; i < 4; ++i)
	{
		now += rebuild::kAskMs + 1;
		step(b, now, here, acts);
	}
	CHECK(b.paused() == 1);
	step(b, now + 1, {17}, acts);
	CHECK(b.empty() && acts.done[17] == 5);
}

TEST(rebuild_whose_destroy_never_happens_pauses_and_tries_again)
{
	rebuild::Book b;
	Acts acts;
	REQUIRE(b.add(17, 0));
	uint64_t now = 0;
	for (int i = 0; i < 5; ++i)
	{
		step(b, now, {17}, acts);
		now += rebuild::kDestroyMs + 1;
	}
	CHECK(acts.count(rebuild::Act::Destroy) == rebuild::kTries && b.paused() == 1);
	step(b, now, {}, acts); // the destroy came late: its copy is asked for
	CHECK(acts.count(rebuild::Act::Ask) == 1 && b.paused() == 0);
}

TEST(rebuild_ends_when_the_host_has_none)
{
	rebuild::Book b;
	Acts acts;
	REQUIRE(b.add(17, 7));
	const auto on = [&](uint16_t id, rebuild::Act a, uint32_t hold) {
		acts.all.push_back({id, a});
		acts.done[id] = hold;
	};
	CHECK(!b.host_has_none(17, on)); // not asked yet: a destroy of an earlier copy says nothing of this one
	step(b, 0, {17}, acts);
	step(b, 1, {}, acts);
	CHECK(b.host_has_none(17, on) && b.empty() && acts.done[17] == 7);
	CHECK(!b.host_has_none(17, on));
}

TEST(rebuild_past_the_active_bound_waits_its_turn_and_past_the_book_is_refused)
{
	rebuild::Book b;
	Acts acts;
	std::set<uint16_t> here;
	for (uint16_t id = 1; id <= rebuild::kMaxItems; ++id)
	{
		REQUIRE(b.add(id, id));
		here.insert(id);
	}
	CHECK(!b.add(9999, 1)); // the book is full: the caller keeps its hold as without a rebuild
	step(b, 0, here, acts);
	CHECK(acts.count(rebuild::Act::Destroy) == rebuild::kMaxActive);
	CHECK(b.find(uint16_t(rebuild::kMaxActive + 1))->stage == rebuild::Stage::Waiting);
	// the first ones finish: the next in order start
	for (uint16_t id = 1; id <= 4; ++id)
		here.erase(id);
	step(b, 1, here, acts);
	for (uint16_t id = 1; id <= 4; ++id)
		here.insert(id);
	step(b, 2, here, acts);
	CHECK(acts.done.size() == 4);
	CHECK(b.find(uint16_t(rebuild::kMaxActive + 1))->stage == rebuild::Stage::Destroying);
	CHECK(b.find(uint16_t(rebuild::kMaxActive + 5))->stage == rebuild::Stage::Waiting);
	CHECK(b.size() == rebuild::kMaxItems - 4);
}

TEST(rebuild_another_world_lets_go_of_every_hold)
{
	rebuild::Book b;
	REQUIRE(b.add(17, 5));
	REQUIRE(b.add(18, 6));
	uint32_t released = 0;
	b.clear([&](uint16_t, uint32_t hold) { released += hold; });
	CHECK(released == 11 && b.empty());
}
