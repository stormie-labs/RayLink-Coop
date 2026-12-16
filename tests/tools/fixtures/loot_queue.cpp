#include "coop_id_lease.h"
#include <algorithm>
#include <cstdio>
#include <deque>
#include <map>
#include <optional>
#include <string>
#include <vector>

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
constexpr u16 kActor = 0, kNoId = 65535, box = 5000;
constexpr u8 kMoveLocal = 1;
enum class Act { Move, Spawn, Destroy };
struct Action
{
	Act kind = Act::Move;
	std::optional<u32> item_world = 1;
	u16 item = 0, from = box, to = kActor;
	u8 flags = 0;
	u32 hold = 0;
	void* removal_entity = nullptr;
};
struct Inflight { bool purchase, gone; u16 item; };
std::map<u32, Inflight> g_inflight;
int g_out_lock;
struct xrCriticalSectionGuard { explicit xrCriticalSectionGuard(int) {} };
std::vector<Action> g_outbox;
std::deque<Action> g_spawn_backlog;
namespace money { void client_release(u32) {} }
struct { size_t size() { return 0; } } g_specs;
struct { void hold(u16, Action&&) {} } g_held;
struct { int held = 0, paced = 0; } g_lc;
u16 held_by_locked(const Action&) { return kNoId; }
bool is_removal(Act kind) { return kind == Act::Destroy; }
struct
{
	void discard_gone(int) {}
	bool ready(u16, void*, u64) { return true; }
	bool pending(u16, void*) { return false; }
} g_removals;
coop::lease::SpawnPacer g_spawn_pacer;
coop::lease::DestroyPacer g_destroy_pacer;
coop::lease::MovePacer g_move_pacer;

template <typename T> using xr_vector = std::vector<T>;
#define PROF_EVENT(name) ((void)0)
u32 g_pool_world = 1;
namespace join
{
u32 world_generation() { return g_pool_world; }
}
struct Clock
{
	u64 now = 0;
	u64 now_ms() const { return now; }
} clock_state;
Clock& mgr() { return clock_state; }
bool is_live_mirror() { return true; }
constexpr u32 kChildSpawnHoldMs = 3000;
std::map<u16, u64> g_child_spawns;
namespace world { constexpr int server_entity = 0; }
std::vector<u16> sent;
void send_action(const Action& a) { sent.push_back(a.item); }
#include "pace.inc"
#include "destroy.inc"

void flush(u64 now, u32 world = 1)
{
	clock_state.now = now;
	g_pool_world = world;
	client_flush();
}

int main(int argc, char** argv)
{
	if (argc != 2) return 9;
	const std::string mode(argv[1]);
	const bool second = mode == "second";
	if (mode == "mixed")
	{
		for (u16 i = 1; i <= 25; ++i)
		{
			Action a;
			a.item = i + 900;
			a.from = kActor;
			a.to = kNoId;
			g_outbox.push_back(a);
		}
		flush(0);
		if (sent.size() != 25) return 10;
	}
	const size_t previous = sent.size();
	for (u16 i = 1; i <= 120; ++i)
	{
		Action a;
		a.item = i;
		g_outbox.push_back(a);
	}
	flush(0);
	std::printf("first frame %zu sent %zu waiting\n", sent.size(), g_outbox.size());
	if (mode == "bulk" && (sent.empty() || sent.size() > 60 || sent.size() + g_outbox.size() != 120)) return 1;
	if (mode == "mixed" && sent.size() != 30) return 2;
	const size_t first = sent.size();
	if (mode == "burst")
	{
		if (first != 30) return 11;
		flush(39);
		if (sent.size() != first) return 12;
		flush(40);
		if (sent.size() != first + 1) return 13;
		flush(10000);
		return sent.size() == first + 31 ? 0 : 14;
	}
	if (mode == "reuse")
	{
		client_object_destroyed(100);
		Action newer;
		newer.item = 100;
		newer.from = box + 1;
		g_outbox.push_back(newer);
		client_object_destroyed(box);
		flush(100);
		return sent.size() == first + 1 && sent.back() == 100 && g_outbox.empty() ? 0 : 15;
	}
	if (mode == "loose" || mode == "applied")
	{
		Action loose;
		if (mode == "loose") loose.from = kNoId;
		else loose.flags = kMoveLocal;
		loose.item = 333;
		g_outbox.push_back(loose);
		flush(0);
		return sent.size() == first + 1 && sent.back() == 333 ? 0 : 16;
	}
	if (mode == "source") client_object_destroyed(box);
	if (mode == "item") client_object_destroyed(100);
	if (mode == "local")
	{
		Action a;
		a.item = 200;
		a.flags = kMoveLocal;
		a.from = kActor;
		a.to = kNoId;
		g_outbox.push_back(a);
		flush(0);
		if (sent.back() != 200) return 3;
		sent.pop_back();
	}
	if (second)
		for (u16 i = 121; i <= 240; ++i)
		{
			Action a;
			a.item = i;
			g_outbox.push_back(a);
		}
	for (u64 now = 0; now <= 12000; now += 20)
	{
		flush(now, mode == "world" ? 2 : 1);
		if (sent.size() > 60 + now * 30 / 1000) return 4;
	}
	if (!g_outbox.empty()) return 5;
	if (mode == "world" || mode == "source") return sent.size() == first ? 0 : 6;
	size_t pos = previous;
	for (u16 i = 1; i <= (second ? 240 : 120); ++i)
	{
		if (i == 100 && mode == "item") continue;
		if (pos == sent.size() || sent[pos++] != i) return 7;
	}
	return pos == sent.size() ? 0 : 8;
}
