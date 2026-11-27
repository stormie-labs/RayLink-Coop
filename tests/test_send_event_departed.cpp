#ifdef COOP_TEST_SEND_EVENT_SLICE

#include "xrCoop/coop_lua_errors.h"
#include "xrCoop/coop_protocol.h"
#include "xrCoop/srv/coop_mapserver_rules.h"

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
#include <string_view>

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
	const PeerInfo* peer(PeerId id) const { return row && row->id == id ? &*row : nullptr; }
	std::optional<PeerInfo> row;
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
namespace net { bool host() { return !mgr().map; } bool client() { return mgr().map; } }
namespace sync { void on_peer_left(PeerId) {} void init() {} }
namespace join { void on_peer_left(PeerId) {} }
namespace diag { void arm_destroyed_object_stacks() {} }
struct ModeStamp { void bump() {} } g_mode_stamp;
void install_world_callbacks(Session&) {}
void log_line(const char*) {}

namespace script
{
#include "send_event_types.inc"
Stats g_stats;
std::deque<Outgoing> g_outbox;
std::deque<int> g_inbox, g_chat, g_engine;
std::map<int, int> g_stash;
size_t g_inbox_bytes = 0, g_lost_events = 0, g_stash_bytes = 0;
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

void refused(PeerId id, u64 now, bool recent)
{
	mgr().now = now;
	lines.clear();
	lua_State args{lua_Number(id)};
	expect(script::l_send_event(&args) == 2 && !args.result && args.reason == "no such player",
	    "a missing player must return false, no such player");
	const std::string expected = recent
	    ? "[coop] coop.send_event refused: player #" + std::to_string(id) + " recently left (test.event)"
	    : "! [coop] coop.send_event refused: no such player";
	if (lines.size() == 1 && lines.front() != expected)
		std::fprintf(stderr, "got %s\n", lines.front().c_str());
	expect(lines.size() == 1 && lines.front() == expected, expected.c_str());
}

void departure(PeerId id, u64 at, const char* reason)
{
	auto& session = mgr().m_session;
	mgr().now = at;
	session.row = PeerInfo{id, "guest", "test"};
	session.on_peer_joined(*session.row);
	session.row.reset();
	session.on_peer_left(id, reason);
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
	refused(1, 1000, false);
	refused(2, 1000, false);
	status("refused sends 4 (recent departures 2)");
}

void server_level_departure()
{
	constexpr PeerId id = kMaxPlayers;
	departure(id, 1000, "he is not on this level any more: moved");
	refused(id, 1000, true);
	refused(id, 1999, true);
	refused(id, 2000, false);
	refused(id, 999, false);
	refused(1, 1100, false);
	status("refused sends 5 (recent departures 2)");

	auto& session = mgr().m_session;
	session.row = PeerInfo{id, "new guest", "test"};
	session.on_peer_joined(*session.row);
	lua_State args{lua_Number(id)};
	expect(script::l_send_event(&args) == 1 && args.result, "a reused slot must accept a send");
	session.row.reset();
	refused(id, 1100, false);

	departure(id, 1200, "he is not on this level any more: moved");
	script::reset();
	status("refused sends 0 (recent departures 0)");
	refused(id, 1200, false);
}
} // namespace

int main(int argc, char** argv)
{
	if (argc != 2)
		return 2;
	coop::mgr().map = std::string_view(argv[1]) == "server";
	coop::mgr().install_session_callbacks();
	if (coop::mgr().map)
		server_level_departure();
	else
		coop_disconnect();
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
	// Compile the send boundary and roster callbacks over deterministic Lua, clock and session fixtures.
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
		         "constexpr s32 kTargetAll", "constexpr u64 kLogBurst"})
		{
			const size_t start = source.find(head);
			REQUIRE(start != std::string::npos);
			types << source.substr(start, source.find(';', start) + 1 - start) << '\n';
		}
		for (const std::string_view head : {"struct Outgoing\n", "struct Stats\n", "struct UiStats\n", "struct MenuMemo\n"})
			types << definition(source, head) << ";\n";
	}
	{
		std::ofstream functions(out / "send_event_functions.inc");
		REQUIRE(functions.good());
		for (const std::string_view head : {"bool valid_name(", "bool decides_world()"})
		{
			const size_t start = source.find(head);
			REQUIRE(start != std::string::npos);
			functions << source.substr(start, source.find('\n', start) - start) << '\n';
		}
		for (const std::string_view head : {"int send_fail(", "int l_send_event(", "void reset()\n", "void print_status()\n"})
			functions << definition(source, head) << '\n';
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
	    engine.string() + "\" /I\"" + out.string() + "\" /Fo\"" + (out / "send_event_departed.obj").string() + "\" /Fe\"" +
	    exe.string() + "\" \"" + test.string() + "\"";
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

#endif
