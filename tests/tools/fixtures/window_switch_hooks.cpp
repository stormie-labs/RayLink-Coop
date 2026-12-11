// Executes the window switch of a game's window and the freeze watcher, cut out by tests/tools/test_window_switch_hooks.py:
//   window_switch_coop.inc    on_blocking_work (xrGame/coop/coop_manager.cpp)
//   window_switch_game.inc    CGamePersistent::OnWindowSwitchBegin (xrGame/GamePersistent.cpp)
//   window_switch_device.inc  g_coop_frames, coop_tell, coop_window_switch_begins, coop_window_switch_ended,
//                             CRenderDevice::OnWM_Activate and mt_FreezeThread (xrEngine/device.cpp)
//   window_switch_idle.inc    the freeze watcher's line of CRenderDevice::on_idle (xrEngine/device.cpp), as run_idle_hook
// over stand-ins for the rest: the switch sequences (their first handler may be the render's, CHW::OnAppActivate /
// OnAppDeactivate, which blocks in exclusive fullscreen), the session's hold, the hang watchdog's excuse, the log, the stock
// freeze timer.
// Each scenario checks what happened, in order: the hold, the handlers, the lines of the log, the stock flush.
// One scenario per run: window_switch_hooks.exe <scenario>.
#include <atomic>
#include <chrono>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <string>
#include <thread>
#include <vector>

using u16 = std::uint16_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using BOOL = int;
using LPCSTR = const char*;
using WPARAM = std::uintptr_t;
using LPARAM = std::intptr_t;
#define TRUE 1
#define FALSE 0
#define WA_INACTIVE 0
#define WA_ACTIVE 1
#define LOWORD(l) (u16(std::uintptr_t(l) & 0xffff))
#define HIWORD(l) (u16((std::uintptr_t(l) >> 16) & 0xffff))
#define PROF_EVENT(...)
#define START_PROFILE(name) {
#define STOP_PROFILE }

#include "coop_device_stalls.h"
#include "coop_link_hold.h"

namespace
{
std::vector<std::string> g_events; // what happened, in order
u32 g_handler_ms = 0; // how long the first handler of a switch sequence works
float g_freeze_elapsed_s = 0.f; // the stock freeze timer: seconds since the main thread's last pass
int g_failures = 0;

void check(bool ok, const std::string& what)
{
	if (ok)
		return;
	std::printf("FAIL: %s\n", what.c_str());
	++g_failures;
}

bool starts(const std::string& s, const std::string& head) { return s.compare(0, head.size(), head) == 0; }
} // namespace

void Msg(const char* format, ...)
{
	char line[1024];
	va_list args;
	va_start(args, format);
	std::vsnprintf(line, sizeof(line), format, args);
	va_end(args);
	g_events.push_back(std::string("log: ") + line);
}

// --- the hang watchdog (xrEngine/coop/coop_hang_watchdog.cpp): a switch excuses the standing frame, with a session or not ---
int g_watchdog_excuses = 0;
namespace coop_hang_watchdog
{
void blocking_work() { ++g_watchdog_excuses; }
} // namespace coop_hang_watchdog

// --- the session's hold (xrGame/coop) ---
namespace coop
{
struct Session
{
	void seal_transport_hold() {}
	void hold_transport(u32 ms) { g_events.push_back("hold " + std::to_string(ms)); }
};
std::atomic<bool> g_crashed{false};

#include "window_switch_coop.inc"
} // namespace coop

// --- the game layer ---
class IGame_Persistent
{
public:
	virtual ~IGame_Persistent() = default;
	virtual void OnWindowSwitchBegin() {}
};
class CGamePersistent : public IGame_Persistent
{
public:
	void OnWindowSwitchBegin() override;
};
IGame_Persistent* g_pGamePersistent = nullptr;

#include "window_switch_game.inc"

// --- the device ---
bool g_dedicated_server = false;
u32 g_screenmode = 2; // exclusive fullscreen
enum
{
	rsAlwaysActive = 1
};
struct DeviceFlags
{
	u32 flags = 0;
	bool test(u32 f) const { return (flags & f) != 0; }
} psDeviceFlags2;
u32 app_inactive_time = 0;
u32 app_inactive_time_start = 0;
std::vector<int> g_loading_events;

