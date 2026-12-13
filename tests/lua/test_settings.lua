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

-- luabind-like class: methods are looked up on the class at call time, so patched methods reach old instances
local function new_ini_class()
	local cls = {}
	local mt = { __index = function(_, k) return cls[k] end }
	function cls.new(data) return setmetatable({ data = data, cache = {}, saves = 0 }, mt) end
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
	function cls.collect_section(self, s)
		local t = {}
		for k, v in pairs(self.data[s] or {}) do t[k] = v end
		return t
	end
	return cls
end

local OPT_DEFS = {
	["gameplay/general/max_tasks"] = { val = 2, def = 2 },
	["gameplay/general/npc_loot_distance"] = { val = 2, def = 5 },
	["video/basic/fov"] = { val = 2, def = 75 },
	["alife/event/emission_state"] = { val = 1, def = true },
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
		keys = keys + 1
		local src = key:match("^settings%.(%a)%.")
		for path, v in pairs(t) do out[src .. "|" .. path] = v end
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
check(Cl.CMDS[1] == "g:type", "difficulty type is applied first")
check(Cl.STATE.trader_buy_condition_override == 40, "trader buy condition (save storage) follows the host")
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
check(HM.stats.lua_sets == sets + 2, "the host sets only the two keys that changed (" .. (HM.stats.lua_sets - sets) .. ")")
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
check(C2.FIRED == 0, "the first update with the same values runs no on_option_change")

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

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
