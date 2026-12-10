#include <stdio.h>

#include "lua.h"
#include "lauxlib.h"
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
  return ok && test_timed_worker(1) && test_timed_worker(2) ? 0 : 1;
}
