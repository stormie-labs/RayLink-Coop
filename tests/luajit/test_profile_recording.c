/* A sampled bytecode must still update the trace's slots before the next call.
 * Force a sample between two writes to the accumulator so a missed write
 * changes the compiled loop's checksum even when the VM stays alive. */
#include <limits.h>
#include <stdio.h>
#include <windows.h>

#include "lua.h"
#include "lauxlib.h"
#include "lualib.h"
#include "luajit.h"
#include "lj_dispatch.h"
#include "lj_profile.h"

static const char workload[] =
	"local usejit = ...\n"
	"local traceinfo = require('jit.util').traceinfo\n"
	"if usejit then jit.on() jit.opt.start('hotloop=3') else jit.off() end\n"
	"local obj = setmetatable({}, {\n"
	"  __call = function(self, x) return x == self and 5 or 2 end,\n"
	"  __tostring = function() return 'object' end\n"
	"})\n"
	"local function run(x)\n"
	"  local sum = 0\n"
	"  for i = 1, 500 do\n"
	"    sum = sum + i\n"
	"    local marker = {}\n"
	"    sum = sum + 7\n"
	"    sum = sum + obj(x) + #tostring(x)\n"
	"  end\n"
	"  return sum\n"
	"end\n"
	"local total = 0\n"
	"for _, x in ipairs({obj, 'text', 123}) do\n"
	"  jit.flush()\n"
	"  total = total + run(x)\n"
	"  if usejit then assert(traceinfo(1), 'loop did not compile') end\n"
	"end\n"
	"return total\n";

typedef struct {
	global_State *g;
	lua_Alloc alloc;
	void *ud;
	int armed, sampled;
} Probe;

/* The count cannot expire in this workload. A profiler-owned line trap
 * must not be delivered to a count-only debugger. */
static void unexpected_hook(lua_State *L, lua_Debug *ar)
{
	if (ar->event == LUA_HOOKLINE)
		luaL_error(L, "unexpected line event at line %d with count-only hook", ar->currentline);
	luaL_error(L, "unexpected debug hook %d", ar->event);
}

static int line_events;

static void count_line(lua_State *L, lua_Debug *ar)
{
	if (ar->event != LUA_HOOKLINE)
		luaL_error(L, "expected line event, got %d", ar->event);
	line_events++;
}

/* With only a count hook, rearm the profiler before dispatch checks the
 * line bit. A real line hook gets a single sample without rearming. */
static void sample_hook(void *data, lua_State *L, int samples, int vmstate)
{
	int *calls = (int *)data;
	(void)samples;
	(void)vmstate;
	if (++*calls == 1 && lua_gethook(L) == unexpected_hook)
		G(L)->hookmask |= HOOK_PROFILE | LUA_MASKLINE;
}

static int check_hooks(const char *name, int mask, int expected_calls)
{
	lua_State *L = luaL_newstate();
	int status, calls = 0;
	if (!L) {
		printf("FAIL: %s: cannot create VM\n", name);
		return 0;
	}
	line_events = 0;
	status = luaL_loadstring(L, "local n = 1\nn = n + 1\nreturn n\n");
	if (!status) {
		lua_sethook(L, mask == LUA_MASKLINE ? count_line : unexpected_hook, mask, INT_MAX);
		if (expected_calls) {
			luaJIT_profile_start(L, "i1", sample_hook, &calls);
			if (!lj_profile_lock()) {
				printf("FAIL: %s: profiler inactive\n", name);
				lua_close(L);
				return 0;
			}
			G(L)->hookmask |= HOOK_PROFILE | LUA_MASKLINE;
		}
		__try {
			status = lua_pcall(L, 0, 0, 0);
		} __except (EXCEPTION_EXECUTE_HANDLER) {
			printf("FAIL: %s: exception 0x%08lx in lua_pcall\n", name, GetExceptionCode());
			return 0;  /* Do not reenter a damaged VM. */
		}
		if (expected_calls) {
			lj_profile_unlock();
			luaJIT_profile_stop(L);
		}
	}
	if (status) {
		printf("FAIL: %s: %s\n", name, lua_tostring(L, -1));
		lua_close(L);
		return 0;
	}
	lua_close(L);
	printf("%s: profile callbacks %d, line events %d\n", name, calls, line_events);
	if (calls != expected_calls) {
		printf("FAIL: %s: expected %d profile callbacks\n", name, expected_calls);
		return 0;
	}
	return 1;
}

