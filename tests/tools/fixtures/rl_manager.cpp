// Only process inputs, transport outcomes and engine side effects are simulated.
#include "coop_game_launch.h"
#include "coop_game_link.h"
#include "coop_steam_join.h"
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <condition_variable>
#include <mutex>
#include <thread>
#include <array>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <vector>

using u64 = uint64_t;
using u32 = uint32_t;
using u16 = uint16_t;
using xr_string = std::string;
constexpr u16 kDefaultPort = 5445;
constexpr u32 kHostSilenceLeaveMs = 1;
const char* g_coop_nick = "";
std::vector<std::string> accepted;
void Msg(const char* fmt, ...)
{
	char text[512];
	va_list args;
	va_start(args, fmt);
	std::vsnprintf(text, sizeof(text), fmt, args);
	va_end(args);
	if (std::string(text).find(" accepted:") != std::string::npos)
		accepted.emplace_back(text);
}
void xr_strcpy(const char*, const char*) {}
struct { const char* Params = ""; } Core;
struct
{
	bool dwPrecacheFrame = false;
	void Screenshot() {}
	bool Paused() { return false; }
	void Pause(bool, bool, bool, const char*) {}
} Device;
bool g_pGameLevel = true, g_actor = true, g_dedicated_server = false;
struct AI { bool get_alife() { return true; } };
AI ai() { return {}; }
bool world_up() { return true; }
enum class RejectReason { Malformed, ContentMismatch, HostNotReady, Timeout };
struct RejectMsg { RejectReason reason; std::string text; struct { std::vector<std::string> local; } rules; };
struct ManifestDiff { std::vector<std::string> missing_here, extra_here, differ; };
const char* reject_reason_name(RejectReason) { return "refused"; }
const char* kEndHostLeft = "left";
unsigned refusals = 0, stops = 0;
namespace sync { void on_session_started() {} void dump_state(const char*) {} void reset() {} }
namespace join { bool host_can_start() { return true; } void on_host_started() {} void on_session_lost(const char*) {} }
namespace autosave { void host_on_session_end() {} }
namespace script
{
void note_user_stop() {}
void on_session_end(const char*, const char* = "") {}
void on_rejected(RejectReason, const char*, const ManifestDiff&) { ++refusals; }
}
namespace op
{
using Token = std::array<unsigned char, 1>;
bool loopback_literal(const char*) { return false; }
bool find_token(const char*, Token&) { return false; }
}
using namespace coop;
#include "auto.inc"
std::string role;
u16 steam_port = 0;
bool accept = true;
unsigned manifests = 0;
unsigned starts = 0, boots = 0, attempts = 0, polls = 0, closes = 0, hosts = 0;
u16 expected_port = 5445, connected_port = 0;
u64 clock_ms = 100;
std::function<void(const std::string&)> read_bytes;
#define VERIFY(condition) do { if (!(condition)) { std::fprintf(stderr, "%d: %s\n", __LINE__, #condition); std::exit(1); } } while (0)
bool cmd_param(const std::string& name, std::string& value)
{
	if (role == "host")
		return name == "-coop_host";
	value = "127.0.0.1:5445";
	return name == "-coop_connect";
}
namespace coop::game_link
{
#include "pipe.inc"
Link::Link() = default;
Link::~Link() = default;
void Link::start(Audience audience, BindingReceiver* receiver)
{
	VERIFY(receiver == &bindings());
	VERIFY(boots && role != "map");
	VERIFY((role == "world") == (audience == Audience::CommandsOnly));
	VERIFY(manifests == (role == "world" ? 1u : 0u));
	++starts;
	m_worker = std::make_unique<Worker>();
	m_worker->audience = m_audience = audience;
	// Drive the production byte reader synchronously so no game frame can interleave the reads.
	read_bytes = [this](const std::string& bytes) {
		m_worker->frames.feed(bytes, [this](const std::string& line) {
			VERIFY(m_worker->receive(nullptr, line));
		});
	};
}
bool Link::enabled() const { return role != "steam" && m_worker != nullptr; }
bool Link::lost() const { return false; }
void Link::publish(const Activity&) { VERIFY(false); }
u64 Link::initial_id() const { return 42; }
std::string Link::initial_target() const { return role == "server" ? "world" : ""; }
void Link::listener(u16) {}
void Link::stop() { ++closes; m_worker.reset(); }
Link& channel() { static Link pipe; return pipe; }
}
std::string command(u64 id, u16 port = 5445)
{
	return "@rl join addr=127.0.0.1:" + std::to_string(port) + " link=" + std::to_string(id) + "\n";
}
namespace steam
{
u64 g_next_poll = 0;
using string64 = char[64];
void xr_sprintf(string64& text, const char* format, const char* address, u32 port)
{
	std::snprintf(text, sizeof(text), format, address, port);
}
bool invite_waits(u16& port)
{
	++polls;
	port = std::exchange(steam_port, 0);
	return port != 0;
}
#include "poll.inc"
}
struct SessionConfig { u32 peer_timeout_ms; op::Token hello_token; };
enum class Role { Client, Host };
enum class SessionMode { None, Coop, Server };
struct Session
{
	std::function<void(const RejectMsg&, const ManifestDiff&)> on_rejected;
	std::function<void(const std::string&)> on_disconnected;
	std::string end_code() { return "lost"; }
	void begin_world_join() {}
	u16 listen_port() const { return 5445; }
	Role role() const { return Role::Client; }
	bool is_active() const { return false; }
	SessionMode session_mode() const { return SessionMode::None; }
	unsigned max_players() const { return 0; }
	unsigned joined_count() const { return 0; }
	bool received_peer_list() const { return false; }
	bool connect(SessionConfig&, const std::string& addr, u16 port, std::string*)
	{
		VERIFY(addr == "127.0.0.1");
		VERIFY(port == expected_port);
		connected_port = port;
		++attempts;
		return accept;
	}
	bool host(SessionConfig&, std::string*) { ++hosts; return accept; }
	void shutdown(const char*) { ++stops; }
};
struct Mode { void configure(SessionConfig&) {} void session_over() {} };
Mode& mode() { static Mode instance; return instance; }
enum class Entry { Host };
enum class Phase { Off, Connecting, Hosting, Live, Handshaked, ReceivingWorld };
enum class SilenceEnd { StoppedWaiting };
void host_silence_off(SilenceEnd) {}
void set_crash_hook(bool) {}
int roles_of(Phase) { return 0; }
struct { void bump() {} } g_mode_stamp;
struct { void stop() {} } g_text_sizes;
struct Manager
{
	Session m_session, m_world;
	bool m_map_server = false;
	int m_roles = 0;
	u64 m_live_since_ms = 0;
	Phase m_phase = Phase::Off;
	u64 now_ms() { return clock_ms; }
	bool active() { return m_phase != Phase::Off; }
	void stop(const char*);
	void install_callbacks(Session& session)
	{
#include "callbacks.inc"
	}
	void install_client_tables() {}
	SessionConfig make_config(u16) { return {}; }
	Mode* mode_for(Entry, SessionMode) { static Mode mode; return &mode; }
	bool enter_mode(Mode*) { return true; }
	void reset_mode() {}
	void set_phase(Phase);
	void print_status() {}
	const char* phase_name(Phase) { return ""; }
	const char* nick() { return ""; }
	void manifest()
	{
		VERIFY(role == "world" && !starts);
		++manifests;
	}
	bool start_map_server(u16, int) { return true; }
	void autostart();
	bool start_client(const char*, u16, game_link::Start);
	bool start_host(u16);
	void app_end();
};
Manager& mgr() { static Manager m; return m; }
void publish_activity(Manager& m)
{
	VERIFY(!g_auto.host && !g_auto.current.id);
	if (m.m_phase == Phase::Hosting)
		VERIFY(g_auto.connect.empty());
}
struct Key { u16 port = 5445; int token = 0; };
namespace dedicated
{
void frame() { ++boots; }
bool on() { return role == "world"; }
Key args() { return {}; }
}
namespace mapserver
{
bool parsed_key() { return role == "map"; }
Key key() { return {}; }
void server_session_over() {}
}
struct Layer
{
	virtual bool player_activity(const Session&, const game_link::Connection&, game_link::Activity&) = 0;
	virtual bool boot_frame() { return false; }
	virtual bool join_request(std::string&, std::string&, u64&) { return false; }
};
namespace srv
{
#include "srv.inc"
}
namespace hostplay
{
#include "hostplay.inc"
}
struct Server : Layer
{
	bool player_activity(const Session& s, const game_link::Connection& c, game_link::Activity& out) override
	{
		return srv::player_activity(s, c, out);
	}
	bool m_parsed = false, m_world = false, m_map = false;
	u16 m_port = 0;
	void world_autostart() {}
	void mapserver_stats_frame() {}
#include "boot.inc"
};
struct Host : Layer
{
	bool player_activity(const Session& s, const game_link::Connection& c, game_link::Activity& out) override
	{
		return hostplay::player_activity(s, c, out);
	}
#include "invite.inc"
};
namespace srv { Layer& layer() { static Server server; return server; } }
namespace hostplay { Layer& layer() { static Host host; return host; } }
struct Layers { Layer* list[2]; };
#include "manager.inc"

