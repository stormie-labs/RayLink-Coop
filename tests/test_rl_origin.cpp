// The world admits a player and reserves the last seat independently of the map-server admission.
#include "test_util.h"
#include "srv/coop_session_srv.h"

using namespace coop;

TEST(rl_srv_origin_and_reserved_place)
{
	t::Node host("world", t::port(38782));
	host.cfg.host_plays = false;
	host.cfg.mode = SessionMode::Server;
	srv::SessionSrv world(host.s);
	srv::Token key{}, ticket{};
	key.fill(12);
	ticket.fill(23);
	world.arm_operator(key);
	REQUIRE(host.host());
	world.issue_bridge(1, ticket);
	auto* part = static_cast<srv::ServerPart*>(host.s.part(srv::ServerPart::kind(), nullptr));
	REQUIRE(part);
	PeerInfo player;
	HelloMsg user{}, map{};
	map.role = kHelloRoleMapServer;
	std::memcpy(user.token, key.data(), key.size());
	std::memcpy(map.token, ticket.data(), ticket.size());
	for (const char* remote : {"127.0.0.2:5301", "127.1.2.3:5302", "203.0.113.5:5303", "127.0.0.10:5304",
		"127.0.0.1.example:5305", "127.0.0.1:", "127.0.0.1:0", "127.0.0.1:65536", "127.0.0.1:05306",
		"127.0.0.1:5306\r", "127.0.0.1:5306:1", "127.0.0.1", "127.1:5306", "127.0.0.01:5306", "localhost:5306",
		"[::1]:5306", "[::ffff:127.0.0.1]:5306", "2130706433:5306", " 127.0.0.1:5306"})
	{
		player.address = remote;
		CHECK(part->holds_place(remote, user, false));
		CHECK(!part->rights_of(player, user));
		CHECK(!part->admit(remote, map).accept);
	}
	player.address = "127.0.0.1:5306";
	CHECK(!part->holds_place(player.address, user, false));
	CHECK(part->rights_of(player, user));
	CHECK(part->admit(player.address, map).accept);
	CHECK(!part->admit(player.address, map).accept);
}
