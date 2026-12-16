#include "test_util.h"
#include "coop_game_link.h"
#include "coop_transport.h"
#include "srv/coop_session_srv.h"
#include "coop_packet_budget.h"
#include "coop_object_wire.h"
#include "hostplay/coop_host_activity.h"
#include "srv/coop_srv_activity.h"
#include <algorithm>
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <enet/enet.h>
#include <windows.h>

using namespace coop;
using namespace coop::game_link;

namespace
{
Activity snapshot(const Session& session, State idle, uint64_t link, bool target)
{
	Activity data{idle};
	const Connection connection{link, target ? "world" : ""};
	if (!srv::player_activity(session, connection, data))
		hostplay::player_activity(session, connection, data);
	return data;
}

struct Environment
{
	const wchar_t* key;
	wchar_t old[512]{};
	explicit Environment(const wchar_t* name, const wchar_t* value) : key(name)
	{
		GetEnvironmentVariableW(key, old, 512);
		SetEnvironmentVariableW(key, value);
	}
	~Environment() { SetEnvironmentVariableW(key, *old ? old : nullptr); }
};

void listen_check(bool world, const wchar_t* bind, const char* actual, bool invalid)
{
	Environment address(L"RAYLINK_LISTEN_IP", bind);
	t::Node host("host", t::port(38783));
	host.cfg.host_plays = !world;
	host.cfg.mode = session_mode_of_seat(!world);
	REQUIRE(host.host());
	CHECK(host.logged(std::string("listening on ") + actual + ":"));
	CHECK(host.logged("invalid RAYLINK_LISTEN_IP") == invalid);
}

void transport_check(bool world, const wchar_t* link, unsigned mtu)
{
	Environment channel(L"RAYLINK_GAME_LINK", link);
	Environment address(L"RAYLINK_LISTEN_IP", nullptr);
	t::Node host("host", t::port(38784));
	host.cfg.host_plays = !world;
	host.cfg.mode = session_mode_of_seat(!world);
	REQUIRE(host.host());
	CHECK(host.logged("listening on 0.0.0.0:"));
	CHECK(host.logged("mtu=" + std::to_string(mtu)));
	net::Transport client;
	auto* peer = client.connect("127.0.0.1", host.cfg.port, nullptr);
	REQUIRE(peer);
	CHECK(peer->mtu == mtu);
}
}

TEST(rl_coop_bind_and_mtu)
{
	listen_check(false, L"127.0.0.1", "127.0.0.1", false);
	listen_check(false, L"0.0.0.0", "0.0.0.0", false);
	listen_check(false, nullptr, "0.0.0.0", false);
	listen_check(false, L"127.0.0.256", "0.0.0.0", true);
	transport_check(false, nullptr, ENET_HOST_DEFAULT_MTU);
	transport_check(false, L"test", 1190);
}

TEST(rl_srv_bind_and_mtu)
{
	listen_check(true, L"127.0.0.1", "127.0.0.1", false);
	listen_check(true, nullptr, "0.0.0.0", false);
	listen_check(true, L"localhost", "0.0.0.0", true);
	transport_check(true, nullptr, ENET_HOST_DEFAULT_MTU);
	transport_check(true, L"test", 1190);
}

TEST(rl_coop_activity_session)
{
	const auto port = t::port(38785);
	t::Node host("host", port), guest("guest", port);
	host.cfg.host_plays = true;
	host.cfg.mode = SessionMode::Coop;
	host.cfg.max_players = 8;
	REQUIRE(host.host());
	CHECK_EQ(format(activity(1, snapshot(host.s, State::Single, 0, false))),
		std::string("@rl activity v=1 seq=1 state=coop_host port=") + std::to_string(port) + " players=1 max=8 link=0");
	REQUIRE(guest.connect(port));
	CHECK(snapshot(guest.s, State::Menu, 42, false).state == State::CoopJoining);
	REQUIRE(t::pump_until({&host.s, &guest.s}, 5000, [&] { return guest.welcomed && guest.s.received_peer_list(); }));
	CHECK_EQ(format(activity(2, snapshot(guest.s, State::Menu, 42, false))),
		std::string("@rl activity v=1 seq=2 state=coop_guest port=0 players=2 max=8 link=42"));
	CHECK(snapshot(host.s, State::Menu, 0, false).players == 2);
	host.s.shutdown("single");
	CHECK(snapshot(host.s, State::Single, 0, false).state == State::Single);
}

