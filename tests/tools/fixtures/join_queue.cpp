// A snapshot covers earlier changes only when it is fresh. The current debug state closes catch-up before JoinComplete.
#include "coop_debug_rules.h"
#include "coop_lua_errors.h"
#include "srv/coop_mapserver_rules.h"
#include "support/fake_mode.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <set>
#include <string>
#include <vector>

#define REQUIRE(test) do { if (!(test)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #test); std::exit(1); } } while (false)

void Msg(const char*, ...) {}

namespace coop
{
using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using string64 = char[64];
template <class T> using xr_vector = std::vector<T>;
template <class T> using xr_set = std::set<T>;
template <class K, class V> using xr_map = std::map<K, V>;

Mode* current;
Mode& mode() { return *current; }

struct Packet
{
	PeerId to;
	Lane lane;
	Msg type;
	std::vector<u8> bytes;
};

class Session
{
public:
	std::vector<Packet> sent;
	std::vector<u8> save;
	PeerId recipient = kInvalidPeer;

	void send(PeerId to, Lane lane, Msg type, const Writer& w) { sent.push_back({to, lane, type, w.data()}); }
	u32 send_blob(PeerId to, u32, std::vector<u8> blob)
	{
		recipient = to;
		save = std::move(blob);
		return 1;
	}
	void kick(PeerId, RejectReason, const char*) { REQUIRE(false); }
};

struct Manager
{
	Session wire;
	Session& session() { return wire; }
	bool active() const { return true; }
	bool is_host() const { return mode().decides_world(); }
	u64 now_ms() const { return 100; }
};
Manager& mgr()
{
	static Manager instance;
	return instance;
}

class Endpoint
{
	void (*handler)(PeerId, Reader&) = nullptr;

public:
	void on(Msg type, void (*receive)(PeerId, Reader&))
	{
		REQUIRE(type == Msg::DebugState);
		handler = receive;
	}
	void deliver(const Packet& packet) const
	{
		REQUIRE(handler && packet.type == Msg::DebugState);
		Reader r(packet.bytes.data(), packet.bytes.size());
		handler(kHostPeer, r);
		REQUIRE(r.ok() && !r.remaining());
	}
};

namespace sync
{
#include "joining.inc"
}
namespace net
{
#include "net.inc"
}
namespace debug
{
unsigned applies = 0, callbacks = 0;
u8 applied = 0;
PeerId player;
void apply_own_actor(const StateMsg& m)
{
	++applies;
	applied = wanted_local(m, player, mode().actor_is_player());
}
void fire_changed(bool, Source) { ++callbacks; }
#include "debug.inc"
}
namespace items { void host_on_peer_in_world(PeerId) {} }
namespace money { void host_on_peer_in_world(PeerId) {} }
namespace sync
{
#include "end_join.inc"
}

namespace syncapi { void host_send_full(PeerId) {} }
namespace survival { void host_send_rules(PeerId) {} }
namespace join
{
#include "world.inc"

void send_player(PeerId from, u8 generation)
{
	struct Character { u16 ID; } character{42};
	auto* proxy = &character;
	struct Loading { bool loading; u64 sent_at; } hp{};
	xr_vector<u16> online;
	std::vector<u8> engine_part{generation}, script_part;
#include "send_player.inc"
}

void bring_online(u16) {}
void guard_begin(PeerId, u16) {}
void player_world_loaded(PeerId from, Reader&)
{
	struct Peer { u16 proxy; };
	std::pair<PeerId, Peer> entry{from, {42}};
	auto it = &entry;
#include "finish_player.inc"
}

bool world_save_ready() { return true; }
HeldSave held_save()
{
	static const std::vector<u8> engine{1}, script;
	return {50, &engine, &script};
}
bool world_save(const char*, std::vector<u8>& engine, std::vector<u8>&)
{
	engine = {2};
	return true;
}
void host_send_owners() {}
}

namespace levels
{
bool changed;
bool logic_came_since(u16, u64) { return changed; }
}
namespace mapserver { u16 level_of_bridge(PeerId) { return 1; } }
namespace srv
{
struct World { std::vector<PeerId> map_wait; } g_world;
void xr_sprintf(string64& name, const char* format, u32 index) { std::snprintf(name, sizeof(name), format, index); }
#include "bridge.inc"
}

void marker(PeerId peer, u8 value)
{
	Writer w;
	w.u8(value);
	net::to_peer(peer, Msg::WeatherSync, w, Lane::Reliable);
}

debug::StateMsg load_snapshot(const Session& wire, PeerId peer, u8 generation)
{
	REQUIRE(wire.recipient == peer);
	Reader r(wire.save.data(), wire.save.size());
	REQUIRE(r.u16() == (mapserver::is_bridge(peer) ? kNoId : 42));
	REQUIRE(r.u32() == 0);
	REQUIRE(r.u32() == 1 && r.u8() == generation);
	REQUIRE(r.u32() == 0);
	debug::StateMsg state;
	REQUIRE(debug::read_state(r, state) && !r.remaining());
	REQUIRE(state.flags_of(debug::player) == debug::kFlagGod);
	debug::client_on_world_state(state);
	if (!mode().decides_world())
	{
		REQUIRE(debug::diagnostics_on() && !debug::on());
		REQUIRE(debug::flags(debug::player) == 0);
	}
	REQUIRE(!debug::applies && !debug::callbacks);
	return state;
}

void expect_state(unsigned count, unsigned stale, u32 serial, u8 flags)
{
	REQUIRE(debug::applies == count);
	REQUIRE(debug::callbacks == (mode().decides_world() ? 0u : count));
	REQUIRE(debug::g_stats.stale == stale);
	REQUIRE(debug::g_seen.serial == serial);
	REQUIRE(debug::g_seen.flags_of(debug::player) == flags);
	REQUIRE(debug::applied == (mode().actor_is_player() ? flags : 0));
	if (!mode().decides_world())
		REQUIRE(debug::flags(debug::player) == flags);
}

void run(const char* sender, const char* receiver, const std::string& route, bool newer)
{
	t::FakeMode host(t::mode_case(sender)), client(t::mode_case(receiver));
	current = &host;
	REQUIRE(host.decides_world());
	const bool bridge = route != "player";
	const bool held = route == "held";
	debug::player = client.decides_world() ? kHostPeer : 1;
	const PeerId peer = bridge ? mapserver::bridge_peer(1) : debug::player;
	Session& wire = mgr().session();
	auto& server = debug::g_server;
	REQUIRE(server.switch_on(debug::Source::Console));
	server.set_flags(debug::player, debug::kFlagGod);

	if (bridge)
		sync::host_begin_join(peer);
	else
		join::send_player(peer, 1);
	marker(peer, 1);
	REQUIRE(wire.sent.empty());
	if (bridge)
	{
		levels::changed = !held;
		srv::serve_bridge(peer);
	}
	else
		join::send_player(peer, 2);
	REQUIRE(sync::host_peer_joining(peer));
	current = &client;
	const auto snapshot = load_snapshot(wire, peer, held ? 1 : 2);
	current = &host;

	marker(peer, 2);
	server.set_flags(debug::player, debug::kFlagAmmo);
	Writer queued;
	debug::write_server_state(queued);
	net::to_peer(peer, Msg::DebugState, queued, Lane::Reliable);
	marker(peer, 3);
	REQUIRE(wire.sent.empty());
	if (newer)
		server.set_flags(debug::player, debug::kFlagGod | debug::kFlagAmmo);
	Reader loaded(nullptr, 0);
	if (bridge)
		srv::world_on_world_loaded(peer, loaded);
	else
		join::player_world_loaded(peer, loaded);

	const auto& sent = wire.sent;
	const size_t start = held ? 1 : 0;
	REQUIRE(sent.size() == start + 5);
	for (const auto& packet : sent)
		REQUIRE(packet.to == peer && packet.lane == Lane::Reliable);
	auto check_marker = [&](size_t index, u8 value) {
		REQUIRE(sent[index].type == Msg::WeatherSync && sent[index].bytes == std::vector<u8>{value});
	};
	if (held)
		check_marker(0, 1);
	check_marker(start, 2);
	const Packet& first = sent[start + 1];
	REQUIRE(first.type == Msg::DebugState && first.bytes == queued.data());
	check_marker(start + 2, 3);
	const Packet& last = sent[start + 3];
	REQUIRE(last.type == Msg::DebugState);
	REQUIRE(sent.back().type == Msg::JoinComplete && sent.back().bytes.empty());
	REQUIRE(!sync::host_peer_joining(peer));
	net::host_flush(peer);
	REQUIRE(sent.size() == start + 5);

	current = &client;
	Endpoint endpoint;
	debug::install_client(endpoint);
	const u32 serial = snapshot.serial + 1;
	endpoint.deliver(first);
	expect_state(1, 0, serial, debug::kFlagAmmo);
	endpoint.deliver(last);
	const unsigned count = newer ? 2 : 1;
	const unsigned stale = newer ? 0 : 1;
	const u8 flags = newer ? debug::kFlagGod | debug::kFlagAmmo : debug::kFlagAmmo;
	expect_state(count, stale, serial + newer, flags);
	endpoint.deliver(last);
	expect_state(count, stale + 1, serial + newer, flags);
	Writer old;
	debug::write_state(old, snapshot);
	endpoint.deliver({peer, Lane::Reliable, Msg::DebugState, old.data()});
	expect_state(count, stale + 2, serial + newer, flags);
}
}

int main(int argc, char** argv)
{
	REQUIRE(argc == 5);
	coop::run(argv[1], argv[2], argv[3], std::string(argv[4]) == "newer");
	return 0;
}
