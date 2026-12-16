// Run the real regular step (CLevel::script_gc), the real parallel step (CLevel::LuaGC) and the real parallel loop of the
// engine's GC task through the frame probe's shared measurer, with a scripted lua_gc, clock and cycle counter.
// The file builds twice: GC_LEVEL_UNIT as xrGame does, without the renderer define, and GC_ENGINE_UNIT as xrEngine.
#include <windows.h>
#include <atomic>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

// Every clock and counter read of the measurer is counted; time moves only when a scripted call or neighbour runs.
extern unsigned long long fakeNow, fakeCycles, clockReads, cycleReads;
extern unsigned long long cycleFailAt; // the cycle read, counted from one, that fails; 0 for none
BOOL fakeQpc(LARGE_INTEGER* out);
BOOL fakeThreadCycles(HANDLE thread, PULONG64 out);
#define QueryPerformanceCounter fakeQpc
#define QueryThreadCycleTime fakeThreadCycles
#include "frame_gc_trace.h"
#undef QueryPerformanceCounter
#undef QueryThreadCycleTime

struct TestDevice
{
	std::atomic<bool> isRendering{false};
	int LuaGCCount = 0;
	bool LuaGCDone = false;
	int (*LuaGC)() = nullptr;
};
extern TestDevice Device;
extern BOOL psLua_ParallelGC;

// The scripted collector: the result, QPC ticks and thread cycles of each step call, and the call during which rendering ends.
struct GcScript
{
	int results[64]{};
	unsigned long long ticks[64]{};
	unsigned long long cycles[64]{};
	int renderEndsIn = 0;
};
extern GcScript gcScript;
extern int stepCalls, heapReads, neighbourCalls;
extern int stepBudgets[64];
extern DWORD stepThreads[64];

#ifdef GC_LEVEL_UNIT
#undef RAYLINK_DX12
enum { LUA_GCCOUNT = 3, LUA_GCCOUNTB = 4, LUA_GCSTEP = 5 };
struct lua_State {};
#define PROF_EVENT(name)

// mt_ph_commander work shares script_gc with the regular step but is not part of it: it moves the clock by 1000 ticks.
struct Neighbour
{
	void update()
	{
		++neighbourCalls;
		fakeNow += 1000;
	}
};
using CPHCommander = Neighbour;
namespace ScriptEngine { enum EScriptProcessors { eScriptProcessorLevel }; }
struct ScriptEngineStub
{
	lua_State state;
	Neighbour processor;
	lua_State* lua() { return &state; }
	Neighbour* script_process(ScriptEngine::EScriptProcessors) { return &processor; }
};
struct AiStub
{
	ScriptEngineStub engine;
	ScriptEngineStub& script_engine() { return engine; }
};
AiStub& ai()
{
	static AiStub stub;
	return stub;
}

int lua_gc(lua_State*, int what, int data)
{
	if (what == LUA_GCCOUNT || what == LUA_GCCOUNTB)
	{
		++heapReads;
		return what == LUA_GCCOUNT ? 120 : 576;
	}
	assert(what == LUA_GCSTEP);
	const int n = stepCalls++;
	stepBudgets[n] = data;
	stepThreads[n] = GetCurrentThreadId();
	fakeNow += gcScript.ticks[n] ? gcScript.ticks[n] : 10;
	fakeCycles += gcScript.cycles[n] ? gcScript.cycles[n] : 7;
	// Rendering ends while this call runs: the call itself goes on to its end.
	if (gcScript.renderEndsIn == n + 1)
		Device.isRendering = false;
	return gcScript.results[n];
}

BOOL mt_ph_commander = FALSE;
class CLevel
{
public:
	CPHCommander* m_ph_commander = nullptr;
	CPHCommander* m_ph_commander_scripts = nullptr;
	void script_gc();
	static int LuaGC();
};

// LEVEL_STEPS

#include "coop/coop_lua_heap_trace.inl"

// SCRIPT_GC

// PARALLEL_STEP

void level_script_gc(bool neighbours)
{
	mt_ph_commander = neighbours;
	Neighbour commander, scripts;
	CLevel level;
	level.m_ph_commander = &commander;
	level.m_ph_commander_scripts = &scripts;
	level.script_gc();
}

int (*level_lua_gc())()
{
	return &CLevel::LuaGC;
}

void set_level_steps(int regular, int parallel)
{
	psLUA_GCSTEP = regular;
	psLua_ParallelGCStep = parallel;
}
#endif

