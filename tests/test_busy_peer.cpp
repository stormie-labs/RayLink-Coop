// Anomaly Coop unit tests: a peer whose game is busy (a save, a level load) keeps its link; a dead one is still dropped in time;
// a client at the door waits for a busy host and tells which stage a failed connection reached. Real sessions over 127.0.0.1.
// The busy side arms what CALifeStorageManager::save and every load stage arm (coop::on_blocking_work:
// link_hold::blocking_work_hold_ms) and stops pumping; its transport's helper thread answers its peers meanwhile. The timeouts are
// scaled down (the game's: a host drops a silent client at 10 s, a client lets a silent host go at 30 s and pauses at 2 s; a client
// gives up at the door at 15 s): the busy stretch is longer than twice a timeout, the latest an unheld peer is dropped by ENet.
// Co-op: the host saves, a client loads; a dead host, a dead client; a joiner at a busy host's door, at no host, at a hung host and
// at a host that never comes back; a link lost in game, also after the client's own stall. Server: the world server saves, a player
// loads, a player at a busy world server's door. The door's rule and the words of each stage (coop_connect_stage.h). Ports 38960+n.
#include "test_util.h"

#include "coop_link_hold.h"

#include <algorithm>
#include <string>

using namespace coop;

namespace
{
using t::Node;

// The silence timeout of the peers in these tests.
constexpr uint32_t kTimeoutMs = 1500;
// How long the busy side does not pump: past twice the timeout.
constexpr uint32_t kBusyMs = 4000;
// A player's game pauses when its host has acknowledged nothing for this long (xrGame coop_manager.cpp kHostSilenceFreezeMs).
constexpr uint32_t kFreezeMs = 2000;
// How long the helper keeps the link of an owner that stopped pumping and holds nothing (coop_transport.cpp kOwnerAliveMs).
constexpr uint32_t kHelperAloneMs = 1000;
// The connect timeout of the clients at the door in these tests (the game's is 15 s).
constexpr uint32_t kDoorMs = 1200;
// Scheduling slack of a loaded test machine.
constexpr uint64_t kSlackMs = 1500;

// The busy stretch begins on the game's main thread: a save or a load stage arms the hold (a session is up, no crash).
void begin_blocking_work(Node& n)
{
	const uint32_t ms = link_hold::blocking_work_hold_ms(true, false);
	REQUIRE(ms != 0);
	n.s.hold_connection(ms);
}

// The next frame of normal play after it (Manager::frame): no load, no precache, not settling, so the hold goes.
void normal_frame(Node& n)
{
	n.s.hold_connection(link_hold::keep_held(link_hold::FrameState()) ? link_hold::kLoadHoldMs : 0);
	n.s.update(t::now_ms());
}

// The process crashed (on_crash seals the hold) and its main thread pumps no more: its transport is silent.
void crash(Node& n) { n.s.seal_connection_hold(); }

void say(Node& from, PeerId to, const std::string& text)
{
	Writer w;
	w.str(text);
	from.s.send(to, Lane::Reliable, Msg::ReqResult, w);
}

bool start_host(Node& host, SessionMode mode)
{
	host.cfg.mode = mode;
	host.cfg.host_plays = mode != SessionMode::Server; // a world server plays nobody
	std::string err;
	return host.host(&err);
}

// The host's busy stretch with only the client pumping: the client neither pauses nor drops.
void host_busy_client_hears_it(Node& host, Node& cl)
{
	begin_blocking_work(host);
	uint32_t worst = 0;
	t::pump_until({&cl.s}, kBusyMs, [&] {
		worst = std::max(worst, cl.s.ms_since_host_heard());
		return cl.disconnected;
	});
	CHECK(worst < kFreezeMs);
	CHECK(!cl.disconnected);
	// The host's next frame: what it sends reaches the client, nobody left.
	normal_frame(host);
	int heard = 0;
	cl.s.on(Msg::ReqResult, [&](PeerId, Reader&) { ++heard; });
	say(host, cl.s.self(), "after");
	CHECK(t::pump_until({&host.s, &cl.s}, 3000, [&] { return heard > 0; }));
	CHECK(!cl.disconnected);
	CHECK(host.left.empty());
}

// The client's busy stretch with only the host pumping: the host keeps him.
void client_busy_host_keeps_him(Node& host, Node& cl)
{
	begin_blocking_work(cl);
	t::pump_for({&host.s}, kBusyMs);
	CHECK(host.left.empty());
	CHECK(!host.logged("timed out"));
	normal_frame(cl);
	t::pump_for({&host.s, &cl.s}, 500);
	CHECK(host.left.empty());
	CHECK(!cl.disconnected);
}

// A joiner at the door of a host that is busy from before the joiner came until well past the connect timeout.
void joiner_waits_for_a_busy_host(Node& host, Node& cl, uint16_t port)
{
	t::pump_for({&host.s}, 100);
	begin_blocking_work(host);
	cl.cfg.connect_timeout_ms = kDoorMs;
	std::string err;
	REQUIRE(cl.connect(port, &err));
	t::pump_for({&cl.s}, kDoorMs + 2000); // past the connect timeout and past a dead host's grace
	CHECK(!cl.disconnected);
	CHECK(!cl.welcomed); // the host's game has not run yet
	// The host's game is back: the joiner is let in.
	normal_frame(host);
	CHECK(t::pump_until({&host.s, &cl.s}, 5000, [&] { return cl.welcomed || cl.disconnected; }));
	CHECK(cl.welcomed);
	CHECK(!cl.disconnected);
}
} // namespace

