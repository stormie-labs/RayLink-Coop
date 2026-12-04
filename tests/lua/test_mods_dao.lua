-- The adapter of 234- Dynamic Anomalies Overhaul (coop_mods_dao). The "Ghost" of Dynamic Anomalies Overhaul (drx_da_main anomalies_spawn_functions.zone_mine_ghost)
-- rolled its own path on every machine and stepped it by its own frame time; that zone is also each player's own anomaly
-- damage. Now the process that leads the map rolls the path with DAO's own choices and hands it to the engine
-- (coop.loop_path), which moves the Ghost and its copies using the section's rule registered through coop.loop_path_rule.
-- The engine path tests cover the points at two frame rates and for a late player. Only the map leader rolls a path.
-- Single player uses DAO's own handler. The fixture runs DAO's mod function and records the engine calls.
-- Runs once per answer set of the facade coop_mode (COOP_LUA_MODE): hostplay (co-op host, and a co-op client by override),
-- srv_map (map server, and a server player by override), srv_world (the world server), none (single player).
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
local modes = dofile("tests/lua/support/modes.lua")
dofile("tests/lua/support/script_sets.lua")

local function source(name)
	local path = build_script("gamma", name)
	local f = assert(io.open(path, "rb"), path)
	local s = f:read("*a")
	f:close()
	return s
end
local function slice(s, first, last)
	local a = assert(s:find(first, 1, true), first)
	local b = assert(s:find(last, a, true), last)
	return s:sub(a, b - 1)
end

