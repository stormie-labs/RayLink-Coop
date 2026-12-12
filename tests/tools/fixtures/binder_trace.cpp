// Executes the engine's own binder router (binder_decision and binder_action, xrGame/coop/coop_router.cpp) and the frame probe's
// lifecycle (frame_measurements::Begin / End, dx12::trace::BeginFrame / EndFrame and the Capture of FrameTrace.h), cut out by
// tests/tools/test_binder_trace.py, over the real headers xrGame/coop/coop_binder_trace.h, xrEngine/frame_binder_trace.h and
// xrCoop/coop_binder_trace_rules.h.
//
// The router's own state (the rule table, g_lock, the binder slots, the session) are stand-ins that count what they are asked;
// the probe keeps four rows and drains two frames, its main CSV is the list of (frame, start) of the rows it saved. The binder
// counts are written into the working folder, read back and compared with that list. One scenario per run:
// binder_trace.exe <scenario>.
#define NOMINMAX
#include <windows.h>

#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <functional>
#include <sstream>
#include <string>
#include <vector>

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using string_path = char[520];

namespace
{
int g_failures = 0;
void check(bool ok, const char* what)
{
	if (!ok)
	{
		std::fprintf(stderr, "FAIL: %s\n", what);
		++g_failures;
	}
}
} // namespace

// --- the engine around the counts ---

std::vector<std::string> g_log;
void Msg(const char* format, ...)
{
	char line[1024];
	va_list args;
	va_start(args, format);
	std::vsnprintf(line, sizeof line, format, args);
	va_end(args);
	g_log.push_back(line);
}

template <size_t N> int xr_sprintf(char (&out)[N], const char* format, ...)
{
	va_list args;
	va_start(args, format);
	const int n = std::vsnprintf(out, N, format, args);
	va_end(args);
	return n;
}

std::string g_logs = "."; // $logs$
struct Filesystem
{
	const char* update_path(string_path& out, const char* alias, const char* name)
	{
		check(std::strcmp(alias, "$logs$") == 0, "the counts go to $logs$");
		std::snprintf(out, sizeof out, "%s\\%s", g_logs.c_str(), name);
		return out;
	}
} FS;

struct xrCriticalSection
{
	int enters = 0;
	void Enter() { ++enters; }
	void Leave() {}
};
struct xrCriticalSectionGuard
{
	xrCriticalSection& cs;
	explicit xrCriticalSectionGuard(xrCriticalSection& c) : cs(c) { cs.Enter(); }
	~xrCriticalSectionGuard() { cs.Leave(); }
};

#include "xrGame/coop/coop_binder_trace.h"

// Both large arrays must exist before the first timestamp. The probe's four test rows are small.
unsigned large_arrays, expected_arrays;
void* operator new[](size_t bytes, const std::nothrow_t&) noexcept
{
	if (bytes >= coop::binder_trace::kFrames * sizeof(uint64_t))
		++large_arrays;
	return ::operator new[](bytes);
}

// --- the frame probe ---

namespace dx12::native
{
struct PassTimings
{
};
} // namespace dx12::native

namespace dx12::trace
{
UINT64 g_clock = 5000;
inline UINT64 Now()
{
	check(large_arrays == expected_arrays, "both arrays must be ready before the first measured tick");
	return g_clock += 7;
}
struct Row
{
	UINT64 ticket{}, start{}, end{};
	DWORD frame{}, thread{};
	native::PassTimings gpu;
};
#include "capture.inc"
constexpr unsigned kRows = 4;
Capture<kRows, 2> capture;

struct Saved
{
	DWORD frame;
	UINT64 start;
};
std::vector<std::vector<Saved>> g_saved; // the main CSV of every capture: (frame, start) of each row
inline void Save()
{
	std::vector<Saved> rows;
	for (unsigned i = 0; i < kRows; ++i)
		rows.push_back({capture.Rows()[i].frame, capture.Rows()[i].start});
	g_saved.push_back(rows);
}
#include "probe_frame.inc"

struct Series
{
	template <class Ready> void Begin(Ready) {}
} series;
} // namespace dx12::trace

namespace dx12::compare
{
bool Busy() { return false; }
void BeginComparison(bool) {}
void EndComparison() {}
} // namespace dx12::compare

namespace frame_measurements
{
#include "measurements.inc"
}

