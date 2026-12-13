#include "test_util.h"
#include "coop_spawn_commit_rules.h"
#include "support/fake_mode.h"

namespace sc = coop::spawn_commit;

TEST(netcrash_nested_spawn_defers_only_objects_still_inside_their_own_spawn)
{
	struct Body { unsigned id; };
	sc::BodyIndex<Body> index;
	const Body npc{17}, nested{18}, other{17};
	index.open(&npc, 1);
	index.open(&nested, 1);
	CHECK_EQ(index.lookup(&npc).thread, 1u);
	CHECK_EQ(index.lookup(&nested).thread, 1u);
	CHECK_EQ(index.lookup(&other).thread, 0u);
	index.close(&nested);
	CHECK_EQ(index.lookup(&nested).thread, 0u);
	CHECK_EQ(index.lookup(&npc).thread, 1u);
	index.open(&other, 2);
	index.reject(&npc);
	CHECK(index.lookup(&npc).rejected);
	CHECK(!index.lookup(&other).rejected);
	index.close(&npc);
	CHECK_EQ(index.lookup(&other).thread, 2u);
	index.open(&nested, 3);
	index.reject(&other);
	CHECK(index.lookup(&other).rejected);
	CHECK(!index.lookup(&nested).rejected);
	index.close(&nested);
	CHECK_EQ(index.lookup(&nested).thread, 0u);
	CHECK(!index.empty());
	CHECK_EQ(index.lookup(&npc).thread, 0u);
	index.close(&other);
	CHECK(index.empty());
}

