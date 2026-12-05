// Anomaly Coop unit tests: a process that stops pumping its transport, on real sessions over 127.0.0.1.
// A game's main thread that blocks for seconds and holds nothing (a frame, a window message: an alt-tab, a display mode switch)
// leaves its link without any service once its transport's helper has given it its second (net::Transport keep-alive): a hang
// must look like silence. The host's transport drops such a player at its silence timeout; his first frame back sees the whole
// stretch as the host's silence at once; what the host sent before the drop reaches him late, and the host never answers again.
// The logs say which process stopped pumping, for how long, how long its peers heard nothing, and how each link ended (a timeout,
// or a goodbye of the other side), on the steady clock all processes of a machine share. Nothing in a world server waits on a map
// server's trunk: a map server that stalls with a full trunk, and a big tunnelled burst to a player, leave the world server's link
// to the player live.
// Co-op: a client stalls; the host stalls (short: the session goes on; long: the client's transport lets the host go). Server: a
// player stalls beside a live trunk; a map server stalls under tunnelled traffic. Both: a goodbye is told apart from a timeout, and
// a held stall (a load) writes no line. Ports 39880+n.
#include "test_util.h"

#include "srv/coop_levels_wire.h"
#include "srv/coop_mapserver_rules.h"
#include "srv/coop_session_srv.h"

#include <algorithm>
#include <array>
#include <cstring>
#include <string>
#include <vector>

using namespace coop;

namespace
{
using srv::SessionSrv;
using t::Node;
using Token = std::array<uint8_t, kHelloTokenSize>;

// A player's game pauses when its host has acknowledged nothing for this long (xrGame coop_manager.cpp kHostSilenceFreezeMs).
constexpr uint32_t kFreezeMs = 2000;
// How long the helper keeps the link of an owner that stopped pumping and holds nothing (coop_transport.cpp kOwnerAliveMs).
constexpr uint32_t kHelperAloneMs = 1000;
// The host's silence timeout in these tests (the game's is 10 s): its transport drops a peer that acknowledged nothing this long.
constexpr uint32_t kHostTimeoutMs = 1000;
// Scheduling slack of a loaded test machine.
constexpr uint64_t kSlackMs = 150;

Token token_of(uint8_t first)
{
	Token out{};
	for (size_t i = 0; i < out.size(); ++i)
		out[i] = uint8_t(first + 3 * i + 2);
	return out;
}

// What a host sends a player all the time, as the game does: its clock (TimeSync, unreliable) and something reliable.
void send_round(Session& host, PeerId to)
{
	Writer w;
	w.u64(t::now_ms());
	host.send(to, Lane::Unreliable, Msg::TimeSync, w);
	host.send(to, Lane::Reliable, Msg::ReqResult, w);
}

// A clock stamp a player handled: when the host sent it, when it ran here.
struct Heard
{
	uint64_t sent = 0, got = 0;
};

void listen_clock(Node& n, std::vector<Heard>& out)
{
	n.s.on(Msg::TimeSync, [&out](PeerId, Reader& r) {
		const uint64_t sent = r.u64();
		out.push_back({sent, t::now_ms()});
	});
}

// Only `pumped` run (each round also sends `host`'s traffic to `to`): the other processes' main threads are blocked. Until `to` has
// left `host` and `after_ms` more have passed. Returns when he left (0: he never did within `limit_ms`).
uint64_t stall_until_dropped(std::initializer_list<Session*> pumped, Node& host, PeerId to, uint32_t after_ms, uint32_t limit_ms)
{
	uint64_t left_at = 0;
	t::pump_until(pumped, limit_ms, [&] {
		if (!left_at)
			send_round(host.s, to);
		if (!left_at && !host.left.empty())
			left_at = t::now_ms();
		return left_at && t::now_ms() - left_at >= after_ms;
	});
	return left_at;
}

// A player's first frame back after a stall that cost him his link: before it pumps, the host's silence is the whole stretch already
// (the game's first "the host does not answer" names it at once, never its 2-s threshold); what the host sent before it dropped him
// runs now, late by the time since the drop; this process says that it did not pump and that its peers heard nothing; and the host
// never answers again, until the game lets it go.
void back_after_losing_the_link(Node& pl, const std::vector<Heard>& clock, uint64_t stall_from, uint64_t dropped_at)
{
	const uint64_t back = t::now_ms();
	CHECK(uint64_t(pl.s.ms_since_host_heard()) + kHelperAloneMs + kSlackMs >= back - stall_from);
	CHECK(pl.s.ms_since_host_heard() >= kFreezeMs);
	const size_t heard_before = clock.size();
	pl.s.update(t::now_ms());
	REQUIRE(clock.size() > heard_before);
	CHECK(clock.back().sent <= dropped_at);
	CHECK(clock.back().got - clock.back().sent >= back - dropped_at);
	CHECK(pl.logged("this process did not pump the network for"));
	CHECK(pl.logged("its peers heard nothing from it for the last"));
	t::pump_for({&pl.s}, 1500);
	CHECK(pl.s.ms_since_host_heard() >= 1500 - kSlackMs);
	pl.s.drop_silent_host();
	CHECK(pl.logged("client: the host has acknowledged nothing for"));
	// What the player is told: the link was lost in game, the host's silence, and that his own game had gone silent before it.
	CHECK_EQ(pl.disc_reason.find("connection to host lost: no answer from the host for "), size_t(0));
	CHECK(pl.disc_reason.find("; after it this game itself was silent for ") != std::string::npos);
	CHECK_EQ(pl.s.end_code(), std::string(kEndLost));
}

// The world server with one map server's trunk, and a player.
struct World
{
	Node world, ms, pl;
	Session level; // the map server's level, hosted through its trunk (srv::SessionSrv::host_virtual)
	PeerId id = kInvalidPeer; // the player's
	PeerId bridge = mapserver::bridge_peer(2);