// ============================================================================ Co-op

TEST(busy_peer_coop_host_saving_past_the_clients_timeout_keeps_its_client)
{
	const uint16_t port = t::port(38960);
	Node host("Boss", port), cl("Alice", port);
	cl.cfg.peer_timeout_ms = kTimeoutMs;
	REQUIRE(start_host(host, SessionMode::Coop));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 300);
	host_busy_client_hears_it(host, cl);
}

TEST(busy_peer_coop_client_loading_past_the_hosts_timeout_stays)
{
	const uint16_t port = t::port(38961);
	Node host("Boss", port), cl("Alice", port);
	host.cfg.peer_timeout_ms = kTimeoutMs;
	REQUIRE(start_host(host, SessionMode::Coop));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 300);
	client_busy_host_keeps_him(host, cl);
}

TEST(busy_peer_coop_dead_host_is_still_dropped_in_time)
{
	const uint16_t port = t::port(38962);
	Node host("Boss", port), cl("Alice", port);
	cl.cfg.peer_timeout_ms = kTimeoutMs;
	REQUIRE(start_host(host, SessionMode::Coop));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 300);
	crash(host);
	const uint64_t t0 = t::now_ms();
	REQUIRE(t::pump_until({&cl.s}, 15000, [&] { return cl.disconnected; }));
	CHECK(cl.disc_at - t0 <= 2 * kTimeoutMs + kSlackMs); // ENet's latest, as before
	CHECK_EQ(cl.s.end_code(), std::string(kEndLost));
}

TEST(busy_peer_coop_dead_client_is_still_dropped_in_time)
{
	const uint16_t port = t::port(38963);
	Node host("Boss", port), cl("Alice", port);
	host.cfg.peer_timeout_ms = kTimeoutMs;
	REQUIRE(start_host(host, SessionMode::Coop));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 300);
	crash(cl);
	const uint64_t t0 = t::now_ms();
	REQUIRE(t::pump_until({&host.s}, 15000, [&] { return !host.left.empty(); }));
	CHECK(t::now_ms() - t0 <= 2 * kTimeoutMs + kSlackMs);
	CHECK_EQ(host.left[0].second, std::string("connection lost"));
}

TEST(connect_stage_coop_busy_host_lets_a_joiner_in_after_its_blocking_step)
{
	const uint16_t port = t::port(38964);
	Node host("Boss", port), cl("Alice", port);
	REQUIRE(start_host(host, SessionMode::Coop));
	joiner_waits_for_a_busy_host(host, cl, port);
}

TEST(connect_stage_coop_in_game_loss_says_how_long_the_host_was_silent_and_the_last_thing_heard)
{
	const uint16_t port = t::port(38965);
	Node host("Boss", port), cl("Alice", port);
	cl.cfg.peer_timeout_ms = kTimeoutMs;
	REQUIRE(start_host(host, SessionMode::Coop));
	REQUIRE(t::join(host, cl, port));
	int heard = 0;
	cl.s.on(Msg::ReqResult, [&](PeerId, Reader&) { ++heard; });
	say(host, cl.s.self(), "last words");
	REQUIRE(t::pump_until({&host.s, &cl.s}, 3000, [&] { return heard > 0; }));
	crash(host);
	REQUIRE(t::pump_until({&cl.s}, 15000, [&] { return cl.disconnected; }));
	CHECK_EQ(cl.s.end_code(), std::string(kEndLost)); // the stage: in game
	CHECK_EQ(cl.disc_reason.find("connection to host lost"), size_t(0));
	CHECK(cl.disc_reason.find("no answer from the host for 1 s") != std::string::npos);
	CHECK(cl.disc_reason.find("last heard: ") != std::string::npos);
}

