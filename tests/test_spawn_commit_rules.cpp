#include "test_util.h"
#include "coop_spawn_commit_rules.h"
#include "support/fake_mode.h"

namespace sc = coop::spawn_commit;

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