	explicit World(uint16_t port) : world("world", port), ms("ms", port), pl("stormie", port) {}

	// What xrGame coop_trunk.cpp trunk_host_on_tunnel does with a Tunnel of a map server: the message goes on to its player.
	void forward_tunnels()
	{
		world.s.on(Msg::Tunnel, [this](PeerId from, Reader& r) {
			levels::wire::TunnelMsg m;
			if (from != bridge || !m.read(r) || m.packet.size() < 2)
				return;
			Writer w(m.packet.size());
			w.bytes(m.packet.data() + 2, m.packet.size() - 2);
			world.s.send(m.peer, mapserver::tunnel_lane(m.flags), m.type(), w);
		});
	}

	void start(uint32_t timeout_ms)
	{
		const Token token = token_of(11);
		world.cfg.host_plays = false;
		world.cfg.mode = SessionMode::Server;
		world.cfg.peer_timeout_ms = timeout_ms;
		std::string err;
		REQUIRE(world.host(&err));
		SessionSrv(world.s).issue_bridge(2, token);
		ms.cfg.hello_role = kHelloRoleMapServer;
		std::memcpy(ms.cfg.hello_token.data(), token.data(), token.size());
		REQUIRE(t::join(world, ms, world.cfg.port));
		ms.cfg.mode = SessionMode::Server;
		REQUIRE(SessionSrv(level).host_virtual(ms.cfg, ms.s, &err));
		REQUIRE(t::join(world, pl, world.cfg.port));
		id = pl.s.self();
		bool came = false;
		level.on_peer_joined = [&came](const PeerInfo&) { came = true; };
		SessionSrv(level).virtual_join(id, "stormie");
		REQUIRE(t::pump_until({&world.s, &ms.s, &level, &pl.s}, 3000, [&came] { return came; }));
		level.on_peer_joined = nullptr;
	}
};
} // namespace

// ============================================================================ Co-op

TEST(link_stall_coop_client_that_stops_pumping_is_dropped_at_the_hosts_timeout_and_both_logs_say_so)
{
	const uint16_t port = t::port(39880);
	Node host("Boss", port), cl("Alice", port);
	host.cfg.mode = SessionMode::Coop;
	host.cfg.peer_timeout_ms = kHostTimeoutMs;
	std::vector<Heard> clock;
	listen_clock(cl, clock);
	std::string err;
	REQUIRE(host.host(&err));
	REQUIRE(t::join(host, cl, port));
	const PeerId id = cl.s.self();
	REQUIRE(t::pump_until({&host.s, &cl.s}, 3000, [&] {
		send_round(host.s, id);
		return !clock.empty();
	}));

	// The client's main thread blocks and holds nothing: only the host pumps, until it dropped him and a second more.
	const uint64_t stall_from = t::now_ms();
	const uint64_t dropped_at = stall_until_dropped({&host.s}, host, id, 1500, 15000);
	REQUIRE(dropped_at != 0);
	CHECK(dropped_at - stall_from >= kHostTimeoutMs);
	CHECK_EQ(host.left[0].second, std::string("connection lost")); // what the game and the other players hear stays the same
	CHECK(host.logged("of peer 1 timed out: nothing acknowledged for 1000 ms or more"));
	CHECK(!host.logged("was closed by the other side"));
	back_after_losing_the_link(cl, clock, stall_from, dropped_at);
}