TEST(rl_srv_activity_session)
{
	const auto port = t::port(38786);
	t::Node host("world", port), guest("player", port);
	host.cfg.host_plays = false;
	host.cfg.mode = SessionMode::Server;
	host.cfg.max_players = 16;
	REQUIRE(host.host());
	REQUIRE(guest.connect(port));
	CHECK(snapshot(guest.s, State::Menu, 72, true).state == State::WorldJoining);
	REQUIRE(t::pump_until({&host.s, &guest.s}, 5000, [&] { return guest.welcomed && guest.s.received_peer_list(); }));
	CHECK_EQ(format(activity(3, snapshot(guest.s, State::Menu, 72, false))),
		std::string("@rl activity v=1 seq=3 state=world_player port=0 players=1 max=16 link=72"));
}

TEST(rl_off_no_channel)
{
	Environment env(L"RAYLINK_GAME_LINK", nullptr);
	Link channel;
	DWORD before = 0, after = 0;
	REQUIRE(GetProcessHandleCount(GetCurrentProcess(), &before));
	channel.start();
	channel.publish({State::Single});
	REQUIRE(GetProcessHandleCount(GetCurrentProcess(), &after));
	CHECK(before == after);
	CHECK(!channel.enabled());
	CHECK(channel.losses().disconnected == 0);
}

namespace
{
void third_player(bool world)
{
	t::Node host("owner", 0), one("one", 0), two("two", 0), third("third", 0);
	host.cfg.mode = session_mode_of_seat(!world);
	host.cfg.host_plays = !world;
	host.cfg.max_players = world ? 16 : 8;
	REQUIRE(host.host());
	const auto port = host.s.listen_port();
	REQUIRE(port != 0);
	REQUIRE(t::join(host, one, port));
	if (world)
		REQUIRE(t::join(host, two, port, &one.s));
	Activity first;
	third.s.on_welcome = [&](const WelcomeMsg&) {
		first = snapshot(third.s, State::Menu, 47, !world);
		third.welcomed = true;
	};
	REQUIRE(third.connect(port));
	REQUIRE(t::pump_until({&host.s, &one.s, &two.s, &third.s}, 5000, [&] {
		return third.welcomed && snapshot(third.s, State::Menu, 47, !world).players == 3;
	}));
	CHECK_EQ(first.state, world ? State::WorldPlayer : State::CoopGuest);
	CHECK_EQ(first.players, 0);
	CHECK_EQ(first.capacity, host.cfg.max_players);
	CHECK_EQ(first.link, 47);
	REQUIRE(third.s.received_peer_list());
	third.s.shutdown("leave");
	CHECK(!third.s.received_peer_list());
	CHECK(idle_state(true, false, true) == State::Menu);
}
}

TEST(rl_coop_third_player) { third_player(false); }
TEST(rl_srv_third_player) { third_player(true); }

TEST(rl_default_ephemeral_port_and_log)
{
	Environment link(L"RAYLINK_GAME_LINK", nullptr);
	Environment ip(L"RAYLINK_LISTEN_IP", nullptr);
	t::Node host("owner", 0), guest("guest", 0);
	host.cfg.mode = SessionMode::Coop;
	REQUIRE(host.host());
	const auto port = host.s.listen_port();
	REQUIRE(port != 0);
	CHECK(host.logged("host: listening on 0.0.0.0:" + std::to_string(port) + " mtu=1392"));
	REQUIRE(t::join(host, guest, port));
}

