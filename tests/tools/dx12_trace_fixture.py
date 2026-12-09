def sample(i):
    start = i * 10000 + 1
    row = dict(frame=i, hz=1000000, start=start, end=start + 8000 + i,
               join_start=start + 7500, join_end=start + 7800, tid=1, fence=i + 1,
               marked_gpu_us=6500, fence_wait_total_us=10 * i)
    for name in ("move", "render", "output", "sound", "static", "dynamic", "portal", "sun", "combine",
                 "game", "bones", "lua_gc", "pre_render", "transforms"):
        row[name + "_start"] = start + 100
        row[name + "_end"] = start + 7400
    for name in ("game", "bones", "lua_gc", "pre_render", "transforms"):
        row[name + "_queue"] = start + 50
        row[name + "_tid"] = 2
    return row
