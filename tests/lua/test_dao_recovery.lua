-- The player machine refreshes and expires its own speed effect; emission cleanup remains on authority.
local modes = dofile("tests/lua/support/modes.lua")
dofile("tests/lua/support/script_sets.lua")

local function slice(s, first, last)
	local a = assert(s:find(first, 1, true), first)
	local b = assert(s:find(last, a, true), last)
	return s:sub(a, b - 1)
end

local function gamma_dao()
	local file = assert(io.open(build_script("gamma", "drx_da_main"), "rb"))
	local src = file:read("*a")
	file:close()
	local deps = [[
local min, random = math.min, function() return 1 end
local function get_time_elapsed() return time_global() / 1000 end
local time_elapsed = 0
timed_effects = {}
]]
	local body = deps .. slice(src, "local CreateTimeEvent =", "local process_queue =") ..
		slice(src, "local add_speed =", "-- MCM") ..
		slice(src, "local default_smoothing =", "local get_safe_sound_object =") ..
		slice(src, "function add_simple_timed_effect(", "-- Callbacks") ..
		"anomalies_near_actor_functions = {\n" ..
		slice(src, "\tzone_mine_green_dragon = function(", "\t-- Radar, negative psy aura") .. "}\n" ..
		slice(src, "local actor_on_update_time =", "function actor_on_item_take(")
	local writes = 0
	local da = setmetatable({
		init_anomaly_table_on_level = function() end,
		build_anomalies_pos_tree = function() end,
		clean_dynamic_anomalies_global = function() writes = writes + 1 end,
	}, { __index = _G })
	setfenv(assert(loadstring(body, "@drx_da_main.script")), da)()
	return da, function() return writes end
end

local function run(tag, mode, leads, player)
	MODE = mode
	local passes, fails = PASSES or 0, FAILS or 0
	dofile("tests/lua/support/stubs_mods.lua")
	PASSES, FAILS = passes, fails
	local base_runs = coop.route.runs
	coop.route.runs = function(domain) return (leads and domain == "level") or base_runs(domain) end
	if script_variant() == "anomaly" then
		load_script("coop_route").install()
		local calls = 0
		local stock_timer = from_script("treasure_manager", "return function(tick) tick(); return true end")
		CreateTimeEvent("zone_mine_green_dragon_speed", "test", 0, stock_timer, function() calls = calls + 1 end)
		run_time_events(0)
		check(rawget(_G, "drx_da_main") == nil, tag .. ": plain Anomaly does not load DAO")
		check(calls == (mode == "client" and 0 or 1), tag .. ": plain Anomaly keeps the stock timer's authority route")
		return
	end

	local events = load_script("demonized_time_events", build_script("gamma", "demonized_time_events"))
	function empty_table(t) for k in pairs(t) do t[k] = nil end end
	function device() return { time_delta = 100 } end
	local speed = load_script("speed", build_script("gamma", "speed"))
	local removed, remove_speed = nil, speed.remove_speed
	speed.remove_speed = function(key)
		removed = key
		return remove_speed(key)
	end
	load_script("coop_route").install()
	local da, emission_writes = gamma_dao()
	da.actor_on_interaction("anomalies", nil, "emission_end")
	if player then
		local baseline, current
		db.actor = {
			set_actor_run_coef = function(_, coef) current = coef end,
			set_actor_runback_coef = function() end,
			set_actor_sprint_koef = function() end,
		}
		speed.add_speed("baseline_probe", 1, false, true)
		baseline = current
		local refresh = da.anomalies_near_actor_functions.zone_mine_green_dragon
		da.actor_on_update()
		for _ = 1, 30 do
			refresh()
			NOW = NOW + 100
			da.actor_on_update()
			events.ProcessEventQueue()
		end
		check(current < baseline and removed == nil, tag .. ": field refresh keeps the local slowdown active")
		-- The client adapter already drives this update locally; stop refreshing and let DAO expire the effect.
		NOW = NOW + 1200
		da.actor_on_update()
		events.ProcessEventQueue()
		for _ = 1, 100 do
			NOW = NOW + 100
			events.ProcessEventQueue()
		end
		check(removed == "zone_mine_green_dragon_speed" and current == baseline,
			tag .. ": recovery runs locally and removes the speed key")
	else
		NOW = NOW + 600
		events.ProcessEventQueue()
	end
	check(emission_writes() == (mode == "client" and 0 or 1), tag .. ": emission cleanup keeps its authority route")
end

for _, set in ipairs(modes.names()) do
	if set == "hostplay" then
		run("Co-op guest", "client", false, true)
		run("Co-op host", "host", true, true)
	elseif set == "srv_map" then
		run("Server player client", "client", false, true)
		run("Server map leader", "host", true, false)
	elseif set == "srv_world" then
		run("Server world decider", "host", false, false)
	else
		run("Single player", "sp", false, true)
	end
end
done("Green Dragon recovery")
