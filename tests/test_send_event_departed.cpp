#ifdef COOP_TEST_SEND_EVENT_SLICE

#include "xrCoop/coop_lua_errors.h"
#include "xrCoop/coop_protocol.h"
#include "xrCoop/coop_wire.h"
#include "xrCoop/srv/coop_mapserver_rules.h"

#include <array>
#include <atomic>
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <functional>
#include <limits>
#include <map>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = unsigned long long;
using s32 = int32_t;
using s64 = int64_t;
using LPCSTR = const char*;
using xr_string = std::string;
#include "xrGame/coop/coop_script.h"

std::vector<std::string> lines;

void Msg(const char* format, ...)
{
	char line[512];
	va_list args;
	va_start(args, format);
	std::vsnprintf(line, sizeof(line), format, args);
	va_end(args);
	lines.emplace_back(line);
}

constexpr int LUA_TNIL = 0, LUA_TNUMBER = 3, LUA_TSTRING = 4;
using lua_Number = double;
struct lua_State
{
	lua_Number target;
	bool result = true;
	std::string reason;
};
int lua_type(lua_State*, int index) { return index == 1 ? LUA_TSTRING : (index == 3 ? LUA_TNUMBER : LUA_TNIL); }
bool lua_isnoneornil(lua_State* L, int index) { return lua_type(L, index) == LUA_TNIL; }
bool lua_isstring(lua_State* L, int index) { return lua_type(L, index) == LUA_TSTRING; }
lua_Number lua_tonumber(lua_State* L, int) { return L->target; }
const char* lua_tolstring(lua_State*, int, size_t* length)
{
	static constexpr char name[] = "test.event";
	*length = sizeof(name) - 1;
	return name;
}
void lua_pushboolean(lua_State* L, int value) { L->result = value != 0; }
void lua_pushstring(lua_State* L, const char* value) { L->reason = value; }

namespace coop
{
struct PeerInfo
{
	PeerId id;
	std::string nick, address;
};

class Session
{
public:
	const PeerInfo* peer(PeerId id) const
	{
		const auto it = players.find(id);
		return it == players.end() ? nullptr : &it->second;
	}
	std::vector<PeerInfo> peers() const
	{
		std::vector<PeerInfo> rows;
		for (const auto& entry : players)
		{
			rows.push_back(entry.second);
		}
		return rows;
	}
	const PeerInfo* local() const { return host_player ? &*host_player : nullptr; }
	bool joined(PeerId id) const { return peer(id) || (bridge && *bridge == id); }

	std::map<PeerId, PeerInfo> players;
	std::optional<PeerInfo> host_player;
	std::optional<PeerId> bridge;
	std::function<void(const PeerInfo&)> on_peer_joined;
	std::function<void(PeerId, const std::string&)> on_peer_left;
	template <class F> void set_log(F) {}
	template <class F> void set_world_gate(F) {}
};

struct Manager
{
	Session m_session, m_world;
	bool map = false;
	u64 now = 0;
	bool active() const { return true; }
	bool is_live_client() const { return map; }
	PeerId self() const { return map ? mapserver::bridge_peer(1) : kHostPeer; }
	u64 now_ms() const { return now; }
	const Session& session() const { return m_session; }
	bool world_state() const { return true; }
	void install_session_callbacks();
};

Manager& mgr()
{
	static Manager instance;
	return instance;
}

struct Mode
{
	bool decides_world() const { return !mgr().map; }
	bool leads_level() const { return true; }
};
Mode mode() { return {}; }
namespace net
{
size_t relay_count = 0;
bool host() { return !mgr().map; }
bool client() { return mgr().map; }
void host_send(PeerId, Msg, const Writer&, Lane = Lane::Reliable) { ++relay_count; }
void host_broadcast(Msg, const Writer&, Lane, PeerId) { ++relay_count; }
}
namespace sync
{
bool host_peer_joining(PeerId) { return false; }
void on_peer_left(PeerId) {}
void init() {}
}
namespace join { void on_peer_left(PeerId) {} }
namespace diag { void arm_destroyed_object_stacks() {} }
// the launcher link: no tunnel registration in the slice, so no welcomed line
namespace game_link
{
struct Registry { bool admitted(const std::string&, std::string&) { return false; } };
struct Channel { void welcomed(const std::string&) {} };
Registry& bindings() { static Registry registry; return registry; }
Channel& channel() { static Channel link; return link; }
}
struct ModeStamp { void bump() {} } g_mode_stamp;
void install_world_callbacks(Session&) {}
void log_line(const char*) {}

namespace script
{
#include "send_event_types.inc"
Stats g_stats;
WorldEventReservations g_world_events;
std::deque<Outgoing> g_outbox;
std::deque<Incoming> g_inbox;
std::deque<int> g_chat, g_engine;
std::map<int, int> g_stash;
size_t g_inbox_bytes = 0, g_stash_bytes = 0;
u32 g_lost_events = 0;
std::atomic<u64> g_tick{0};
UiStats g_ui;
MenuMemo g_menu;
struct { bool pending = false; } g_reject;
struct { void reset() {} } g_pacer;
struct { void clear_kept() {} } g_releases;
std::mutex g_release_lock;
bool lua_ready() { return false; }
template <class F> void call_lua(const char*, F) {}
template <class F> void call_module(const char*, const char*, F) {}
#include "send_event_functions.inc"
} // namespace script

#include "send_event_callbacks.inc"
} // namespace coop

