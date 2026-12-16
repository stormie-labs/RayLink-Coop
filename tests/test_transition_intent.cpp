// A player's requests and the host's delayed view of them.
#include "test_util.h"
#include "coop_transition.h"

#include <cstdint>
#include <vector>

using namespace coop::transition;

namespace
{
constexpr uint32_t kA = 7;
constexpr uint32_t kB = 9;
} // namespace

TEST(transition_intent_says_ready_once_and_refreshes)
{
	Intent i;
	CHECK(i.wants(true, kA, false, 0, 100) == Send::Ready); // not known to the host yet
	i.sent(100);
	CHECK(i.wants(true, kA, true, kA, 200) == Send::Nothing); // the host says ready: quiet
	CHECK(i.wants(true, kA, true, kA, 100 + kClaimRefreshMs - 1) == Send::Nothing);
	CHECK(i.wants(true, kA, true, kA, 100 + kClaimRefreshMs) == Send::Ready); // the refresh
	i.sent(100 + kClaimRefreshMs);
	CHECK(i.wants(true, kA, true, kA, 200 + kClaimRefreshMs) == Send::Nothing);
}

TEST(transition_intent_cancels_and_corrects)
{
	Intent i;
	CHECK(i.wants(false, 0, false, 0, 100) == Send::Nothing); // nothing wanted, nothing known
	CHECK(i.wants(false, 0, true, kA, 100) == Send::Cancel); // the host thinks I am ready, I am not
	CHECK(i.wants(true, kB, true, kA, 100) == Send::Ready); // the host has me at another exit
	CHECK(i.wants(true, kA, false, 0, 100) == Send::Ready); // a lost message: say it again
}

TEST(transition_intent_withdraws_when_the_first_ready_view_is_late)
{
	Board board;
	std::vector<Member> members(3);
	for (uint32_t id = 0; id < members.size(); ++id)
	{
		members[id].id = id;
		members[id].remote = id != 0;
	}
	VoteMsg consent;
	consent.op = VoteConsent;
	consent.changer = kA;
	VoteFacts far;
	far.in_world = true;
	far.exit_known = true;
	far.dist = 480.f;
	board.claim(0, kA, 10);
	Intent guest;
	CHECK(guest.wants(true, kA, false, 0, 100, VoteConsent) == Send::Ready);
	guest.sent(100, VoteConsent);
	CHECK(apply_vote(board, 1, consent, far, 150) == Verdict::Claimed);
	// The board has our consent but the client has not seen its own ready row yet.
	const uint64_t now = 100 + kIntentSettleMs;
	const auto first = guest.wants(false, 0, false, 0, now);
	CHECK(first == Send::Cancel);
	if (first == Send::Cancel) guest.sent(now, VoteCancel);
	// Lose that cancellation. A second packet must still withdraw the claim.
	CHECK(guest.wants(false, 0, false, 0, now + 1) == Send::Nothing);
	const auto retry = guest.wants(false, 0, false, 0, now + kIntentSettleMs);
	CHECK(retry == Send::Cancel);
	if (retry == Send::Cancel)
	{
		guest.sent(now + kIntentSettleMs, VoteCancel);
		VoteMsg cancel;
		cancel.op = VoteCancel;
		cancel.changer = kNoChanger;
		CHECK(apply_vote(board, 1, cancel, VoteFacts(), now + kIntentSettleMs) == Verdict::Released);
	}
	board.claim(2, kA, now + kIntentSettleMs + 1);
	const DistFn near_exit = [](uint32_t, uint32_t) { return 1.f; };
	CHECK(board.tick(members, near_exit, now + kIntentSettleMs + 2).state == State::Waiting);
	CHECK(!board.claimed(1));
	CHECK(guest.wants(false, 0, false, 0, now + 5 * kIntentSettleMs) == Send::Nothing);
}