TEST(connect_stage_coop_in_game_loss_after_its_own_stall_says_so)
{
	const uint16_t port = t::port(38966);
	Node host("Boss", port), cl("Alice", port);
	host.cfg.peer_timeout_ms = kTimeoutMs;
	cl.cfg.peer_timeout_ms = kTimeoutMs;
	REQUIRE(start_host(host, SessionMode::Coop));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 300);
	// The client's main thread blocks and holds nothing: the host drops him; back, he hears the host no more.
	REQUIRE(t::pump_until({&host.s}, 15000, [&] { return !host.left.empty(); }));
	REQUIRE(t::pump_until({&cl.s}, 15000, [&] { return cl.disconnected; }));
	CHECK_EQ(cl.s.end_code(), std::string(kEndLost));
	CHECK(cl.disc_reason.find("; after it this game itself was silent for ") != std::string::npos);
}

TEST(connect_stage_no_answer_at_all_is_the_transport_stage)
{
	const uint16_t port = t::port(38967); // nobody listens here
	Node cl("Alice", port);
	cl.cfg.connect_timeout_ms = kDoorMs;
	std::string err;
	const uint64_t t0 = t::now_ms();
	REQUIRE(cl.connect(port, &err));
	REQUIRE(t::pump_until({&cl.s}, 10000, [&] { return cl.disconnected; }));
	CHECK(cl.disc_at - t0 >= kDoorMs);
	CHECK(cl.disc_at - t0 <= kDoorMs + kSlackMs); // a host that does not answer is given up at the connect timeout, as before
	CHECK_EQ(cl.s.end_code(), std::string(kEndNoResponse));
	CHECK(cl.disc_reason.find("no response from host") != std::string::npos);
}

TEST(connect_stage_a_hung_host_is_given_up_soon_after_the_connect_timeout)
{
	const uint16_t port = t::port(38968);
	Node host("Boss", port), cl("Alice", port);
	REQUIRE(start_host(host, SessionMode::Coop));
	// The host's main thread hangs from here on and holds nothing: its helper answers its last second, then nothing.
	cl.cfg.connect_timeout_ms = kDoorMs;
	std::string err;
	const uint64_t t0 = t::now_ms();
	REQUIRE(cl.connect(port, &err));
	REQUIRE(t::pump_until({&cl.s}, 15000, [&] { return cl.disconnected; }));
	CHECK(cl.disc_at - t0 >= kDoorMs);
	CHECK(cl.disc_at - t0 <= kHelperAloneMs + kFreezeMs + kSlackMs); // the host went quiet: no longer than that
	CHECK_EQ(cl.s.end_code(), std::string(kEndNoWelcome)); // its transport did answer: the handshake stage
	CHECK(cl.disc_reason.find("no Welcome from host") != std::string::npos);
}

TEST(connect_stage_a_host_that_answers_but_never_welcomes_is_given_up_at_the_busy_limit)
{
	const uint16_t port = t::port(38972);
	Node host("Boss", port), cl("Alice", port);
	REQUIRE(start_host(host, SessionMode::Coop));
	t::pump_for({&host.s}, 100);
	begin_blocking_work(host); // its game never comes back; its link hold answers all along
	constexpr uint32_t kBusyLimitMs = 3000;
	cl.cfg.connect_timeout_ms = kDoorMs;
	cl.cfg.busy_host_wait_ms = kBusyLimitMs;
	std::string err;
	const uint64_t t0 = t::now_ms();
	REQUIRE(cl.connect(port, &err));
	REQUIRE(t::pump_until({&cl.s}, 15000, [&] { return cl.disconnected; }));
	CHECK(cl.disc_at - t0 >= kBusyLimitMs);
	CHECK(cl.disc_at - t0 <= kBusyLimitMs + kSlackMs);
	CHECK(cl.logged("its game is busy")); // the log says why the door waited past its timeout
	CHECK_EQ(cl.s.end_code(), std::string(kEndNoWelcome));
	CHECK(cl.disc_reason.find("no Welcome from host") != std::string::npos);
	CHECK(cl.disc_reason.find("its transport last answered") != std::string::npos);
}

// ============================================================================ Rules