#ifdef GC_ENGINE_UNIT
#define PROF_EVENT(name)
#define RL_FRAME_SPAN(part)
// The frame probe's wiring of the parallel call (MeasureLuaStep): the call goes once through the shared measurer.
#define RL_LUA_STEP(call) dx12::trace::MeasureGc(dx12::trace::GcPath::Parallel, [&] { return (call); })
namespace script_sound_deferred { struct ParallelGCScope { ParallelGCScope() {} }; }

unsigned long long fakeNow = (1ull << 40) + 3, fakeCycles = 1ull << 36, clockReads, cycleReads, cycleFailAt;
GcScript gcScript;
int stepCalls, heapReads, neighbourCalls;
int stepBudgets[64];
DWORD stepThreads[64];
TestDevice Device;
BOOL psLua_ParallelGC = TRUE;

BOOL fakeQpc(LARGE_INTEGER* out)
{
	++clockReads;
	out->QuadPart = static_cast<LONGLONG>(fakeNow);
	return TRUE;
}

BOOL fakeThreadCycles(HANDLE, PULONG64 out)
{
	if (++cycleReads == cycleFailAt)
		return FALSE;
	*out = fakeCycles;
	return TRUE;
}

// GC_LIMIT

void level_script_gc(bool neighbours);
int (*level_lua_gc())();
void set_level_steps(int regular, int parallel);

using dx12::trace::GcSample;
using coop::gc_trace::Stop;

// The engine's GC task body, run on its own thread as the task system does.
DWORD parallel_task()
{
	// GC_TASK
	DWORD thread = 0;
	std::thread worker([&thread] {
		thread = GetCurrentThreadId();
		LuaGC();
	});
	worker.join();
	return thread;
}

// The frame owner around one frame, as on_idle and the frame probe do.
void begin_frame(GcSample* sample)
{
	Device.isRendering = true;
	Device.LuaGCDone = false;
	Device.LuaGCCount = 0;
	dx12::trace::BindGc(sample);
}

void end_frame()
{
	Device.isRendering = false;
	dx12::trace::UnbindGc();
}

void reset_script()
{
	gcScript = GcScript{};
	stepCalls = heapReads = neighbourCalls = 0;
	clockReads = cycleReads = cycleFailAt = 0;
}

int failures = 0;
void check(bool ok, const char* what, int line)
{
	if (!ok)
	{
		std::printf("line %d: %s\n", line, what);
		++failures;
	}
}
#define CHECK(cond) check(bool(cond), #cond, __LINE__)

constexpr long long kHeap = 120 * 1024 + 576;

void without_a_sample_nothing_is_read()
{
	reset_script();
	psLua_ParallelGC = TRUE;
	psLua_ParallelGC_CallAmount = 25;
	begin_frame(nullptr);
	gcScript.results[3] = 1;
	parallel_task();
	end_frame();
	CHECK(stepCalls == 4 && Device.LuaGCCount == 4 && Device.LuaGCDone);
	psLua_ParallelGC = FALSE;
	level_script_gc(true);
	CHECK(stepCalls == 5 && stepBudgets[4] == 718 && neighbourCalls == 3);
	CHECK(clockReads == 0 && cycleReads == 0 && heapReads == 0);
}

void the_regular_step_is_timed_alone_on_its_own_thread()
{
	for (bool deferred : {false, true})
	{
		reset_script();
		psLua_ParallelGC = FALSE;
		gcScript.ticks[0] = 900;
		gcScript.cycles[0] = 2500;
		GcSample s;
		begin_frame(&s);
		DWORD thread = GetCurrentThreadId();
		if (deferred) // mtLUA_GC: the Game task runs it among its deferred calls
		{
			std::thread game([&thread] {
				thread = GetCurrentThreadId();
				level_script_gc(true);
			});
			game.join();
		}
		else
			level_script_gc(true);
		end_frame();
		CHECK(stepCalls == 1 && stepBudgets[0] == 718 && neighbourCalls == 3);
		CHECK(s.steps == 1); // the regular step is measured
		CHECK(s.ticks == 900 && s.longest == 900); // the neighbours' 3000 ticks are not in it
		CHECK(s.path == coop::gc_trace::Regular && s.budget == 718 && s.call_limit == -1);
		CHECK(s.stop == Stop::Single && s.tid == thread && stepThreads[0] == thread);
		CHECK(s.steps_cycles == 2500 && s.peak_cycles == 2500);
		CHECK(s.peak_step == 1 && s.peak_start == s.last_start && s.peak_end == s.last_end);
		CHECK(s.last_end - s.last_start == 900);
		CHECK(s.heap_begin == kHeap && s.heap_end == kHeap && s.cycle_bytes == -1 && s.completed == 0);
		CHECK(heapReads == 4 && clockReads == 2 && cycleReads == 2);
	}
}