namespace
{
void mixed_mtu(bool world)
{
	Environment bind(L"RAYLINK_LISTEN_IP", L"127.0.0.1");
	t::Node host("host", 0), guest("direct", 0);
	host.cfg.host_plays = !world;
	host.cfg.mode = session_mode_of_seat(!world);
	{
		Environment tunnel(L"RAYLINK_GAME_LINK", L"test");
		REQUIRE(host.host());
		CHECK(host.logged("mtu=1190"));
	}
	Environment direct(L"RAYLINK_GAME_LINK", nullptr);
	REQUIRE(t::join(host, guest, host.s.listen_port()));
	REQUIRE(guest.s.session_mode() == host.cfg.mode);
	const auto server = host.s.peer_traffic();
	const auto client = guest.s.peer_traffic();
	REQUIRE(server.size() == 1 && client.size() == 1);
	CHECK_EQ(server.front().mtu, 1190u);
	CHECK_EQ(client.front().mtu, 1190u);
	CHECK_EQ(client.front().local_mtu, 1392u);
}

void moving_bodies(const wchar_t* link, size_t threshold)
{
	Environment env(L"RAYLINK_GAME_LINK", link);
	Environment bind(L"RAYLINK_LISTEN_IP", L"127.0.0.1");
	net::Transport host;
	net::ListenInfo bound;
	REQUIRE(host.listen(0, 1, nullptr, &bound));
	// Keep the raw client on this thread. No service call can release its packet while we inspect the queued commands.
	std::unique_ptr<ENetHost, decltype(&enet_host_destroy)> guest(enet_host_create(nullptr, 1, size_t(Lane::Count), 0, 0), enet_host_destroy);
	REQUIRE(guest);
	ENetAddress address{};
	REQUIRE(enet_address_set_host_ip(&address, "127.0.0.1") == 0);
	address.port = bound.port;
	auto* client = enet_host_connect(guest.get(), &address, size_t(Lane::Count), 0);
	REQUIRE(client);
	net::PeerHandle peer = nullptr;
	bool connected = false;
	REQUIRE(t::pump_until({}, 5000, [&] {
		net::Event ev;
		if (host.service(ev) > 0 && ev.type == net::Event::Type::Connect)
			peer = ev.peer;
		ENetEvent raw;
		if (enet_host_service(guest.get(), &raw, 0) > 0 && raw.type == ENET_EVENT_TYPE_CONNECT)
			connected = true;
		return peer && connected;
	}));
	CHECK_EQ(peer->mtu - packet_budget::kFragmentOverhead, threshold);
	uint64_t fragments = 0, sent = 0;
	for (unsigned count : {35u, 36u, 42u, 43u})
	{
		struct Vec { float x, y, z; };
		struct Pose { Vec p; struct { float x, y, z, w; } q; Vec v, w; };
		std::vector<Pose> poses(count);
		Writer entry, body;
		// These poses are stationary. The engine slice checks the quantizer and complete packets at the same counts.
		object_wire::write_body(entry, 1, 1, poses, [](float value) {
			CHECK_EQ(value, 0.f);
			return uint16_t{0};
		});
		object_wire::batch(body, entry, 1, true, 0, false, 1);
		auto packet = net::Transport::make_packet(Lane::Unreliable, uint16_t(Msg::EntityState),
			body.ptr(), body.size(), nullptr, 0, nullptr);
		CHECK_EQ(packet.size(), 12 + 32 * count);
		auto* raw = enet_packet_create(nullptr, packet.size(), ENET_PACKET_FLAG_UNRELIABLE_FRAGMENT);
		REQUIRE(raw);
		REQUIRE(enet_peer_send(client, enet_uint8(Lane::Unreliable), raw) == 0);
		CHECK_EQ(raw->referenceCount, packet.size() > threshold ? 2u : 1u);
		if (raw->referenceCount > 1)
			++fragments;
		REQUIRE(host.send(peer, Lane::Unreliable, std::move(packet)));
		const auto stats = host.traffic({peer});
		CHECK_EQ(stats.front().sent, ++sent);
		CHECK_EQ(stats.front().fragmented, fragments);
	}
	CHECK_EQ(fragments, link ? 3u : 1u);
}
}