TEST(connect_stage_door_rule)
{
	using connect_stage::at_door;
	using connect_stage::Door;
	constexpr uint32_t kTimeout = 15000, kBusy = connect_stage::kBusyHostWaitMs, kHeard = connect_stage::kHostHeardMs;
	CHECK(at_door(0, kTimeout, kBusy, false, UINT32_MAX) == Door::Wait);
	CHECK(at_door(kTimeout - 1, kTimeout, kBusy, true, UINT32_MAX) == Door::Wait); // before the timeout nothing is decided
	// No transport: the address never answered, at the timeout whatever else.
	CHECK(at_door(kTimeout, kTimeout, kBusy, false, 0) == Door::NoResponse);
	// The transport answered, then went quiet: the game's thread is stuck without a hold (or the process is gone).
	CHECK(at_door(kTimeout, kTimeout, kBusy, true, kHeard) == Door::NoWelcome);
	CHECK(at_door(kTimeout, kTimeout, kBusy, true, UINT32_MAX) == Door::NoWelcome);
	// It answers: its game is busy, the Welcome is waited for up to the busy limit.
	CHECK(at_door(kTimeout, kTimeout, kBusy, true, kHeard - 1) == Door::Wait);
	CHECK(at_door(kBusy - 1, kTimeout, kBusy, true, 0) == Door::Wait);
	CHECK(at_door(kBusy, kTimeout, kBusy, true, 0) == Door::NoWelcome);
	// A busy limit at or below the timeout waits no longer than the timeout.
	CHECK(at_door(kTimeout, kTimeout, kTimeout, true, 0) == Door::NoWelcome);
	CHECK(at_door(kTimeout, kTimeout, 0, true, 0) == Door::NoWelcome);
	// A host's held stretch lasts up to one hold; the door waits that long for it.
	CHECK_EQ(connect_stage::kBusyHostWaitMs, link_hold::kLoadHoldMs);
	CHECK_EQ(SessionConfig().busy_host_wait_ms, connect_stage::kBusyHostWaitMs);
}

TEST(connect_stage_words)
{
	using connect_stage::door_text;
	using connect_stage::Door;
	using connect_stage::Loss;
	using connect_stage::lost_text;
	CHECK_EQ(door_text(Door::NoResponse, "1.2.3.4:5", 15000, UINT32_MAX),
		std::string("timeout: no response from host 1.2.3.4:5 within 15000 ms"));
	CHECK_EQ(door_text(Door::NoWelcome, "1.2.3.4:5", 120000, 300),
		std::string("timeout: no Welcome from host 1.2.3.4:5 within 120000 ms; its transport last answered 300 ms ago"));
	CHECK_EQ(door_text(Door::NoWelcome, "h:1", 15000, UINT32_MAX), std::string("timeout: no Welcome from host h:1 within 15000 ms"));

	Loss l;
	l.silent_ms = 30400;
	CHECK_EQ(lost_text(l), std::string("connection to host lost: no answer from the host for 30 s"));
	l.last = "TimeSync";
	l.last_ago_ms = 31999;
	CHECK_EQ(lost_text(l), std::string("connection to host lost: no answer from the host for 30 s; last heard: TimeSync 31 s ago"));
	l.own_quiet_ms = 14000;
	CHECK_EQ(lost_text(l), std::string("connection to host lost: no answer from the host for 30 s; last heard: TimeSync 31 s ago; "
										"after it this game itself was silent for 14 s"));
	Loss closed;
	closed.closed = true;
	closed.silent_ms = 99000; // a closed link says how it ended, not a silence
	CHECK_EQ(lost_text(closed), std::string("connection to host lost: the host's side closed it"));
	CHECK_EQ(connect_stage::whole_seconds(999), 0u);
	CHECK_EQ(connect_stage::whole_seconds(uint64_t(UINT32_MAX) * 2000), uint32_t(UINT32_MAX));
}

// ============================================================================ Server

TEST(busy_peer_server_world_server_saving_keeps_its_player)
{
	const uint16_t port = t::port(38969);
	Node world("world", port), pl("stormie", port);
	pl.cfg.peer_timeout_ms = kTimeoutMs;
	REQUIRE(start_host(world, SessionMode::Server));
	REQUIRE(t::join(world, pl, port));
	t::pump_for({&world.s, &pl.s}, 300);
	host_busy_client_hears_it(world, pl);
}

TEST(busy_peer_server_player_loading_stays_with_the_world_server)
{
	const uint16_t port = t::port(38970);
	Node world("world", port), pl("stormie", port);
	world.cfg.peer_timeout_ms = kTimeoutMs;
	REQUIRE(start_host(world, SessionMode::Server));
	REQUIRE(t::join(world, pl, port));
	t::pump_for({&world.s, &pl.s}, 300);
	client_busy_host_keeps_him(world, pl);
}

TEST(connect_stage_server_busy_world_server_lets_a_player_in_after_its_blocking_step)
{
	const uint16_t port = t::port(38971);
	Node world("world", port), pl("stormie", port);
	REQUIRE(start_host(world, SessionMode::Server));
	joiner_waits_for_a_busy_host(world, pl, port);
}