/* The empty table allocates while the recorder still points at TNEW.
 * Recording already dispatches every instruction through lj_dispatch_ins. */
static void *arm_sample(void *data, void *ptr, size_t oldsize, size_t size)
{
	Probe *p = (Probe *)data;
	jit_State *J = G2J(p->g);
	if (!ptr && size == sizeof(GCtab) && J->state == LJ_TRACE_RECORD &&
		J->pt && bc_op(J->pc[0]) == BC_TNEW && bc_op(J->pc[1]) == BC_ADDVN) {
		p->g->hookmask |= HOOK_PROFILE | LUA_MASKLINE;
		p->armed++;
	}
	return p->alloc(p->ud, ptr, oldsize, size);
}

static void on_sample(void *data, lua_State *L, int samples, int vmstate)
{
	Probe *p = (Probe *)data;
	jit_State *J = L2J(L);
	size_t len;
	(void)samples;
	(void)vmstate;
	luaJIT_profile_dumpstack(L, "", 1, &len);
	if (J->state == LJ_TRACE_RECORD && J->pt && bc_op(*J->pc) == BC_TNEW && len)
		p->sampled++;
}

static int run(const char *name, int usejit, int profile, lua_Number *sum)
{
	lua_State *L = luaL_newstate();
	Probe p = {0};
	int status;
	if (!L) {
		printf("FAIL: %s: cannot create VM\n", name);
		return 0;
	}
	luaL_openlibs(L);
	status = luaL_loadstring(L, workload);
	if (!status) {
		lua_pushboolean(L, usejit);
		if (profile) {
			p.g = G(L);
			p.alloc = lua_getallocf(L, &p.ud);
			lua_sethook(L, unexpected_hook, LUA_MASKCOUNT, INT_MAX);
			luaJIT_profile_start(L, "i1", on_sample, &p);
			/* The Windows profiler lock is recursive. Keep timer ticks out of
			 * this call while allowing dispatch and the callback to reenter. */
			if (!lj_profile_lock()) {
				printf("FAIL: profiler inactive\n");
				lua_close(L);
				return 0;
			}
			lua_setallocf(L, arm_sample, &p);
		}
		__try {
			status = lua_pcall(L, 1, 1, 0);
		} __except (EXCEPTION_EXECUTE_HANDLER) {
			printf("FAIL: %s: exception 0x%08lx in lua_pcall\n", name, GetExceptionCode());
			return 0;  /* Do not reenter a damaged VM. */
		}
		if (profile) {
			lua_setallocf(L, p.alloc, p.ud);
			lj_profile_unlock();
			luaJIT_profile_stop(L);
		}
	}
	if (status || lua_type(L, -1) != LUA_TNUMBER) {
		printf("FAIL: %s: %s\n", name, status ? lua_tostring(L, -1) : "missing checksum");
		lua_close(L);
		return 0;
	}
	*sum = lua_tonumber(L, -1);
	lua_close(L);
	printf("%s: checksum %.0f, recording samples %d/%d\n", name, *sum, p.sampled, p.armed);
	if (profile && (!p.armed || p.sampled != p.armed)) {
		printf("FAIL: expected a profile callback for each armed recording\n");
		return 0;
	}
	return 1;
}

int main(void)
{
	lua_Number interp, jit, profiled;
	int baseline;
	if (!run("interpreter", 0, 0, &interp) || !run("JIT", 1, 0, &jit) ||
		!run("profiled JIT", 1, 1, &profiled))
		return 1;
	if (jit != interp || profiled != interp) {
		printf("FAIL: checksum mismatch: interpreter %.0f, JIT %.0f, profiled JIT %.0f\n",
			interp, jit, profiled);
		return 1;
	}
	if (!check_hooks("count-only, rearmed", LUA_MASKCOUNT, 2) ||
		!check_hooks("line hook", LUA_MASKLINE, 0))
		return 1;
	baseline = line_events;
	if (!check_hooks("profiled line hook", LUA_MASKLINE, 1))
		return 1;
	if (!baseline || line_events != baseline) {
		printf("FAIL: line events without profile %d, with profile %d\n", baseline, line_events);
		return 1;
	}
	return 0;
}
