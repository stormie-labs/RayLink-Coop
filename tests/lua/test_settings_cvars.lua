-- G2-2: exercise the real settings snapshot, delta and overlay with distinct consoles.
MODE = "host"
dofile("tests/lua/support/stubs.lua")
dofile("tests/lua/support/fake_sync.lua")
load_coop_main()
local encode, decode = coop_main.encode, coop_main.decode
local modes = dofile("tests/lua/support/modes.lua")

local CVAR = "g_progressive_stamina_cost"
local PATH = "modded_exes/gameplay/gameplay_general/" .. CVAR
local SCOPE_KEY = "settings.o.modded_exes.1" -- coop_settings: the decider's stock options of the root modded_exes
local SAVE_KEY = "coop_progressive_stamina_cost"

local function load_script(w, name, optional)
	local path = "gamedata/scripts/" .. name .. ".script"
	local file = io.open(path, "r")
	if optional and not file then return end -- the regression can run against the tree before the adapter exists
	assert(file, path)
	local src = file:read("*a")
	file:close()
	local module = setmetatable({}, { __index = w })
	module.this = module
	w[name] = module
	local chunk = assert(loadstring(src, "@" .. path))
	setfenv(chunk, module)()
	return module
end

-- machine: the fake_sync machine of this process (coop.sync)
local function make_world(set, machine, cvar, saved, level_name)
	local peer = machine.peer
	local w = setmetatable({}, { __index = _G })
	w._G = w
	w.machine, w.peer, w.level_name, w.cvar, w.state = machine, machine.peer, level_name, cvar, saved or {}
	w.active, w.now, w.sent, w.callbacks, w.handlers = set ~= "none", 100000, {}, {}, {}
	w.commands, w.config_saves, w.players = {}, {}, {}
	w.db = { actor = {} }
	w.printf = function() end
	local console = {}
	function console:get_integer(name)
		assert(name == CVAR)
		return w.cvar
	end
	function console:execute(command)
		w.commands[#w.commands + 1] = command
		local v = command:match("^" .. CVAR .. " ([01])$")
		assert(v, "unexpected console command " .. command)
		w.cvar = tonumber(v)
	end
	w.get_console = function() return console end
	w.exec_console_cmd = function(command)
		if command == "cfg_save" then
			w.config_saves[#w.config_saves + 1] = w.cvar
		else
			console:execute(command)
		end
	end
	w.coop = {
		is_active = function() return w.active end,
		is_live = function() return w.active end,
		is_host = function() return w.active and peer == 0 end,
		is_client = function() return w.active and peer ~= 0 and set ~= "srv_map" end,
		is_dedicated = function() return set == "srv_world" end,
		players = function() return w.players end,
		send_event = function(name, payload, target)
			w.sent[#w.sent + 1] = { name = name, payload = payload, target = target }
			return true
		end,
		sync = machine.sync,
		game = { set_cvars = function() error("the Lua adapter must not use the engine whitelist") end },
	}
	w.coop_main = {
		encode = encode, decode = decode,
		add_event_handler = function(name, fn)
			w.handlers[name] = w.handlers[name] or {}
			table.insert(w.handlers[name], fn)
		end,
	}
	w.time_global = function() return w.now end
	w.RegisterScriptCallback = function(name, fn)
		w.callbacks[name] = w.callbacks[name] or {}
		table.insert(w.callbacks[name], fn)
	end
	w.SendScriptCallback = function(name, ...)
		for _, fn in ipairs(w.callbacks[name] or {}) do fn(...) end
	end
	w.alife_storage_manager = { get_state = function() return w.state end }
	w.ini_file_ex = {
		collect_section = function(self, section)
			local result = {}
			for k, v in pairs(self.data[section] or {}) do result[k] = v end
			return result
		end,
		r_value = function(self, section, key) return (self.data[section] or {})[key] end,
		w_value = function(self, section, key, value) self.data[section][key] = value end,
		save = function() end,
	}
	w.axr_main = { config = setmetatable({ data = { options = {}, mcm = {} } }, { __index = w.ini_file_ex }) }

	load_script(w, "coop_util")
	local facade = load_script(w, "coop_mode")
	local answers = { applies = function() return w.active end }
	if w.coop.is_client() then
		answers.decides_world = function() return false end
		answers.actor_is_player = function() return true end
		answers.leads_here = function() return false end
		answers.is_player_mirror = function() return true end
	end
	modes.install(facade, set, answers)
	load_script(w, "coop_mods_core")
	load_script(w, "coop_option_class")
	load_script(w, "coop_option_values")
	load_script(w, "coop_option_choice")
	load_script(w, "coop_option_defaults")
	load_script(w, "coop_settings").on_game_start()
	local adapter = load_script(w, "coop_settings_cvars", true)
	if adapter then adapter.on_game_start() end
	w.SendScriptCallback("load_state", w.state)
	return w
end

local function tick(w)
	w.now = w.now + 3500
	w.SendScriptCallback("actor_on_update")
end

-- the decider's value of the option in the scope it shares (coop.sync "session")
local function shared_value(world)
	local t = world.machine.sync.get("session", SCOPE_KEY)
	return t and t[PATH]
end

-- the decider ticks, coop.sync delivers, the players tick: -> the decider's value in the scope
local function share(world, ...)
	tick(world)
	fake_sync.pump()
	for _, p in ipairs({ ... }) do tick(p) end
	return shared_value(world)
end

local function hostplay()
	local hm, cm = fake_sync.machines(2)
	local host = make_world("hostplay", hm, 1)
	local client = make_world("hostplay", cm, 0)
	host.players = { { id = host.peer }, { id = client.peer } }
	host.axr_main.config.data.options[PATH] = "0" -- stale AXR data must not be the source
	check(share(host, client) == "1" and client.cvar == 1,
		"co-op join uses effective host 1 rather than stale AXR 0 or client 0")
	check(host.axr_main.config.data.options[PATH] == "0" and client.axr_main.config.data.options[PATH] == nil,
		"the existing settings channel does not write AXR on either player")

	client.exec_console_cmd("cfg_save")
	check(client.config_saves[1] == 0 and client.cvar == 1,
		"the options menu saves the personal value while gameplay keeps the host rule")

	local refused = fake_sync.as(cm, function() return cm.sync.set("session", SCOPE_KEY, { [PATH] = "0" }) end)
	fake_sync.pump()
	tick(client)
	check(refused == false and client.cvar == 1, "a player cannot set a world CVar (the scope is the decider's)")
	local commands = #client.commands
	fake_sync.as(hm, function() hm.sync.set("session", SCOPE_KEY, { [PATH] = "0;cfg_save" }) end)
	fake_sync.pump()
	tick(client)
	check(client.cvar == 1 and #client.commands == commands, "a malformed world value cannot become a console command")

	host.cvar = 0
	check(share(host, client) == "0" and client.cvar == 0, "the next share carries a live host change to 0")
	host.cvar = 1
	check(share(host, client) == "1" and client.cvar == 1,
		"another share applies 1 without recapturing the personal value")

	client.active = false
	tick(client)
	check(client.cvar == 0, "leaving co-op restores the starting CVar without waiting for a new world")
end

local function srv_world()
	local wm, m1, m2 = fake_sync.machines(3)
	local world = make_world("srv_world", wm, 0, { [SAVE_KEY] = 1 })
	local first = make_world("srv_world", m1, 0, nil, "escape")
	local second = make_world("srv_world", m2, 1, nil, "escape")
	world.players = { { id = first.peer, level = first.level_name }, { id = second.peer, level = second.level_name } }
	check(share(world, first, second) == "1" and first.cvar == 1 and second.cvar == 1,
		"server uses the stored world rule over its machine default for players on one map")
	check(world.state[SAVE_KEY] == 1 and world.cvar == 1, "startup loads the stored rule into the world console")

	second.level_name = "garbage"
	world.players[2].level = second.level_name
	world.cvar = 0 -- a local administration change on the world server
	check(share(world, first, second) == "0" and first.cvar == 0 and second.cvar == 0,
		"server distributes the changed rule to players on two distinct maps")
	local saved = {}
	world.SendScriptCallback("save_state", saved)
	check(saved[SAVE_KEY] == 0, "the changed world rule is saved as 0")
	local rm, r1 = fake_sync.machines(2)
	local restarted = make_world("srv_world", rm, 1, saved)
	local joined = make_world("srv_world", r1, 1, nil, "garbage")
	check(share(restarted, joined) == "0" and joined.cvar == 0,
		"server restart uses the persisted 0 over a different machine default")

	-- The actor is destroyed before the old Lua state is discarded on a map load.
	second.SendScriptCallback("actor_on_net_destroy")
	check(second.cvar == 1, "actor teardown restores the player's local console before a map load")
	local reloaded = make_world("srv_world", m2, second.cvar, nil, "garbage")
	tick(reloaded)
	check(reloaded.cvar == 0, "after a map load the scope the engine keeps reapplies the rule at the first update")
	reloaded.active = false
	reloaded.SendScriptCallback("actor_on_net_destroy")
	check(reloaded.cvar == 1, "disconnect teardown restores personal 1 without another update")
	first.active = false
	tick(first)
	check(first.cvar == 0, "the first player keeps personal 0 after disconnect")
end

local function srv_map()
	local wm, mm = fake_sync.machines(2)
	fake_sync.as(wm, function() wm.sync.set("session", SCOPE_KEY, { [PATH] = "1" }) end)
	fake_sync.pump()
	local map = make_world("srv_map", mm, 0)
	map.axr_main.config.data.options[PATH] = "0"
	tick(map)
	local saved = {}
	map.SendScriptCallback("save_state", saved)
	check(map.cvar == 0 and #map.commands == 0, "the map server does not have a player's CVar to override")
	check(#map.sent == 0 and saved[SAVE_KEY] == nil, "the map server neither publishes nor stores the world's rule")
end

local function solo()
	local player = make_world("none", fake_sync.single(), 1)
	player.exec_console_cmd(CVAR .. " 0")
	player.exec_console_cmd("cfg_save")
	player.SendScriptCallback("on_option_change")
	tick(player)
	player.SendScriptCallback("actor_on_net_destroy")
	local saved = {}
	player.SendScriptCallback("save_state", saved)
	check(player.cvar == 0 and #player.commands == 1 and player.config_saves[1] == 0,
		"single player keeps the stock console, options save and actor teardown behavior")
	check(#player.sent == 0 and saved[SAVE_KEY] == nil, "single player sends no settings and adds no world rule")
end

local scenarios = { hostplay = hostplay, srv_world = srv_world, srv_map = srv_map, none = solo }
for _, name in ipairs(modes.names()) do scenarios[name]() end
print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
