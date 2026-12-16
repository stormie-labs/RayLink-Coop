/* A native callback can unwind past the recorder, Lua pcalls, a coroutine or
 * a __gc call. After luaJIT_recover the next call finishes the pending abort
 * before it records fresh code, no Lua frame points into the dead C stack,
 * the collector steps by itself and Lua errors unwind as they always do. */
#include <stdio.h>
#include <windows.h>

#include "lua.h"
#include "lauxlib.h"
#include "lualib.h"
#include "luajit.h"
#include "lj_dispatch.h"

#define CHECK(cond) do { if (!(cond)) { printf("FAIL: %s\n", #cond); return 1; } } while (0)

static int records, hooks, fault_state, finalized, gc_fault_armed;

/* Above the null page, so err_null_access leaves it to the outer handler. */
static void fault(void)
{
	*(volatile unsigned char *)(uintptr_t)-1 = 1;
}

/* An ordinary C call aborts recording before the callback runs. A record
 * event enters C while trace_state still owns an unfinished trace. */
static int on_record(lua_State *L)
{
	if (L2J(L)->state != LJ_TRACE_IDLE && ++records == 1)
		fault();
	return 0;
}

static int c_fault(lua_State *L)
{
	(void)L;
	fault();
	return 0;
}

static int on_gc(lua_State *L)
{
	(void)L;
	if (gc_fault_armed) {
		gc_fault_armed = 0;
		fault();
		return 0;
	}
	finalized++;
	return 0;
}

/* The argument's error stays in this C frame. */
static int c_pcall(lua_State *L)
{
	lua_pushinteger(L, lua_pcall(L, 0, 1, 0));
	lua_insert(L, -2);
	return 2;
}

/* The argument's error leaves this C frame for the caller's pcall. */
static int c_call(lua_State *L)
{
	lua_call(L, 0, 0);
	return 0;
}

static int fault_filter(lua_State *L, EXCEPTION_POINTERS *info)
{
	const EXCEPTION_RECORD *r = info->ExceptionRecord;
	if (r->ExceptionCode != EXCEPTION_ACCESS_VIOLATION || r->NumberParameters < 2 ||
		r->ExceptionInformation[0] != 1 || r->ExceptionInformation[1] <= 0x10000)
		return EXCEPTION_CONTINUE_SEARCH;
	fault_state = luaJIT_vmstate(L);
	return EXCEPTION_EXECUTE_HANDLER;
}

/* Runs the function on top of the stack; 0 if the fault reached this handler. */
static int fault_in_call(lua_State *L)
{
	__try {
		lua_pcall(L, 0, 0, 0);
		printf("FAIL: native fault did not reach the outer handler\n");
		return 1;
	} __except (fault_filter(L, GetExceptionInformation())) {
		luaJIT_recover(L);
	}
	return 0;
}

static void count_hook(lua_State *L, lua_Debug *ar)
{
	(void)L;
	if (ar->event == LUA_HOOKCOUNT) hooks++;
}

static void new_finalized(lua_State *L)
{
	lua_newuserdata(L, 16);
	lua_newtable(L);
	lua_pushcfunction(L, on_gc);
	lua_setfield(L, -2, "__gc");
	lua_setmetatable(L, -2);
	lua_pop(L, 1);
}

static const char lua_errors[] =
	"local ok, e = pcall(function()\n"
	"  local ok2, e2 = pcall(error, 'inner', 0)\n"
	"  assert(not ok2 and e2 == 'inner')\n"
	"  error('outer', 0)\n"
	"end)\n"
	"assert(not ok and e == 'outer')\n"
	"local status, msg = c_pcall(function() error('in lua_pcall', 0) end)\n"
	"assert(status == 2 and msg == 'in lua_pcall')\n"
	"ok, e = pcall(c_call, function() error('through lua_call', 0) end)\n"
	"assert(not ok and e == 'through lua_call')\n"
	"local co = coroutine.create(function() error('in coroutine', 0) end)\n"
	"ok, e = coroutine.resume(co)\n"
	"assert(not ok and e == 'in coroutine' and coroutine.status(co) == 'dead')\n"
	"co = coroutine.wrap(function()\n"
	"  coroutine.yield(pcall(function() coroutine.yield(1) error('after yield', 0) end))\n"
	"end)\n"
	"assert(co() == 1)\n"
	"local okc, ec = co()\n"
	"assert(okc == false and ec == 'after yield')\n";

