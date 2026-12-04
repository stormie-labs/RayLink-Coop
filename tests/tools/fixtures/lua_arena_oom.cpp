#include <cstdarg>
#include <cstdio>
#include <cstring>

extern "C" {
#include "lua.h"
#include "lauxlib.h"
}
#include "xr_alloc.h"

#define XR_SCRIPT_LOW_ARENA
#define NODEFAULT return
#define xr_strcmp std::strcmp

struct lua_State
{
	int type;
	const char* text;
};

static unsigned reports, snapshots, heap_reads, conversions;
static char last_line[512];

int lua_type(lua_State* state, int) { return state->type; }

const char* lua_tolstring(lua_State* state, int, size_t*)
{
	++conversions;
	return state->text;
}

int lua_gc(lua_State*, int command, int)
{
	if (command != LUA_GCCOUNT)
		return -1;
	++heap_reads;
	return 385024;
}

void XR_STATS(XR_ARENA_STATS* out)
{
	++snapshots;
	*out = {8, 64, 4, 4, 2, 201, 196607};
}

void Msg(const char* format, ...)
{
	++reports;
	va_list args;
	va_start(args, format);
	std::vsnprintf(last_line, sizeof(last_line), format, args);
	va_end(args);
}

namespace ScriptStorage {
enum { eLuaMessageTypeError, eLuaMessageTypeInfo };
}
struct CScriptStorage
{
	static void print_error(lua_State*, int);
	static void script_log(int, const char*, ...) {}
};

// SLICE_REPORT

int main()
{
	lua_State error{LUA_TNONE, nullptr};
	CScriptStorage::print_error(&error, LUA_ERRMEM);
	error = {LUA_TSTRING, "not enough memory"};
	CScriptStorage::print_error(&error, LUA_ERRRUN);
	error.text = "not enough money";
	CScriptStorage::print_error(&error, LUA_ERRRUN);
	error.type = LUA_TNUMBER;
	CScriptStorage::print_error(&error, LUA_ERRRUN);
	const char* expected = "! [lua] OOM: Lua heap 385024 KB, arena 4 used / 4 free chunks, longest free run 2 chunks "
		"(64 KB/chunk), last failed request 196607 bytes, failures 201";
	if (reports == 2 && snapshots == 2 && heap_reads == 2 && conversions == 2 && std::strcmp(last_line, expected) == 0)
		return 0;
	std::fprintf(stderr, "OOM reports %u, snapshots %u, heap reads %u, string reads %u, last line: %s\n",
		reports, snapshots, heap_reads, conversions, last_line);
	return 1;
}