void frame()
{
	const auto before = boots;
	mgr().autostart();
	VERIFY(boots == before + 1);
	if (mgr().m_phase == Phase::Connecting)
	{
		VERIFY(!g_auto.host && g_auto.current.id == g_auto.request.id);
		game_link::Activity activity;
		VERIFY(layer_player_activity(mgr().m_session, g_auto.current, activity));
		VERIFY(activity.link == g_auto.current.id);
		const bool world = role == "server" && activity.link == 42;
		VERIFY(activity.state == (world ? game_link::State::WorldJoining : game_link::State::CoopJoining));
	}
}

void pending_replay(bool cancel, bool split, bool replace)
{
	if (cancel)
		mgr().stop("menu");
	const auto first = (replace ? command(43) : "") + command(44, 5446);
	const auto last = command(42) + (replace ? command(44, 5445) : "");
	if (split)
	{
		read_bytes(first);
		read_bytes(last);
	}
	else
	{
		read_bytes(first + last);
	}
	expected_port = 5446;
	frame();
	VERIFY(g_auto.current.id == 44 && connected_port == 5446);
	VERIFY(attempts == 2 && stops == 1 && g_auto.connect_tries == 1);
	VERIFY(accepted.size() == 1 && accepted.front() == "[coop] the launcher accepted: joining the host through it");
	VERIFY(game_link::channel().losses().replaced == (replace ? 1u : 0u));
	VERIFY(game_link::channel().losses().stale == 1 && !g_auto.stale);
	read_bytes(command(43));
	frame();
	VERIFY(stops == 1 && attempts == 2 && accepted.size() == 1 && g_auto.current.id == 44);
	VERIFY(game_link::channel().losses().stale == 1 && g_auto.stale == 1);
}

