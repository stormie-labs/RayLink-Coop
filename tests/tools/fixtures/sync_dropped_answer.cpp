// coop.sync's queue of Lua calls (engine/src/xrGame/coop/coop_sync_api.cpp: queue_call, deliver_calls, deliver_answer,
// forget_lua, cut out by tests/tools/test_sync_dropped_answer.py) over stubs: a request's callback is a reference kept in the
// Lua state, and it is let go once whatever happens to its answer, delivered or dropped by the full queue.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <map>
#include <string>
#include <vector>

using u8 = unsigned char;
using u16 = unsigned short;
using u32 = unsigned int;
using u64 = unsigned long long;
using PeerId = u32;
constexpr PeerId kHostPeer = 0;
#define LUA_NOREF (-2)

struct lua_State;
inline void lua_pushboolean(lua_State*, int) {}
namespace sn { struct Change {}; }
struct Value {};
inline void push_value(lua_State*, const Value&) {}
inline void Msg(const char*, ...) {}
namespace lua_errors { inline bool line_allowed(u64, u64) { return false; } }

std::vector<int> g_released; // what unref let go, in order
bool g_in_queue = false; // queue_call is running (it may run on the ALife thread: no Lua there)
int g_released_in_queue = 0;
void unref(int ref)
{
	g_released.push_back(ref);
	if (g_in_queue)
		++g_released_in_queue;
}
template <class Push, class Read>
bool pcall_ref(int, const char*, const char*, Push, int, Read, std::string* = nullptr) { return true; }
struct Manager
{
	bool connected = true;
	bool active() const { return connected; }
};
Manager& mgr() { static Manager manager; return manager; }
bool g_pump_on = false;
int g_pump;
constexpr int REG_PRIORITY_LOW = 0;
struct FrameCallbacks { void Add(int*, int) {} void Remove(int*) {} };
struct { FrameCallbacks seqFrame; } Device;

struct Stats
{
	u64 calls = 0, calls_dropped = 0, calls_stale = 0;
} g_stats;
constexpr u64 kLogBurst = 10;

// SLICE_TYPES

struct HostCall { Waiting fn; };
struct Limits { void clear() {} } g_limits;
std::vector<int> g_watches;
std::map<std::string, int> g_handlers;
std::map<std::string, std::vector<int>> g_effects;
std::deque<HostCall> g_host_calls;
u32 g_lua_gen = 0;

// SLICE_GLOBALS

void deliver_change(const sn::Change&) {}
void deliver_effect(const Call&) {}

// SLICE_FUNCTIONS

int g_fails = 0;
void expect(bool ok, const char* what)
{
	std::printf("  %s %s\n", ok ? "ok  " : "FAIL", what);
	if (!ok)
		++g_fails;
}

Call answer(int ref, u32 gen)
{
	Call c;
	c.kind = Call::Answer;
	c.fn.ref = ref;
	c.fn.gen = gen;
	return c;
}
Call changed()
{
	Call c;
	c.kind = Call::Changed;
	return c;
}
void queue(Call&& c)
{
	g_in_queue = true;
	queue_call(std::move(c));
	g_in_queue = false;
}
void deliver_all()
{
	for (int frames = 0; frames < 1000 && !g_calls.empty(); ++frames)
		deliver_calls();
}
int released(int ref)
{
	int n = 0;
	for (int r : g_released)
		n += r == ref;
	return n;
}

int main(int argc, char** argv)
{
	const char* mode = argc > 1 ? argv[1] : "";
	g_lua_gen = 1;
	const int full = int(kMaxCalls);
	if (!std::strcmp(mode, "answer-pushes-answer-out"))
	{
		for (int ref = 1; ref <= full; ++ref)
			queue(answer(ref, g_lua_gen));
		queue(answer(full + 1, g_lua_gen)); // the queue is full: the oldest answer goes
		expect(g_released.empty(), "nothing is let go inside queue_call (it may run off the main thread)");
		deliver_all();
		expect(released(1) == 1, "the dropped answer's callback is let go once");
		bool each_once = true;
		for (int ref = 2; ref <= full + 1; ++ref)
			each_once = each_once && released(ref) == 1;
		expect(each_once, "every delivered answer's callback is let go once");
		expect(g_released_in_queue == 0, "no reference is let go from queue_call");
	}
	else if (!std::strcmp(mode, "change-pushes-answer-out"))
	{
		queue(answer(7, g_lua_gen));
		for (int i = 1; i < full; ++i)
			queue(changed());
		queue(changed()); // an entity's scope went (on_entity_destroyed, the ALife thread): the waiting answer goes
		expect(g_released.empty(), "nothing is let go inside queue_call");
		deliver_all();
		expect(released(7) == 1, "the dropped answer's callback is let go at the next delivery");
	}
	else if (!std::strcmp(mode, "disconnected-before-delivery"))
	{
		queue(answer(7, g_lua_gen));
		for (int i = 0; i < full; ++i)
			queue(changed());
		mgr().connected = false;
		forget_world_calls();
		pump_sync();
		expect(g_calls.empty() && g_pump_on, "standalone frame pump stays on for the last dropped reference");
		if (g_pump_on)
			deliver_calls();
		pump_sync();
		expect(released(7) == 1 && !g_pump_on, "the standalone pump releases the reference and stops");
	}
	else if (!std::strcmp(mode, "dropped-then-new-state"))
	{
		queue(answer(7, g_lua_gen));
		for (int i = 0; i < full; ++i)
			queue(changed());
		forget_lua(); // a new Lua state: the old one's references died with it
		deliver_all();
		expect(released(7) == 0, "a reference of a closed Lua state is never let go in the new one");
	}
	else if (!std::strcmp(mode, "dropped-without-callback"))
	{
		queue(answer(LUA_NOREF, g_lua_gen));
		for (int i = 0; i < full; ++i)
			queue(changed());
		deliver_all();
		expect(released(LUA_NOREF) == 0, "an answer without a callback lets nothing go");
	}
	else
	{
		std::printf("unknown mode '%s'\n", mode);
		return 2;
	}
	return g_fails ? 1 : 0;
}
