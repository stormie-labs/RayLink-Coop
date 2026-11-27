// Anomaly Coop unit tests: a window switch holds the session link (coop_link_hold.h blocking_work_hold_ms, on real sessions over
// 127.0.0.1). In exclusive fullscreen the switch blocks the main thread inside its window message (the swap chain leaves or takes
// the display): a Server player's game stood about 20 s in an alt-tab, his transport's helper let the link go after its second,
// and the world server dropped him at its 10 s silence timeout. The switch now arms the hold before the work
// (CRenderDevice::OnWM_Activate -> IGame_Persistent::OnWindowSwitchBegin -> coop::on_blocking_work), as a device reset does, and
// the main thread's next frame decides again (Manager::frame, keep_held): a frame of normal play lets it go, so a hang after the
// switch is silence again. A process without a window has no switch (a server's process returns first in OnWM_Activate: the
// slice tests/tools/test_window_switch_hooks.py runs it); a game outside a session holds nothing, and a crashed one neither.
// Co-op: a client alt-tabs; the host player alt-tabs. Server: a player alt-tabs. Ports 39960+n.
#include "test_util.h"

#include "coop_link_hold.h"

#include <algorithm>
#include <string>

using namespace coop;

namespace
{
using t::Node;

// The silence timeout of the peers in these tests (the game's is 10 s).
constexpr uint32_t kTimeoutMs = 1500;
// How long the switch keeps the main thread from pumping here: past the peer's silence timeout.
constexpr uint32_t kSwitchMs = 3500;
// A player's game pauses when its host has acknowledged nothing for this long (xrGame coop_manager.cpp kHostSilenceFreezeMs).
constexpr uint32_t kFreezeMs = 2000;

// The window switch on the game's main thread: the hook arms what blocking work arms (a session is up, no crash).
void switch_window(Node& n)
{
	const uint32_t ms = link_hold::blocking_work_hold_ms(true, false);
	REQUIRE(ms != 0);
	n.s.hold_connection(ms);
}

// The next frame of normal play after the switch (Manager::frame): no load, no precache, not settling.
void normal_frame(Node& n)
{
	n.s.hold_connection(link_hold::keep_held(link_hold::FrameState()) ? link_hold::kLoadHoldMs : 0);
	n.s.update(t::now_ms());
}
} // namespace

TEST(window_switch_hold_arms_what_blocking_work_arms)
{
	CHECK_EQ(link_hold::blocking_work_hold_ms(true, false), link_hold::kLoadHoldMs); // the longest hold, as a load stage
	CHECK_EQ(link_hold::blocking_work_hold_ms(false, false), 0u); // a single player game alt-tabs: no session, nothing held
	CHECK_EQ(link_hold::blocking_work_hold_ms(true, true), 0u); // a crashed game holds nothing
	CHECK(!link_hold::keep_held(link_hold::FrameState())); // the next frame of normal play lets it go
}

// ============================================================================ Co-op

TEST(window_switch_hold_coop_client_stays_through_a_long_switch_and_the_next_frame_lets_go)
{
	const uint16_t port = t::port(39960);
	Node host("Boss", port), cl("Alice", port);
	host.cfg.mode = SessionMode::Coop;
	host.cfg.peer_timeout_ms = kTimeoutMs;
	std::string err;
	REQUIRE(host.host(&err));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 200);

	// The client alt-tabs: only the host pumps, past its silence timeout.
	switch_window(cl);
	t::pump_for({&host.s}, kSwitchMs);
	CHECK(host.left.empty());
	CHECK(!host.logged("timed out"));

	// The client's next frame lets the hold go; after it a stall is silence: the host drops him.
	normal_frame(cl);
	t::pump_for({&host.s, &cl.s}, 300);
	CHECK(host.left.empty());
	CHECK(!cl.disconnected);
	REQUIRE(t::pump_until({&host.s}, 15000, [&] { return !host.left.empty(); }));
	CHECK(host.logged("timed out: nothing acknowledged for 1500 ms or more"));
}

TEST(window_switch_hold_coop_host_switch_keeps_its_clients_hearing_it)
{
	const uint16_t port = t::port(39961);
	Node host("Boss", port), cl("Alice", port);
	host.cfg.mode = SessionMode::Coop;
	cl.cfg.peer_timeout_ms = kTimeoutMs; // the client's transport lets a silent host go at once (the game waits 30 s)
	std::string err;
	REQUIRE(host.host(&err));
	REQUIRE(t::join(host, cl, port));
	t::pump_for({&host.s, &cl.s}, 300);

	// The host player alt-tabs: only the client pumps. The host's helper answers for it: the client neither pauses nor drops.
	switch_window(host);
	uint32_t worst = 0;
	t::pump_until({&cl.s}, kSwitchMs, [&] {
		worst = std::max(worst, cl.s.ms_since_host_heard());
		return false;
	});
	CHECK(worst < kFreezeMs);
	CHECK(!cl.disconnected);

	// The host's next frame lets the hold go; after it a stall of the host is silence to the client.
	normal_frame(host);
	t::pump_for({&host.s, &cl.s}, 300);
	CHECK(!cl.disconnected);
	CHECK(host.left.empty());
	REQUIRE(t::pump_until({&cl.s}, 15000, [&] { return cl.disconnected; }));
	CHECK(cl.logged("timed out: nothing acknowledged for 1500 ms or more"));
}

// ============================================================================ Server

TEST(window_switch_hold_server_player_stays_with_the_world_server_through_a_long_switch)
{
	const uint16_t port = t::port(39962);
	Node world("world", port), pl("stormie", port);
	world.cfg.host_plays = false; // the world server plays nobody
	world.cfg.mode = SessionMode::Server;
	world.cfg.peer_timeout_ms = kTimeoutMs;
	std::string err;
	REQUIRE(world.host(&err));
	REQUIRE(t::join(world, pl, port));
	t::pump_for({&world.s, &pl.s}, 200);

	// The player alt-tabs: only the world server pumps, past its silence timeout.
	switch_window(pl);
	t::pump_for({&world.s}, kSwitchMs);
	CHECK(world.left.empty());
	CHECK(!world.logged("timed out"));

	// The player's next frame lets the hold go; after it a stall is silence: the world server drops him.
	normal_frame(pl);
	t::pump_for({&world.s, &pl.s}, 300);
	CHECK(world.left.empty());
	CHECK(!pl.disconnected);
	REQUIRE(t::pump_until({&world.s}, 15000, [&] { return !world.left.empty(); }));
	CHECK(world.logged("timed out: nothing acknowledged for 1500 ms or more"));
}