void late_replay(unsigned count, bool host)
{
	auto& m = mgr();
	m.stop("menu");
	for (unsigned i = 1; i < count; ++i)
	{
		read_bytes(command(42 + i));
		frame();
		VERIFY(g_auto.current.id == 42 + i && attempts == i + 1);
		m.stop("menu");
	}
	VERIFY(stops == count && accepted.size() == count - 1);
	if (host)
	{
		VERIFY(m.start_host(5445));
	}
	else
	{
		VERIFY(m.start_client("127.0.0.1", 5445, game_link::Start::Manual));
	}
	const auto tries = g_auto.connect_tries;
	const auto deadline = g_auto.next_connect;
	for (u64 id : {42ULL, 41ULL + count})
	{
		read_bytes(command(id));
		frame();
		VERIFY(stops == count && attempts == count + !host && accepted.size() == count - 1);
		VERIFY(m.m_phase == (host ? Phase::Hosting : Phase::Connecting) && hosts == unsigned(host));
		VERIFY(!g_auto.current.id && !g_auto.request.id && g_auto.connect.empty());
		VERIFY(g_auto.connect_tries == tries && g_auto.next_connect == deadline);
	}
	VERIFY(!game_link::channel().losses().replaced && !game_link::channel().losses().stale && g_auto.stale == 2);
}

