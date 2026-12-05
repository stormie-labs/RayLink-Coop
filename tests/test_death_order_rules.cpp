#include "test_util.h"

#include "coop_death_order_rules.h"

namespace death = coop::death_order;

// The co-op host decides the death. The client has the record and its own server's spawn, but no body yet.
TEST(death_order_coop_client_waits_for_queued_spawn)
{
	CHECK_EQ(death::decide(true, true, true, false, true), death::Action::WaitForBody);
	CHECK_EQ(death::decide(true, true, true, true, true), death::Action::ApplyToBody);
}

// The map server reports the death. Its player's client can receive it while the model is still being prefetched.
TEST(death_order_server_client_waits_for_prefetched_spawn)
{
	CHECK_EQ(death::decide(true, true, true, false, true), death::Action::WaitForBody);
	CHECK_EQ(death::decide(true, true, true, true, true), death::Action::ApplyToBody);
}

TEST(death_order_offline_record_takes_death_immediately)
{
	CHECK_EQ(death::decide(true, true, true, false, false), death::Action::ApplyToRecord);
	CHECK_EQ(death::decide(true, true, false, false, false), death::Action::WaitForRecord);
}

TEST(death_order_destroy_replacement_and_epoch_change_clear_pending)
{
	CHECK_EQ(death::decide(true, false, false, false, false), death::Action::Discard);
	CHECK_EQ(death::decide(true, false, true, true, true), death::Action::Discard);
	CHECK_EQ(death::decide(false, true, true, true, true), death::Action::Discard);
}