void the_parallel_loop_records_its_budget_limit_and_stop()
{
	for (int limit : {25, 10, 5})
	{
		reset_script();
		psLua_ParallelGC = TRUE;
		psLua_ParallelGC_CallAmount = limit;
		GcSample s;
		begin_frame(&s);
		const DWORD thread = parallel_task();
		end_frame();
		CHECK(stepCalls == limit && Device.LuaGCCount == limit && !Device.LuaGCDone);
		CHECK(s.steps == static_cast<unsigned long long>(limit) && s.ticks == 10ull * limit);
		CHECK(s.path == coop::gc_trace::Parallel && s.budget == 75 && s.call_limit == limit);
		CHECK(s.stop == Stop::Limit && s.tid == thread && s.completed == 0);
		for (int i = 0; i < limit; ++i)
			CHECK(stepBudgets[i] == 75 && stepThreads[i] == thread);
		// Two heap reads in all, not one per call.
		CHECK(s.heap_begin == kHeap && s.heap_end == kHeap && heapReads == 4);
		CHECK(s.steps_cycles == 7ll * limit && clockReads == 2ull * limit);
	}
}

// LENS_WAIT

void early_lens_join_keeps_one_configured_parallel_step()
{
	psLua_ParallelGC = TRUE;
	struct Case { int regular, parallel, limit; };
	const Case cases[] = {
		{718, 75, 1},
		{718, 75, 3},
		{718, 75, 25},
		{300, 75, 25},
		{200, 75, 25},
		{40, 75, 25},
		{718, 25, 3},
		{718, 25, 25},
	};
	for (const auto& test : cases)
	{
		reset_script();
		set_level_steps(test.regular, test.parallel);
		psLua_ParallelGC_CallAmount = test.limit;
		GcSample s;
		begin_frame(&s);
		{
			const Waiting wait;
			CHECK(!Device.isRendering);
			parallel_task();
		}
		CHECK(Device.isRendering);
		end_frame();
		CHECK(stepCalls == 1 && s.steps == 1);
		CHECK(stepBudgets[0] == test.parallel && s.budget == test.parallel);
		CHECK(s.stop == (test.limit == 1 ? Stop::Limit : Stop::RenderEnd));
	}

	Device.isRendering = false;
	{
		const Waiting wait;
		CHECK(!Device.isRendering);
	}
	CHECK(!Device.isRendering);
	set_level_steps(718, 75);
}

void rendering_ends_inside_a_call_without_cutting_it()
{
	reset_script();
	psLua_ParallelGC = TRUE;
	psLua_ParallelGC_CallAmount = 25;
	gcScript.ticks[2] = 5000;
	gcScript.renderEndsIn = 3;
	GcSample s;
	begin_frame(&s);
	parallel_task();
	end_frame();
	CHECK(stepCalls == 3 && s.steps == 3 && !Device.LuaGCDone);
	CHECK(s.stop == Stop::RenderEnd && s.call_limit == 25);
	CHECK(s.peak_step == 3 && s.longest == 5000 && s.last_end - s.last_start == 5000);
	CHECK(s.heap_end == kHeap && heapReads == 4);
}

void a_cycle_completes_on_the_first_or_a_later_call()
{
	for (int at : {1, 3})
	{
		reset_script();
		psLua_ParallelGC = TRUE;
		psLua_ParallelGC_CallAmount = 25;
		gcScript.results[at - 1] = 1;
		gcScript.ticks[0] = 100;
		gcScript.ticks[1] = 300;
		gcScript.ticks[2] = 300;
		GcSample s;
		begin_frame(&s);
		parallel_task();
		end_frame();
		CHECK(stepCalls == at && s.steps == static_cast<unsigned long long>(at) && Device.LuaGCDone);
		CHECK(s.stop == Stop::Completed && s.completed == 1);
		CHECK(s.cycle_start == s.last_start && s.cycle_end == s.last_end);
		CHECK(s.cycle_bytes == kHeap && s.heap_end == kHeap && heapReads == 4);
		CHECK(s.peak_step == (at == 1 ? 1ull : 2ull)); // equal calls keep the first
	}
}

void a_new_capture_starts_from_an_empty_sample()
{
	reset_script();
	psLua_ParallelGC = TRUE;
	psLua_ParallelGC_CallAmount = 3;
	GcSample s;
	begin_frame(&s);
	parallel_task();
	end_frame();
	CHECK(s.steps == 3);
	const unsigned long long reads = clockReads;
	begin_frame(&s); // the same storage, a later capture
	end_frame();
	CHECK(s.steps == 0 && s.path == coop::gc_trace::NoPath && s.stop == Stop::None);
	CHECK(s.heap_begin == -1 && s.heap_end == -1 && s.budget == -1 && s.call_limit == -1 && s.last_end == 0);
	CHECK(clockReads == reads);
	// After the join nothing writes into the unbound sample.
	psLua_ParallelGC = FALSE;
	level_script_gc(false);
	CHECK(s.steps == 0 && clockReads == reads);
}