void numbered(const std::string& event)
{
	auto& m = mgr();
	const auto target = role == "server" ? "world" : "";
	VERIFY(attempts == 1 && g_auto.current.id == 42 && g_auto.current.target == target);
	VERIFY(connected_port == 5445 && accepted.empty());
	if (event == "cancel_batch" || event == "active_batch" || event == "cancel_split" ||
		event == "active_split" || event == "replace_batch")
	{
		return pending_replay(event.find("cancel") == 0, event.find("split") != std::string::npos, event == "replace_batch");
	}
	if (event == "late64" || event == "late65" || event == "late4096" || event == "late_host")
	{
		return late_replay(event == "late64" ? 64 : event == "late4096" ? 4096 : 65, event == "late_host");
	}
	if (event == "gap" || event == "maximum")
	{
		const u64 id = event == "maximum" ? UINT64_MAX : 99;
		read_bytes(command(id));
		frame();
		VERIFY(g_auto.current.id == id && attempts == 2 && stops == 1);
		m.stop("menu");
		read_bytes(command(id - 1));
		frame();
		read_bytes(command(id));
		frame();
		VERIFY(!m.active() && attempts == 2 && stops == 2 && accepted.size() == 1 && g_auto.stale == 2);
		return;
	}
	if (event == "older")
	{
		// The launch's own number 42 makes every lower number an older operation.
		read_bytes(command(41, 5446));
		frame();
		VERIFY(m.active() && attempts == 1 && !stops && accepted.empty() && g_auto.stale == 1);
		VERIFY(g_auto.current.id == 42 && g_auto.current.target == target && connected_port == 5445);
		return;
	}
	if (event == "source" || event == "superseded" || event == "replace_retry" || event == "two_stops")
	{
		if (event == "replace_retry")
			m.m_session.on_disconnected("lost");
		const unsigned expected = event == "replace_retry" ? 0 : 1;
		read_bytes(command(43));
		frame();
		VERIFY(stops == expected && attempts == 2 && g_auto.current.id == 43);
		if (event == "source")
			VERIFY(accepted.size() == 1 && accepted.front() == "[coop] the launcher accepted: joining the host through it");
		if (event == "two_stops")
			m.stop("menu");
		read_bytes(command(event == "source" ? 43 : 42));
		frame();
		VERIFY(attempts == 2 && g_auto.current.id == (event == "two_stops" ? 0 : 43));
		VERIFY(stops == expected + (event == "two_stops") && accepted.size() == 1);
		VERIFY(g_auto.stale == (event == "source" ? 0u : 1u));
		return;
	}
	if (event == "timeout" || event == "loading")
	{
		m.m_session.on_rejected({event == "timeout" ? RejectReason::Timeout : RejectReason::HostNotReady}, {});
		read_bytes(command(42));
		clock_ms = 5099;
		frame();
		VERIFY(!m.active() && attempts == 1 && g_auto.request.target == target && accepted.empty());
		++clock_ms;
		frame();
		VERIFY(attempts == 2 && g_auto.current.id == 42 && g_auto.current.target == target && refusals == 1);
		VERIFY(!g_auto.stale);
		return;
	}
	if (event == "queued")
		read_bytes(command(42));
	if (event == "refused")
		m.m_session.on_rejected({RejectReason::ContentMismatch}, {});
	else
	{
		if (event == "cancel_retry")
			m.m_session.on_disconnected("lost");
		m.stop("menu");
	}
	VERIFY(!m.active() && !g_auto.current.id && g_auto.connect.empty() && !g_auto.request.id);
	const auto stopped = stops;
	if (event == "manual")
	{
		expected_port = 5446;
		VERIFY(m.start_client("127.0.0.1", 5446, game_link::Start::Manual));
	}
	if (event == "new_address")
		expected_port = 5446;
	if (event != "queued")
		read_bytes(command(event == "new_link" || event == "new_address" ? 43 : 42,
			event == "new_address" || event == "same_id" ? 5446 : 5445));
	const auto tries = g_auto.connect_tries;
	const auto deadline = g_auto.next_connect;
	frame();
	VERIFY(stops == stopped);
	if (event == "new_link" || event == "new_address")
	{
		VERIFY(attempts == 2 && connected_port == expected_port && g_auto.current.id == 43 && !g_auto.stale);
		return;
	}
	clock_ms += 60000;
	frame();
	VERIFY(attempts == (event == "manual" ? 2u : 1u) && m.active() == (event == "manual"));
	VERIFY(!g_auto.current.id && g_auto.connect.empty() && accepted.empty());
	VERIFY(g_auto.connect_tries == tries && g_auto.next_connect == deadline);
	VERIFY(refusals == (event == "refused" ? 1u : 0u));
	VERIFY(g_auto.stale == 1);
}