TEST(link_stall_coop_host_that_stops_pumping_freezes_its_client_and_the_session_goes_on)
{
	const uint16_t port = t::port(39881);
	Node host("Boss", port), cl("Alice", port);
	host.cfg.mode = SessionMode::Coop;
	cl.cfg.peer_timeout_ms = 15000; // the client's own limit is longer than the stall (the game's is 30 s)
	std::string err;
	REQUIRE(host.host(&err));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 300);

	// The host player's main thread blocks (his alt-tab): his client hears nothing past the freeze threshold.
	uint32_t worst = 0;
	t::pump_until({&cl.s}, 3500, [&] {
		worst = std::max(worst, cl.s.ms_since_host_heard());
		return false;
	});
	CHECK(worst >= kFreezeMs);
	// The host is back: it says what it did, the client hears it again, nobody left.
	t::pump_for({&host.s, &cl.s}, 1000);
	CHECK(cl.s.ms_since_host_heard() < kHelperAloneMs);
	CHECK(host.logged("this process did not pump the network for"));
	CHECK(!cl.logged("this process did not pump the network for"));
	CHECK(host.left.empty());
	CHECK(!cl.disconnected);
}

TEST(link_stall_coop_host_stall_past_the_clients_timeout_is_a_timeout_on_the_client)
{
	const uint16_t port = t::port(39882);
	Node host("Boss", port), cl("Alice", port);
	host.cfg.mode = SessionMode::Coop;
	cl.cfg.peer_timeout_ms = kHostTimeoutMs; // the client's transport lets a silent host go at once (the game waits 30 s)
	std::string err;
	REQUIRE(host.host(&err));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 300);
	REQUIRE(t::pump_until({&cl.s}, 15000, [&] { return cl.disconnected; })); // only the client pumps: the host is blocked
	CHECK_EQ(cl.disc_reason.find("connection to host lost: no answer from the host for 1 s"), size_t(0));
	CHECK(cl.logged("timed out: nothing acknowledged for 1000 ms or more"));
	CHECK(!cl.logged("was closed by the other side"));
}

TEST(link_stall_coop_a_client_that_lets_its_host_go_is_a_goodbye_on_the_host)
{
	const uint16_t port = t::port(39883);
	Node host("Boss", port), cl("Alice", port);
	host.cfg.mode = SessionMode::Coop;
	std::string err;
	REQUIRE(host.host(&err));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 200);
	cl.s.drop_silent_host(); // the game stopped waiting: the client closes its transport connection
	CHECK(cl.logged("client: the host has acknowledged nothing for"));
	REQUIRE(t::pump_until({&host.s}, 3000, [&] { return !host.left.empty(); }));
	CHECK_EQ(host.left[0].second, std::string("connection lost"));
	CHECK(host.logged("of peer 1 was closed by the other side"));
	CHECK(!host.logged("timed out"));
}

TEST(link_stall_coop_held_stall_of_a_client_writes_no_stall_line)
{
	const uint16_t port = t::port(39884);
	Node host("Boss", port), cl("Alice", port);
	host.cfg.mode = SessionMode::Coop;
	host.cfg.peer_timeout_ms = kHostTimeoutMs;
	std::string err;
	REQUIRE(host.host(&err));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 200);
	cl.s.hold_connection(10000); // a load: the helper keeps the link
	t::pump_for({&host.s}, 2500);
	cl.s.hold_connection(0);
	t::pump_for({&host.s, &cl.s}, 300);
	CHECK(host.left.empty());
	CHECK(!cl.logged("did not pump the network"));
}

// ============================================================================ Server

TEST(link_stall_server_player_that_stops_pumping_is_dropped_by_the_world_server_beside_a_live_trunk)
{
	World w(t::port(39885));
	std::vector<Heard> clock;
	listen_clock(w.pl, clock);
	w.start(kHostTimeoutMs);
	REQUIRE(t::pump_until({&w.world.s, &w.ms.s, &w.level, &w.pl.s}, 3000, [&] {
		send_round(w.world.s, w.id);
		return !clock.empty();
	}));

	// The player's main thread blocks; the world server and its map server pump on.
	const uint64_t stall_from = t::now_ms();
	const uint64_t dropped_at = stall_until_dropped({&w.world.s, &w.ms.s, &w.level}, w.world, w.id, 1500, 15000);
	REQUIRE(dropped_at != 0);
	CHECK_EQ(w.world.left[0].first, w.id);
	CHECK_EQ(w.world.left[0].second, std::string("connection lost"));
	CHECK(w.world.logged("of peer 1 timed out: nothing acknowledged for 1000 ms or more"));
	CHECK(w.world.s.joined(w.bridge)); // the trunk lives on
	CHECK(!w.ms.logged("did not pump the network"));
	CHECK(!w.world.logged("did not pump the network"));
	back_after_losing_the_link(w.pl, clock, stall_from, dropped_at);
}