namespace
{
using namespace coop;

void expect(bool ok, const char* failure)
{
	if (!ok)
	{
		std::fputs(failure, stderr);
		std::fputc('\n', stderr);
		std::exit(1);
	}
}

// left_ms: how long ago the player left, as the line of an event to a player who is not there names it; -1: this session did
// not see him leave.
void refused(PeerId id, u64 now, bool recent, long long left_ms = -1)
{
	mgr().now = now;
	lines.clear();
	lua_State args{lua_Number(id)};
	expect(script::l_send_event(&args) == 2 && !args.result && args.reason == "no such player",
	    "a missing player must return false, no such player");
	const std::string absent = "! [coop] coop.send_event 'test.event' to #" + std::to_string(id) + " refused: no such player (" +
	    (left_ms >= 0 ? "he left " + std::to_string(left_ms) + " ms ago)" : std::string("this session did not see him leave)"));
	const std::string expected = recent
	    ? "[coop] coop.send_event refused: player #" + std::to_string(id) + " recently left (test.event)"
	    : absent;
	if (lines.size() == 1 && lines.front() != expected)
		std::fprintf(stderr, "got %s\n", lines.front().c_str());
	expect(lines.size() == 1 && lines.front() == expected, expected.c_str());
}

void join_player(PeerId id)
{
	auto& session = mgr().m_session;
	auto& row = session.players[id];
	row = PeerInfo{id, "guest", "test"};
	session.on_peer_joined(row);
}

void leave_player(PeerId id, u64 at, const char* reason)
{
	auto& session = mgr().m_session;
	mgr().now = at;
	session.players.erase(id);
	session.on_peer_left(id, reason);
}

void departure(PeerId id, u64 at, const char* reason)
{
	mgr().now = at;
	join_player(id);
	leave_player(id, at, reason);
}

void status(const char* expected)
{
	lines.clear();
	script::print_status();
	expect(lines.size() > 1 && lines[1].find(expected) != std::string::npos, expected);
}

void coop_disconnect()
{
	departure(1, 0, "disconnected");
	refused(1, 0, true);
	refused(1, 999, true);
	refused(1, 1000, false, 1000);
	refused(2, 1000, false);
	status("refused sends 4 (recent departures 2)");
}

void server_level_departure()
{
	constexpr PeerId id = kMaxPlayers;
	departure(id, 1000, "he is not on this level any more: moved");
	refused(id, 1000, true);
	refused(id, 1999, true);
	refused(id, 2000, false, 1000);
	refused(id, 999, false);
	refused(1, 1100, false);
	status("refused sends 5 (recent departures 2)");

	join_player(id);
	lua_State args{lua_Number(id)};
	expect(script::l_send_event(&args) == 1 && args.result, "a reused slot must accept a send");
	mgr().m_session.players.erase(id);
	refused(id, 1100, false);

	departure(id, 1200, "he is not on this level any more: moved");
	script::reset();
	status("refused sends 0 (recent departures 0)");
	refused(id, 1200, false);
}

Writer queued_event(PeerId from, s32 target, const char* name, const char* payload = "")
{
	Writer wire;
	script::write_event(wire, from, target, name, payload);
	return wire;
}

void expect_relay_drop(PeerId from, const Writer& wire, u64 now, const char* expected_line)
{
	mgr().now = now;
	lines.clear();
	Reader reader(wire.ptr(), wire.size());
	script::server_on_script_event(from, reader);
	expect(net::relay_count == 0 && script::g_stats.relayed == 0, "a dropped event must produce zero relays");
	expect(script::g_inbox.empty(), "a dropped event must produce no Lua delivery");
	if (lines.size() == 1 && lines.front() != expected_line)
	{
		std::fprintf(stderr, "got %s\n", lines.front().c_str());
	}
	expect(lines.size() == 1 && lines.front() == expected_line, expected_line);
}

void coop_relay_after_departure()
{
	mgr().m_session.host_player = PeerInfo{kHostPeer, "host", "local"};
	join_player(1);
	join_player(2);
	const Writer wire = queued_event(1, 2, "test.event");
	leave_player(2, 1000, "disconnected");

	constexpr char recent[] = "[coop] script event 'test.event' from #1 to #2 dropped: player recently left";
	expect_relay_drop(1, wire, 1000, recent);
	status("dropped: invalid 0, recent departures 1");
	expect_relay_drop(1, wire, 1999, recent);
	status("dropped: invalid 0, recent departures 2");
	expect_relay_drop(1, queued_event(1, 3, "test.event"), 1999,
	    "! [coop] script event 'test.event' from #1 to #3 dropped: no such player");
	expect_relay_drop(1, queued_event(1, 1, "test.event"), 1999,
	    "! [coop] script event 'test.event' from #1 to #1 dropped: no such player");
	expect_relay_drop(1, queued_event(1, -2, "test.event"), 1999,
	    "! [coop] script event 'test.event' from #1 to #-2 dropped: no such player");
	expect_relay_drop(1, queued_event(1, 2, "bad name"), 1999, "! [coop] malformed script event from #1 dropped");
	expect_relay_drop(1, wire, 2000, "! [coop] script event 'test.event' from #1 to #2 dropped: no such player");
	status("dropped: invalid 5, recent departures 2");
}

void server_bridge_relay_after_departure()
{
	constexpr PeerId bridge = mapserver::bridge_peer(1);
	mgr().m_session.bridge = bridge;
	join_player(1);
	const Writer wire = queued_event(bridge, 1, "npc.disg_meter", "m=b0;s=b1;v=n50");
	leave_player(1, 1000, "disconnected");

	expect_relay_drop(bridge, wire, 1000, "[coop] script event 'npc.disg_meter' from #257 to #1 dropped: player recently left");
	status("dropped: invalid 0, recent departures 1");
}
} // namespace