int ShowCursor(BOOL) { return 0; }
struct Input
{
	void OnAppActivate() { g_events.push_back("input activate"); }
	void OnAppDeactivate() { g_events.push_back("input deactivate"); }
};
Input g_input;
Input* pInput = &g_input;

void rp_AppActivate(void*) {}
void rp_AppDeactivate(void*) {}

// A switch sequence: its first handler is the render's, which blocks for g_handler_ms.
struct Sequence
{
	const char* what;
	template <class Proc>
	void Process(Proc)
	{
		g_events.push_back(what);
		if (g_handler_ms)
			std::this_thread::sleep_for(std::chrono::milliseconds(g_handler_ms));
	}
};

class CRenderDevice
{
public:
	BOOL b_is_Active = FALSE;
	BOOL b_hide_cursor = FALSE;
	bool m_window_focused = false;
	Sequence seqAppActivate{"render activate"};
	Sequence seqAppDeactivate{"render deactivate"};
	struct Timer
	{
		u32 GetElapsed_ms() const { return 1000; }
	} TimerMM;
	void UpdateCursorClip(bool) {}
	void OnWM_Activate(WPARAM wParam, LPARAM lParam);
};
CRenderDevice Device;

struct
{
	float GetElapsed_sec() const { return g_freeze_elapsed_s; }
} FreezeTimer;
namespace xrLogger
{
void FlushLog() { g_events.push_back("flush"); }
} // namespace xrLogger
struct WatcherStopped
{
};
void Sleep(float) { throw WatcherStopped(); } // one look of the watcher per run

#include "window_switch_device.inc"
#include "window_switch_idle.inc"

namespace
{
// One look of the freeze watcher (its loop sleeps between looks: the stand-in ends it there).
void watcher_looks()
{
	try
	{
		mt_FreezeThread(nullptr);
	}
	catch (const WatcherStopped&)
	{
	}
}

void expect(const std::vector<std::string>& want)
{
	bool same = want.size() == g_events.size();
	for (size_t i = 0; same && i < want.size(); ++i)
		same = want[i] == g_events[i];
	if (same)
		return;
	std::string got;
	for (const std::string& e : g_events)
		got += "\n  " + e;
	std::string w;
	for (const std::string& e : want)
		w += "\n  " + e;
	check(false, "events:" + got + "\nwanted:" + w);
}

const std::string kHold = "hold " + std::to_string(coop::link_hold::kLoadHoldMs);

// A switch of a second or more: the hold, the handler, then one line with how long it took on the steady clock.
void expect_long_switch(const char* handler, const std::string& head)
{
	check(g_events.size() == 3, "three events");
	if (g_events.size() != 3)
		return expect({});
	check(g_events[0] == kHold && g_events[1] == handler, "the hold comes before the handler");
	const std::string& line = g_events[2];
	check(starts(line, "log: " + head + " "), "the line names the switch: " + line);
	unsigned ms = 0;
	unsigned long long from = 0, to = 0;
	const int n = std::sscanf(line.c_str() + 5 + head.size(), " %u ms (steady clock %llu to %llu ms)", &ms, &from, &to);
	check(n == 3 && ms >= g_handler_ms && ms < g_handler_ms + 1000 && to - from == ms, "the length on the steady clock: " + line);
}
} // namespace