TEST(rl_coop_mixed_mtu) { mixed_mtu(false); }
TEST(rl_srv_mixed_mtu) { mixed_mtu(true); }
TEST(rl_moving_bodies_fragmentation)
{
	moving_bodies(nullptr, 1364);
	moving_bodies(L"test", 1162);
}

TEST(rl_session_exit_and_manual_replacement)
{
	CHECK(idle_state(true, false, false) == State::Single);
	CHECK(idle_state(true, false, true) == State::Menu);
	CHECK(idle_state(true, true, true) == State::Menu);
	CHECK(idle_state(false, false, false) == State::Menu);
	CHECK(idle_state(true, true, false) == State::Loading);
	Launch launch;
	launch.request = {42, "world"};
	launch.started(Start::Automatic);
	launch.end();
	CHECK(!launch.current.id && launch.current.target.empty());
}

namespace
{
void exit_transition(bool world, bool host)
{
	LevelExit exit;
	Launch launch;
	launch.request = {42, world ? "world" : ""};
	launch.started(Start::Automatic);
	CHECK(exit.on_loss(true, host, true) == !host);
	launch.end();
	CHECK(!launch.current.id && launch.current.target.empty());
	CHECK(exit.idle(true, false) == (host ? State::Single : State::Menu));
	CHECK(exit.idle(true, true) == (host ? State::Loading : State::Menu));
	CHECK(exit.idle(false, false) == State::Menu);
	CHECK(exit.idle(true, false) == State::Single);
	CHECK(!exit.on_loss(false, false, true));
	CHECK(!exit.on_loss(true, false, false));
	CHECK(exit.on_loss(true, false, true));
	exit.complete();
	CHECK(exit.idle(true, false) == State::Single);
}

enum class Choice { Manual, Change, Repeat };

void invite_transition(bool world, Choice choice)
{
	t::Node host("owner", 0), guest("guest", 0);
	host.cfg.host_plays = !world;
	host.cfg.mode = session_mode_of_seat(!world);
	REQUIRE(host.host());
	const auto port = host.s.listen_port();
	const auto address = "127.0.0.1:" + std::to_string(port);
	Launch launch;
	launch.connect = address;
	launch.request = {42, world ? "world" : ""};
	unsigned starts = 0, stops = 0;
	auto start = [&](const std::string& destination) {
		CHECK_EQ(destination, address);
		guest.welcomed = false;
		REQUIRE(guest.connect(port));
		REQUIRE(t::pump_until({&host.s, &guest.s}, 5000, [&] { return guest.welcomed; }));
		launch.started(Start::Automatic);
		++starts;
	};
	auto stop = [&] {
		guest.s.shutdown("switch");
		launch.clear_request();
		launch.end();
		++stops;
		REQUIRE(t::pump_until({&host.s}, 5000, [&] { return !host.s.joined_count(); }));
	};
	launch.step(false, false, 100, start);
	REQUIRE(starts == 1 && guest.s.is_active());
	launch.step(true, true, 101, start);
	REQUIRE(launch.welcomed);
	if (choice == Choice::Manual)
	{
		guest.s.shutdown("lost A");
		launch.end();
		REQUIRE(!launch.connect.empty());
		t::Node other("B", 0);
		other.cfg.host_plays = !world;
		other.cfg.mode = host.cfg.mode;
		REQUIRE(other.host());
		guest.welcomed = false;
		REQUIRE(t::join(other, guest, other.s.listen_port()));
		launch.started(Start::Manual);
		CHECK(launch.current.id == 0 && launch.current.target.empty());
		other.s.shutdown("lost B");
		REQUIRE(t::pump_until({&guest.s}, 5000, [&] { return !guest.s.is_active(); }));
		launch.end();
		launch.step(false, false, 100000, start);
		CHECK_EQ(starts, 1u);
		CHECK(!guest.s.is_active() && launch.connect.empty());
		return;
	}
	const bool change = choice == Choice::Change;
	const uint64_t id = change ? 43 : 42;
	launch.invite(guest.s.is_active(), address, id, stop);
	launch.step(guest.s.is_active(), false, 102, start);
	CHECK_EQ(stops, change ? 1u : 0u);
	CHECK_EQ(starts, change ? 2u : 1u);
	CHECK(guest.s.is_active());
	CHECK_EQ(launch.current.id, id);
	CHECK_EQ(launch.connect_tries, 1u);
	CHECK(launch.welcomed == !change);
	CHECK_EQ(snapshot(guest.s, State::Menu, launch.current.id, world).link, id);
}
}