-- drx_da_main as GAMMA loads it: its callbacks (register_callback / unregister_callback) and its spawn and destroy functions,
-- with the file locals they use.
GROUND_Y = 1.75
FRAME_MS = 16
RANDOM_CALLS = 0
function random_choice(...)
	RANDOM_CALLS = RANDOM_CALLS + 1
	local a = { ... }
	return a[math.random(1, #a)]
end
level.vertex_id = function() return 7 end
level.vertex_position = function() return vec3(0, GROUND_Y, 0) end
function device() return { time_delta = FRAME_MS } end
do
	local src = source("drx_da_main")
	local pre = [[
local random = function(...) RANDOM_CALLS = RANDOM_CALLS + 1 return math.random(...) end
local abs, min, floor = math.abs, math.min, math.floor
local level_vertex_id = level.vertex_id
local level_vertex_position = level.vertex_position
anomalies_vars = { sin_lut = {}, cos_lut = {} }
for i = 0, 360 do anomalies_vars.sin_lut[i] = math.sin(i * 0.0174533) anomalies_vars.cos_lut[i] = math.cos(i * 0.0174533) end
]]
	local body = pre .. slice(src, "\ncallbacks = {}", "-- Get psy table") ..
		slice(src, "anomalies_spawn_functions = {", "anomaly_detector_ignore = {")
	local m = setmetatable({}, { __index = _G })
	rawset(_G, "drx_da_main", m)
	local f = assert(loadstring(body, "@drx_da_main.script"))
	setfenv(f, m)
	f()
end
local DA = drx_da_main
local DAO_SPAWN = DA.anomalies_spawn_functions.zone_mine_ghost

-- The path stub records the call and returns ZONE_PATH_OK. The shared stub keeps the section rule in LOOP_RULES.
ZONE_PATHS = {}
ZONE_PATH_OK = true
local function engine_path(...)
	ZONE_PATHS[#ZONE_PATHS + 1] = { ... }
	return ZONE_PATH_OK
end
coop.loop_path = engine_path

-- DAO's psy impact on its own table (drx_da_main.change_psy_health) and the psy health the player has (arszi_psy)
PSY_DAO, PSY_PLAYER = {}, {}
function DA.change_psy_health(amount) PSY_DAO[#PSY_DAO + 1] = amount end
arszi_psy = { change_psy_health = function(amount) PSY_PLAYER[#PSY_PLAYER + 1] = amount end }

make_actor()
AddScriptCallback("actor_on_before_hit")
start_all()
local before_hit = axr_main.count("actor_on_before_hit")
local before_start = axr_main.count("actor_on_update")
local loaded = pcall(load_script, "coop_mods_dao")
check(loaded, "coop_mods_dao loads")
if loaded then coop_mods_dao.on_game_start() end
do
	local r = LOOP_RULES.zone_mine_ghost
	check(r ~= nil and r.tick_ms == 22 and r.rad_per_degree == 0.0174533 and r.max_step_y == 0.5 and r.min_amplitude == 0.5
		and r.max_amplitude == 3.0 and r.max_i_step == 3 and r.max_j_step == 4 and r.reach == 10,
		"the adapter registers DAO's numbers of the Ghost's path on every machine")
end
check(axr_main.count("actor_on_update") == before_start + 1, "DAO registers exactly one frame callback")
check(axr_main.count("actor_on_before_hit") == before_hit + 1, "DAO registers exactly one hit callback")

-- a Ghost as its binder holds it (bind_anomaly_field net_spawn: spawn_position = object:position())
local function ghost(pos)
	local _, obj = spawn("zone_mine_ghost", pos or vec3(10, 2, 30))
	obj.moves = 0
	obj.name = function(self) return "zone_mine_ghost_" .. self._id end
	obj.set_anomaly_position = function(self, v)
		self.moves = self.moves + 1
		self._pos = vector():set(v)
	end
	return { object = obj, section = "zone_mine_ghost", spawn_position = obj:position() }, obj
end
local function net_spawn(b) DA.anomalies_spawn_functions[b.section](b) end
local function net_destroy(b) DA.anomalies_destroy_functions[b.section](b) end
local function frames(n, ms)
	for _ = 1, n do
		NOW = NOW + ms
		FRAME_MS = ms
		SendScriptCallback("actor_on_update")
	end
end
local function stock_wander(obj) return DA.callbacks[obj:name()] ~= nil end
local function reset_counts()
	ZONE_PATHS = {}
	RANDOM_CALLS = 0
	ZONE_PATH_OK = true
	coop.loop_path = engine_path
end

-- the values DAO rolls (:2413-2432): what the engine accepts
local J_OF = { [1] = { [2] = true, [3] = true }, [2] = { [1] = true, [3] = true }, [3] = { [2] = true, [4] = true } }
local function rolled_like_dao(c, b)
	local id, x, y, z, i0, is, js, xm, zm = unpack(c)
	local sp = b.spawn_position
	local function amp(v) return type(v) == "number" and math.abs(v) >= 0.5 and math.abs(v) <= 3.0 end
	return id == b.object:id() and x == sp.x and y == sp.y and z == sp.z and (i0 == 0 or i0 == 45 or i0 == 90 or i0 == 135 or
		i0 == 180) and J_OF[is] ~= nil and J_OF[is][js] == true and amp(xm) and amp(zm)
end

-- The process that leads the map: one roll, handed to the engine; no wander of its own in Lua.
local function decider_case(tag)
	reset_counts()
	local b, obj = ghost()
	net_spawn(b)
	check(#ZONE_PATHS == 1, tag .. ": the path goes to the engine once (" .. #ZONE_PATHS .. ")")
	check(ZONE_PATHS[1] ~= nil and rolled_like_dao(ZONE_PATHS[1], b),
		tag .. ": the zone, its spawn point and a roll DAO makes (" .. table.concat(ZONE_PATHS[1] or {}, " ") .. ")")
	check(not stock_wander(obj), tag .. ": no Lua wander of its own (the engine moves the zone)")
	frames(30, 16)
	check(obj.moves == 0, tag .. ": Lua does not move the zone (" .. obj.moves .. ")")
	net_destroy(b)
	check(not stock_wander(obj), tag .. ": destroyed: nothing left registered")

	-- a Ghost that was online before the session (single player, then hosting): DAO's own wander is taken back and the
	-- engine gets a path around its spawn point, not around where it has wandered to
	reset_counts()
	MODE = "sp"
	b, obj = ghost(vec3(-40, 5, 12))
	net_spawn(b)
	check(stock_wander(obj), tag .. ": before the session DAO's own wander runs")
	frames(10, 33)
	check(obj.moves > 0, tag .. ": and moves the zone")
	MODE = "host"
	frames(1, 16)
	check(not stock_wander(obj), tag .. ": the session took DAO's wander back")
	check(#ZONE_PATHS == 1 and rolled_like_dao(ZONE_PATHS[1], b),
		tag .. ": and gave the engine a path around the spawn point (" .. #ZONE_PATHS .. ")")
	frames(5, 16)
	check(#ZONE_PATHS == 1, tag .. ": once (" .. #ZONE_PATHS .. ")")
	-- the session is over (the host plays on alone): DAO's wander again
	MODE = "sp"
	frames(1, 16)
	check(stock_wander(obj), tag .. ": after the session DAO's own wander is back")
	MODE = "host"
	frames(1, 16)
	net_destroy(b)

	-- the engine refuses the path: DAO's own wander here, counted
	reset_counts()
	ZONE_PATH_OK = false
	b, obj = ghost()
	net_spawn(b)
	check(#ZONE_PATHS == 1 and stock_wander(obj), tag .. ": a refused path: DAO's own wander on this machine")
	net_destroy(b)
	reset_counts()
end

-- A player's machine (or the world server): nothing rolled, nothing registered, the zone not moved by Lua.
local function quiet_case(tag)
	reset_counts()
	local b, obj = ghost()
	net_spawn(b)
	check(#ZONE_PATHS == 0, tag .. ": no path of its own (" .. #ZONE_PATHS .. ")")
	check(RANDOM_CALLS == 0, tag .. ": no roll of its own (" .. RANDOM_CALLS .. " random calls)")
	check(not stock_wander(obj), tag .. ": no Lua wander")
	frames(30, 16)
	check(obj.moves == 0, tag .. ": Lua does not move the zone (" .. obj.moves .. ")")
	net_destroy(b)
end

local MIRROR = { leads_here = function() return false end, is_player_mirror = function() return true end,
	decides_world = function() return false end, actor_is_player = function() return true end }

for _, name in ipairs(modes.names()) do
	print("== DAO Ghost path (" .. name .. ")")
	if name == "hostplay" then
		MODE = "client"
		modes.install(coop_mode, name, MIRROR)
		quiet_case("co-op client")
		MODE = "host"
		modes.install(coop_mode, name)
		decider_case("co-op host")
	elseif name == "srv_map" then
		MODE = "client"
		modes.install(coop_mode, name, MIRROR)
		quiet_case("server player")
		MODE = "host"
		modes.install(coop_mode, name)
		decider_case("map server")
	elseif name == "srv_world" then
		MODE = "host"
		modes.install(coop_mode, name)
		quiet_case("world server")
	else
		-- single player: DAO's own function, exactly
		MODE = "sp"
		modes.install(coop_mode, name)
		reset_counts()
		local b, obj = ghost()
		net_spawn(b)
		check(#ZONE_PATHS == 0, "single player: no engine path")
		check(stock_wander(obj), "single player: DAO's own wander")
		check(RANDOM_CALLS > 0, "single player: DAO's own roll")
		frames(20, 33)
		check(obj.moves == 20, "single player: DAO moves the zone every frame (" .. obj.moves .. ")")
		net_destroy(b)
		check(not stock_wander(obj), "single player: DAO's destroy unregisters it")
		check(DA.anomalies_spawn_functions.zone_mine_ghost ~= DAO_SPAWN or not loaded,
			"single player: the function is wrapped (and calls DAO's own)")
	end
end

-- on_game_start never throws, also without DAO
do
	local saved = rawget(_G, "drx_da_main")
	rawset(_G, "drx_da_main", nil)
	local ok, err = pcall(function() if loaded then coop_mods_dao.on_game_start() end end)
	check(ok, "on_game_start without DAO does not throw (" .. tostring(err) .. ")")
	rawset(_G, "drx_da_main", saved)
end

-- Psy impact: on a player's machine DAO's change goes to the psy health the player has; the map's leader and single player
-- keep DAO's own table.
for _, name in ipairs(modes.names()) do
	print("== DAO psy impact (" .. name .. ")")
	PSY_DAO, PSY_PLAYER = {}, {}
	if name == "none" then
		MODE = "sp"
		modes.install(coop_mode, name)
		drx_da_main.change_psy_health(-0.01)
		check(#PSY_DAO == 1 and #PSY_PLAYER == 0, "single player: DAO's own psy table")
	else
		MODE = "client"
		modes.install(coop_mode, name, MIRROR)
		drx_da_main.change_psy_health(-0.02)
		check(#PSY_DAO == 0 and PSY_PLAYER[1] == -0.02, name .. ": a player's machine changes the player's own psy health")
		MODE = "host"
		modes.install(coop_mode, name)
		PSY_DAO, PSY_PLAYER = {}, {}
		drx_da_main.change_psy_health(-0.03)
		check(PSY_DAO[1] == -0.03 and #PSY_PLAYER == 0, name .. ": a process that is no player's copy keeps DAO's table")
	end
end

-- The level's row for the world's save: the adapter declares it (coop_mode.share_up); only a Server process reads the
-- share, a Co-op game has no reader. The common Server tables file no longer builds the row.
do
	print("== DAO level row")
	local entry = coop_quests_core.shared().up.dao
	check(entry ~= nil and entry.every == 5000, "the row of a level is declared to the world server every 5 s")
	if entry then
		check(debug.getinfo(entry.get, "S").source:find("coop_mods_dao", 1, true) ~= nil, "the share is the adapter's")
		local saved_levels = DA.updated_anomaly_levels
		DA.updated_anomaly_levels = { l01_escape = { time = 5, anomalies = { 9 },
			anomalies_properties = { [9] = { time_active = 7, update_time = 1, active = true } } } }
		local row = entry.get()
		check(row and row.time == 5 and row.anomalies_properties[9].time_active == 7
			and row.anomalies_properties[9].update_time == nil and row.anomalies_properties[9].active == nil,
			"a map server's row, without what the behaviours change every few seconds")
		local sim = alife()
		local level_name = sim.level_name
		sim.level_name = function(_, lid) return lid == 2 and "k00_marsh" or nil end
		local real_alife = alife
		alife = function() return sim end
		entry.set({ time = 6 }, 2)
		alife = real_alife
		sim.level_name = level_name
		check(DA.updated_anomaly_levels.k00_marsh and DA.updated_anomaly_levels.k00_marsh.time == 6,
			"the world server keeps a map server's row under its level")
		DA.updated_anomaly_levels = saved_levels
	end
	local f = assert(io.open(assert(our_file("scripts", "coop_srv_levels_tables.script")), "rb"))
	local src = f:read("*a") f:close()
	check(not src:find('share_up("dao"', 1, true) and not src:find("dao_row", 1, true),
		"coop_srv_levels_tables no longer builds or declares DAO's row (its emission roll stays)")
	check(our_file("scripts", "coop_mods_dao_fx.script") == nil, "the old adapter name is gone (one adapter per mod)")
end

-- DAO's behaviours, hit table and flash time jump are attached by its adapter.
do
	local set = modes.names()[1]
	local mirror = set == "hostplay" or set == "srv_map"
	MODE = mirror and "client" or set == "none" and "sp" or "host"
	modes.install(coop_mode, set, mirror and MIRROR or nil)
	local story = load_script("coop_quests_story")
	local qc = coop_quests_core
	local first = function() end
	DA.register_callback("actor_on_key_press", first, nil, "test_behaviour")
	local called, flash_requests, time_jumps, timed = 0, 0, 0, 0
	local zone = { id = function() return 912 end, section = function() return "zone_mine_flash" end }
	level.change_game_time = function() end
	local before_jump = story.flash_jump
	local before_request = qc.request_host_action
	if before_jump then story.flash_jump = function() time_jumps = time_jumps + 1 end end
	qc.request_host_action = function(k, t)
		if k == "flash" and t.z == 912 and t.h == 5 and t.m == 10 then flash_requests = flash_requests + 1 end
	end
	DA.anomalies_hit_functions = { zone_mine_flash = function(_, _, _, who)
		if who == db.actor then called = called + 1 end
		level.change_game_time(0, 5, 10)
	end }
	DA.actor_on_update = function() timed = timed + 1 end
	SendScriptCallback("actor_on_first_update")
	local wired = DA.callbacks.test_behaviour.func
	check(mirror and wired ~= first and debug.getinfo(wired, "S").source:find("coop_mods_dao", 1, true)
		or not mirror and wired == first, set .. ": DAO's behaviours use the adapter's callback on the client")
	local next_handler = function() end
	DA.register_callback("actor_on_key_press", next_handler, nil, "test_behaviour_next")
	check((DA.callbacks.test_behaviour_next.func ~= next_handler) == mirror,
		set .. ": new DAO behaviours are wrapped only on a client")
	SendScriptCallback("actor_on_before_hit", { draftsman = zone }, 0, 0)
	check(called == (mirror and 1 or 0), set .. ": the adapter uses DAO's hit table for its own client")
	check(flash_requests == (mirror and 1 or 0) and time_jumps == 0,
		set .. ": the flash hit requests the world's clock jump only on the client")
	if not mirror and set ~= "none" then
		DA.anomalies_hit_functions.zone_mine_flash({ draftsman = zone }, 0, 0, db.actor)
		check(time_jumps == 1, set .. ": the original flash uses the story's clock jump on the decider")
	end
	SendScriptCallback("actor_on_update")
	check(timed == (mirror and 1 or 0), set .. ": the adapter drives DAO's timed effects only on the client")
	qc.request_host_action = before_request
	story.flash_jump = before_jump
end

done("DAO adapter")

