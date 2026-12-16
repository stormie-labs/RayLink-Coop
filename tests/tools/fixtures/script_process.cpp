// Real CScriptProcess and VM entry points. Only the script thread, engine services and stack writer are stand-ins.
#include <windows.h>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include <string_view>
#include <thread>
#include <vector>
#include "xrCoop/coop_stack_report_rules.h"
#include "xrGame/coop/coop_vm_entry.h"

using u32 = unsigned;
using string256 = char[256];
using string4096 = char[4096];
template<class T> using xr_vector = std::vector<T>;
#define IC inline
#define PROF_EVENT(name) ((void)0)
struct shared_str
{
	const char* value;
	shared_str(const char* s) : value(s) {}
	const char* operator*() const { return value; }
};
char* xr_strdup(const char* s) { return _strdup(s); }
void xr_free(char* p) { free(p); }
template<class T, class... Args> T* xr_new(Args... args) { return new T(args...); }
template<class T> void xr_delete(T* p) { delete p; }
template<class T> void delete_data(T& items) { for (auto p : items) delete p; }
u32 _GetItemCount(const char* scripts) { return *scripts ? 1 : 0; }
const char* _GetItem(const char* scripts, u32, char*) { return scripts; }
namespace ScriptStorage { constexpr int eLuaMessageTypeInfo = 0; }
struct Engine
{
	Engine& script_engine() { return *this; }
	void script_log(int, const char*, const char*) {}
};
Engine ai() { return {}; }
void Msg(const char* format, ...)
{
	va_list args;
	va_start(args, format);
	vprintf(format, args);
	va_end(args);
	putchar('\n');
}
namespace coop_stack_report
{
bool path_next_to_log(char*, size_t, const char*, const char*) { return false; }
bool write(const char*, const char*, HANDLE, const CONTEXT&) { return false; }
}
namespace coop::vm_entry
{
Book g_book;
using xrCriticalSectionGuard = std::lock_guard<std::mutex>;
std::mutex g_lock;
std::atomic<u32> g_main_thread{0};
struct { std::atomic<bool> isRendering{true}; } Device;
// VM_ENTRY
}

#include "xrServerEntities/script_process.h"
CScriptProcess* game;
bool overlapping = false;
int starts = 0, resumes = 0;
void run_game()
{
	// Join inside the holder's scope. No sleeps, no concurrent accesses to the script buffer or Book readers.
	std::thread worker([] { game->update(); });
	worker.join();
}
struct CScriptThread
{
	std::string name;
	CScriptThread(const char* s, bool, bool) : name(s)
	{
		if (name == "work" && overlapping)
		{
			++starts;
			if (coop::vm_entry::g_book.holders() != 2)
				ExitProcess(11);
		}
	}
	bool active() const { return true; }
	bool update()
	{
		if (name == "level")
			run_game();
		else if (name == "work" && overlapping)
		{
			++resumes;
			if (coop::vm_entry::g_book.holders() != 2)
				ExitProcess(12);
		}
		return true;
	}
};
// PROCESS

int main(int argc, char** argv)
{
	using namespace coop::vm_entry;
	if (argc != 4)
		return 1;
	const bool host = std::string_view(argv[1]) == "coop-host";
	const bool level = std::string_view(argv[2]) == "level";
	const bool active = std::string_view(argv[3]) == "active";
	g_main_thread = GetCurrentThreadId();
	g_book.set_on(true);
	CScriptProcess local("game", "");
	CScriptProcess other("level", "level");
	game = &local;
	{
		Scope held(Kind::ParallelGc);
		run_game(); // empty Game must not conflict
	}
	if (g_book.conflicts() || g_book.holders())
		return 2;
	// Two ways into the same local queue: configured script or one added after creation.
	CScriptProcess configured("game", host ? "work" : "");
	if (host)
		game = &configured;
	else
		local.add_script("work", false, false);
	if (active)
		game->update(); // drain the queue, leave just a resumable script
	overlapping = true;
	for (int i = 0; i < 2; ++i)
	{
		if (level)
			other.update();
		else
		{
			Scope held(Kind::ParallelGc);
			run_game();
		}
		if (g_book.holders() || g_book.conflicts() != i + 1)
			return 3;
	}
	return starts == int(!active) && resumes == 2 ? 0 : 4;
}