int main(int argc, char** argv)
{
	if (argc != 2)
		return 2;
	const std::string_view scenario = argv[1];
	coop::mgr().map = scenario == "server";
	coop::mgr().install_session_callbacks();
	if (scenario == "server")
	{
		server_level_departure();
	}
	else if (scenario == "coop")
	{
		coop_disconnect();
	}
	else if (scenario == "coop-relay")
	{
		coop_relay_after_departure();
	}
	else if (scenario == "server-relay")
	{
		server_bridge_relay_after_departure();
	}
	else
	{
		return 2;
	}
}

#else

#include "test_util.h"

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string_view>

namespace
{
namespace fs = std::filesystem;

std::string read(const fs::path& path)
{
	std::ifstream input(path);
	REQUIRE(input.good());
	return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}

std::string definition(const std::string& source, std::string_view head)
{
	const size_t start = source.find(head);
	REQUIRE(start != std::string::npos);
	const size_t end = source.find("\n}", start);
	REQUIRE(end != std::string::npos);
	return source.substr(start, end + 2 - start);
}

fs::path build_slice()
{
	// Compile the script event boundaries and roster callbacks over deterministic Lua, clock and session fixtures.
	const fs::path test = fs::absolute(__FILE__);
	const fs::path root = test.parent_path().parent_path();
	const fs::path engine = root / "engine/src";
	const fs::path coop = engine / "xrGame/coop";
	const char* output = std::getenv("COOP_TEST_OUT");
	const fs::path out = (output && *output ? fs::absolute(output) : root / "temp/tests") / "send_event_departed";
	fs::create_directories(out);
	const auto source = read(coop / "coop_script.cpp");
	{
		std::ofstream types(out / "send_event_types.inc");
		REQUIRE(types.good());
		for (const std::string_view head : {"constexpr size_t kMaxPayload", "constexpr size_t kMaxOutbox",
		         "constexpr size_t kMaxInbox =", "constexpr size_t kMaxInboxBytes",
	         "constexpr s32 kTargetAll", "constexpr u64 kLogBurst"})
		{
			const size_t start = source.find(head);
			REQUIRE(start != std::string::npos);
			types << source.substr(start, source.find(';', start) + 1 - start) << '\n';
		}
		for (const std::string_view head : {"struct Outgoing\n", "struct Incoming\n", "struct Stats\n",
		         "struct UiStats\n", "struct MenuMemo\n"})
			types << definition(source, head) << ";\n";
	}
	{
		std::ofstream functions(out / "send_event_functions.inc");
		REQUIRE(functions.good());
		for (const std::string_view head : {"bool decides_world()"})
		{
			const size_t start = source.find(head);
			REQUIRE(start != std::string::npos);
			functions << source.substr(start, source.find('\n', start) - start) << '\n';
		}
		for (const std::string_view head : {"void write_event(", "void deliver_later(", "void host_relay(", "bool read_event("})
		{
			functions << definition(source, head) << '\n';
		}
		functions << definition(source, "s64 left_ms(") << '\n';
		if (source.find("bool recently_left(") != std::string::npos)
		{
			functions << definition(source, "bool recently_left(") << '\n';
		}
		for (const std::string_view head : {"void server_on_script_event(", "int send_fail(", "int l_send_event(",
		         "void reset()\n", "void print_status()\n"})
		{
			functions << definition(source, head) << '\n';
		}
		for (const std::string_view head : {"void note_peer_left(", "void note_peer_joined("})
			if (source.find(head) != std::string::npos)
				functions << definition(source, head) << '\n';
	}
	{
		std::ofstream callbacks(out / "send_event_callbacks.inc");
		REQUIRE(callbacks.good());
		callbacks << definition(read(coop / "coop_manager.cpp"), "void Manager::install_session_callbacks()") << '\n';
	}
	const auto exe = out / "send_event_departed.exe";
	const std::string compile = "cl /nologo /std:c++17 /EHsc /utf-8 /DCOOP_TEST_SEND_EVENT_SLICE /I\"" +
	    engine.string() + "\" /I\"" + out.string() + "\" /Fo\"" + out.string() + "\\\\\" /Fe\"" +
	    exe.string() + "\" \"" + test.string() + "\" \"" + (engine / "xrCoop/coop_wire.cpp").string() + "\"";
	REQUIRE(std::system(compile.c_str()) == 0);
	return exe;
}

void run_slice(const char* mode)
{
	static const fs::path exe = build_slice();
	CHECK_EQ(std::system(("call \"" + exe.string() + "\" " + mode).c_str()), 0);
}
} // namespace

TEST(send_event_departed_coop_disconnect) { run_slice("coop"); }
TEST(send_event_departed_server_level_departure) { run_slice("server"); }
TEST(send_event_departed_coop_relay_after_departure) { run_slice("coop-relay"); }
TEST(send_event_departed_server_bridge_relay_after_departure) { run_slice("server-relay"); }

#endif