void paths_mixed_in_one_frame_are_marked()
{
	reset_script();
	GcSample s;
	begin_frame(&s);
	psLua_ParallelGC = FALSE;
	level_script_gc(false);
	psLua_ParallelGC = TRUE;
	psLua_ParallelGC_CallAmount = 2;
	parallel_task();
	end_frame();
	CHECK(s.steps == 3 && s.path == coop::gc_trace::Mixed && s.budget == -1);
	CHECK(s.stop == Stop::Limit && s.call_limit == 2 && heapReads == 6);
}

void a_failed_cycle_read_is_unknown()
{
	reset_script();
	psLua_ParallelGC = TRUE;
	psLua_ParallelGC_CallAmount = 3;
	cycleFailAt = 4; // the second call's closing read
	GcSample s;
	begin_frame(&s);
	parallel_task();
	end_frame();
	CHECK(s.steps == 3 && s.steps_cycles == -1 && s.peak_cycles == 7);
}

void the_row_has_one_integer_per_column()
{
	reset_script();
	psLua_ParallelGC = TRUE;
	psLua_ParallelGC_CallAmount = 25;
	gcScript.results[1] = 1;
	gcScript.ticks[1] = 2600;
	GcSample s;
	begin_frame(&s);
	parallel_task();
	end_frame();
	char path[MAX_PATH];
	std::snprintf(path, sizeof(path), "gc_row_%lu.csv", GetCurrentProcessId());
	FILE* file = nullptr;
	CHECK(fopen_s(&file, path, "w+") == 0 && file);
	dx12::trace::WriteGcHeader(file);
	fputc('\n', file);
	dx12::trace::WriteGc(file, s, 0.5);
	fputc('\n', file);
	rewind(file);
	char header[2048], row[2048];
	CHECK(std::fgets(header, sizeof(header), file) && std::fgets(row, sizeof(row), file));
	fclose(file);
	std::remove(path);
	std::vector<std::string> names, values;
	for (char* text : {header, row})
	{
		auto& out = text == header ? names : values;
		CHECK(text[0] == ',');
		std::string field;
		for (const char* p = text + 1; *p && *p != '\n'; ++p)
		{
			if (*p == ',')
			{
				out.push_back(field);
				field.clear();
			}
			else
				field += *p;
		}
		out.push_back(field);
	}
	CHECK(names.size() == 21 && values.size() == names.size());
	for (size_t i = 0; i < values.size() && i < names.size(); ++i)
	{
		char* end = nullptr;
		const long long value = std::strtoll(values[i].c_str(), &end, 10);
		CHECK(!values[i].empty() && *end == '\0');
		if (names[i] == "lua_gc_steps") CHECK(value == 2);
		if (names[i] == "lua_gc_steps_us") CHECK(value == 1305); // (10 + 2600) ticks at 0.5 us
		if (names[i] == "lua_gc_step_max_us") CHECK(value == 1300);
		if (names[i] == "lua_gc_peak_step") CHECK(value == 2);
		if (names[i] == "lua_gc_cycle_bytes" || names[i] == "lua_gc_heap_end_bytes") CHECK(value == kHeap);
		if (names[i] == "lua_gc_path") CHECK(value == 1);
		if (names[i] == "lua_gc_step_budget") CHECK(value == 75);
		if (names[i] == "lua_gc_call_limit") CHECK(value == 25);
		if (names[i] == "lua_gc_completed_cycles") CHECK(value == 1);
		if (names[i] == "lua_gc_stop_reason") CHECK(value == 1);
		if (names[i] == "lua_gc_peak_start") CHECK(static_cast<unsigned long long>(value) == s.peak_start);
	}
}

int main()
{
	Device.LuaGC = level_lua_gc();
	set_level_steps(718, 75);
	without_a_sample_nothing_is_read();
	the_regular_step_is_timed_alone_on_its_own_thread();
	the_parallel_loop_records_its_budget_limit_and_stop();
	early_lens_join_keeps_one_configured_parallel_step();
	rendering_ends_inside_a_call_without_cutting_it();
	a_cycle_completes_on_the_first_or_a_later_call();
	a_new_capture_starts_from_an_empty_sample();
	paths_mixed_in_one_frame_are_marked();
	a_failed_cycle_read_is_unknown();
	the_row_has_one_integer_per_column();
	std::printf("%d failure(s)\n", failures);
	return failures ? 1 : 0;
}
#endif