TEST(link_stall_server_map_server_stall_and_tunnelled_bursts_leave_the_players_link_live)
{
	World w(t::port(39886));
	w.forward_tunnels();
	uint32_t got = 0;
	w.pl.s.on(Msg::ReqResult, [&got](PeerId, Reader&) { ++got; });
	w.start(5000); // the trunk outlives the map server's stall below
	uint32_t down = 0;
	w.ms.s.on(Msg::Tunnel, [&down](PeerId, Reader&) { ++down; });

	// A burst of 1.5 MB from the map server's level to the player, tunnelled through the world server.
	constexpr uint32_t kBurst = 1500;
	const std::vector<uint8_t> body(1000, 0x5a);
	for (uint32_t i = 0; i < kBurst; ++i)
	{
		Writer m;
		m.bytes(body.data(), body.size());
		w.level.send(w.id, Lane::Reliable, Msg::ReqResult, m);
	}
	uint32_t worst = 0;
	REQUIRE(t::pump_until({&w.world.s, &w.ms.s, &w.level, &w.pl.s}, 20000, [&] {
		worst = std::max(worst, w.pl.s.ms_since_host_heard());
		return got == kBurst;
	}));
	CHECK(worst < kFreezeMs);

	// The map server's main thread blocks while the world server sends it 1 MB down the trunk (its window fills, nothing acknowledges
	// it) and goes on with the player's own traffic.
	const std::vector<uint8_t> shot = [] {
		std::vector<uint8_t> p(1000, 0x33);
		p[0] = uint8_t(uint16_t(Msg::PlayerShot) & 0xff);
		p[1] = uint8_t(uint16_t(Msg::PlayerShot) >> 8);
		return p;
	}();
	for (uint32_t i = 0; i < 1000; ++i)
	{
		Writer m;
		REQUIRE(levels::wire::TunnelMsg::write_raw(m, w.id, mapserver::tunnel_lane_flags(Lane::Reliable), shot.data(), shot.size()));
		w.world.s.send(w.bridge, Lane::Reliable, Msg::Tunnel, m);
	}
	const uint32_t got_before = got;
	worst = 0;
	t::pump_until({&w.world.s, &w.pl.s}, 2500, [&] {
		send_round(w.world.s, w.id);
		worst = std::max(worst, w.pl.s.ms_since_host_heard());
		return false;
	});
	CHECK(worst < kFreezeMs);
	CHECK(got > got_before);
	CHECK(w.world.left.empty());
	CHECK(w.world.s.joined(w.bridge));

	// The map server is back: it says what it did, and the trunk delivers what waited.
	REQUIRE(t::pump_until({&w.world.s, &w.ms.s, &w.level, &w.pl.s}, 10000, [&down] { return down == 1000; }));
	CHECK(w.ms.logged("this process did not pump the network for"));
	CHECK(!w.world.logged("did not pump the network"));
	CHECK(!w.pl.logged("did not pump the network"));
	CHECK(w.world.left.empty());
	CHECK(!w.pl.disconnected);
}

TEST(link_stall_server_a_player_that_lets_the_world_server_go_is_a_goodbye_there)
{
	World w(t::port(39887));
	w.start(15000);
	w.pl.s.drop_silent_host();
	CHECK(w.pl.logged("client: the host has acknowledged nothing for"));
	REQUIRE(t::pump_until({&w.world.s, &w.ms.s, &w.level}, 3000, [&] { return !w.world.left.empty(); }));
	CHECK_EQ(w.world.left[0].second, std::string("connection lost"));
	CHECK(w.world.logged("of peer 1 was closed by the other side"));
	CHECK(!w.world.logged("timed out"));
	CHECK(w.world.s.joined(w.bridge));
}

TEST(link_stall_server_held_stall_of_a_player_writes_no_stall_line)
{
	World w(t::port(39888));
	w.start(kHostTimeoutMs);
	w.pl.s.hold_connection(10000); // a level change: the helper keeps the link
	t::pump_for({&w.world.s, &w.ms.s, &w.level}, 2500);
	w.pl.s.hold_connection(0);
	t::pump_for({&w.world.s, &w.ms.s, &w.level, &w.pl.s}, 300);
	CHECK(w.world.left.empty());
	CHECK(!w.pl.logged("did not pump the network"));
}