int main(int argc, char** argv)
{
	VERIFY(argc == 2 || argc == 3);
	role = argv[1];
	auto& m = mgr();
	m.install_callbacks(m.m_session);
	if (role == "host")
		steam_port = 5445;
	frame();
	VERIFY(starts == (role == "map" ? 0u : 1u));
	if (argc == 3)
		numbered(argv[2]);
	else if (role == "world" || role == "map")
	{
		frame();
		VERIFY(!attempts && !hosts && g_auto.connect.empty());
	}
	else if (role == "steam" || role == "host")
	{
		VERIFY(attempts == 1 && !hosts && !g_auto.current.id);
		steam_port = 5445;
		clock_ms += 499;
		frame();
		VERIFY(polls == 1 && steam_port == 5445);
		++clock_ms;
		frame();
		VERIFY(polls == 2 && !steam_port && !stops && attempts == 1);
		VERIFY(accepted.size() == (role == "host" ? 1u : 0u));
		if (role == "host")
			VERIFY(accepted.front() == "[coop] a Steam invite accepted: joining the host through it");
		m.m_session.on_disconnected("lost");
		accept = false;
		VERIFY(!m.start_host(5445) && !g_auto.connect.empty());
		VERIFY(!m.start_client("127.0.0.1", 5445, game_link::Start::Manual) && !g_auto.connect.empty());
		accept = true;
		VERIFY(m.start_host(5445) && g_auto.connect.empty());
	}
	else
	{
		const auto target = role == "server" ? "world" : "";
		VERIFY(attempts == 1 && g_auto.current.id == 42 && g_auto.current.target == target);
		m.m_session.on_disconnected("lost");
		read_bytes(command(42));
		clock_ms = 5099;
		frame();
		VERIFY(attempts == 1 && !m.active() && g_auto.request.target == target);
		clock_ms = 5100;
		frame();
		VERIFY(attempts == 2 && g_auto.current.target == target);
		clock_ms += 500;
		steam_port = 5446;
		const auto before = polls;
		read_bytes(command(43));
		frame();
		VERIFY(polls == before && stops == 1 && attempts == 3 && g_auto.current.id == 43);
	}
	VERIFY(manifests == (role == "world" ? 1u : 0u));
	VERIFY(!closes && starts == (role == "map" ? 0u : 1u));
	m.app_end();
	VERIFY(closes == 1 && !g_auto.current.id && g_auto.current.target.empty());
}
