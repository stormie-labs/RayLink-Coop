#include <stdio.h>

#include "lua.h"
#include "lauxlib.h"
#include "lualib.h"
#include "lj_obj.h"
#include "lj_gc.h"

enum { userdata_count = 1200, step_limit = 10000 };

struct tally
{
  int finalized;
  int foreign;
  int duplicate;
  unsigned char seen[userdata_count];
};

struct payload
{
  struct tally *owner;
  int index;
};

static int finalize(lua_State *L)
{
  struct tally *self = lua_touserdata(L, lua_upvalueindex(1));
  struct payload *object = lua_touserdata(L, 1);
  if (!object || object->owner != self || object->index < 0 || object->index >= userdata_count)
    self->foreign++;
  else if (self->seen[object->index])
    self->duplicate++;
  else {
    self->seen[object->index] = 1;
    self->finalized++;
  }
  return 0;
}

static void add_userdata(lua_State *L, struct tally *owner)
{
  int i;
  lua_gc(L, LUA_GCSTOP, 0);
  lua_newtable(L);
  lua_pushlightuserdata(L, owner);
  lua_pushcclosure(L, finalize, 1);
  lua_setfield(L, 1, "__gc");
  for (i = 0; i < userdata_count; i++) {
    struct payload *object = lua_newuserdata(L, sizeof(*object));
    object->owner = owner;
    object->index = i;
    lua_pushvalue(L, 1);
    lua_setmetatable(L, -2);
    lua_pop(L, 1);
  }
  lua_settop(L, 0);
}

static int enter_separation(lua_State *L)
{
  int i;
  lua_gc(L, LUA_GCSETSTEPMUL, 1);
  for (i = 0; i < step_limit; i++) {
    lua_gc(L, LUA_GCXRSTEP, 1);
    if (G(L)->gc.state == GCSxrseparate)
      return 1;
  }
  return 0;
}

static int finalized_own_objects(const struct tally *result)
{
  return result->finalized == userdata_count && result->foreign == 0 && result->duplicate == 0;
}

static int test_userdata_byte_accounting(void)
{
  lua_State *a = luaL_newstate(), *b = luaL_newstate();
  int a_base, b_base, a_bytes, b_bytes, ok;
  if (!a || !b) {
    if (a)
      lua_close(a);
    if (b)
      lua_close(b);
    return 0;
  }
  a_base = lua_gc(a, LUA_GCXRUDATABYTES, 0);
  b_base = lua_gc(b, LUA_GCXRUDATABYTES, 0);
  lua_gc(a, LUA_GCSTOP, 0);
  lua_gc(b, LUA_GCSTOP, 0);
  lua_newuserdata(a, 13);
  lua_pop(a, 1);
  lua_newuserdata(a, 29);
  lua_pop(a, 1);
  lua_newuserdata(b, 17);
  lua_pop(b, 1);
  a_bytes = lua_gc(a, LUA_GCXRUDATABYTES, 0);
  b_bytes = lua_gc(b, LUA_GCXRUDATABYTES, 0);
  ok = a_bytes - a_base == (int)(2 * sizeof(GCudata) + 42) &&
       b_bytes - b_base == (int)(sizeof(GCudata) + 17);
  lua_gc(a, LUA_GCCOLLECT, 0);
  lua_gc(b, LUA_GCCOLLECT, 0);
  ok = ok && lua_gc(a, LUA_GCXRUDATABYTES, 0) == a_base &&
       lua_gc(b, LUA_GCXRUDATABYTES, 0) == b_base;
  printf("userdata byte accounting: %s\n", ok ? "ok" : "FAILED");
  lua_close(a);
  lua_close(b);
  return ok;
}

static int read_weak_gc_snapshot(lua_State *L, int result[3])
{
  lua_getglobal(L, "snapshot");
  if (lua_pcall(L, 0, 3, 0) == 0) {
    result[0] = lua_toboolean(L, -3);
    result[1] = lua_toboolean(L, -2);
    result[2] = (int)lua_tointeger(L, -1);
    lua_pop(L, 3);
    return 1;
  }
  lua_pop(L, 1);
  return 0;
}