// --- the router ---

namespace coop
{
namespace router
{
#include "binder_method.inc"

struct BinderSlot
{
	routes::BinderAction action[routes::kBinderMethodCount] = {};
	u64 skipped[routes::kBinderMethodCount] = {};
};
bool g_mirror = false; // a player's machine in a session
int g_overrides = 0;   // load_overrides
int g_slot_asks = 0;   // binder_slot
BinderSlot g_slot;
xrCriticalSection g_lock;
bool is_mirror() { return g_mirror; }
void load_overrides() { ++g_overrides; }
BinderSlot& binder_slot(const char*) { ++g_slot_asks; return g_slot; }

binder_trace::Probe g_binder_trace;
thread_local binder_trace::ThreadLane t_binder_lane;

#include "router.inc"
} // namespace router
} // namespace coop

namespace
{
using coop::routes::BinderAction;
using coop::router::BinderMethod;
namespace router = coop::router;

// One frame of the device: the probe's Begin, the frame's work, the probe's End.
void frame(DWORD number, const std::function<void()>& work = [] {})
{
	frame_measurements::Begin([] { return true; });
	work();
	frame_measurements::End(number);
}

void request_capture()
{
	check(dx12::trace::capture.Request(), "a capture is requested");
	expected_arrays += 2;
}

DWORD g_frame = 1;
// A whole capture: the probe's rows, then the drain until it saves.
void capture(const std::function<void()>& work = [] {})
{
	request_capture();
	const size_t saved = dx12::trace::g_saved.size();
	for (int i = 0; i < 20 && dx12::trace::g_saved.size() == saved; ++i)
		frame(g_frame++, work);
	check(dx12::trace::g_saved.size() == saved + 1, "the probe saved its capture");
}

std::vector<std::string> fields_of(const std::string& line)
{
	std::vector<std::string> out(1);
	bool quoted = false;
	for (size_t i = 0; i < line.size(); ++i)
	{
		const char c = line[i];
		if (quoted && c == '"' && i + 1 < line.size() && line[i + 1] == '"')
			out.back() += line[++i];
		else if (c == '"')
			quoted = !quoted;
		else if (c == ',' && !quoted)
			out.emplace_back();
		else
			out.back() += c;
	}
	return out;
}

enum Column : size_t
{
	CaptureStart,
	Frame,
	FrameStart,
	Id,
	Binding,
	Attempts,
	Run,
	HostOnly,
	Overflow,
	Main
};

struct Counts
{
	bool found = false;
	std::string header;
	std::vector<std::vector<std::string>> rows;
	std::vector<std::vector<std::string>> of(const std::string& id) const
	{
		std::vector<std::vector<std::string>> out;
		for (const auto& r : rows)
			if (r[Id] == id)
				out.push_back(r);
		return out;
	}
};

// The binder counts of the last saved capture, read from the file named after it.
Counts last_counts()
{
	Counts c;
	char name[128];
	std::snprintf(name, sizeof name, "%s\\binder_counts_%lu_%llu.csv", g_logs.c_str(), GetCurrentProcessId(),
		(unsigned long long)dx12::trace::g_saved.back().at(0).start);
	std::ifstream in(name, std::ios::binary);
	if (!in)
		return c;
	c.found = true;
	std::getline(in, c.header);
	for (std::string line; std::getline(in, line);)
		c.rows.push_back(fields_of(line));
	return c;
}

u64 num(const std::vector<std::string>& row, Column c) { return std::stoull(row.at(c)); }

// The frame totals: one row per saved probe row, with its frame and start.
void check_frames_match_the_probe(const Counts& c)
{
	const auto& saved = dx12::trace::g_saved.back();
	const auto totals = c.of("-1");
	check(totals.size() == saved.size(), "one total row per probe row");
	for (size_t i = 0; i < totals.size() && i < saved.size(); ++i)
	{
		check(num(totals[i], Frame) == saved[i].frame, "the frame of the probe row");
		check(num(totals[i], FrameStart) == saved[i].start, "the start of the probe row");
		check(num(totals[i], CaptureStart) == saved[0].start, "the start of the capture's first row");
		check(num(totals[i], Attempts) == num(totals[i], Run) + num(totals[i], HostOnly), "attempts = run + host_only");
	}
}

// --- the router's scenarios: the same decision and the same router state with the counts off and on ---

struct RouterState
{
	int overrides, slot_asks, lock_enters;
	u64 skipped[coop::routes::kBinderMethodCount];
};
RouterState router_state()
{
	RouterState s{router::g_overrides, router::g_slot_asks, router::g_lock.enters, {}};
	std::memcpy(s.skipped, router::g_slot.skipped, sizeof s.skipped);
	return s;
}
bool same_change(const RouterState& a0, const RouterState& a1, const RouterState& b0, const RouterState& b1)
{
	bool same = a1.overrides - a0.overrides == b1.overrides - b0.overrides && a1.slot_asks - a0.slot_asks == b1.slot_asks - b0.slot_asks &&
		a1.lock_enters - a0.lock_enters == b1.lock_enters - b0.lock_enters;
	for (size_t i = 0; i < coop::routes::kBinderMethodCount; ++i)
		same = same && a1.skipped[i] - a0.skipped[i] == b1.skipped[i] - b0.skipped[i];
	return same;
}

int g_calls = 0; // binder calls made by the frames of the last one_call_each_frame, the drain included

// One binder call outside the probe and the same call in every frame of a capture (its rows and its drain): the router answers
// and changes the same. Returns the counts of the capture.
Counts one_call_each_frame(const char* binding, BinderMethod method, BinderAction expected)
{
	const RouterState off0 = router_state();
	check(router::binder_action(binding, method) == expected, "the decision without the probe");
	const RouterState off1 = router_state();
	check(!router::g_binder_trace.on(), "no count outside the probe");
	bool same = true;
	g_calls = 0;
	capture([&] {
		check(router::g_binder_trace.on() == (dx12::trace::capture.Current() != nullptr), "counted only in a probe row");
		const RouterState on0 = router_state();
		same = same && router::binder_action(binding, method) == expected;
		same = same && same_change(off0, off1, on0, router_state());
		++g_calls;
	});
	check(g_calls > int(dx12::trace::kRows), "the drain's frames ask the router too");
	check(same, "the same decision and router state while counted");
	const Counts c = last_counts();
	check(c.found, "the counts file of the capture");
	check_frames_match_the_probe(c);
	return c;
}

void expect_rows(const Counts& c, const char* id, const char* binding, u64 run, u64 host_only)
{
	const auto rows = c.of(id);
	check(rows.size() == dx12::trace::kRows, "the binding's row in every frame");
	for (const auto& r : rows)
	{
		check(r[Binding] == binding, "the binding's name");
		check(num(r, Attempts) == run + host_only && num(r, Run) == run && num(r, HostOnly) == host_only, "the binding's counts");
		check(num(r, Main) == run + host_only, "asked on the frame's own thread");
	}
	for (const auto& r : c.of("-1"))
		check(num(r, Attempts) == run + host_only && num(r, Overflow) == 0, "the frame's total");
}

void host_known()
{
	router::g_mirror = false;
	const Counts c = one_call_each_frame("bind_camp.bind", BinderMethod::Update, BinderAction::Run);
	expect_rows(c, "1", "bind_camp.bind", 1, 0);
	check(router::g_overrides == 0 && router::g_slot_asks == 0 && router::g_lock.enters == 0,
		"the host asks no rule, no slot and no router lock");
}

void host_empty()
{
	router::g_mirror = false;
	const Counts c = one_call_each_frame("", BinderMethod::Update, BinderAction::Run);
	expect_rows(c, "0", "", 1, 0);
	check(router::g_overrides == 0 && router::g_lock.enters == 0, "an empty binding asks nothing");
}

void client_run()
{
	router::g_mirror = true;
	const Counts c = one_call_each_frame("bind_stalker.bind", BinderMethod::Update, BinderAction::Run);
	expect_rows(c, "1", "bind_stalker.bind", 1, 0);
	check(router::g_overrides == 1 + g_calls, "one rule read per decision");
	check(router::g_slot.skipped[size_t(BinderMethod::Update)] == 0, "a Run is no skip");
}

void client_host_only()
{
	router::g_mirror = true;
	router::g_slot.action[size_t(BinderMethod::Update)] = BinderAction::HostOnly;
	const Counts c = one_call_each_frame("bind_camp.bind", BinderMethod::Update, BinderAction::HostOnly);
	expect_rows(c, "1", "bind_camp.bind", 0, 1);
	check(router::g_slot.skipped[size_t(BinderMethod::Update)] == u64(1 + g_calls), "one skip per decision");
}

void map_server()
{
	router::g_mirror = false; // a map server runs its maps' binders as the host does
	router::g_slot.action[size_t(BinderMethod::Update)] = BinderAction::HostOnly;
	const Counts c = one_call_each_frame("bind_smart_terrain.bind", BinderMethod::Update, BinderAction::Run);
	expect_rows(c, "1", "bind_smart_terrain.bind", 1, 0);
	check(router::g_overrides == 0 && router::g_lock.enters == 0, "a map server asks no rule");
}

void other_method()
{
	router::g_mirror = true;
	router::g_slot.action[size_t(BinderMethod::Save)] = BinderAction::HostOnly;
	u64 save_skips = 0;
	for (const BinderMethod m : {BinderMethod::Reinit, BinderMethod::Reload, BinderMethod::NetSpawn, BinderMethod::NetDestroy,
			 BinderMethod::Save, BinderMethod::Load, BinderMethod::NetSaveRelevant})
	{
		const Counts c = one_call_each_frame("bind_camp.bind", m, m == BinderMethod::Save ? BinderAction::HostOnly : BinderAction::Run);
		check(c.rows.size() == dx12::trace::kRows, "only the frames' totals");
		for (const auto& r : c.of("-1"))
			check(num(r, Attempts) == 0, "no update counted");
		if (m == BinderMethod::Save)
			save_skips = u64(1 + g_calls);
	}
	check(router::g_slot.skipped[size_t(BinderMethod::Save)] == save_skips, "the router still counts its skips");
}

void off()
{
	router::g_mirror = true;
	for (int i = 0; i < 6; ++i)
		frame(g_frame++, [] {
			check(!router::g_binder_trace.on(), "no probe, no count");
			check(router::binder_action("bind_camp.bind", BinderMethod::Update) == BinderAction::Run, "the decision");
		});
	check(router::g_overrides == 6, "every decision");
	check(dx12::trace::g_saved.empty(), "no capture");
	WIN32_FIND_DATAA found;
	const HANDLE h = FindFirstFileA("binder_counts_*.csv", &found);
	check(h == INVALID_HANDLE_VALUE, "no counts file");
	if (h != INVALID_HANDLE_VALUE)
		FindClose(h);
}

// --- the lifecycle ---

// Sparse frame numbers, a frame with no update, the drain that follows the rows.
void lifecycle_sparse()
{
	router::g_mirror = false;
	const DWORD numbers[] = {100, 103, 110, 111, 112, 113, 114};
	const int updates[] = {2, 0, 5, 1, 3, 3, 3};
	request_capture();
	for (size_t i = 0; i < 7 && dx12::trace::g_saved.empty(); ++i)
		frame(numbers[i], [&] {
			for (int k = 0; k < updates[i]; ++k)
				router::binder_action("bind_stalker.bind", BinderMethod::Update);
			check(router::g_binder_trace.on() == (i < dx12::trace::kRows), "counted only while the probe has a row");
		});
	check(dx12::trace::g_saved.size() == 1, "the probe saved after its drain");
	const Counts c = last_counts();
	check(c.found, "the counts file");
	check(c.header == "capture_start_qpc,frame,frame_start_qpc,binding_id,binding,update_attempts,update_run,"
		"update_host_only,overflow,update_attempts_main", "the header");
	check_frames_match_the_probe(c);
	const auto totals = c.of("-1");
	for (size_t i = 0; i < totals.size(); ++i)
		check(num(totals[i], Attempts) == u64(updates[i]), "the frame's updates");
	check(c.of("1").size() == 3, "no binding row in the frame with no update");
	check(c.rows.size() == 7, "four totals and three binding rows; nothing of the drain");
	check(!router::g_binder_trace.on(), "off after the capture");
	check(!g_log.empty() && g_log.back().find("every update in its binding row") != std::string::npos, "the save line says no loss");
}

// Bindings past the table lose their rows, not their counts: the save line says how many updates and from which frame.
void lifecycle_overflow()
{
	router::g_mirror = false;
	const DWORD numbers[] = {200, 204, 207, 209, 210, 211};
	request_capture();
	for (size_t i = 0; i < 6 && dx12::trace::g_saved.empty(); ++i)
		frame(numbers[i], [&] {
			const int bindings = numbers[i] == 204 || numbers[i] == 209 ? coop::binder_trace::kMaxBindings + 1 : 1;
			for (int k = 0; k < bindings; ++k)
				router::binder_action(("bind_" + std::to_string(k) + ".bind").c_str(), BinderMethod::Update);
		});
	check(dx12::trace::g_saved.size() == 1, "the probe saved after its drain");
	const Counts c = last_counts();
	u64 overflow = 0;
	for (const auto& r : c.of("-1"))
		overflow += num(r, Overflow);
	check(overflow == 2, "one update past the table in two frames");
	check(!g_log.empty() && g_log.back().find("2 update(s) without their binding row, the first in frame 204") != std::string::npos,
		"the save line names the lost rows and their first frame");
}

// Two captures: each its own file, ids and rows.
void lifecycle_repeat()
{
	router::g_mirror = false;
	capture([] { router::binder_action("bind_camp.bind", BinderMethod::Update); });
	const Counts first = last_counts();
	capture([] { router::binder_action("bind_heli.bind", BinderMethod::Update); });
	const Counts second = last_counts();
	check(first.found && second.found, "a file per capture");
	check(dx12::trace::g_saved[0][0].start != dx12::trace::g_saved[1][0].start, "two capture starts");
	check_frames_match_the_probe(second);
	check(second.of("1").size() == dx12::trace::kRows && second.of("1")[0][Binding] == "bind_heli.bind", "new ids");
	check(second.of("2").empty(), "nothing of the first capture");
	check(first.of("1").size() == dx12::trace::kRows && first.of("1")[0][Binding] == "bind_camp.bind", "the first file stays");
}

// A long series (r4_frame_series) has no probe row: nothing is counted or written.
void lifecycle_series()
{
	router::g_mirror = false;
	check(dx12::trace::capture.Request(true), "a series is requested");
	for (int i = 0; i < 10; ++i)
		frame(g_frame++, [] {
			check(!router::g_binder_trace.on(), "no count in a series");
			router::binder_action("bind_camp.bind", BinderMethod::Update);
		});
	check(dx12::trace::g_saved.empty(), "no probe capture");
	WIN32_FIND_DATAA found;
	const HANDLE h = FindFirstFileA("binder_counts_*.csv", &found);
	check(h == INVALID_HANDLE_VALUE, "no counts file");
	if (h != INVALID_HANDLE_VALUE)
		FindClose(h);
}

// The file cannot be opened: one line in the log, the game goes on, the next capture is written.
void lifecycle_open_fails()
{
	router::g_mirror = false;
	g_logs = ".\\no_such_folder";
	capture([] { router::binder_action("bind_camp.bind", BinderMethod::Update); });
	size_t errors = 0;
	for (const std::string& line : g_log)
		errors += line.rfind("! [binder-counts]", 0) == 0;
	check(errors == 1, "one log line for the failed file");
	g_logs = ".";
	capture([] { router::binder_action("bind_camp.bind", BinderMethod::Update); });
	check(last_counts().found, "the next capture is written");
}
} // namespace

int main(int argc, char** argv)
{
	frame_binder_trace::listener.store(&router::g_binder_trace);
	const std::string scenario = argc > 1 ? argv[1] : "";
	const struct
	{
		const char* name;
		void (*run)();
	} scenarios[] = {
		{"host-known", host_known},
		{"host-empty", host_empty},
		{"client-run", client_run},
		{"client-host-only", client_host_only},
		{"map-server", map_server},
		{"other-method", other_method},
		{"off", off},
		{"lifecycle-sparse", lifecycle_sparse},
		{"lifecycle-repeat", lifecycle_repeat},
		{"lifecycle-series", lifecycle_series},
		{"lifecycle-open-fails", lifecycle_open_fails},
		{"lifecycle-overflow", lifecycle_overflow},
	};
	for (const auto& s : scenarios)
		if (scenario == s.name)
		{
			s.run();
			if (g_failures)
				return 1;
			std::printf("ok %s\n", s.name);
			return 0;
		}
	std::fprintf(stderr, "unknown scenario %s\n", scenario.c_str());
	return 2;
}
