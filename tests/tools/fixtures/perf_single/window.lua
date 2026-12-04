-- Exercise the two installed probes together, using only their callback and engine interfaces.
local callbacks, lines, jumps = {}, {}, {}
local now, serial, cpu, frame = 0, 0, 0, 0
local function load_probe(name)
	local env = setmetatable({}, { __index = _G })
	_G[name] = env
	setfenv(assert(loadfile("tools/stand/" .. name .. ".script")), env)()
	return env
end
function RegisterScriptCallback(name, fn)
	assert(not callbacks[name])
	callbacks[name] = fn
end
function printf(line) lines[#lines + 1] = line end
function command_line() return "-coop_perf -coop_perf_items -coop_perf_wait_peer -coop_perf_move" end
function time_global() return now end
function device() return { frame = frame } end
function get_console() return { execute = function() end } end
function profile_timer()
	local total, start = 0, nil
	return {
		start = function() start = cpu end,
		stop = function() total = total + cpu - start end,
		time = function() return total end,
	}
end
coop = {
	players = function() return { { id = 1, nick = "other" }, { id = 2, nick = "perf_guest" } } end,
	join_generation = function(id) return id == 2 and serial or 99 end,
}
function vector()
	return {
		set = function(v, x, y, z) v.x, v.y, v.z = x, y, z; return v end,
		distance_to = function(v, w) return math.sqrt((v.x-w.x)^2 + (v.y-w.y)^2 + (v.z-w.z)^2) end,
	}
end
local a = vector():set(2, 1, 3)
local b = vector():set(152, 1, 4)
db = { actor = {
	position = function() return a end,
	set_actor_position = function(_, v) jumps[#jumps + 1] = v end,
} }
level = {
	get_nearby_vertices = function() return { [4] = true, [3] = true } end,
	vertex_position = function(id) return id == 3 and b or vector():set(152, 1, 2) end,
}

local function sync(cost)
	cpu = cpu + cost
	return nil, "second", cost
end
local function spawned(cost) return sync(cost) end
local parts_asked = {}
local function retry(id) return parts_asked[id] end
local function update() cpu = cpu + 1 end
local actor = function() update() end
local lists = { game_object_on_net_spawn = { [spawned] = 3, [retry] = 9 }, actor_on_update = { [actor] = 1 } }
coop_route = {
	intercepts = function() return lists end,
	handlers_from = function(name, script)
		assert(script == "coop_mods_item_state")
		return name == "actor_on_update" and { actor } or { spawned, retry }
	end,
}

local items = load_probe("coop_zz_perf_items")
local probe = load_probe("coop_zz_perf")
items.on_game_start()
probe.on_game_start()
callbacks.actor_on_first_update()
local timed_spawn
for fn, priority in pairs(lists.game_object_on_net_spawn) do
	if priority == 3 then timed_spawn = fn end
end
assert(timed_spawn and timed_spawn ~= spawned)
local function tick(ms, gen)
	now, serial, frame = ms, gen, frame + 1
	callbacks.actor_on_update()
end
local function count(text)
	local n = 0
	for _, line in ipairs(lines) do if line:find(text, 1, true) then n = n + 1 end end
	return n
end
tick(0, 0)
tick(30000, 0)
tick(31000, 1)
tick(50000, 2)
tick(69999, 2)
assert(count("[coop-perf] host world ready") == 1 and count("[coop-perf] armed") == 0)
timed_spawn(1000)
tick(70000, 2)
assert(count("[coop-perf] armed") == 1 and #jumps == 0)
local first, second, third = timed_spawn(4)
assert(first == nil and second == "second" and third == 4)
timed_spawn(7)
timed_spawn(15)
tick(70100, 2)
timed_spawn(10)
tick(80000, 2)
assert(count("sync_spawned: 0.036 ms, 4 calls, 9.00 us/call") == 1)
assert(count("worst 15.00 us, max 3 calls/frame") == 1 and count("parts retry:") == 1)
assert(count("guest live through sample 1") == 1 and jumps[1] == b)
tick(81000, 0)
tick(82000, 3)
tick(90000, 3)
assert(count("guest live through sample 2") == 0 and count("guest lost") == 1)
assert(count("last sample max 3 calls/frame") == 1 and count("last sample max 0 calls/frame") >= 1)
assert(jumps[2]:distance_to(a) == 0 and count("[coop-perf] move a=") == 1)
print("guest warm-up, continuous join, movement and spawn counters passed")