#define SPAWN_COMMIT_MODE_TEST(kind) \
	TEST(spawn_commit_authority_##kind) \
	{ \
		const auto& c = t::mode_case(#kind); \
		t::FakeMode mode(c); \
		const bool active = &t::mode_case("none") != &c; \
		CHECK_EQ(sc::tracks(active, mode.decides_here(), false), c.delivers); \
		CHECK(!sc::tracks(active, mode.decides_here(), true)); \
		CHECK(!sc::tracks(false, mode.decides_here(), false)); \
	}
MODE_CASES(SPAWN_COMMIT_MODE_TEST)
#undef SPAWN_COMMIT_MODE_TEST

// The host has both the ALife entity and the local level's result.
TEST(spawn_commit_coop_host_publishes_only_once_after_local_success)
{
	sc::Attempt npc{1};
	CHECK(sc::decide(npc.result, false) == sc::Action::Wait);
	CHECK(npc.report(1, true));
	CHECK(!npc.report(1, false));
	CHECK(sc::decide(npc.result, false) == sc::Action::PublishOnline);
}

TEST(spawn_commit_failure_rolls_back_and_publishes_offline_only_if_advertised)
{
	sc::Attempt npc{2};
	CHECK(npc.report(2, false));
	CHECK(!npc.report(2, false));
	CHECK(!npc.report(2, true));
	CHECK(sc::decide(npc.result, false) == sc::Action::Rollback);
	CHECK(sc::decide(npc.result, true) == sc::Action::RollbackAndPublishOffline);
	CHECK(sc::decide(sc::Result::Committed, true) == sc::Action::Ignore);
}

// The map server has the level's results for the squad it leads. Its world and players must not see a partial squad.
TEST(spawn_commit_map_server_publishes_squad_after_last_member)
{
	sc::Attempt first{1}, last{2};
	CHECK(first.report(1, true));
	CHECK(sc::decide(sc::combine(first.result, last.result), false) == sc::Action::Wait);
	CHECK(last.report(2, true));
	CHECK(sc::decide(sc::combine(first.result, last.result), false) == sc::Action::PublishOnline);
}

TEST(spawn_commit_map_server_rolls_back_whole_squad_after_one_failure)
{
	sc::Attempt first{1}, middle{2}, last{3};
	CHECK(first.report(1, true));
	CHECK(middle.report(2, false));
	CHECK(sc::combine(first.result, middle.result) == sc::Result::Failed);
	CHECK(sc::combine(middle.result, last.result) == sc::Result::Wait);
	CHECK(last.report(3, true));
	const auto squad = sc::combine(sc::combine(first.result, middle.result), last.result);
	CHECK(sc::decide(squad, false) == sc::Action::Rollback);
	CHECK(sc::decide(squad, true) == sc::Action::RollbackAndPublishOffline);
}

TEST(spawn_commit_replaced_incarnation_ignores_old_outcome)
{
	sc::Attempt npc{8};
	CHECK(!npc.report(7, true));
	CHECK(!npc.report(7, false));
	CHECK(sc::decide(npc.result, false) == sc::Action::Wait);
	CHECK(npc.report(8, true));
	CHECK(sc::decide(npc.result, false) == sc::Action::PublishOnline);
}

TEST(spawn_commit_publication_hides_pending_entities_and_members)
{
	CHECK(!sc::published_online(true, true, false));
	CHECK(!sc::published_online(true, false, true));
	CHECK(!sc::published_online(false, false, false));
	CHECK(sc::published_online(true, false, false));
}

// Members that came keep their bodies while a failed one is spawned again; a squad is decided whole only when no failed member may
// be retried (none came, or one is past its retries, unbound or offline).
TEST(spawn_commit_squad_retries_failed_members_and_keeps_the_rest)
{
	CHECK(sc::squad_step(true, 1, 0, 1) == sc::SquadStep::Wait);
	CHECK(sc::squad_step(true, 0, 0, 0) == sc::SquadStep::Wait);
	CHECK(sc::squad_step(false, 1, 0, 1) == sc::SquadStep::Retry);
	CHECK(sc::squad_step(false, 2, 0, 3) == sc::SquadStep::Retry);
	CHECK(sc::squad_step(false, 0, 0, 2) == sc::SquadStep::Commit); // every body came: published
	CHECK(sc::squad_step(false, 2, 0, 0) == sc::SquadStep::Commit); // none came: offline at once, nothing to keep
	CHECK(sc::squad_step(false, 2, 1, 1) == sc::SquadStep::Commit); // one may not be retried: offline whole
	CHECK(sc::squad_step(false, 0, 0, 0) == sc::SquadStep::Commit); // no members at all
}

static_assert(sc::kMemberRetries == 2, "a member without a body is spawned again twice (tests/test_s6_npc_paths.inc kRetries)");

TEST(spawn_commit_member_retries_are_bounded)
{
	CHECK(sc::member_retries(true, 0));
	CHECK(sc::member_retries(true, sc::kMemberRetries - 1));
	CHECK(!sc::member_retries(true, sc::kMemberRetries));
	CHECK(!sc::member_retries(false, 0)); // offline in an online squad: only the squad's own switch brings it
}

// Each cause of a missing body has its own words in the failure line: a stand's log tells them apart.
TEST(spawn_commit_failure_names_its_cause)
{
	CHECK_EQ(std::string(sc::why_text(sc::Why::NotSent)), std::string("no local packet"));
	CHECK_EQ(std::string(sc::why_text(sc::Why::NoConnection)), std::string("no local connection in time"));
	CHECK_EQ(std::string(sc::why_text(sc::Why::Refused)), std::string("local spawn failed"));
	CHECK_EQ(std::string(sc::why_text(sc::Why::Dropped)), std::string("dropped before spawn"));
	CHECK_EQ(std::string(sc::why_text(sc::Why::Timeout)), std::string("no local answer in time"));
	CHECK_EQ(std::string(sc::why_text(sc::Why::Lost)), std::string("body gone"));
	CHECK_EQ(std::string(sc::why_text(sc::Why::Offline)), std::string("taken offline alone"));
	CHECK_EQ(std::string(sc::why_text(sc::Why::None)), std::string("unknown"));
}

// A member with no attempt of its own and no body: online, its body went; offline inside its online squad, something switched it
// offline alone after the squad's switch brought it online (the stock never does: members go with their squad).
TEST(spawn_commit_member_without_attempt_names_whether_it_was_taken_offline)
{
	CHECK(sc::missing_body(true) == sc::Why::Lost);
	CHECK(sc::missing_body(false) == sc::Why::Offline);
}

// A squad whose switch rolls back waits before its next one, twice as long each time it rolls back again, up to a cap; the first
// rollback of a run is said, the rest are counted. Co-op: the host decides its squads; Server: the map server of their level.
TEST(spawn_commit_squad_rolled_back_again_is_held_back_with_a_bounded_backoff)
{
	CHECK_EQ(sc::hold_ms(0), uint64_t{0});
	CHECK_EQ(sc::hold_ms(1), sc::kHoldFirstMs);
	CHECK_EQ(sc::hold_ms(2), 2 * sc::kHoldFirstMs);
	CHECK_EQ(sc::hold_ms(3), 4 * sc::kHoldFirstMs);
	CHECK_EQ(sc::hold_ms(64), sc::kHoldMaxMs);
	CHECK_EQ(sc::hold_ms(0xffffffffu), sc::kHoldMaxMs);
	for (uint32_t n = 1; n < 40; ++n)
	{
		CHECK(sc::hold_ms(n) <= sc::hold_ms(n + 1));
		CHECK(sc::hold_ms(n) <= sc::kHoldMaxMs);
	}
	for (const char* kind : {"coop_host", "map_server"})
	{
		t::FakeMode mode(t::mode_case(kind));
		REQUIRE(sc::tracks(true, mode.decides_here(), false)); // this process decides the squad's commit and its next switch
		sc::Hold hold;
		CHECK(!hold.holds(0)); // a squad that never rolled back switches by the stock rules
		const uint64_t start = 5000;
		CHECK(hold.rolled_back(start)); // the first rollback of the run: said
		CHECK(hold.holds(start));
		CHECK(hold.holds(start + sc::kHoldFirstMs - 1));
		CHECK(!hold.holds(start + sc::kHoldFirstMs));
		uint64_t now = start + sc::kHoldFirstMs;
		for (uint32_t again = 2; again <= 12; ++again)
		{
			CHECK(!hold.rolled_back(now)); // counted, not said
			CHECK_EQ(hold.rollbacks, again);
			CHECK(hold.holds(now + sc::hold_ms(again) - 1));
			CHECK(!hold.holds(now + sc::hold_ms(again)));
			now += sc::hold_ms(again);
		}
		CHECK_EQ(hold.until - (now - sc::hold_ms(12)), sc::kHoldMaxMs); // capped: never longer than kHoldMaxMs
		hold.rollbacks = 0xffffffffu;
		CHECK(!hold.rolled_back(now)); // the count saturates, the run is never said again
		CHECK_EQ(hold.rollbacks, 0xffffffffu);
		CHECK_EQ(hold.until, now + sc::kHoldMaxMs);
	}
	static_assert(sc::kHeldSquadsMax > 0, "the book of held squads has a bound (BUG-6)");
}

// B1100: R_ASSERT(m_bOnline) in CSE_ALifeOnlineOfflineGroup::switch_offline. The rollback of a squad switches it offline by
// the stock path only while it is online; one switched offline meanwhile is left as it is (and the line says so). The online
// squad of the normal path is undone exactly as before. Co-op: the host decides its squads; Server: the map server of their level.
TEST(spawn_commit_rollback_of_a_squad_switched_offline_meanwhile_does_not_switch_it_again)
{
	for (const char* kind : {"coop_host", "map_server"})
	{
		t::FakeMode mode(t::mode_case(kind));
		REQUIRE(sc::tracks(true, mode.decides_here(), false)); // this process decides the squad's commit
		CHECK(sc::undo_of(sc::Action::Rollback, true) == sc::Undo::Offline);
		CHECK(sc::undo_of(sc::Action::RollbackAndPublishOffline, true) == sc::Undo::OfflineAndPublish);
		CHECK(sc::undo_of(sc::Action::Rollback, false) == sc::Undo::AlreadyOffline);
		CHECK(sc::undo_of(sc::Action::RollbackAndPublishOffline, false) == sc::Undo::AlreadyOffline);
		for (bool online : {true, false})
		{
			CHECK(sc::undo_of(sc::Action::PublishOnline, online) == sc::Undo::None);
			CHECK(sc::undo_of(sc::Action::Ignore, online) == sc::Undo::None);
			CHECK(sc::undo_of(sc::Action::Wait, online) == sc::Undo::None);
		}
	}
}