TEST(transition_intent_a_new_claim_supersedes_a_cancel_even_with_a_stale_ready_row)
{
	Intent i;
	i.sent(100, VoteRoute);
	i.sent(100 + kIntentSettleMs, VoteCancel);
	i.reconsider();
	CHECK(i.wants(true, kA, true, kA, 101 + kIntentSettleMs, VoteRoute) == Send::Ready);
	i.sent(102 + kIntentSettleMs, VoteRoute);
	CHECK(i.wants(true, kA, true, kA, 102 + 2 * kIntentSettleMs, VoteRoute) == Send::Nothing);
	i.reset();
	CHECK(i.wants(false, 0, false, 0, 103 + 3 * kIntentSettleMs) == Send::Nothing);
}

TEST(transition_intent_the_explicit_cancel_bypasses_the_settle_period_and_is_bounded)
{
	for (const auto op : {VoteReady, VoteConsent, VoteRoute})
	{
		Intent guest;
		guest.sent(100, op);
		guest.reconsider();
		CHECK(guest.wants(false, 0, false, 0, 101) == Send::Cancel);
		// A refused pace slot is not a send.
		CHECK(guest.wants(false, 0, false, 0, 102) == Send::Cancel);
		guest.sent(102, VoteCancel);
		CHECK(guest.wants(false, 0, false, 0, 103) == Send::Nothing);
		CHECK(guest.wants(false, 0, false, 0, 102 + kIntentSettleMs) == Send::Cancel);
		guest.sent(102 + kIntentSettleMs, VoteCancel);
		CHECK(guest.wants(false, 0, false, 0, 102 + 2 * kIntentSettleMs) == Send::Nothing);
		CHECK(guest.wants(false, 0, true, kA, 102 + 2 * kIntentSettleMs) == Send::Cancel);
	}
}

TEST(transition_intent_gives_the_host_a_moment_to_answer)
{
	Intent i;
	CHECK(i.wants(true, kA, false, 0, 100) == Send::Ready);
	i.sent(100);
	// the host's board has not said "ready" yet (its message is on the way): saying it again each frame would burn the pace
	CHECK(i.wants(true, kA, false, 0, 100 + 16) == Send::Nothing);
	CHECK(i.wants(true, kA, false, 0, 100 + kIntentSettleMs - 1) == Send::Nothing);
	CHECK(i.wants(true, kA, false, 0, 100 + kIntentSettleMs) == Send::Ready); // it did not take: again
	CHECK(i.wants(false, 0, true, kA, 100 + 16) == Send::Nothing); // the same for a cancel
	CHECK(i.wants(false, 0, true, kA, 100 + kIntentSettleMs) == Send::Cancel);
}

TEST(transition_intent_forgets_on_reset)
{
	Intent i;
	i.sent(100);
	i.reset(); // a new world: the refresh clock starts over
	CHECK(i.wants(true, kA, true, kA, 100 + kClaimRefreshMs) == Send::Nothing);
}

TEST(transition_intent_says_it_again_when_the_way_changes)
{
	// The same exit another way: from "go with the group" into the zone (a claim measured at the exit now), from a route
	// restrictor into the changer's own zone. The board shows "ready" either way, so the op that went out decides.
	Intent i;
	CHECK(i.wants(true, kA, false, 0, 100, VoteConsent) == Send::Ready);
	i.sent(100, VoteConsent);
	CHECK(i.wants(true, kA, true, kA, 100 + kIntentSettleMs, VoteConsent) == Send::Nothing);
	CHECK(i.wants(true, kA, true, kA, 100 + kIntentSettleMs, VoteReady) == Send::Ready); // he walked into the zone
	CHECK(i.wants(true, kA, true, kA, 100 + 16, VoteReady) == Send::Nothing); // not while the last one settles
	i.sent(100 + kIntentSettleMs, VoteReady);
	CHECK(i.wants(true, kA, true, kA, 100 + 2 * kIntentSettleMs, VoteReady) == Send::Nothing);
	CHECK(i.wants(true, kA, true, kA, 100 + 2 * kIntentSettleMs, VoteRoute) == Send::Ready);
}
