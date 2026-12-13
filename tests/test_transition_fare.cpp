// Anomaly Coop unit tests: the offers of the decider's board (coop_transition.h). The host measures each passenger and decides
// whether his trip is free; each offer has a number, and a yes from afar names that number and the price the player's own
// game counted for it. The board keeps the yes with its price only within its attempt and offer, and the decided roster
// keeps it with its row (the host takes it before Going: tests/test_item_state_send.cpp, group_fares). An exit the level's
// scripts switched off is no exit for any lookup (exit_usable).
#include "test_util.h"

#include "coop_transition.h"

#include <initializer_list>
#include <vector>

using namespace coop;
using namespace coop::transition;

namespace
{
constexpr uint32_t kA = 7; // the host's exit 7 (a level changer id)

Reader reader_of(const Writer& w) { return Reader(w.ptr(), w.size()); }

std::vector<Member> party(std::initializer_list<uint32_t> ids)
{
	std::vector<Member> v;
	for (uint32_t id : ids)
	{
		Member m;
		m.id = id;
		m.remote = id != 0;
		v.push_back(m);
	}
	return v;
}

const DistFn kNear = [](uint32_t, uint32_t) { return 1.f; };

Row row_of(const Status& s, uint32_t id)
{
	for (const Row& r : s.rows)
		if (r.id == id)
			return r;
	Row none;
	none.id = 0xdeadbeef;
	return none;
}

VoteMsg vote_of(uint8_t op, uint32_t exit)
{
	VoteMsg v;
	v.op = op;
	v.changer = uint16_t(exit);
	return v;
}

VoteFacts in_world_far()
{
	VoteFacts f;
	f.in_world = true;
	f.exit_known = true;
	f.dist = 480.f;
	return f;
}
} // namespace

TEST(transition_a_yes_from_afar_carries_its_fare_and_nothing_else_does)
{
	// The guide yes (a ready without an exit) carries attempt and fare like a consent; a cancel the attempt only; a claim at
	// an exit (ready, route) neither: it is free.
	VoteMsg yes = vote_of(VoteReady, kNoChanger);
	yes.attempt = 15;
	yes.quote = 307;
	yes.fare = 1400;
	Writer w;
	yes.write(w);
	CHECK_EQ(w.size(), size_t(15));
	VoteMsg back;
	Reader r = reader_of(w);
	CHECK(back.read(r));
	CHECK(back.pays());
	CHECK_EQ(back.attempt, 15u);
	CHECK_EQ(back.quote, 307u);
	CHECK_EQ(back.fare, 1400u);
	VoteMsg cancel = vote_of(VoteCancel, kNoChanger);
	cancel.attempt = 15;
	cancel.fare = 1400;
	Writer wc;
	cancel.write(wc);
	CHECK_EQ(wc.size(), size_t(11));
	Reader rc = reader_of(wc);
	CHECK(back.read(rc));
	CHECK(!back.pays());
	CHECK_EQ(back.fare, 0u);
	VoteMsg at_exit = vote_of(VoteReady, 16601);
	at_exit.fare = 1400;
	Writer we;
	at_exit.write(we);
	CHECK_EQ(we.size(), size_t(3));
	// a yes cut before its fare is refused (no yes from afar is free by accident)
	Writer cut;
	cut.u8(VoteConsent);
	cut.u16(16601);
	cut.u32(15);
	Reader rcut = reader_of(cut);
	CHECK(!back.read(rcut));
}

TEST(transition_each_passenger_accepts_only_their_current_offer)
{
	Board b;
	b.start_guide(1, 0);
	const auto m = party({0, 1, 2});
	float distance = 20.4f;
	const DistFn dist = [&](uint32_t id, uint32_t) { return id == 1 ? 0.f : distance; };
	auto s = b.tick(m, dist, 100, 20.f);
	const Row me = row_of(s, 0);
	CHECK(me.quote && me.metres == distance && !me.free && me.dist_m == 20);
	CHECK(!b.accepts(2, b.attempt(), me.quote, 100));
	CHECK(!b.accepts(0, b.attempt(), me.quote, 0));
	CHECK(b.accepts(0, b.attempt(), me.quote, 100));
	b.claim(0, kGuideGoal, 110, 100);
	distance = 20.f;
	s = b.tick(m, dist, 200, 20.f);
	CHECK(!b.claimed(0));
	CHECK(row_of(s, 0).free);
	CHECK(!b.accepts(0, b.attempt(), me.quote, 100));
	distance = 20.4f;
	s = b.tick(m, dist, 300, 20.f);
	CHECK(row_of(s, 0).quote != me.quote);
	CHECK(!b.accepts(0, b.attempt(), me.quote, 100));
	CHECK(b.accepts(0, b.attempt(), row_of(s, 0).quote, 100));
}

TEST(transition_force_requires_a_new_yes_from_a_paid_passenger)
{
	Board b;
	b.claim(1, kA, 10);
	auto m = party({0, 1, 2});
	const DistFn dist = [](uint32_t id, uint32_t) { return id == 0 ? 50.f : 0.f; };
	b.tick(m, dist, 100, 20.f);
	const auto first = b.attempt();
	b.consent(0, kA, 105, 100);
	b.force(kA);
	const auto next = b.tick(m, dist, 110, 20.f);
	CHECK(b.attempt() != first && !next.go && !b.claimed(0));
	CHECK(row_of(next, 2).mark == Mark::Ready);
	b.consent(0, kA, 120, 100);
	CHECK(b.tick(m, dist, 130, 20.f).go);
}

