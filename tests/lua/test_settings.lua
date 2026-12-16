-- Anomaly Coop temp test: coop_settings.script host/client sync, overlay, refusals, level loads, big sets (W3d).
-- Host and client run as two isolated "worlds" (own globals, own ini_file_ex class) in one LuaJIT state; coop.sync is
-- tests\lua\support\fake_sync.lua (the engine's rules), the decider's values travel in its scope "session".
MODE = "host"
dofile("tests/lua/support/stubs.lua")
dofile("tests/lua/support/fake_sync.lua")
load_coop_main() -- real encode/decode
local ENCODE, DECODE = coop_main.encode, coop_main.decode
local F = fake_sync
print("== settings")

-- Exercise the reader the game actually loads. Count calls outside it so its implementation stays intact.
dofile("tests/lua/support/script_sets.lua")
local source = assert(io.open(stock_script("_g"), "r"))
local method = assert(source:read("*a"):match("function ini_file_ex:collect_section%b().-\nend"))
source:close()
local stock_reader = assert(loadstring("local ini_file_ex = {}\n" .. method .. "\nreturn ini_file_ex.collect_section"))()

-- luabind-like class: methods are looked up on the class at call time, so patched methods reach old instances
local function new_ini_class()
	local cls = {}
	local mt = { __index = function(_, k) return cls[k] end }
	function cls.new(data)
		local cfg = setmetatable({ data = data, cache = {}, saves = 0, lines = 0 }, mt)
		cfg.ini = cfg
		return cfg
	end
	function cls.section_exist(self, s) return self.data[s] ~= nil end
	function cls.line_count(self, s)
		local n = 0
		for _ in pairs(self.data[s]) do n = n + 1 end
		return n
	end
	-- Both ini_file_ex variants enumerate a section in index order, starting at zero.
	function cls.r_line(self, s, i)
		if i == 0 then self.cursor = nil end
		local k, v = next(self.data[s], self.cursor)
		self.cursor = k
		self.lines = self.lines + 1
		return true, k, v
	end
	function cls.r_value(self, s, k, typ, def)
		local c = self.cache[s .. "&" .. k]
		if c then return c end
		local sec = self.data[s]
		if not (sec and sec[k] ~= nil) then return def end
		local v = sec[k]
		if typ == 1 then
			v = v == nil and def or v == "true" or false
		elseif typ == 2 then
			v = tonumber(v) or def
		end
		self.cache[s .. "&" .. k] = v
		return v == nil and def or v
	end
	function cls.w_value(self, s, k, val)
		self.cache[s .. "&" .. k] = val
		self.data[s] = self.data[s] or {}
		self.data[s][k] = val ~= nil and tostring(val) or ""
	end
	function cls.save(self) self.saves = self.saves + 1 end
	cls.collect_section = stock_reader
	return cls
end

local OPT_DEFS = {
	["gameplay/general/max_tasks"] = { val = 2, def = 2 },
	["gameplay/general/npc_loot_distance"] = { val = 2, def = 5 },
	["video/basic/fov"] = { val = 2, def = 75 },
	["alife/event/emission_state"] = { val = 1, def = true },
	["alife/event/psi_storm_state"] = { val = 1, def = true },
	["alife/event/psi_storm_frequency"] = { val = 2, def = 24 },
	["alife/event/emission_frequency"] = { val = 2, def = 24 },
}
local MCM_DEFS = { ["my_mod/general/loot_mult"] = 1, ["my_mod/hud/show_icons"] = true, ["other_mod/drop_chance"] = 0.5,
	["my_mod/general/key_heal"] = 33 }

local function make_world(role, machine, options, mcm, factors)
	local W = setmetatable({}, { __index = _G })
	W._G = W
	W.ROLE = role
	W.LIVE = true
	W.NOW = 100000
	W.SENT, W.handlers, W.cbs, W.CMDS = {}, {}, {}, {}
	W.coop = {
		is_active = function() return W.ROLE ~= "off" end,
		is_host = function() return W.ROLE == "host" end,
		is_client = function() return W.ROLE == "client" end,
		is_live = function() return W.ROLE ~= "off" and W.LIVE end,
		players = function()
			return { { id = 0, nick = "host", is_self = role == "host" }, { id = 1, nick = "cl", is_self = role == "client" } }
		end,
		send_event = function(name, payload, target)
			if #payload > 16384 then return false, "payload is larger than 16 KiB" end
			W.SENT[#W.SENT + 1] = { name = name, payload = payload, target = target }
			return true
		end,
		sync = machine.sync,
	}
	W.coop_main = {
		encode = ENCODE, decode = DECODE,
		add_event_handler = function(n, f) W.handlers[n] = f end,
	}
	W.time_global = function() return W.NOW end
	W.RegisterScriptCallback = function(n, f) W.cbs[n] = W.cbs[n] or {}; table.insert(W.cbs[n], f) end
	W.SendScriptCallback = function(n, ...)
		W.FIRED = (W.FIRED or 0) + (n == "on_option_change" and 1 or 0)
		for _, f in ipairs(W.cbs[n] or {}) do f(...) end
	end
	W.actor_menu = { set_msg = function(_, t) W.MSG = t end }
	W.db = { actor = {} }
	W.ini_file_ex = new_ini_class()
	W.axr_main = { config = W.ini_file_ex.new({ options = options, mcm = mcm }) }
	local cfg = W.axr_main.config
	W.ui_options = {
		get = function(id)
			local v = OPT_DEFS[id]
			local value = cfg:r_value("options", id, v and v.val)
			if value ~= nil then return value end
			value = v and v.def
			cfg:w_value("options", id, value)
			cfg:save()
			return value
		end,
		set = function(id, value) cfg:w_value("options", id, value); cfg:save() end,
		check_opt_table = function(id) return OPT_DEFS[id] ~= nil end,
		get_opt_table = function(id) return OPT_DEFS[id] or {} end,
	}
	local UIO = {}
	function UIO.CacheValue(self, path, opt, value, v) self.cached = { path .. "/" .. opt, value } end
	function UIO.Update(self) self.updates = (self.updates or 0) + 1 end
	function UIO.Reset_opt(self, tree, path) self.redraws = (self.redraws or 0) + 1 end
	W.ui_options.UIOptions = UIO
	W.new_menu = function()
		local o = { last_curr_tree = {}, last_path = "gameplay/general" }
		o.pending = { SetText = function(_, t) o.hint = t end }
		return setmetatable(o, { __index = function(_, k) return UIO[k] end })
	end
	W.ui_mcm = {
		get = function(id)
			local def = MCM_DEFS[id]
			local typ = type(def) == "boolean" and 1 or type(def) == "number" and 2 or 0
			local v = cfg:r_value("mcm", id, typ)
			if v == nil then return def end
			return v
		end,
		set = function(id, v) cfg:w_value("mcm", id, v) end,
	}
	W.GIVE = 0
	W.give_info = function() W.GIVE = W.GIVE + 1 end
	local gameplay, eco = factors.g, factors.e
	W.game_difficulties = {
		get_game_factor = function(k) return gameplay[k] end,
		get_eco_factor = function(k) return eco[k] end,
		set_game_factor = function(k, v)
			if gameplay[k] ~= v then W.give_info("diff_gameplay_flag_change") end
			gameplay[k] = v
			W.CMDS[#W.CMDS + 1] = "g:" .. k
		end,
		set_eco_factor = function(k, v)
			if eco[k] ~= v then W.give_info("diff_economy_flag_change") end
			eco[k] = v
			W.CMDS[#W.CMDS + 1] = "e:" .. k
		end,
	}
	W.STATE = { diff_game = { addon_factor = true }, diff_eco = {}, trader_buy_condition_override = factors.tbco }
	W.alife_storage_manager = { get_state = function() return W.STATE end }
	return W
end

local function load_module(W, name)
	local fh = assert(io.open(ROOT .. "scripts/" .. name .. ".script", "r"))
	local src = fh:read("*a")
	fh:close()
	local header = 'local this = {} ' .. name .. ' = this setmetatable(this, {__index = _G}) setfenv(1, this) '
	local f = assert(loadstring(header .. src, "@D:\\Games\\Anomaly\\gamedata\\scripts\\" .. name .. ".script"))
	setfenv(f, W)
	f()
	return W[name]
end

local modes = dofile("tests/lua/support/modes.lua")
local function start_mode(W)
	load_module(W, "coop_util")
	load_module(W, "coop_mods_core")
	load_module(W, "coop_settings_snapshot")
	load_module(W, "coop_option_class")
	load_module(W, "coop_option_values")
	load_module(W, "coop_option_choice")
	load_module(W, "coop_option_defaults")
	modes.live(load_module(W, "coop_mode"), function(name) return load_module(W, name) end)
end

local function tick(W, ms)
	W.NOW = W.NOW + (ms or 300)
	for _, f in ipairs(W.cbs["actor_on_update"] or {}) do f() end
end

-- the decider ticks, coop.sync delivers its changes, the client ticks (it reads the scope after a change)
local function share(H, C, ms)
	tick(H, ms)
	F.pump()
	if C then tick(C) end
end

-- every value the decider's machine holds in the scope: { ["<src>|<path>"] = value }
local function scope_of(m)
	local out, keys = {}, 0
	for key, t in pairs(m.sync.keys("session", "settings.")) do
		local src = key:match("^settings%.(%a)%.")
		if src ~= "r" then
			keys = keys + 1
			for path, v in pairs(t) do out[src .. "|" .. path] = v end
		end
	end
	return out, keys
end

local function sent_named(W, name)
	for _, e in ipairs(W.SENT) do if e.name == name then return true end end
	return false
end

local HM, CM = F.machines(2)
-- host world
local H = make_world("host", HM,
	{ ["gameplay/general/max_tasks"] = "5", ["video/basic/fov"] = "80", ["alife/event/emission_state"] = "false" },
	{ ["my_mod/general/loot_mult"] = "2", ["my_mod/hud/show_icons"] = "true", ["unknown_mod/opt"] = "x",
		["my_mod/general/key_heal"] = "44" },
	{ g = { type = 2, hit_power = 2, thirst = false, addon_factor = 7 }, e = { type = 2, buy = 1.5 }, tbco = 40 })
-- client world (its own axr_options.ltx)
local Cl = make_world("client", CM,
	{ ["gameplay/general/max_tasks"] = "2", ["video/basic/fov"] = "65", ["gameplay/general/npc_loot_distance"] = "10",
		["alife/event/emission_state"] = "true" },
	{ ["my_mod/general/loot_mult"] = "1", ["my_mod/hud/show_icons"] = "false", ["other_mod/drop_chance"] = "0.3",
		["my_mod/general/key_heal"] = "55" },
	{ g = { type = 1, hit_power = 1, thirst = true }, e = { type = 1, buy = 1 } })

start_mode(H)
start_mode(Cl)
local hs = load_module(H, "coop_settings")
local cs = load_module(Cl, "coop_settings")
hs.on_game_start()
cs.on_game_start()

-- classification
check(hs.owner_of("options", "gameplay/general/max_tasks") == "host", "stock gameplay option is host-owned")
check(hs.owner_of("options", "gameplay/general/player_name") == "player", "player name stays per player")
check(hs.owner_of("options", "video/basic/fov") == "player", "video option is per player")
check(hs.owner_of("options", "video/weather/rain_period") == "host", "weather generation is host-owned")
check(hs.owner_of("options", "control/general/mouse_sens") == "player", "controls are per player")
check(hs.owner_of("mcm", "my_mod/general/loot_mult") == "host", "MCM loot multiplier is host-owned (word)")
check(hs.owner_of("mcm", "my_mod/hud/show_icons") == "player", "MCM hud option is per player (word)")
check(hs.owner_of("mcm", "unknown_mod/opt") == "host", "unknown MCM option defaults to host")
check(hs.owner_of("mcm", "my_mod/general/key_heal") == "player", "MCM key binding is per player even with a gameplay word")
check(hs.owner_of("mcm", "my_mod/hud_damage_mult") == "host", "gameplay word wins over a cosmetic word")
check(hs.owner_of("mcm", "aim_assist/ai_aim") == "host", "short word must match a whole word (ai)")
check(hs.owner_of("mcm", "x/aim_hud") == "player", "'ai' does not match 'aim'")

-- before the snapshot the client uses its own values; writes of host-owned keys are already refused
check(Cl.ui_options.get("gameplay/general/max_tasks") == 2, "client reads own value before the host's arrive")
Cl.ui_options.set("gameplay/general/max_tasks", 9)
check(Cl.axr_main.config.data.options["gameplay/general/max_tasks"] == "2", "client cannot write a host-owned option")
check(Cl.axr_main.config.saves == 0, "save after a dropped write is skipped")
Cl.ui_options.set("video/basic/fov", 90)
check(Cl.axr_main.config.data.options["video/basic/fov"] == "90" and Cl.axr_main.config.saves == 1,
	"client writes and saves its own cosmetic option")

-- the host shares its values in coop.sync; the client asks for nothing and reads the scope
tick(Cl)
check(#Cl.SENT == 0, "the client sends no settings request (coop.sync carries the settings)")
Cl.FIRED = 0
share(H, Cl)
check(#H.SENT == 0, "the host sends no settings message of its own")
local first = scope_of(HM)
check(first["o|gameplay/general/max_tasks"] == "5" and first["o|video/basic/fov"] == nil,
	"the scope holds host-owned stock options only")
check(first["m|my_mod/hud/show_icons"] == nil and first["m|my_mod/general/key_heal"] == nil and
	first["m|unknown_mod/opt"] == "x", "the scope holds host-owned MCM options only")
check(first["g|hit_power"] == 2 and first["e|buy"] == 1.5 and first["g|thirst"] == false and first["g|addon_factor"] == 7,
	"difficulty factors (incl. addon keys from the save) are in the scope")

check(Cl.ui_options.get("gameplay/general/max_tasks") == 5, "client reads the host's stock option")
check(Cl.ui_options.get("video/basic/fov") == 90, "client keeps its own cosmetic option")
check(Cl.ui_options.get("alife/event/emission_state") == false, "boolean host option converted")
check(Cl.ui_options.get("gameplay/general/npc_loot_distance") == 5, "host-owned key absent on host -> stock default, not own 10")
check(Cl.ui_mcm.get("my_mod/general/loot_mult") == 2, "client reads the host's MCM option")
check(Cl.ui_mcm.get("my_mod/hud/show_icons") == false, "client keeps its own cosmetic MCM option")
check(Cl.ui_mcm.get("other_mod/drop_chance") == 0.5, "host-owned MCM key absent on host -> addon default, not own 0.3")
check(Cl.ui_mcm.get("my_mod/general/key_heal") == 55, "client keeps its own MCM key binding")
check(Cl.axr_main.config.data.options["gameplay/general/max_tasks"] == "2", "client's axr_options.ltx is untouched")
check(Cl.game_difficulties.get_game_factor("hit_power") == 2 and Cl.game_difficulties.get_eco_factor("buy") == 1.5
	and Cl.game_difficulties.get_game_factor("thirst") == false, "client difficulty factors follow the host")
check(#Cl.CMDS == 0 and Cl.game_difficulties.get_game_factor("type") == 2, "difficulty preset is read without setters")
check(Cl.alife_storage_manager.get_state().trader_buy_condition_override == 40 and Cl.STATE.trader_buy_condition_override == nil, "trader buy condition (save storage) follows the host")
check(Cl.GIVE == 0, "no info portion given on the client while applying")
check(Cl.give_info ~= nil and Cl.FIRED == 1, "give_info restored, on_option_change fired once")

-- client edits are refused
check(Cl.game_difficulties.set_game_factor("hit_power", 3) == nil and Cl.game_difficulties.get_game_factor("hit_power") == 2,
	"client cannot change a difficulty factor")
local menu = Cl.new_menu()
Cl.ui_options.UIOptions.CacheValue(menu, "gameplay/general", "max_tasks", 7, {})
check(menu.cached[2] == nil and menu.coop_redraw == true, "options menu: host-owned edit not cached")
Cl.ui_options.UIOptions.Update(menu)
check(menu.redraws == 1 and menu.hint and menu.hint:find("set by the host"), "options menu redrawn with a hint")
Cl.ui_options.UIOptions.CacheValue(menu, "video/basic", "fov", 100, {})
check(menu.cached[2] == 100, "options menu: cosmetic edit cached normally")
Cl.ui_mcm.set("my_mod/general/loot_mult", 9)
check(Cl.axr_main.config.data.mcm["my_mod/general/loot_mult"] == "1", "ui_mcm.set of host-owned refused")

-- host changes options: the changed keys of the scope
H.axr_main.config:w_value("options", "gameplay/general/max_tasks", 8)
H.axr_main.config:w_value("mcm", "unknown_mod/opt", nil)
H.axr_main.config.data.mcm["unknown_mod/opt"] = nil
H.axr_main.config:w_value("options", "video/basic/fov", 95) -- cosmetic: not in the scope
H.SendScriptCallback("on_option_change")
local sets = HM.stats.lua_sets
Cl.FIRED = 0
share(H, Cl)
local d, keys = scope_of(HM)
check(HM.stats.lua_sets == sets + 4, "two changed groups plus start and completion of the update")
check(d["o|gameplay/general/max_tasks"] == "8" and d["m|unknown_mod/opt"] == nil and d["o|video/basic/fov"] == nil,
	"scope content: change + removal, no cosmetic")
check(HM.sync.get("session", "settings.m.unknown_mod.1") == nil, "a root with no value left: its key is removed")
check(Cl.ui_options.get("gameplay/general/max_tasks") == 8, "client follows the host's change")
check(Cl.FIRED == 1, "on_option_change fired on the client after the change")
sets = HM.stats.lua_sets
share(H, Cl, 4000)
check(HM.stats.lua_sets == sets and Cl.FIRED == 1, "nothing is set when nothing changed")
check(#H.SENT == 0 and #Cl.SENT == 0 and not sent_named(H, "coop_set"), "no settings message of its own, ever")
-- the old wire names stay received for one Dev build (LAYER-6): counted, logged a few times without "!", nothing done
do
	local lines, before = {}, Cl.ui_options.get("gameplay/general/max_tasks")
	Cl.printf = function(fmt, ...) lines[#lines + 1] = string.format(fmt, ...) end
	H.printf = Cl.printf
	local ok = type(Cl.handlers.coop_set) == "function" and type(H.handlers.coop_set_req) == "function"
	if ok then
		for _ = 1, 5 do Cl.handlers.coop_set("o|gameplay/general/max_tasks=1", 0) end
		H.handlers.coop_set_req("", 7)
	end
	Cl.printf, H.printf = nil, nil
	local bang = false
	for _, l in ipairs(lines) do bang = bang or l:find("!", 1, true) ~= nil end
	check(ok, "coop_set and coop_set_req are still received (transitional)")
	check(#lines == 4 and not bang, "old events logged on the first few, without '!' (" .. #lines .. ")")
	check(Cl.ui_options.get("gameplay/general/max_tasks") == before and #H.SENT == 0 and #Cl.SENT == 0,
		"an old event changes nothing and is not answered")
end
check(keys >= 4 and keys <= 8, "one key a root: o.gameplay, o.alife, m.my_mod, g/e/s (" .. keys .. ")")

-- Free Zoom and LAM keep the console's fov and hud_fov from on_option_change as the player's values. The stock game sends it
-- from a menu; the host's settings come in the middle of a talk, and a talk has those two lowered (live 2026-11-01).
do
	local seen = { zoom = 0, lam = 0, other = 0 }
	local zoom = function() seen.zoom = seen.zoom + 1 end
	local lam = function() seen.lam = seen.lam + 1 end
	local other = function() seen.other = seen.other + 1 end
	for _, f in ipairs({ zoom, lam, other }) do Cl.RegisterScriptCallback("on_option_change", f) end
	Cl.UnregisterScriptCallback = function(n, f)
		for i, g in ipairs(Cl.cbs[n] or {}) do
			if g == f then table.remove(Cl.cbs[n], i); return end
		end
	end
	Cl.coop_route = {
		handlers_of = function(callback, script)
			local own = { free_zoomv2_mcm = zoom, lam_fov_manager = lam }
			local f = callback == "on_option_change" and own[script]
			for _, g in ipairs(f and Cl.cbs[callback] or {}) do
				if g == f then return { f } end
			end
			return {}
		end,
	}
	H.axr_main.config:w_value("options", "gameplay/general/npc_loot_distance", 9)
	H.SendScriptCallback("on_option_change")
	share(H, Cl)
	check(Cl.ui_options.get("gameplay/general/npc_loot_distance") == 9, "the host's setting arrived")
	check(seen.other == 1, "the host's settings reach a handler that reads them")
	check(seen.zoom == 0 and seen.lam == 0, "the host's settings pass by the handlers that read the player's console")
	Cl.SendScriptCallback("on_option_change")
	check(seen.zoom == 1 and seen.lam == 1, "the player's own menu still reaches them")
	Cl.UnregisterScriptCallback("on_option_change", zoom)
	Cl.UnregisterScriptCallback("on_option_change", lam)
	Cl.UnregisterScriptCallback("on_option_change", other)
	Cl.coop_route, Cl.UnregisterScriptCallback = nil, nil
	tick(H, 4000)
end

-- level load: a new Lua state on the client reads the scope the engine keeps, before any update
local C2 = make_world("client", CM, { ["gameplay/general/max_tasks"] = "2" }, {}, { g = {}, e = {} })
start_mode(C2)
local cs2 = load_module(C2, "coop_settings")
check(C2.ui_options.get("gameplay/general/max_tasks") == 8, "the scope gives the host's values at load time")
cs2.on_game_start()
C2.FIRED = 0
tick(C2)
check(C2.game_difficulties.get_game_factor("hit_power") == 2, "the host's difficulty applied on the first update")
check(C2.FIRED == 1, "the first application refreshes cached values")
tick(C2)
check(C2.FIRED == 1, "the same snapshot does not repeat on_option_change")

-- A group mover may load Lua and even tick before the host sends the new full copy.
-- SyncFull is silent. The first live update must pick up the snapshot exactly once.
do
	local m = F.join()
	local keys, copied, reads = m.sync.keys, false, 0
	m.sync.keys = function(scope, prefix)
		if scope == "session" and prefix == "settings." then
			reads = reads + 1
			if not copied then return {} end
		end
		return keys(scope, prefix)
	end
	local w = make_world("client", m, { ["gameplay/general/max_tasks"] = "3", ["video/basic/fov"] = "72" },
		{ ["my_mod/general/loot_mult"] = "0.5" }, { g = {}, e = {} })
	w.LIVE = false
	start_mode(w)
	load_module(w, "coop_settings").on_game_start()
	tick(w)
	check(w.ui_options.get("gameplay/general/max_tasks") == 3, "loading with no scope keeps local values")
	local before = reads
	tick(w)
	check(reads == before, "the load hold does not spin on an empty scope")
	copied, w.LIVE, w.FIRED = true, true, 0
	tick(w)
	check(w.ui_options.get("gameplay/general/max_tasks") == 8, "a mover reads the silent copy on going live")
	check(w.ui_mcm.get("my_mod/general/loot_mult") == H.ui_mcm.get("my_mod/general/loot_mult"),
		"a mover reads world MCM from the new host copy")
	check(w.ui_options.get("video/basic/fov") == 72, "the copy keeps personal options")
	check(w.FIRED == 1, "going live refreshes cached values once")
	tick(w, 5000)
	check(reads == before + 1 and w.FIRED == 1, "the live client waits for a new change")
end

-- a player who joins later gets the scope with his world
local C4 = make_world("client", F.join(), { ["gameplay/general/max_tasks"] = "3" }, {}, { g = {}, e = {} })
start_mode(C4)
load_module(C4, "coop_settings").on_game_start()
check(C4.ui_options.get("gameplay/general/max_tasks") == 8, "a later joiner reads the host's values at load time")

-- session ends: own values are back
Cl.ROLE = "off"
Cl.FIRED = 0
tick(Cl)
check(Cl.ui_options.get("gameplay/general/max_tasks") == 2, "after the session the client's own value is back")
check(Cl.FIRED == 1, "on_option_change fired when the session ended")

-- a big MCM set: one root in several keys, each below the engine's 16 KiB (fake_sync refuses a bigger one)
local big = {}
for i = 1, 3000 do big[string.format("big_mod/page_%d/loot_value_%d", i % 7, i)] = tostring(i * 1.5) end
local HM3, CM3 = F.machines(2)
local H3 = make_world("host", HM3, {}, big, { g = { hit_power = 1 }, e = {} })
local C3 = make_world("client", CM3, {}, {}, { g = {}, e = {} })
start_mode(H3)
start_mode(C3)
local hs3 = load_module(H3, "coop_settings")
load_module(C3, "coop_settings")
hs3.on_game_start()
C3.coop_settings.on_game_start()
share(H3, C3)
local parts = 0
for key in pairs(HM3.sync.keys("session", "settings.m.big_mod.")) do parts = parts + 1 end
check(parts > 1 and HM3.stats.lua_refused == 0, string.format("big root shared in %d keys, none refused", parts))

check(C3.coop_settings.host_value("mcm", "big_mod/page_3/loot_value_10") == "15", "all chunks applied")
local n = 0
for k in pairs(big) do if C3.coop_settings.host_value("mcm", k) == big[k] then n = n + 1 end end
check(n == 3000, "3000 of 3000 MCM values arrived")

local patch = assert(io.open(build_input_dir("gamma") .. "/_g_patches.script", "r"))
local loop = assert(patch:read("*a"):match("function new_ini_file_ex:collect_section%b().-\nend"))
patch:close()
local direct = assert(loadstring("local new_ini_file_ex = {}\n" .. loop .. "\nreturn new_ini_file_ex.collect_section"))()

do
	local function load_world_options(mode, options, values)
		local m = F.machines(2)
		local h = make_world("host", m, options, {}, { g = {}, e = {} })
		h.ini_file_ex = new_ini_class()
		start_mode(h)
		modes.install(h.coop_mode, mode)
		h.level = { present = function() return true end }
		local encoded
		h.marshal = { encode = function(t) encoded = t return "record" end, decode = function() return encoded end }
		load_module(h, "coop_game_schema")
		load_module(h, "coop_game_record")
		local game = load_module(h, "coop_game_settings")
		game.load_state({ coop_game = { v = 1, id = "world", values = values } })
		local settings = load_module(h, "coop_settings")
		settings.on_game_start()
		return h, game, settings
	end

	local path = "coop/coop_session/wipe_tasks"
	for _, mode in ipairs({ "hostplay", "srv_world" }) do
		for _, rule in ipairs({ "keep", "cancel" }) do
			local fallback = rule == "keep" and "cancel" or "keep"
			local h, game, settings = load_world_options(mode, { [path] = fallback }, { ["o|" .. path] = rule })
			check(game.value("o", path) == rule, mode .. " loaded wipe rule " .. rule)
			check(settings.rule("core/wipe_tasks") == rule, mode .. " reads the world's wipe rule " .. rule)
			check(h.axr_main.config.data.options[path] == fallback, mode .. " local wipe rule remains unchanged")
		end

		local event = "alife/event/"
		local expected = { emission_state = true, psi_storm_state = false, emission_frequency = 96, psi_storm_frequency = 12 }
		local local_values = { emission_state = false, psi_storm_state = true, emission_frequency = 12, psi_storm_frequency = 96 }
		local options, values = {}, {}
		for key, value in pairs(expected) do
			options[event .. key] = tostring(local_values[key])
			values["o|" .. event .. key] = tostring(value)
		end
		local h, game = load_world_options(mode, options, values)
		for key, value in pairs(expected) do
			local option = event .. key
			check(h.coop_game_schema.item("o|" .. option) ~= nil, mode .. " offers " .. key .. " in world settings")
			check(game.value("o", option) == tostring(value), mode .. " loads " .. key)
			check(h.ui_options.get(option) == value, mode .. " reads the saved " .. key)
			check(h.axr_main.config.data.options[option] == tostring(local_values[key]), mode .. " preserves local " .. key)
		end
	end
end

local function check_publisher(name, reader)
	local machine, peer = F.machines(2)
	local path = "big_mod/page_3/loot_value_10"
	local values = {}
	for k, v in pairs(big) do values[k] = v end
	local factors = { g = { thirst = false }, e = { buy = 1 } }
	local w = make_world("host", machine, {}, values, factors)
	local cfg = w.axr_main.config
	w.ini_file_ex.collect_section = reader
	if name == "hostplay" and reader == stock_reader then cfg.ini = w.ini_file_ex.new(cfg.data) end
	local record = { values = {} }
	w.coop_game_settings = { locked = function() return true end, active = function() return record end }
	start_mode(w)
	modes.install(w.coop_mode, name)
	-- Count materialized snapshot tables and their composite MCM key strings, independently of sync.set.
	local marker = "m|" .. path
	local snapshots, strings, sorts = 0, 0, 0
	w.pairs = function(t)
		if t[marker] then
			snapshots = snapshots + 1
			for key in pairs(t) do if key:sub(1, 2) == "m|" then strings = strings + 1 end end
		end
		return pairs(t)
	end
	w.table = setmetatable({ sort = function(t, ...)
		sorts = sorts + 1
		return table.sort(t, ...)
	end }, { __index = table })
	load_module(w, "coop_settings").on_game_start()
	if reader == direct then
		local console = { get_integer = function() return 1 end }
		w.get_console = function() return console end
		w.exec_console_cmd = function() end
		load_module(w, "coop_settings_cvars").on_game_start()
	end
	tick(w)
	local baseline = machine.stats.lua_sets
	if name == "srv_map" or name == "none" then
		w.SendScriptCallback("on_option_change")
		tick(w, 3000)
		check(machine.stats.lua_sets == 0 and cfg.lines == 0, name .. " never publishes")
		return
	end
	check(baseline > 0 and snapshots == 1 and strings == 3000 and sorts > 0, name .. " first publication")
	local copies = 0
	local function count_calls()
		if debug.getinfo(2, "f").func == reader then copies = copies + 1 end
	end
	debug.sethook(count_calls, "c")
	cfg:collect_section("options")
	assert(copies == 1)
	snapshots, strings, sorts, copies, cfg.ini.lines = 0, 0, 0, 0, 0
	for _ = 1, 10 do tick(w, 3000) end
	debug.sethook()
	local reads = cfg.ini.lines
	check(snapshots == 0 and strings == 0 and sorts == 0 and copies == 0 and reads == 30000 and machine.stats.lua_sets == baseline,
		string.format("%s idle: %d snapshots, %d composite keys, %d sorts, %d section copies, %d lines",
			name .. (reader == direct and " P2.8 direct" or " stock"), snapshots, strings, sorts, copies, reads))

	if reader == direct then return end
	local function client(m)
		local c = make_world("client", m, {}, {}, { g = {}, e = {} })
		start_mode(c)
		load_module(c, "coop_settings").on_game_start()
		return c
	end
	F.pump()
	local c = client(peer)
	local function received(k) return c.coop_settings.host_value("mcm", k) end
	cfg:w_value("mcm", path, "16")
	w.SendScriptCallback("on_option_change")
	share(w, c, 250)
	check(received(path) == "16" and machine.stats.lua_sets == baseline + 1, name .. " menu change on next tick")
	values[path] = "17"
	share(w, c, 2750)
	check(received(path) == "16", name .. " no extra poll")
	share(w, c, 250)
	check(received(path) == "17", name .. " direct write at poll deadline")
	local extra = "extra_mod/loot_value"
	values[extra] = "5"
	share(w, c, 3000)
	check(received(extra) == "5", name .. " new root without callback")
	local set, refused = machine.sync.set, false
	machine.sync.set = function(scope, key, value)
		if key == "settings.m.extra_mod.1" and value == nil and not refused then
			refused = true
			return false, "busy"
		end
		return set(scope, key, value)
	end
	values[extra] = nil
	values[path] = "18"
	share(w, c, 3000)
	check(refused and received(extra) == "5" and received(path) == "17", name .. " partial refusal keeps the entire overlay")
	local accepted = machine.stats.lua_sets
	share(w, c, 3000)
	check(received(extra) == nil and received(path) == "18" and machine.stats.lua_sets == accepted + 2,
		name .. " retries only missing deletion and completes publication")
	record.values["m|" .. path] = "19"
	factors.g.thirst, factors.e.buy, w.STATE.trader_buy_condition_override = true, 2, 33
	share(w, c, 3000)
	local scope = scope_of(machine)
	check(received(path) == "19" and scope["g|thirst"] == true and scope["e|buy"] == 2
		and scope["s|trader_buy_condition_override"] == 33, name .. " record and factors without callback")
	record.values["m|" .. path] = nil
	share(w, c, 3000)
	check(received(path) == "18", name .. " uncovered file value")
	factors.g.thirst, factors.e.buy, w.STATE.trader_buy_condition_override = false, nil, nil
	share(w, c, 3000)
	scope = scope_of(machine)
	check(scope["g|thirst"] == false and scope["e|buy"] == nil and scope["s|trader_buy_condition_override"] == nil,
		name .. " factor changes alone invalidate the snapshot")
	cfg.data.options["gameplay/general/max_tasks"] = "8"
	share(w, c, 3000)
	check(c.ui_options.get("gameplay/general/max_tasks") == 8, name .. " direct options write")
	tick(w, 3000)
	check(client(F.join()).coop_settings.host_value("mcm", path) == "18", name .. " late join after idle poll")
	local level = make_world("host", machine, {}, {}, { g = { hit_power = 2 }, e = {} })
	start_mode(level)
	modes.install(level.coop_mode, name)
	load_module(level, "coop_settings").on_game_start()
	share(level, c)
	check(received(path) == nil and scope_of(machine)["g|hit_power"] == 2, name .. " level load replaces stale keys")
	level.game_difficulties.set_game_factor("hit_power", nil)
	share(level, c, 3000)
	check(select(2, scope_of(machine)) == 0 and select(2, scope_of(peer)) == 0,
		name .. " last scope deletion reaches both stores")
	check(c.coop_settings.host_value("g", "hit_power") == nil, name .. " last factor leaves the client overlay")
	w.ROLE = "off"
	tick(w)
	w.ROLE = "host"
	share(w, c, 3000)
	check(received(path) == "18", name .. " new session with identical inputs publishes again")
end

-- Fill the real fake_sync session budget. Leave less than one key free, without faking a set refusal.
local function fill_session(machine)
	local i = 0
	while true do
		i = i + 1
		local key = "filler." .. i
		local free = 1048576 - machine.store.scopes.session.bytes
		local len = math.min(16000, free - #key - 76) -- key length, version, entry, string tag and length
		if len < 1 then return end
		assert(machine.sync.set("session", key, string.rep("x", len)))
	end
end

local function check_receiver(role)
	local machine, peer = F.machines(2)
	local path, personal = "gameplay/general/max_tasks", "video/basic/fov"
	local options, mcm = { [path] = "8" }, {}
	local name = role .. " receiver"
	local w = make_world("host", machine, options, mcm, { g = {}, e = {} })
	start_mode(w)
	modes.install(w.coop_mode, role == "hostplay" and "hostplay" or "srv_world")
	local function receiver(m, factors, prepare)
		local c = make_world("client", m, { [path] = "6", [personal] = "91" }, {}, factors or { g = {}, e = {} })
		c.lines = {}
		c.printf = function(fmt, ...) c.lines[#c.lines + 1] = string.format(fmt, ...) end
		if prepare then prepare(c) end
		start_mode(c)
		if role == "srv_map" then c.coop.is_map_server = function() return true end
		elseif role == "srv_world" then c.coop.levels = { split = function() return true end } end
		assert(c.coop_mode.actor_is_player() == (role ~= "srv_map") and not c.coop_mode.decides_world())
		assert(c.coop_mode.is_player_mirror() == (role ~= "srv_map"))
		assert(c.coop_mode.group_travels() == (role == "hostplay"))
		load_module(c, "coop_settings").on_game_start()
		return c
	end
	load_module(w, "coop_settings").on_game_start()
	local c = receiver(peer)
	tick(c)
	check(c.ui_options.get(path) == 6 and (c.FIRED or 0) == 0, name .. " no overlay before the first snapshot")
	assert(machine.sync.set("session", "unrelated.value", 42))
	share(w, c)
	check(c.ui_options.get(path) == 8 and c.FIRED == 1, name .. " client receives the only option")
	do
		local early = receiver(F.join(), nil, function(scope)
			scope.ini_file_ex = new_ini_class()
		end)
		local cfg = early.axr_main.config
		check(early.ui_options.get(path) == 8, name .. " an existing configuration reads the session after a class replacement")
		cfg:w_value("options", path, 12)
		cfg:save()
		check(cfg.data.options[path] == "6" and cfg.saves == 0, name .. " the same configuration refuses client writes")
		early.ui_options.set(personal, 81)
		check(early.ui_options.get(personal) == 81 and cfg.saves == 1, name .. " an existing configuration keeps personal edits")
	end

	options[path] = nil
	local keys = peer.sync.keys
	peer.sync.keys = function(scope, prefix)
		if scope == "session" and prefix == "settings." then return nil, "unavailable" end
		return keys(scope, prefix)
	end
	share(w, c, 3000)
	peer.sync.keys = keys
	check(c.ui_options.get(path) == 8 and c.FIRED == 1, name .. " unavailable snapshot keeps the last value")
	tick(c)
	check(c.coop_settings.host_value("options", path) == nil and c.ui_options.get(path) == OPT_DEFS[path].def,
		name .. " confirmed empty snapshot uses the stock default")
	tick(c)
	check(c.FIRED == 2, name .. " last deletion refreshes option caches once")
	check(receiver(F.join()).ui_options.get(path) == 2, name .. " late join after last deletion")
	check(receiver(peer).ui_options.get(path) == 2, name .. " level reload after last deletion")
	check(c.ui_options.get(personal) == 91 and c.axr_main.config.data.options[path] == "6"
		and peer.sync.get("session", "unrelated.value") == 42, name .. " player settings and unrelated keys survive")
	options[path] = "9"
	share(w, c, 3000)
	check(c.ui_options.get(path) == 9 and c.FIRED == 3, name .. " next publication replaces the empty snapshot")

	local cfg, extra = w.axr_main.config, "x/loot_mult"
	local original = cfg.collect_section
	for _, failure in ipairs({ "throw", "nil", "false" }) do
		local before, sets = c.ui_options.get(path), machine.stats.lua_sets
		options[path], mcm[extra] = tostring(before + 1), tostring(before)
		cfg.collect_section = function(self, section)
			if section ~= "options" then return original(self, section) end
			if failure == "throw" then error("section unavailable") end
			if failure == "false" then return false end
			return nil
		end
		share(w, c, 3000)
		check(c.ui_options.get(path) == before and machine.stats.lua_sets == sets, name .. " abort all on " .. failure)
		cfg.collect_section = nil
		share(w, c, 3000)
		check(c.ui_options.get(path) == before + 1 and c.coop_settings.host_value("mcm", extra) == tostring(before),
			name .. " retry after " .. failure)
	end

	local transformed
	cfg.collect_section = function(self, section)
		local t = original(self, section)
		if section == "options" and transformed then t[path] = transformed end
		return t
	end
	options[path] = "8"
	share(w, c, 3000)
	transformed = "11"
	share(w, c, 3000)
	check(c.ui_options.get(path) == 11, name .. " transformed section without notification")
	transformed = "12"
	w.SendScriptCallback("on_option_change")
	share(w, c, 250)
	check(c.ui_options.get(path) == 12, name .. " transformed section on notification")
	cfg.collect_section = function(self, section)
		original(self, section)
		return self.data[section]
	end
	mcm[extra] = nil
	share(w, c, 3000)
	options[path] = "9"
	share(w, c, 3000)
	check(c.ui_options.get(path) == 9, name .. " mutable section without notification")
	options[path] = "8"
	w.SendScriptCallback("on_option_change")
	share(w, c, 250)
	check(c.ui_options.get(path) == 8, name .. " mutable section on notification")
	cfg.collect_section = nil
	local set, blocked = machine.sync.set, false
	machine.sync.set = function(scope, key, value)
		if key == "settings.r.all.1" and value.ready then
			blocked = true
			return false, "busy"
		end
		return set(scope, key, value)
	end
	options[path], mcm[extra] = "10", "15"
	share(w, c, 3000)
	local waiting = receiver(F.join())
	check(blocked and c.ui_options.get(path) == 8 and waiting.ui_options.get(path) == 6,
		name .. " refused completion hides partial data from current and new peers")
	machine.sync.set = set
	share(w, c, 3000)
	tick(waiting)
	check(c.ui_options.get(path) == 10 and waiting.ui_options.get(path) == 10, name .. " completion retried")
	options[path], mcm[extra] = "8", nil
	share(w, c, 3000)
	fill_session(machine)
	local refused = machine.stats.lua_refused
	options[path], mcm[extra] = nil, "13"
	share(w, c, 3000)
	check(machine.stats.lua_refused == refused + 1 and select(2, scope_of(machine)) == 0, name .. " ScopeFull frees old group")
	check(c.ui_options.get(path) == 8 and c.coop_settings.host_value("mcm", extra) == nil, name .. " ScopeFull keeps overlay")
	local late = receiver(F.join())
	check(late.ui_options.get(path) == 6, name .. " late join waits during interrupted update")
	share(w, c, 3000)
	tick(late)
	check(c.ui_options.get(path) == 2 and c.coop_settings.host_value("mcm", extra) == "13"
		and late.coop_settings.host_value("mcm", extra) == "13" and machine.stats.lua_refused == refused + 1,
		name .. " retry succeeds within same session budget")
	check(peer.stats.lua_sets == 0, name .. " does not publish")

	local function pair(values, mods, factors, prepare, own)
		local h, p = F.machines(2)
		local host = make_world("host", h, values, mods, factors or { g = {}, e = {} })
		local lines = {}
		host.printf = function(fmt, ...) lines[#lines + 1] = string.format(fmt, ...) end
		if prepare then prepare(host, h) end
		start_mode(host)
		modes.install(host.coop_mode, role == "hostplay" and "hostplay" or "srv_world")
		load_module(host, "coop_settings").on_game_start()
		return host, receiver(p, own), h, lines
	end
	local ready = "settings.r.all.1"
	local function completed(h)
		local marker = h.sync.get("session", ready)
		return marker and marker.ready
	end
	dofile("tests/lua/support/settings_overlay.lua")(role, path, pair, receiver, tick, share, F, ready, load_module, modes)
	dofile("tests/lua/support/settings_transitions.lua")(name, path, pair, receiver, tick, share, F, ready)
	dofile("tests/lua/support/settings_faults.lua")(name, path, pair, receiver, tick, share, F, ready, load_module)
	-- The real subscriber caches the base weight on first update and on_option_change.
	local function weight_reader(client)
		local actor, seen = client.db.actor, {}
		function actor:set_actor_max_weight(n) self.weight = n end
		function actor:set_actor_max_walk_weight(n) self.walk = n end
		local weight = setmetatable({}, { __index = client })
		local file = build_script("gamma", "weight")
		setfenv(assert(loadfile(file)), weight)()
		weight.on_game_start()
		client.SendScriptCallback("actor_on_first_update")
		client.RegisterScriptCallback("on_option_change", function()
			seen[#seen + 1] = client.game_difficulties.get_game_factor("weight")
		end)
		return function(sequence, total)
			for _ = 1, 10 do tick(client) end
			weight.add_weight("test", 1, true)
			return table.concat(seen, ",") == sequence and actor.weight == total and #client.CMDS == 0 and client.GIVE == 0
		end
	end
	do
		local factors = { g = { weight = 50 }, e = {} }
		local host, client = pair({}, {}, factors, nil, { g = { weight = 25 }, e = {} })
		local verify = weight_reader(client)
		share(host, client)
		check(verify("50", 51), name .. " initial weight")
		local late_peer = receiver(F.join(), { g = { weight = 25 }, e = {} })
		check(weight_reader(late_peer)("50", 51), name .. " late join refreshes weight once")
		local actor = client.db.actor
		client.db.actor, client.ROLE = nil, "off"
		tick(client)
		check(client.FIRED == 1, name .. " wait for actor on disconnect")
		client.db.actor = actor
		check(verify("50,25", 26), name .. " disconnected weight restored once")
	end
	for _, kind in ipairs({ "game", "eco" }) do
		local host = pair({}, {}, { g = { weight = 50 }, e = { buy = 4 } })
		share(host)
		local method, setter = "set_" .. kind .. "_factor"
		local own = { g = { weight = 25 }, e = { buy = 1 } }
		local client = receiver(F.join(), own, function(peer_world)
			setter = peer_world.game_difficulties[method]
			peer_world.game_difficulties[method] = nil
		end)
		local gd = client.game_difficulties
		tick(client)
		check(client.FIRED == 1 and gd.get_game_factor("weight") == 50, name .. " independent of " .. method)
		gd[method] = setter
		tick(client)
		local wrapped = gd[method]
		for _ = 1, 20 do tick(client) end
		gd[method](kind == "game" and "weight" or "buy", 99)
		check(own.g.weight == 25 and own.e.buy == 1 and client.FIRED == 1 and #client.CMDS == 0
			and wrapped ~= setter and gd[method] == wrapped and client.GIVE == 0, name .. " late protected " .. method)
		client.ROLE = "off"
		tick(client)
		check(own.g.weight == 25 and own.e.buy == 1 and #client.CMDS == 0, name .. " release late " .. method)
	end
	do
		local own, factors = { g = { weight = 25 }, e = { buy = 1 } }, { g = { weight = 50 }, e = { buy = 4 } }
		local host, client = pair({}, {}, factors, nil, own)
		local verify, gd = weight_reader(client), client.game_difficulties
		share(host, client)
		local calls, rebinds = 0, 0
		local wrap = client.coop_mods_core.wrap
		client.coop_mods_core.wrap = function(tbl, ...)
			if tbl == gd then rebinds = rebinds + 1 end
			return wrap(tbl, ...)
		end
		for _, method in ipairs({ "set_game_factor", "set_eco_factor" }) do
			local inner = gd[method]
			gd[method] = function(...) calls = calls + 1 return inner(...) end
		end
		factors.g.weight, factors.e.buy = 30, 3
		share(host, client, 3000)
		check(verify("50,30", 31) and own.g.weight == 25 and own.e.buy == 1 and calls == 0,
			name .. " transparent setters and real GAMMA weight")
		gd.set_game_factor("weight", 99)
		gd.set_eco_factor("buy", 99)
		local registered = 0
		for _, label in ipairs(client.coop_mods_core.wrapped) do
			if label:find("set_game_factor") or label:find("set_eco_factor") then registered = registered + 1 end
		end
		check(own.g.weight == 25 and own.e.buy == 1 and calls == 0 and rebinds == 2 and registered == 2,
			name .. " registered guards still refuse local changes")
		client.ROLE = "off"
		check(verify("50,30,25", 26) and own.e.buy == 1, name .. " release without either wrapped setter")
		client.give_info("diff_gameplay_flag_change")
		check(client.GIVE == 1, name .. " unrelated writes outside application pass through")
	end
	do
		local values = { [path] = "8" }
		local host, client, h = pair(values, {}, { g = { weight = 50 }, e = { buy = 4 } })
		share(host, client)
		local gd, writes = host.game_difficulties, h.stats.lua_sets
		local original = gd.set_eco_factor
		gd.set_eco_factor = function() end
		values[path] = "9"
		local n = host.coop_settings.apply_factor_table({ g = { weight = 30 }, e = { buy = 3 } }, "record")
		share(host, client, 3000)
		check(n == 0 and h.stats.lua_sets == writes and completed(h) and gd.get_game_factor("weight") == 50
			and client.ui_options.get(path) == 8 and client.FIRED == 1, name .. " failed record setter prevents publication")
		gd.set_eco_factor = original
		share(host, client, 3000)
		check(client.ui_options.get(path) == 9 and client.game_difficulties.get_game_factor("weight") == 30
			and client.game_difficulties.get_eco_factor("buy") == 3 and client.FIRED == 2, name .. " record setter recovered")
	end
	for _, kind in ipairs({ "game", "eco" }) do
		local field, getter = "diff_" .. kind, "get_" .. kind .. "_factor"
		for _, issue in ipairs({ "busy", "invalid value", "invalid table" }) do
			local values = { [path] = "8" }
			local own = { g = { addon_factor = 2 }, e = { addon_factor = 3 } }
			local factors = { g = { addon_factor = 7 }, e = { addon_factor = 8 } }
			local host, client, h, lines = pair(values, {}, factors, nil, own)
			host.STATE.diff_eco.addon_factor = true
			share(host, client)
			local writes, read, stored = h.stats.lua_sets, host.game_difficulties[getter], host.STATE[field]
			values[path] = "9"
			if issue == "invalid table" then host.STATE[field] = false
			else
				host.game_difficulties[getter] = function(k)
					if k ~= "addon_factor" then return read(k) end
					if issue == "busy" then return nil, "busy" end
					return {}
				end
			end
			for _ = 1, 2 do share(host, client, 3000) end
			check(h.stats.lua_sets == writes and completed(h) and client.ui_options.get(path) == 8 and client.FIRED == 1
				and client.game_difficulties.get_game_factor("addon_factor") == 7 and client.game_difficulties.get_eco_factor("addon_factor") == 8, name .. " abort " .. kind .. " " .. issue)
			local prior = #lines
			host.coop_settings.print_status()
			local _, reports = table.concat(lines, "\n", 1, prior):gsub("settings not published", "")
			check(reports == 1 and table.concat(lines, "\n", prior + 1):find("publish blocked"),
				name .. " one log and status for " .. kind .. " " .. issue)
			host.game_difficulties[getter], host.STATE[field] = read, stored
			share(host, client, 3000)
			check(h.stats.lua_sets == writes + 1 and completed(h) and client.ui_options.get(path) == 9
				and client.FIRED == 2, name .. " recover " .. kind .. " " .. issue)
		end
		local values, own = { [path] = "8" }, { g = { addon_factor = 2 }, e = { addon_factor = 3 } }
		local factors = { g = {}, e = {} }
		local src = kind == "game" and "g" or "e"
		factors[src].addon_factor = 7
		local host, client, h = pair(values, {}, factors, nil, own)
		host.STATE[field].addon_factor = true
		share(host, client)
		assert(not h.sync.get("session", "settings.s.all.1") and client.game_difficulties[getter]("addon_factor") == 7)
		local fresh = make_world("host", h, { [path] = "9" }, {}, factors)
		fresh.STATE[field].addon_factor = true
		local read, writes = fresh.alife_storage_manager.get_state, h.stats.lua_sets
		fresh.alife_storage_manager.get_state = nil
		start_mode(fresh)
		modes.install(fresh.coop_mode, role == "hostplay" and "hostplay" or "srv_world")
		load_module(fresh, "coop_settings").on_game_start()
		share(fresh, client)
		check(h.stats.lua_sets == writes and completed(h) and client.ui_options.get(path) == 8 and client.FIRED == 1
			and client.game_difficulties[getter]("addon_factor") == 7, name .. " fresh publisher needs save without s " .. kind)
		fresh.alife_storage_manager.get_state = read
		share(fresh, client, 3000)
		check(h.stats.lua_sets == writes + 1 and client.ui_options.get(path) == 9 and client.FIRED == 2
			and client.game_difficulties[getter]("addon_factor") == 7, name .. " fresh publisher recovered " .. kind)
	end
	for _, issue in ipairs({ "first", "persistent", "forced", "mcm" }) do
		local values, mods = { [path] = "8" }, { [extra] = "4" }
		local host, client, h = pair(values, mods)
		share(host, client)
		local ini, writes, faults = host.axr_main.config.ini, h.stats.lua_sets, 0
		local read = ini.r_line
		ini.r_line = function(self, section, ...)
			if section == (issue == "mcm" and "mcm" or "options") and (issue ~= "first" or faults == 0) then
				faults = faults + 1
				return false, "", ""
			end
			return read(self, section, ...)
		end
		values[path] = "9"
		if issue == "forced" then host.SendScriptCallback("on_option_change") end
		share(host, client, 3000)
		check(faults == 1 and h.stats.lua_sets == writes and completed(h) and client.ui_options.get(path) == 8
			and client.coop_settings.host_value("mcm", extra) == "4" and client.FIRED == 1, name .. " reject failed row " .. issue)
		ini.r_line = read
		share(host, client, 3000)
		check(completed(h) and client.ui_options.get(path) == 9 and client.FIRED == 2
			and h.stats.lua_sets == writes + 1, name .. " row recovered " .. issue)
	end
	for _, failure in ipairs({ "get_game_factor", "get_eco_factor", "get_state", "nil state", "bad state" }) do
		local values = { [path] = "8" }
		local own = { g = { weight = 1 }, e = { buy = 1 }, tbco = 17 }
		local host, client, h = pair(values, {}, { g = { weight = 5 }, e = { buy = 4 }, tbco = 40 }, nil, own)
		share(host, client)
		local writes = h.stats.lua_sets
		local source_api = failure:find("state") and host.alife_storage_manager or host.game_difficulties
		local key = failure:find("state") and "get_state" or failure
		local original = source_api[key]
		values[path], source_api[key] = "9", nil
		if failure == "nil state" then source_api[key] = function() return nil, "busy" end end
		if failure == "bad state" then source_api[key] = function() return false end end
		for _ = 1, 2 do share(host, client, 3000) end
		check(h.stats.lua_sets == writes and completed(h) and client.ui_options.get(path) == 8 and client.FIRED == 1
			and client.game_difficulties.get_game_factor("weight") == 5 and client.game_difficulties.get_eco_factor("buy") == 4 and client.alife_storage_manager.get_state().trader_buy_condition_override == 40,
			name .. " keep confirmed snapshot on missing " .. failure)
		source_api[key] = original
		share(host, client, 3000)
		check(h.stats.lua_sets == writes + 1 and completed(h) and client.ui_options.get(path) == 9
			and client.FIRED == 2, name .. " recover missing " .. failure)
	end
	-- A new publisher Lua state inherits the session, including proof of earlier sources.
	for _, missing in ipairs({ "get_game_factor", "get_eco_factor", "get_state" }) do
		local source_api, original
		local function restart(host, store)
			assert(store.sync.set("session", "settings.g.all.1", { weight = 5 }))
			assert(store.sync.set("session", "settings.e.all.1", { buy = 4 }))
			assert(store.sync.set("session", "settings.s.all.1", { trader_buy_condition_override = 40 }))
			assert(store.sync.set("session", ready, { ready = true }))
			F.pump()
			source_api = missing == "get_state" and host.alife_storage_manager or host.game_difficulties
			original, source_api[missing] = source_api[missing], nil
		end
		local own = { g = { weight = 1 }, e = { buy = 1 }, tbco = 17 }
		local host, client, h = pair({ [path] = "9" }, {}, nil, restart, own)
		local writes = h.stats.lua_sets
		share(host, client)
		check(h.stats.lua_sets == writes and client.game_difficulties.get_game_factor("weight") == 5 and client.game_difficulties.get_eco_factor("buy") == 4
			and client.alife_storage_manager.get_state().trader_buy_condition_override == 40, name .. " inherited source " .. missing)
		source_api[missing] = original
		share(host, client, 3000)
		check(completed(h) and client.ui_options.get(path) == 9 and client.game_difficulties.get_game_factor("weight") == 1
			and client.game_difficulties.get_eco_factor("buy") == 1 and client.alife_storage_manager.get_state().trader_buy_condition_override == 17
			and client.STATE.trader_buy_condition_override == 17, name .. " inherited source recovered " .. missing)
	end
	for _, failure in ipairs({ "locked", "level.present" }) do
		local values = { [path] = "8" }
		local host, client, h, host_log = pair(values, {})
		host.level = { present = function() return true end }
		local encoded
		host.marshal = { encode = function(t) encoded = t return "record" end, decode = function() return encoded end }
		load_module(host, "coop_game_record")
		local game = load_module(host, "coop_game_settings")
		game.load_state({ coop_game = { v = 1, id = "test", values = { ["o|" .. path] = "11" } } })
		assert(game.locked(), table.concat(host_log or {}, "\n"))
		share(host, client)
		local writes = h.stats.lua_sets
		local source_api, key = game, "locked"
		if failure == "level.present" then source_api, key = host.level, "present" end
		local original = source_api[key]
		values[path] = "9"
		source_api[key] = function() error("unavailable") end
		share(host, client, 3000)
		check(h.stats.lua_sets == writes and completed(h) and client.ui_options.get(path) == 11,
			name .. " hold active record on " .. failure)
		source_api[key] = function() return false, "busy" end
		share(host, client, 3000)
		check(h.stats.lua_sets == writes and completed(h) and client.ui_options.get(path) == 11 and client.FIRED == 1,
			name .. " explicit probe error " .. failure)
		source_api[key] = original
		game.active().values["o|" .. path] = "12"
		share(host, client, 3000)
		check(client.ui_options.get(path) == 12 and h.stats.lua_sets == writes + 1, name .. " retry " .. failure)
		host.level.present = function() return false end
		share(host, client, 3000)
		check(client.ui_options.get(path) == 9, name .. " legitimate inactive record after " .. failure)
	end
	do
		local host, client, h, lines = pair({ [path] = "9" }, {}, nil, function(_, store)
			assert(store.sync.set("session", "settings.o.gameplay.1", { [path] = "8" }))
			fill_session(store)
			F.pump()
		end)
		local writes = h.stats.lua_sets
		for _ = 1, 3 do share(host, client, 3000) end
		host.coop_settings.print_status()
		check(h.stats.lua_sets == writes + 1 and client.ui_options.get(path) == 9 and not completed(h)
			and table.concat(lines):find("shared 1 time(s), keys set 1, refused 4", 1, true),
			name .. " count atomic write before refused marker")
	end
	do
		local values = { [path] = "8" }
		local on, starts, stops, queries = false, 0, 0, 0
		local host, client, h, lines = pair(values, {}, nil, function(world)
			world.coop.debug = { state = function() queries = queries + 1 return { on = on } end }
		end)
		host.profile_timer = function()
			return { start = function() starts = starts + 1 end, stop = function() stops = stops + 1 end,
				time = function() return 125 end }
		end
		share(host, client)
		host.coop_settings.print_status()
		check(starts == 0 and not table.concat(lines):find("poll check"), name .. " no timer by default")
		queries = 0
		for _ = 1, 10 do share(host, client, 3000) end
		check(queries == 0 and starts == 0, name .. " disabled polls allocate no debug state")
		on = true
		host.SendScriptCallback("coop_debug_changed", on)
		share(host, client, 3000)
		values[path] = "9"
		share(host, client, 3000)
		host.coop_settings.print_status()
		local status = table.concat(lines)
		check(starts == 3 and stops == 3 and status:find("poll check 2, avg 0.125 ms", 1, true)
			and status:find("rebuild 1, avg 0.125 ms", 1, true), name .. " separate poll and rebuild timers")
		on = false
		host.SendScriptCallback("coop_debug_changed", on)
		share(host, client, 3000)
		check(starts == 3 and completed(h) and client.ui_options.get(path) == 9, name .. " stop poll timing")
	end
	local root = string.rep("x", 115)
	local good, bad = root .. "/loot", root .. "x/loot"
	assert(#("settings.m." .. root .. ".1") == 128)
	for _, first in ipairs({ true, false }) do
		local values, mods = { [path] = "8" }, { [good] = "5" }
		local host, client, h, lines = pair(values, mods)
		if not first then
			share(host, client)
			check(client.coop_settings.host_value("mcm", good) == "5", name .. " 128 byte key")
		end
		values[path], mods[bad] = "9", "7"
		share(host, client, 3000)
		local label = name .. (first and " first" or " subsequent")
		check(completed(h) and client.ui_options.get(path) == 9 and client.coop_settings.host_value("mcm", good) == "5"
			and client.coop_settings.host_value("mcm", bad) == nil, label .. " isolate 129 byte key")
		local writes = h.stats.lua_sets
		share(host, client, 3000)
		check(h.stats.lua_sets == writes and receiver(F.join()).ui_options.get(path) == 9, label .. " stable late join")
		host.coop_settings.print_status()
		check(table.concat(lines):find("path too long 1", 1, true) ~= nil, label .. " count skipped key")
	end
	do
		local mods = {}
		for i = 1, 10 do mods[root .. string.format("/loot%02d", i)] = string.rep("a", 6100) end
		local host, client, h = pair({ [path] = "9" }, mods)
		share(host, client)
		check(completed(h) and client.ui_options.get(path) == 9 and client.coop_settings.host_value("mcm", root .. "/loot09")
			and not client.coop_settings.host_value("mcm", root .. "/loot10"), name .. " part 9 fits, part 10 isolated")
	end
	do
		local transformed
		local host, client = pair({ [path] = "8" }, {}, nil, function(world)
			local original_reader = world.ini_file_ex.collect_section
			world.ini_file_ex.collect_section = function(self, section)
				local rows = original_reader(self, section)
				if section == "options" and transformed then rows[path] = transformed end
				return rows
			end
		end)
		share(host, client)
		check(client.ui_options.get(path) == 8, name .. " early reader baseline")
		transformed = "11"
		share(host, client, 3000)
		check(client.ui_options.get(path) == 11, name .. " early class wrapper without event")
	end
	for _, getter in ipairs({ "get_game_factor", "get_eco_factor", "get_state" }) do
		local values = { [path] = "8" }
		local factors = { g = { hit_power = 2 }, e = { buy = 3 }, tbco = 30 }
		local host, client, h = pair(values, {}, factors)
		local source_api = getter == "get_state" and host.alife_storage_manager or host.game_difficulties
		local read = source_api[getter]
		share(host, client)
		local writes = h.stats.lua_sets
		values[path] = "9"
		source_api[getter] = function(k)
			if not k or k == "hit_power" or k == "buy" then error("factor unavailable") end
			return read(k)
		end
		share(host, client, 3000)
		check(h.stats.lua_sets == writes and client.ui_options.get(path) == 8 and client.coop_settings.host_value("g", "hit_power") == 2
			and client.coop_settings.host_value("e", "buy") == 3 and client.alife_storage_manager.get_state().trader_buy_condition_override == 30,
			name .. " abort all on " .. getter)
		source_api[getter] = read
		share(host, client, 3000)
		check(client.ui_options.get(path) == 9 and completed(h), name .. " retry " .. getter)
	end
	do
		local factors = { g = { hit_power = 2, thirst = true }, e = { buy = 3 }, tbco = 30 }
		local own = { g = { hit_power = 1, thirst = false }, e = {} }
		local host, client = pair({}, {}, factors, nil, own)
		local refreshes = 0
		client.coop_trade_window = { on_factors = function() refreshes = refreshes + 1 end }
		share(host, client)
		check(client.game_difficulties.get_game_factor("hit_power") == 2 and client.game_difficulties.get_game_factor("thirst") and client.game_difficulties.get_eco_factor("buy") == 3 and client.alife_storage_manager.get_state().trader_buy_condition_override == 30,
			name .. " factors applied")
		factors.g.hit_power, factors.g.thirst, factors.e.buy, host.STATE.trader_buy_condition_override = nil, nil, nil, nil
		share(host, client, 3000)
		check(client.game_difficulties.get_game_factor("hit_power") == 1 and client.game_difficulties.get_game_factor("thirst") == false
			and client.game_difficulties.get_eco_factor("buy") == nil and client.alife_storage_manager.get_state().trader_buy_condition_override == nil
			and refreshes == 2 and client.GIVE == 0, name .. " nil restores factors, trade and prices")
		local n = #client.CMDS
		share(host, client, 3000)
		check(#client.CMDS == n, name .. " restore only once")
		own.g.hit_power, client.STATE.trader_buy_condition_override = 4, 17
		factors.g.hit_power, host.STATE.trader_buy_condition_override = 5, 40
		share(host, client, 3000)
		client.ROLE = "off"
		tick(client)
		check(own.g.hit_power == 4 and client.STATE.trader_buy_condition_override == 17, name .. " release on disconnect")
	end
	do
		local host, client, h = pair({}, {}, nil, function(_, store)
			assert(store.sync.set("session", "settings.o.gameplay.1", { [path] = "8" }))
			fill_session(store)
			F.pump()
		end)
		check(client.ui_options.get(path) == 8, name .. " markerless full baseline")
		for _ = 1, 3 do share(host, client, 3000) end
		check(completed(h) and client.ui_options.get(path) == 2 and receiver(F.join()).ui_options.get(path) == 2
			and h.sync.get("session", "filler.1") ~= nil, name .. " recover full markerless scope")
	end
	do
		local host, client, h = pair({ [path] = "9" }, {}, nil, function(_, store)
			assert(store.sync.set("session", "settings.o.gameplay.1", { [path] = "8" }))
			assert(store.sync.set("session", "settings.m.old.1", { ["old/loot"] = "1" }))
			fill_session(store)
			F.pump()
		end)
		local write = h.sync.set
		h.sync.set = function(scope, key, value)
			if key == "settings.o.gameplay.1" and value and value[path] then return false, "busy" end
			return write(scope, key, value)
		end
		share(host, client)
		local waiting_client = receiver(F.join())
		check(client.ui_options.get(path) == 8 and client.coop_settings.host_value("mcm", "old/loot")
			and waiting_client.ui_options.get(path) == 6, name .. " hide interrupted markerless migration")
		h.sync.set = write
		share(host, client, 3000)
		tick(waiting_client)
		check(completed(h) and client.ui_options.get(path) == 9 and waiting_client.ui_options.get(path) == 9
			and not client.coop_settings.host_value("mcm", "old/loot"), name .. " finish markerless migration")
	end
	do
		local host, client, h = pair({}, { ["old/loot"] = "2" }, nil, function(_, store)
			assert(store.sync.set("session", "settings.m.old.1", { ["old/loot"] = string.rep("x", 500) }))
			fill_session(store)
			F.pump()
		end)
		share(host, client)
		check(completed(h) and client.coop_settings.host_value("mcm", "old/loot") == "2",
			name .. " shrinking legacy group pays for the marker")
	end
	do
		local host, client, h, lines = pair({}, {})
		share(host, client)
		host.coop_settings.print_status()
		local status = table.concat(lines)
		check(completed(h) and status:find("baseline 0 value(s) in 0 coop.sync key(s)", 1, true)
			and status:find("keys set 0,", 1, true) and not status:find("settings shared:", 1, true),
			name .. " marker excluded from counters")
	end
end

for _, name in ipairs(modes.names()) do
	check_publisher(name, stock_reader)
	check_publisher(name, direct)
	if name ~= "none" then check_receiver(name) end
end

do
	local m = F.machines(2)
	local path = "alife/event/emission_state"
	local h = make_world("host", m, { [path] = "true" }, {}, { g = {}, e = {} })
	local cfg = h.axr_main.config
	h.ini_file_ex = new_ini_class()
	local other = h.ini_file_ex.new({ options = { [path] = "true" } })
	local value = "false"
	h.coop_game_settings = {
		locked = function() return true end,
		value = function(src, key) if src == "o" and key == path then return value end end,
		put = function(src, key, v) if src == "o" and key == path then value = tostring(v) end end,
	}
	start_mode(h)
	load_module(h, "coop_settings").on_game_start()
	check(h.ui_options.get(path) == false, "host reads the world through the configuration opened before a class replacement")
	check(other:r_value("options", path, 1) == true, "unrelated files keep their own values")
	cfg:w_value("options", path, true)
	cfg:save()
	check(value == "true" and cfg.saves == 0, "host writes to the world without saving the machine's file")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