static int recorder_fault(void)
{
	lua_State *L = luaL_newstate();
	const char *work = "local s = 0 for i = 1, 500 do s = s + i * (i % 11) end return s";
	lua_Number sum;
	int normal_dispatch;
	CHECK(L);
	luaL_openlibs(L);
	lua_register(L, "on_record", on_record);
	lua_register(L, "c_pcall", c_pcall);
	lua_register(L, "c_call", c_call);
	CHECK(luaL_dostring(L, "jit.on() jit.opt.start('hotloop=3') jit.attach(on_record, 'record')") == 0);
	normal_dispatch = G(L)->dispatchmode;
	CHECK(luaL_loadstring(L, "pcall(function() local s = 0 for i = 1, 500 do s = s+i end end)") == 0);
	if (fault_in_call(L)) return 1;
	printf("after unwind: records=%d state=%d hooks=0x%x cframe=%p\n",
		records, L2J(L)->state, G(L)->hookmask, L->cframe);
	CHECK(records == 1 && fault_state == LUAJIT_VM_C);
	CHECK(!(L2J(L)->state & LJ_TRACE_ACTIVE));
	CHECK(!(G(L)->hookmask & (HOOK_ACTIVE | HOOK_GC | HOOK_VMEVENT)));
	CHECK(!gcref(G(L)->jit_L) && L->status == 0);
	CHECK(L->cframe == NULL && L->base == tvref(L->stack) + 1);
	lua_settop(L, 0);
	CHECK(luaL_dostring(L, "return 1") == 0);
	CHECK(L2J(L)->state == LJ_TRACE_IDLE && !L2J(L)->cur.traceno);
	CHECK(G(L)->dispatchmode == normal_dispatch);
	CHECK(luaL_dostring(L, work) == 0);
	sum = lua_tonumber(L, -1);
	CHECK(records > 1 && luaL_dostring(L, "assert(require('jit.util').traceinfo(1))") == 0);
	if (luaL_dostring(L, lua_errors)) {
		printf("FAIL: Lua errors after recovery: %s\n", lua_tostring(L, -1));
		return 1;
	}
	CHECK(luaL_dostring(L, "jit.off()") == 0);
	lua_sethook(L, count_hook, LUA_MASKCOUNT, 10);
	CHECK(luaL_dostring(L, work) == 0);
	CHECK(hooks > 0 && sum == lua_tonumber(L, -1));
	printf("idle, checksum=%.0f (jit.off=%.0f), count hooks=%d, Lua errors unwind as before\n",
		sum, lua_tonumber(L, -1), hooks);
	lua_close(L);
	return 0;
}

/* Every Lua pcall on the way shares a native frame that Windows removes. */
static int unwound_to_the_handler(lua_State *L, const char *chunk)
{
	CHECK(luaL_loadstring(L, chunk) == 0);
	if (fault_in_call(L)) return 1;
	printf("%s -> cframe=%p\n", chunk, L->cframe);
	CHECK(fault_state == LUAJIT_VM_C);
	CHECK(L->cframe == NULL && L->base == tvref(L->stack) + 1);
	lua_settop(L, 0);
	return 0;
}

static int nested_faults(void)
{
	lua_State *L = luaL_newstate(), *co;
	CHECK(L);
	luaL_openlibs(L);
	lua_register(L, "c_fault", c_fault);
	if (unwound_to_the_handler(L, "pcall(function() pcall(c_fault) end)")) return 1;
	if (unwound_to_the_handler(L, "co = coroutine.create(function() pcall(c_fault) end) coroutine.resume(co)")) return 1;
	lua_getglobal(L, "co");
	co = lua_tothread(L, -1);
	CHECK(co && co->cframe == NULL && co->status == LUA_ERRRUN);
	lua_settop(L, 0);
	if (luaL_dostring(L,
		"assert(coroutine.status(co) == 'dead')\n"
		"local c = coroutine.wrap(function() coroutine.yield(1) return 2 end)\n"
		"assert(c() == 1 and c() == 2)\n"
		"local ok, e = pcall(function() pcall(error, 'inner', 0) error('outer', 0) end)\n"
		"assert(not ok and e == 'outer')")) {
		printf("FAIL: Lua after nested faults: %s\n", lua_tostring(L, -1));
		return 1;
	}
	printf("two nested pcalls and a coroutine unwound, the coroutine is dead, Lua runs on\n");
	lua_close(L);
	return 0;
}

static int finalizer_fault(void)
{
	lua_State *L = luaL_newstate();
	CHECK(L);
	luaL_openlibs(L);
	gc_fault_armed = 1;
	new_finalized(L);
	CHECK(luaL_loadstring(L, "collectgarbage()") == 0);
	if (fault_in_call(L)) return 1;
	printf("after __gc fault: vmstate=%d threshold=%u total=%u hooks=0x%x\n", fault_state,
		(unsigned)G(L)->gc.threshold, (unsigned)G(L)->gc.total, G(L)->hookmask);
	CHECK(fault_state == LUAJIT_VM_C && !gc_fault_armed && finalized == 0);
	CHECK(!(G(L)->hookmask & (HOOK_ACTIVE | HOOK_GC)));
	lua_settop(L, 0);
	new_finalized(L);
	CHECK(luaL_dostring(L, "local t for i = 1, 200000 do t = {i} end") == 0);
	CHECK(finalized == 1);
	printf("the collector stepped by itself: finalizers run=%d\n", finalized);
	lua_close(L);
	return 0;
}

int main(void)
{
	return recorder_fault() || nested_faults() || finalizer_fault();
}