int main(int argc, char** argv)
{
	const std::string s = argc > 1 ? argv[1] : "";
	CGamePersistent persistent;
	g_pGamePersistent = &persistent;
	coop::Session session;
	coop::g_world_hold.select(&session);

	if (s == "player-deactivates") // a player's game in exclusive fullscreen alt-tabs out
	{
		Device.b_is_Active = TRUE;
		Device.OnWM_Activate(WA_INACTIVE, 0);
		expect({kHold, "render deactivate"}); // a switch under a second: no line
		check(!Device.b_is_Active, "inactive");
		check(g_watchdog_excuses == 1, "the switch excuses the standing frame for the hang watchdog");
	}
	else if (s == "player-activates") // and comes back
	{
		Device.OnWM_Activate(WA_ACTIVE, 0);
		expect({kHold, "render activate"});
		check(Device.b_is_Active != FALSE, "active");
	}
	else if (s == "long-deactivate")
	{
		Device.b_is_Active = TRUE;
		g_handler_ms = 1100;
		Device.OnWM_Activate(WA_INACTIVE, 0);
		expect_long_switch("render deactivate", "* device: deactivating the window took");
	}
	else if (s == "long-activate")
	{
		g_handler_ms = 1100;
		Device.OnWM_Activate(WA_ACTIVE, 0);
		expect_long_switch("render activate", "* device: activating the window took");
	}
	else if (s == "minimized") // a click on the taskbar button of a minimized game: no switch yet
	{
		Device.OnWM_Activate(WPARAM(WA_ACTIVE) | (WPARAM(1) << 16), 0);
		expect({});
	}
	else if (s == "windowless-server") // a server's process: its window is never shown, it is active from Run() on
	{
		g_dedicated_server = true;
		Device.b_is_Active = TRUE;
		Device.OnWM_Activate(WA_INACTIVE, 0);
		Device.OnWM_Activate(WA_ACTIVE, 0);
		expect({});
		check(Device.b_is_Active != FALSE, "still active");
	}
	else if (s == "always-active-window") // g_always_active in a window: only the cursor changes, nothing blocks
	{
		psDeviceFlags2.flags = rsAlwaysActive;
		g_screenmode = 1;
		Device.b_hide_cursor = TRUE;
		Device.OnWM_Activate(WA_INACTIVE, 0);
		expect({"input deactivate"});
	}
	else if (s == "always-active-fullscreen") // exclusive fullscreen ignores g_always_active: the stock switch
	{
		psDeviceFlags2.flags = rsAlwaysActive;
		Device.b_is_Active = TRUE;
		Device.OnWM_Activate(WA_INACTIVE, 0);
		expect({kHold, "render deactivate"});
	}
	else if (s == "no-session") // single player: the switch runs as in stock, nothing is held
	{
		coop::g_world_hold.select(nullptr);
		Device.b_is_Active = TRUE;
		Device.OnWM_Activate(WA_INACTIVE, 0);
		expect({"render deactivate"});
		check(g_watchdog_excuses == 1, "a single player's switch excuses the standing frame too");
	}
	else if (s == "crashed") // a crashed game holds nothing
	{
		coop::g_crashed = true;
		Device.OnWM_Activate(WA_ACTIVE, 0);
		expect({"render activate"});
	}
	else if (s == "no-game-layer") // the window activates before the game layer exists
	{
		g_pGamePersistent = nullptr;
		Device.OnWM_Activate(WA_ACTIVE, 0);
		expect({"render activate"});
	}
	else if (s == "same-state") // a message that changes nothing
	{
		Device.b_is_Active = TRUE;
		Device.OnWM_Activate(WA_ACTIVE, 0);
		expect({});
	}
	else if (s == "freeze-told") // no pass of the main loop for 6 s: one line, then the stock flush writes it out
	{
		run_idle_hook();
		g_coop_frames.began(coop::device::steady_ms() - 6000);
		g_freeze_elapsed_s = 6.f;
		watcher_looks();
		check(g_events.size() == 2 && starts(g_events[0], "log: ! device: no frame has run for 6") && g_events[1] == "flush",
			"the line, then the flush");
		watcher_looks();
		check(g_events.size() == 3 && g_events[2] == "flush", "told once, the stock flush again");
		g_events.clear();
		run_idle_hook(); // the main thread is back
		check(g_events.size() == 1 && starts(g_events[0], "log: * device: frames run again after 6"), "the end of it, once");
		run_idle_hook();
		check(g_events.size() == 1, "the frames after it are silent");
	}
	else if (s == "freeze-under") // 1 s without a pass: nothing
	{
		run_idle_hook();
		g_coop_frames.began(coop::device::steady_ms() - 1000);
		g_freeze_elapsed_s = 1.f;
		watcher_looks();
		run_idle_hook();
		expect({});
	}
	else if (s == "freeze-load") // a load stage of 10 s: the stock limit of a load is 25 s
	{
		g_loading_events.push_back(1);
		g_coop_frames.began(coop::device::steady_ms() - 10000);
		g_freeze_elapsed_s = 10.f;
		watcher_looks();
		run_idle_hook();
		expect({});
	}
	else
	{
		std::printf("unknown scenario '%s'\n", s.c_str());
		return 2;
	}
	if (g_failures)
		std::printf("%s: %d failure(s)\n", s.c_str(), g_failures);
	return g_failures ? 1 : 0;
}