TEST(transition_the_board_keeps_the_fare_of_the_latest_yes)
{
	const auto m = party({0, 1, 2});
	Board b;
	b.claim(1, kA, 0);
	b.consent(0, kA, 10, 1400);
	Status s = b.tick(m, kNear, 20);
	CHECK_EQ(row_of(s, 0).fare, 1400u);
	CHECK_EQ(row_of(s, 1).fare, 0u); // at the exit: free
	b.consent(0, kA, 30, 700); // a new yes from closer: its own price
	CHECK_EQ(b.tick(m, kNear, 40).rows.front().fare, 700u);
	b.claim(0, kA, 50); // he walked into the exit: free
	CHECK_EQ(b.tick(m, kNear, 60).rows.front().fare, 0u);
	b.consent(2, kA, 70, 500);
	b.consent(2, kA, 80, 500); // his refresh: the same yes, the same price
	s = b.tick(m, kNear, 90);
	CHECK(s.go);
	CHECK_EQ(row_of(s, 2).fare, 500u);
	CHECK(row_of(s, 2).consent);
	// a guide trip: every yes keeps its price, the one who asked pays nothing
	Board g;
	g.start_guide(1, 0);
	g.claim(0, kGuideGoal, 10, 1200);
	g.claim(2, kGuideGoal, 10, 300);
	g.claim(2, kGuideGoal, 20, 300); // the refresh of the same yes
	s = g.tick(m, kNear, 30);
	CHECK(s.go);
	CHECK_EQ(row_of(s, 0).fare, 1200u);
	CHECK_EQ(row_of(s, 1).fare, 0u);
	CHECK_EQ(row_of(s, 2).fare, 300u);
}

TEST(transition_an_exit_switched_off_here_is_no_exit_anywhere)
{
	ExitFacts f{false, false, false, false};
	CHECK(!exit_usable(f)); // no record
	f.record = true;
	CHECK(exit_usable(f)); // another level's exit: its own world decides it
	f.ours = true;
	CHECK(exit_usable(f)); // this level's, its object not up: as the record says
	f.online = true;
	CHECK(!exit_usable(f)); // up and switched off by the level's scripts
	f.enabled = true;
	CHECK(exit_usable(f));
}

TEST(transition_force_does_not_replace_the_new_leader)
{
	Board b;
	b.claim(1, kA, 10);
	b.claim(2, 8, 20);
	b.claim(3, kA, 30);
	b.force(kA);
	b.forget(1);
	const Status s = b.tick(party({0, 2, 3}), kNear, 40);
	CHECK(!s.go);
	CHECK_EQ(s.goal, 8u);
}

TEST(transition_losing_and_regaining_an_exit_revokes_both_kinds_of_passenger)
{
	for (uint32_t passenger : {0u, 4u})
	{
		Board b;
		b.claim(1, kA, 10);
		b.claim(2, 8, 20);
		b.claim(3, kA, 30);
		b.consent(passenger, kA, 40, 1400);
		b.forget(1);
		b.forget(2);
		const Status s = b.tick(party({passenger, 3}), kNear, 50);
		CHECK(!s.go);
		CHECK_EQ(row_of(s, passenger).fare, 0u);
	}
}

TEST(transition_a_paid_yes_keeps_its_price_while_the_passenger_walks)
{
	Board b;
	b.claim(1, kA, 10);
	const auto m = party({0, 1, 2}); // 2 stays away: the board keeps waiting
	float distance = 120.f;
	const DistFn dist = [&](uint32_t id, uint32_t) { return id == 1 ? 1.f : id == 2 ? 500.f : distance; };
	auto s = b.tick(m, dist, 100, 20.f);
	const uint32_t open = row_of(s, 0).quote;
	distance = 120.f + kQuoteStepM * 0.5f; // a step: the open offer stays, a held key is not reset
	s = b.tick(m, dist, 110, 20.f);
	CHECK_EQ(row_of(s, 0).quote, open);
	CHECK_EQ(row_of(s, 0).metres, 120.f);
	distance = 120.f + kQuoteStepM; // a walk: a new offer for the new metres
	s = b.tick(m, dist, 120, 20.f);
	const uint32_t offer = row_of(s, 0).quote;
	CHECK(offer != open && row_of(s, 0).metres == distance);
	CHECK(b.accepts(0, b.attempt(), offer, 300));
	b.consent(0, kA, 130, 300);
	for (float walk : {400.f, 21.f, 90.f}) // walking after the yes changes nothing while the trip stays paid
	{
		distance = walk;
		s = b.tick(m, dist, 140, 20.f);
		CHECK(b.claimed(0) && row_of(s, 0).quote == offer && row_of(s, 0).fare == 300u && row_of(s, 0).mark == Mark::Ready);
	}
	distance = 20.f; // within the free radius: another offer, the paid yes is gone
	s = b.tick(m, dist, 150, 20.f);
	CHECK(!b.claimed(0) && row_of(s, 0).free && row_of(s, 0).quote != offer);
}