TEST(rl_coop_guest_exit) { exit_transition(false, false); }
TEST(rl_srv_player_exit) { exit_transition(true, false); }
TEST(rl_coop_host_exit) { exit_transition(false, true); }
TEST(rl_coop_manual_no_retry) { invite_transition(false, Choice::Manual); }
TEST(rl_srv_manual_no_retry) { invite_transition(true, Choice::Manual); }
TEST(rl_coop_change_link) { invite_transition(false, Choice::Change); }
TEST(rl_srv_change_link) { invite_transition(true, Choice::Change); }
TEST(rl_coop_repeat_link) { invite_transition(false, Choice::Repeat); }
TEST(rl_srv_repeat_link) { invite_transition(true, Choice::Repeat); }

TEST(rl_activity_ring_overflow_and_failure)
{
	Outbox queue;
	for (uint64_t i = 1; i <= 66; ++i)
		queue.push({State::CoopJoining, 0, 0, 0, i});
	CHECK_EQ(queue.overflow.load(), 2u);
	Activity next;
	for (uint64_t i = 3; i <= 66; ++i)
	{
		REQUIRE(queue.pop(next));
		CHECK_EQ(next.link, i);
	}
	CHECK(!queue.pop(next));
	queue.disconnect();
	CHECK_EQ(queue.lost.load(), 0u);
	Outbox full;
	for (uint64_t i = 1; i <= 64; ++i)
		full.push({State::CoopJoining, 0, 0, 0, i});
	full.disconnect();
	CHECK_EQ(full.lost.load(), 64u);
	CHECK_EQ(full.overflow.load(), 0u);
	CHECK(!full.pop(next));
}

