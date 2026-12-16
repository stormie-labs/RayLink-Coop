// No engine, no bad memory access. Raise controlled exceptions at the VM boundary and in the crash reporter.
#include <windows.h>
#include <cstdio>
#include <mutex>
#include <string_view>
#include <thread>
#include "xrCoop/coop_native_fault_rules.h"
#include "xrCoop/coop_stack_report_rules.h"
#include "xrGame/coop/coop_vm_entry.h"
#define XRCORE_API
#include "xrCore/WorkerFailureReport.h"

using u32 = unsigned;
using string256 = char[256];
constexpr DWORD original = 0xe0000123;
std::string_view scenario;
bool recoverable, recovered, unwound;
struct lua_State {} state;
struct Engine
{
	Engine& script_engine() { return *this; }
	lua_State* lua() { return &state; }
} engine;
Engine& ai() { return engine; }
luaJIT_VMState luaJIT_vmstate(const lua_State*)
{
	if (unwound)
		ExitProcess(10);
	return recoverable ? LUAJIT_VM_C : LUAJIT_VM_RECORD;
}
void luaJIT_recover(lua_State*)
{
	if (!unwound || coop::vm_entry::g_book.holders() != size_t(scenario == "nested"))
		ExitProcess(9);
	recovered = true;
}

void stage(const char* name)
{
	if (scenario == name)
	{
		puts(name);
		fflush(stdout);
		if (scenario != "normal")
			RaiseException(scenario == "overflow" ? EXCEPTION_STACK_OVERFLOW : 0xe0000456, 0, 0, nullptr);
	}
}
void Msg(const char*, ...)
{
	stage("host_call");
	stage("map_process");
	stage("message");
	stage("overflow");
	stage("recover_log");
}
namespace coop_stack_report
{
bool path_next_to_log(char*, size_t, const char*, const char*) { return false; }
bool write(const char*, const char*, HANDLE, const CONTEXT&) { return false; }
}
namespace xrLogger { void FlushLog() { stage("flush"); } }
void xr_sprintf(char*, const char*, ...) { stage("format"); }
void LogStackTrace(const char*, bool) {}
struct Line { const char* c_str() const { return ""; } };
Line lines[1];
auto& get_lua_stack(lua_State*) { return lines; }
namespace worker_failure
{
[[noreturn]] void Stop(unsigned code, const char* why)
{
	Report(code, why, [](EXCEPTION_POINTERS*, const char*) -> LONG {
		stage("report");
		stage("normal");
		return EXCEPTION_CONTINUE_SEARCH;
	});
}
}
namespace coop
{
namespace routes
{
enum class BinderAction { HostOnly, Run };
constexpr size_t kBinderMethodCount = 1;
constexpr std::string_view kBinderMethodNames[] = {"update"};
}
namespace router
{
enum class BinderMethod { Update };
routes::BinderAction binder_action(const char*, BinderMethod) { return routes::BinderAction::Run; }
}
namespace vm_entry
{
Book g_book;
using xrCriticalSectionGuard = std::lock_guard<std::mutex>;
std::mutex g_lock;
std::atomic<u32> g_main_thread{0};
struct { std::atomic<bool> isRendering{false}; } Device;
// VM_ENTRY
}
// CALL
// FILTER
}
namespace luabind::detail
{
using pcall_callback_fun = lua_CFunction;
pcall_callback_fun get_pcall_callback() { return nullptr; }
}
int lua_gettop(lua_State*) { return 0; }
void lua_pushcclosure(lua_State*, lua_CFunction, int) {}
void lua_insert(lua_State*, int) {}
void lua_remove(lua_State*, int) {}
int lua_resume(lua_State*, int)
{
	if (!coop::vm_entry::g_book.holders())
		ExitProcess(8);
	__try
	{
		RaiseException(scenario == "drop" ? EXCEPTION_STACK_OVERFLOW : original, 0, 0, nullptr);
	}
	__finally
	{
		unwound = true;
	}
	return 0;
}
namespace luabind::detail { int resume_impl(lua_State*, int, int); }
int lua_pcall(lua_State* L, int, int, int)
{
	if (scenario == "nested")
		return luabind::detail::resume_impl(L, 0, 0);
	return lua_resume(L, 0);
}
// LUABIND

int routed()
{
	using namespace coop;
	__try
	{
		const auto result = binder_fault::call_routed("test", router::BinderMethod::Update, [] {
			if (scenario == "resume")
				luabind::detail::resume_impl(&state, 0, 0);
			else
				luabind::detail::pcall(&state, 0, 0);
		});
		return result == binder_fault::Call::Dropped ? 0 : 1;
	}
	__except (EXCEPTION_EXECUTE_HANDLER)
	{
		return 2; // An enclosing script callback could continue here.
	}
}

bool enter_on_worker()
{
	using namespace coop::vm_entry;
	if (scenario == "map_process")
	{
		Scope process(Kind::ScriptProcess);
		return false;
	}
	return invoke(Kind::LuaCall, [] { return g_book.holders() == 2 ? 1 : 0; }) == 1;
}

bool try_worker()
{
	__try
	{
		return enter_on_worker() && scenario == "reported";
	}
	__except (GetExceptionCode() == 0xe0000456 ? EXCEPTION_EXECUTE_HANDLER : EXCEPTION_CONTINUE_SEARCH)
	{
		return scenario != "reported";
	}
}

int first_conflict()
{
	using namespace coop::vm_entry;
	const auto holder = enter(Kind::ParallelGc);
	bool expected = false;
	std::thread([&] { expected = try_worker(); }).join();
	if (!expected || !g_book.has_first() || g_book.first().holder.thread != GetCurrentThreadId())
		return 11;
	const size_t after_report = g_book.holders();
	leave(holder);
	std::thread([] { Scope next(Kind::LuaResume); }).join();
	std::printf("after report %zu, after probe %zu, conflicts %llu\n", after_report, g_book.holders(), g_book.conflicts());
	return after_report == 1 && g_book.holders() == 0 && g_book.conflicts() == 1 ? 0 : 12;
}

int main(int, char** argv)
{
	using namespace coop::vm_entry;
	scenario = argv[1];
	recoverable = scenario == "recover" || scenario == "resume" || scenario == "nested" || scenario == "recover_log";
	g_book.set_on(true);
	if (scenario == "host_call" || scenario == "map_process" || scenario == "reported")
		return first_conflict();
	const bool outer = scenario == "nested";
	const Token token = outer ? enter(Kind::ScriptProcess) : kUntracked;
	if (int escaped = routed())
		return escaped;
	if (recovered != recoverable || g_book.holders() != size_t(outer))
		return 3;
	leave(token);
	std::thread([] { leave(enter(Kind::ParallelGc)); }).join();
	if (g_book.conflicts() || g_book.holders())
		return 4;
	return 0;
}