static int run_weak_gc_observation(int mode, int result[9])
{
  static const char script[] =
    "local finalized = 0\n"
    "local weak_values = setmetatable({}, { __mode = 'v' })\n"
    "local weak_keys = setmetatable({}, { __mode = 'k' })\n"
    "do\n"
    "  local value = newproxy(true)\n"
    "  getmetatable(value).__gc = function() finalized = finalized + 1 end\n"
    "  weak_values[1] = value\n"
    "  weak_keys[value] = true\n"
    "end\n"
    "local padding = {}\n"
    "for i = 1, 1200 do\n"
    "  local item = newproxy(true)\n"
    "  getmetatable(item).__gc = function() finalized = finalized + 1 end\n"
    "  padding[i] = item\n"
    "end\n"
    "padding = nil\n"
    "_G.snapshot = function()\n"
    "  return weak_values[1] ~= nil, next(weak_keys) ~= nil, finalized\n"
    "end\n";
  lua_State *L = luaL_newstate();
  int i, ok = 0;
  if (!L)
    return 0;
  luaL_openlibs(L);
  lua_gc(L, LUA_GCSTOP, 0);
  if (luaL_dostring(L, script) != 0) {
    fprintf(stderr, "weak GC setup failed: %s\n", lua_isstring(L, -1) ? lua_tostring(L, -1) : "?");
    lua_close(L);
    return 0;
  }
  lua_gc(L, LUA_GCXRDEFER, mode);
  lua_gc(L, LUA_GCRESTART, 0);
  if (mode == 2) {
    for (i = 0; i < step_limit && G(L)->gc.state != GCSxrseparate; i++)
      lua_gc(L, LUA_GCXRSTEP, 1);
    if (G(L)->gc.state != GCSxrseparate || !read_weak_gc_snapshot(L, result + 6)) {
      fprintf(stderr, "incremental GC did not reach userdata separation: state %d after %d steps\n",
        G(L)->gc.state, i);
      goto done;
    }
  }
  lua_gc(L, LUA_GCCOLLECT, 0);
  if (!read_weak_gc_snapshot(L, result))
    goto done;
  lua_gc(L, LUA_GCCOLLECT, 0);
  if (!read_weak_gc_snapshot(L, result + 3))
    goto done;
  ok = 1;
done:
  lua_gc(L, LUA_GCXRDEFER, 0);
  lua_close(L);
  return ok;
}

static int test_weak_gc_semantics_match_incremental_separation(void)
{
  int legacy[9] = {0}, incremental[9] = {0}, i, ok;
  if (!run_weak_gc_observation(0, legacy) || !run_weak_gc_observation(2, incremental))
    return 0;
  ok = incremental[6] == 0 && incremental[7] == 1 && incremental[8] == 0 &&
       incremental[2] > 0 && incremental[5] > 0;
  for (i = 0; i < 6; i++)
    ok = ok && legacy[i] == incremental[i];
  printf("weak table/finalizer semantics: legacy %d/%d/%d then %d/%d/%d, "
    "incremental atomic %d/%d/%d then %d/%d/%d and %d/%d/%d, %s\n",
    legacy[0], legacy[1], legacy[2], legacy[3], legacy[4], legacy[5],
    incremental[6], incremental[7], incremental[8],
    incremental[0], incremental[1], incremental[2], incremental[3], incremental[4], incremental[5],
    ok ? "match" : "FAILED");
  return ok;
}

static int test_timed_worker(int mode)
{
  struct tally count = {0};
  lua_State *L = luaL_newstate();
  int res = 0, i, ok;
  if (!L)
    return 0;
  add_userdata(L, &count);
  lua_gc(L, LUA_GCXRDEFER, mode);
  for (i = 0; i < step_limit && res == 0; i++)
    res = lua_gc(L, LUA_GCXRTIMEDSTEP, 25);

  ok = res == 2 && count.finalized == 0 && count.foreign == 0;
  if (ok) {
    ok = lua_gc(L, LUA_GCXRTIMEDSTEP, 25) == 2 && count.finalized == 0;
    for (i = 0; i < step_limit && G(L)->gc.state != GCSpause; i++)
      lua_gc(L, LUA_GCXRFINALIZE, 25);
    ok = ok && finalized_own_objects(&count) && G(L)->gc.state == GCSpause;
  }
  printf("timed worker mode %d: result %d, %d finalizers on owner, %s\n",
    mode, res, count.finalized, ok ? "ok" : "FAILED");
  lua_gc(L, LUA_GCXRDEFER, 0);
  lua_close(L);
  return ok;
}

int main(void)
{
  struct tally a_count = {0}, b_count = {0};
  lua_State *a = luaL_newstate(), *b = luaL_newstate();
  int ok;
  if (!a || !b) {
    fprintf(stderr, "failed to allocate two Lua states\n");
    return 1;
  }
  add_userdata(a, &a_count);
  add_userdata(b, &b_count);
  lua_gc(a, LUA_GCXRDEFER, 2);
  if (!enter_separation(a) || !enter_separation(b)) {
    fprintf(stderr, "failed to interleave two userdata separation phases\n");
    return 1;
  }

  /* A full collection while both cursors are active must only access its own heap. */
  lua_gc(a, LUA_GCCOLLECT, 0);
  ok = finalized_own_objects(&a_count) && b_count.finalized == 0 && b_count.foreign == 0;
  if (!ok) {
    fprintf(stderr, "first VM finalized %d objects (%d foreign); second VM finalized %d\n",
      a_count.finalized, a_count.foreign, b_count.finalized);
    return 1;
  }
  lua_close(a);
  lua_gc(b, LUA_GCCOLLECT, 0);
  lua_gc(b, LUA_GCXRDEFER, 0);
  lua_close(b);
  ok = finalized_own_objects(&a_count) && finalized_own_objects(&b_count);
  printf("VM A/B finalized %d/%d of %d objects each, foreign %d/%d, duplicate %d/%d\n",
    a_count.finalized, b_count.finalized, userdata_count, a_count.foreign, b_count.foreign,
    a_count.duplicate, b_count.duplicate);
  return ok && test_userdata_byte_accounting() && test_weak_gc_semantics_match_incremental_separation() &&
    test_timed_worker(1) && test_timed_worker(2) ? 0 : 1;
}
