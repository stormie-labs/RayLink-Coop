#include "test_util.h"
#include "hostplay/coop_host_activity.h"
#include "srv/coop_srv_activity.h"

using namespace coop;
using namespace coop::game_link;

namespace
{
void finished_operations(bool world)
{
	const std::string a = "127.0.0.1:5445", b = "127.0.0.1:5446";
	const std::string target = world ? "world" : "";
	Launch launch;
	launch.connect = a;
	launch.initial({42, target});
	unsigned stops = 0;
	auto stop = [&] {
		++stops;
		launch.clear_request();
		launch.end();
	};
	launch.started(Start::Automatic);
	CHECK(!launch.invite(true, b, 41, stop));
	CHECK(!launch.invite(true, b, 42, stop));
	CHECK_EQ(launch.stale, 1u);
	CHECK(launch.connect == a && launch.current.id == 42 && launch.current.target == target && !stops);
	// A newer operation replaces the active one; every delivery of a lower number is stale from then on.
	REQUIRE(launch.invite(true, b, 44, stop));
	CHECK(stops == 1 && launch.connect == b && launch.request.id == 44 && launch.request.target.empty());
	launch.started(Start::Automatic);
	CHECK(!launch.invite(true, a, 43, stop));
	CHECK(!launch.invite(true, a, 44, stop));
	CHECK(launch.connect == b && stops == 1 && launch.stale == 2);
	stop();
	for (const uint64_t id : {42ULL, 43ULL, 44ULL})
	{
		CHECK(!launch.invite(false, a, id, stop));
	}
	CHECK(launch.connect.empty() && launch.stale == 5);
	REQUIRE(launch.invite(false, a, UINT64_MAX, stop));
	launch.started(Start::Manual);
	CHECK(!launch.invite(true, a, UINT64_MAX, stop) && !launch.invite(true, a, 45, stop));
	CHECK(launch.connect.empty() && launch.stale == 7 && stops == 2);
	// An unnumbered invite does not depend on operation numbers.
	CHECK(launch.invite(true, a, 0, stop) && stops == 3 && launch.connect == a);
}

void waiting_invite(bool world, unsigned attempts, bool joined)
{
	const std::string address = "127.0.0.1:5445";
	const std::string target = world ? "world" : "";
	Launch launch;
	launch.connect = address;
	launch.request = {42, target};
	unsigned starts = 0;
	auto connect = [&](const std::string& to) {
		CHECK_EQ(to, address);
		launch.started(Start::Automatic);
		++starts;
	};
	unsigned stops = 0;
	auto stop = [&] { ++stops; };
	uint64_t now = 100;
	for (unsigned i = 0; i < attempts; ++i)
	{
		launch.step(false, false, now, connect);
		if (!i && joined)
			launch.step(true, true, now + 1, connect);
		launch.end();
		now += joined && i ? 60000 : 5000;
	}
	REQUIRE(starts == attempts);
	REQUIRE(launch.next_connect == now);
	launch.invite(false, address, 42, stop);
	CHECK_EQ(stops, 0u);
	CHECK_EQ(launch.request.id, 42u);
	CHECK_EQ(launch.request.target, target);
	CHECK_EQ(launch.connect_tries, attempts);
	CHECK_EQ(launch.welcomed, joined);
	CHECK_EQ(launch.next_connect, now);
	launch.step(false, false, now - 1, connect);
	CHECK_EQ(starts, attempts);
	launch.step(false, false, now, connect);
	if (attempts == 120)
	{
		CHECK_EQ(starts, attempts);
		launch.invite(false, address, 43, stop);
		CHECK_EQ(stops, 0u);
		CHECK(!launch.welcomed && !launch.connect_tries && !launch.next_connect);
		launch.step(false, false, now, connect);
		CHECK_EQ(starts, attempts + 1);
		CHECK_EQ(launch.current.id, 43u);
		CHECK(launch.current.target.empty());
		return;
	}
	CHECK_EQ(starts, attempts + 1);
	CHECK_EQ(launch.current.id, 42u);
	CHECK_EQ(launch.current.target, target);
	// Before Welcome the destination comes only from the saved launch request.
	t::Node client("player", 0), owner("owner", 0);
	owner.cfg.host_plays = !world;
	owner.cfg.mode = session_mode_of_seat(!world);
	REQUIRE(owner.host());
	REQUIRE(client.connect(owner.s.listen_port()));
	Activity state;
	REQUIRE(srv::player_activity(client.s, launch.current, state) ||
		hostplay::player_activity(client.s, launch.current, state));
	CHECK_EQ(state.state, world ? State::WorldJoining : State::CoopJoining);
	CHECK_EQ(state.link, 42u);
	launch.end();
	const std::string changed = "127.0.0.1:5446";
	CHECK(!launch.invite(false, changed, 42, stop));
	CHECK_EQ(launch.connect, address);
	CHECK_EQ(launch.current.id, 0u);
	CHECK_EQ(launch.request.target, target);
	CHECK_EQ(launch.connect_tries, attempts + 1);
	REQUIRE(launch.invite(false, changed, 43, stop));
	CHECK_EQ(launch.connect, changed);
	CHECK(!launch.connect_tries && !launch.next_connect && !launch.welcomed && !stops);
}
}

TEST(rl_coop_repeat_before_first_retry) { waiting_invite(false, 1, false); }
TEST(rl_srv_repeat_before_first_retry) { waiting_invite(true, 1, false); }
TEST(rl_coop_repeat_after_welcome) { waiting_invite(false, 2, true); }
TEST(rl_srv_repeat_after_welcome) { waiting_invite(true, 2, true); }
TEST(rl_coop_repeat_at_limit) { waiting_invite(false, 120, true); }
TEST(rl_srv_repeat_at_limit) { waiting_invite(true, 120, true); }
TEST(rl_coop_finished_operations) { finished_operations(false); }
TEST(rl_srv_finished_operations) { finished_operations(true); }