TEST(rl_coop_pipe_join_request_and_loss)
{
	const std::wstring name = L"\\\\.\\pipe\\rl-native-" + std::to_wstring(GetCurrentProcessId());
	Environment env(L"RAYLINK_GAME_LINK", name.c_str());
	HANDLE pipe = CreateNamedPipeW(name.c_str(), PIPE_ACCESS_DUPLEX, PIPE_TYPE_BYTE | PIPE_NOWAIT, 1, 4096, 4096, 0, nullptr);
	REQUIRE(pipe != INVALID_HANDLE_VALUE);
	Link channel;
	channel.start();
	channel.publish({State::Single});
	std::string text;
	const bool received = t::pump_until({}, 3000, [&] {
		char buf[512];
		DWORD n = 0;
		if (ReadFile(pipe, buf, sizeof(buf), &n, nullptr))
			text.append(buf, n);
		return text.find("state=single") != std::string::npos;
	});
	CHECK(received);
	const auto first = t::now_ms();
	channel.publish({State::Single});
	CHECK(t::pump_until({}, 15000, [&] {
		char buf[512];
		DWORD count = 0;
		if (ReadFile(pipe, buf, sizeof(buf), &count, nullptr))
			text.append(buf, count);
		return text.find("@rl activity v=1 seq=2 state=single") != std::string::npos;
	}));
	CHECK(t::now_ms() - first >= 9500);
	CHECK(text.find("@rl hello v=1 run=" + std::to_string(GetCurrentProcessId()) + "\n") == 0);
	const std::string join = "@rl join addr=127.0.0.1:51234 link=";
	const std::string command = "@rl peer x=y\n" + join + "40\n" + join + "41 ext=\xc0\xaf\n" +
		join + "41 ext=x\ry\n" + join + "41 ext=x" + '\0' + "y\n" + join + "42\r\n" + join + "41\n";
	DWORD sent = 0;
	CHECK(WriteFile(pipe, command.data(), DWORD(command.size()), &sent, nullptr));
	std::string address, via;
	uint64_t id = 0;
	REQUIRE(t::pump_until({}, 3000, [&] { return channel.losses().stale == 1; }));
	CHECK_EQ(channel.losses().replaced, 1u);
	REQUIRE(channel.join_request(address, via, id));
	CHECK_EQ(address, std::string("127.0.0.1:51234"));
	CHECK_EQ(id, uint64_t(42));
	CloseHandle(pipe);
	CHECK(t::pump_until({}, 3000, [&] { return channel.lost(); }));
	CHECK_EQ(channel.losses().disconnected, 0u);
	CHECK(!channel.enabled());
	unsigned reports = 0, collected = 0;
	for (int i = 0; i < 10; ++i)
		channel.publish_frame([&](Activity&) { ++collected; return true; }, [&](const char*) { ++reports; });
	CHECK_EQ(reports, 2u); // one replacement, one disconnect
	CHECK_EQ(collected, 0u);
	CHECK_EQ(channel.losses().disconnected, 0u);
	CHECK_EQ(channel.losses().replaced, 1u);
	CHECK_EQ(channel.losses().stale, 1u);
	CHECK_EQ(channel.losses().overflow, 0u);
	channel.stop();

	pipe = CreateNamedPipeW(name.c_str(), PIPE_ACCESS_DUPLEX, PIPE_TYPE_BYTE | PIPE_NOWAIT, 1, 4096, 1024 * 1024, 0, nullptr);
	REQUIRE(pipe != INVALID_HANDLE_VALUE);
	channel.start();
	DWORD bytes = 0;
	REQUIRE(t::pump_until({}, 3000, [&] {
		return PeekNamedPipe(pipe, nullptr, 0, nullptr, &bytes, nullptr) && bytes;
	}));
	REQUIRE(WriteFile(pipe, command.data(), DWORD(command.size()), &sent, nullptr));
	REQUIRE(t::pump_until({}, 3000, [&] { return channel.losses().replaced == 1; }));
	// The reader is active, but its invitation stays pending while the game publishes a burst.
	t::Node owner("owner", 0);
	owner.cfg.mode = SessionMode::Coop;
	REQUIRE(owner.host());
	LevelExit exit;
	Connection current;
	std::array<long long, 4096> elapsed{};
	using Clock = std::chrono::steady_clock;
	for (size_t i = 0; i < elapsed.size(); ++i)
	{
		const auto begin = Clock::now();
		channel.publish_frame([&](Activity& data) {
			if (i % 2)
			{
				data.state = exit.idle(true, false);
				return true;
			}
			return srv::player_activity(owner.s, current, data) || hostplay::player_activity(owner.s, current, data);
		}, [](const char*) {});
		elapsed[i] = std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - begin).count();
	}
	CHECK(!channel.lost());
	channel.stop();
	CloseHandle(pipe);
	CHECK(!channel.join_request(address, via, id));
	CHECK(!channel.enabled());
	std::sort(elapsed.begin(), elapsed.end());
	std::printf("pipe frame (idle/host) ns: n=%zu p50=%lld p99=%lld max=%lld\n", elapsed.size(),
		elapsed[elapsed.size() / 2], elapsed[elapsed.size() * 99 / 100], elapsed.back());
}

namespace
{
void bridge_traffic(const wchar_t* link, unsigned player_mtu)
{
	Environment ip(L"RAYLINK_LISTEN_IP", L"127.0.0.1");
	Environment env(L"RAYLINK_GAME_LINK", link);
	t::Node world("world", 0), map("map", 0), player("player", 0);
	world.cfg.host_plays = false;
	world.cfg.mode = SessionMode::Server;
	REQUIRE(world.host());
	map.cfg.mode = SessionMode::Server;
	map.cfg.hello_role = kHelloRoleMapServer;
	map.cfg.hello_token.fill(7);
	srv::SessionSrv(world.s).issue_bridge(2, map.cfg.hello_token);
	{
		Environment internal(L"RAYLINK_GAME_LINK", nullptr);
		REQUIRE(t::join(world, map, world.s.listen_port()));
	}
	REQUIRE(t::join(world, player, world.s.listen_port()));
	const auto peers = world.s.peer_traffic();
	REQUIRE(peers.size() == 2);
	for (const auto& p : peers)
		CHECK_EQ(p.mtu, p.id == mapserver::bridge_peer(2) ? 1392u : player_mtu);
	const auto down = player.s.peer_traffic();
	REQUIRE(down.size() == 1);
	CHECK_EQ(down.front().mtu, player_mtu);
	Session level;
	std::string error;
	REQUIRE(srv::SessionSrv(level).host_virtual(map.cfg, map.s, &error));
	srv::SessionSrv(level).virtual_join(5, "virtual");
	REQUIRE(t::pump_until({&world.s, &map.s, &level}, 3000, [&] { return level.joined(5); }));
	CHECK(level.peer_traffic().empty());
	const auto before = map.s.peer_traffic();
	REQUIRE(before.size() == 1);
	CHECK_EQ(before.front().mtu, 1392u);
	unsigned tunnels = 0;
	world.s.on(Msg::Tunnel, [&](PeerId, Reader& r) {
		levels::wire::TunnelMsg msg;
		if (msg.read(r) && msg.peer == 5 && msg.type() == Msg::ReqResult)
			++tunnels;
	});
	for (unsigned size : {1200u, 1500u})
	{
		Writer w;
		for (unsigned i = 0; i < size; ++i)
			w.u8(1);
		level.send(5, Lane::Reliable, Msg::ReqResult, w);
	}
	REQUIRE(t::pump_until({&world.s, &map.s, &level}, 3000, [&] { return tunnels == 2; }));
	const auto after = map.s.peer_traffic();
	REQUIRE(after.size() == 1);
	CHECK_EQ(after.front().sent, before.front().sent + 2);
	CHECK_EQ(after.front().fragmented, before.front().fragmented + 1);
	CHECK_EQ(after.front().mtu, 1392u);
}
}

TEST(rl_srv_world_map_and_player_mtu) { bridge_traffic(L"test", 1190); }
TEST(rl_srv_world_map_and_player_direct) { bridge_traffic(nullptr, 1392); }

TEST(rl_initial_link_id_from_environment)
{
	// The launch's own operation number (RAYLINK_GAME_LINK_ID): a canonical decimal u64, anything else is no number.
	const std::pair<const wchar_t*, uint64_t> cases[] = {
		{nullptr, 0}, {L"0", 0}, {L"1", 1}, {L"42", 42}, {L"18446744073709551615", UINT64_MAX},
		{L"18446744073709551616", 0}, {L"042", 0}, {L"4x2", 0}, {L"-1", 0}, {L"", 0}, {L" 42", 0},
		{L"123456789012345678901234", 0},
	};
	Link channel;
	for (const auto& [text, expected] : cases)
	{
		Environment id(L"RAYLINK_GAME_LINK_ID", text);
		CHECK_EQ(channel.initial_id(), expected);
	}
}
