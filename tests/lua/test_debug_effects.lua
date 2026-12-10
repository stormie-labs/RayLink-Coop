-- Anomaly Coop test: the effects of a player's personal debug flags no_needs (8) and no_part_wear (16) on his own machine.
-- The world server keeps the flags (coop.debug, DebugState); his machine applies them where the effect happens:
--   no_needs      coop_mods_fixes keeps his actor fed (the actor condition's satiety), not thirsty and rested (the
--                 actor_status_thirst / actor_status_sleep of a plain install and of G.A.M.M.A., through their own
--                 save_state / load_state)
--   no_part_wear  the adapter of arti_jamming leaves out the write of a shot's part and barrel wear (its public
--                 persist_current_weapon), the adapter of 3DSS makes the suppressor's parts wear multiplier 1, so
--                 z_3dss_silencer_parts_wear_patch adds no wear; the points are found on the real G.A.M.M.A. files
-- Roles: cooph, coopc (Co-op), srvw, srvm, srvc (Server), as tests\lua\support\stubs.lua ROLE_ANSWERS states them. A process
-- whose actor is no player (the world server, a map server) holds no needs. Not shipped. Run: tools\test_lua.cmd debug_effects
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

local ROLES = { "cooph", "coopc", "srvw", "srvm", "srvc" }
local PLAYER_MACHINE = { cooph = true, coopc = true, srvw = false, srvm = false, srvc = true }
local NO_NEEDS, NO_PART_WEAR = 8, 16
local UNJAM, DSS = "coop_mods_gamma_unjam_reload", "coop_mods_3dss"

-- the engine's coop.debug: the server's rows by peer
FLAGS = {}
coop.debug = {
	state = function() return { on = true, source = 2, serial = 1 } end,
	flags = function(peer) return FLAGS[peer] or 0 end,
	is_operator = function() return false end,
}
for _, name in ipairs({ "coop_debug_changed", "actor_on_weapon_fired" }) do AddScriptCallback(name) end
USE_MARSHAL = true
utils_data = { CTime_to_table = function(t) return t end, CTime_from_table = function(t) return t end }
actor_status = { add_indicator = function() end }
function printdbg() end

local function noop() end
local function self_peer(role) return ROLE_ANSWERS[role].self end

-- the actor's own condition (CActorCondition): satiety and the queued change of its next update
local function body(actor)
	local cond = { satiety = 1, change = 0 }
	function cond:GetSatiety() return self.satiety end
	function cond:ChangeSatiety(v) self.change = self.change + v end
	function cond:update()
		self.satiety = math.max(0, math.min(1, self.satiety + self.change))
		self.change = 0
	end
	actor.cast_Actor = function() return { conditions = function() return cond end } end
	return cond
end

-- the ticks of the coop_route service: fn -> ms; the needs are held once a second (the other ticks of coop_mods_fixes
-- are of other periods)
local TICKS = {}
local HOLD_MS = 1000
local function new_ticks(since)
	local out = {}
	for fn, ms in pairs(TICKS) do if not since[fn] and ms == HOLD_MS then out[#out + 1] = { fn = fn, ms = ms } end end
	return out
end
local function snapshot()
	local t = {}
	for fn in pairs(TICKS) do t[fn] = true end
	return t
end

-- every role starts on a clean callback table: the callbacks the scripts of the last role registered go
local REGISTERED = {}
local register = RegisterScriptCallback
function RegisterScriptCallback(n, f)
	REGISTERED[#REGISTERED + 1] = { n, f }
	return register(n, f)
end

local function start_role(role)
	for _, r in ipairs(REGISTERED) do UnregisterScriptCallback(r[1], r[2]) end
	REGISTERED = {}
	for _, n in ipairs({ "coop_main", "coop_mode", "coop_mods_core", "coop_debug_client", "coop_mods_fixes", UNJAM, DSS }) do
		rawset(_G, n, nil)
	end
	load_script("coop_main")
	load_script("coop_mode")
	ROLE_INSTALL[role](coop_mode)
	load_script("coop_mods_core")
	load_script("coop_debug_client")
	TICKS = {}
	coop_route.every = function(ms, fn)
		TICKS[fn] = ms
		return true
	end
	FLAGS = {}
end

-- the needs scripts of a plain install or of the build, enabled as game_difficulties does
local NEEDS_FROM = {
	{ "stock", stock_script },
	{ "gamma", function(n) return build_script("gamma", n) end },
}
local function needs_scripts(from)
	for _, n in ipairs({ "actor_status_thirst", "actor_status_sleep" }) do
		rawset(_G, n, nil)
		load_script(n, (from(n)))
		_G[n].create()
	end
end
local function need(name, key, field)
	local m = {}
	_G[name].save_state(m)
	return m[key] and m[key][field]
end
local function set_need(name, key, field, v) _G[name].load_state({ [key] = { [field] = v } }) end

print("== no_needs: the player's own machine keeps him fed, not thirsty and rested")
for _, run in ipairs(NEEDS_FROM) do for _, plain in ipairs(ROLES) do
	local role = plain
	start_role(role)
	needs_scripts(run[2])
	role = plain .. " (" .. run[1] .. ")"
	local actor = make_actor()
	local cond = body(actor)
	local before = snapshot()
	load_script("coop_mods_fixes").on_game_start()
	local first = new_ticks(before)
	check(#first == 1 and first[1].fn() == true, role .. ": the script loaded with the flag off: its first tick leaves the service")
	if first[1] then TICKS[first[1].fn] = nil end
	cond.satiety = 0.4
	set_need("actor_status_thirst", "drink", "last_drink", 5000)
	set_need("actor_status_sleep", "sleep", "last_sleep", 7000)
	FLAGS[self_peer(plain)] = NO_NEEDS
	SendScriptCallback("coop_debug_changed", true, 2)
	local ticks = new_ticks(before)
	if PLAYER_MACHINE[plain] then
		check(#ticks == 1, role .. ": the flag on: one tick of the service, once a second")
		local tick = ticks[1] and ticks[1].fn or noop
		local leaves = tick()
		cond:update()
		check(leaves ~= true and math.abs(cond.satiety - 1) < 1e-6, role .. ": the tick fills his satiety (" .. cond.satiety .. ")")
		check(need("actor_status_thirst", "drink", "last_drink") == 0 and need("actor_status_sleep", "sleep", "last_sleep") == 0,
			role .. ": and puts his thirst and sleepiness back to none, through the scripts' own state")
		-- they grow again (the scripts' updates, the engine's): the next tick puts them back
		cond.satiety = 0.9
		set_need("actor_status_thirst", "drink", "last_drink", 30)
		tick()
		cond:update()
		check(math.abs(cond.satiety - 1) < 1e-6 and need("actor_status_thirst", "drink", "last_drink") == 0,
			role .. ": the next tick holds them")
		-- the session is over: no effect is due, the tick leaves the service
		coop.is_active = function() return false end
		check(tick() == true, role .. ": outside a session the tick leaves the service")
		coop.is_active = function() return true end
		-- the flag off: the tick leaves, the needs grow again from there
		FLAGS[self_peer(plain)] = 0
		cond.satiety = 0.5
		set_need("actor_status_thirst", "drink", "last_drink", 40)
		check(tick() == true and cond.change == 0 and need("actor_status_thirst", "drink", "last_drink") == 40,
			role .. ": the flag off: the tick leaves the service and changes nothing")
		-- another player's flag is not his
		FLAGS[self_peer(plain) == 1 and 0 or 1] = NO_NEEDS
		local again = snapshot()
		SendScriptCallback("coop_debug_changed", true, 2)
		check(#new_ticks(again) == 0, role .. ": another player's flag takes no tick here")
	else
		check(#ticks == 0, role .. ": the actor here is no player: no tick, his needs are left alone")
		check(cond.satiety == 0.4 and need("actor_status_thirst", "drink", "last_drink") == 5000, role .. ": nothing changed")
	end
end end

print("== no_needs: a script loaded with the flag already on (a level loaded in the session) holds from its first tick")
for _, role in ipairs({ "cooph", "srvc" }) do
	start_role(role)
	needs_scripts(stock_script)
	local cond = body(make_actor())
	cond.satiety = 0.3
	FLAGS[self_peer(role)] = NO_NEEDS
	local before = snapshot()
	load_script("coop_mods_fixes").on_game_start()
	local first = new_ticks(before)
	local stays = first[1] and first[1].fn()
	cond:update()
	check(#first == 1 and stays ~= true and math.abs(cond.satiety - 1) < 1e-6, role .. ": the first tick fills him and stays")
end

-- The real G.A.M.M.A. arti_jamming over stand-ins of what its file reads at load; its public persist_current_weapon is the
-- point: the shot's damage (a file local) writes the parts only through it.
local function load_arti_jamming()
	itms_manager = { ini_parts = {} }
	a_arti_jamming_mcm = { get_config = function() return nil end }
	key_bindings = { kWPN_FIRE = 1, kWPN_ZOOM = 2, kWPN_RELOAD = 3, kWPN_FIREMODE_PREV = 4, kWPN_FIREMODE_NEXT = 5,
		kWPN_FUNC = 6, kCUSTOM21 = 7 }
	game.actor_lower_weapon = noop
	rawset(_G, "arti_jamming", nil)
	return load_script("arti_jamming", (build_script("gamma", "arti_jamming")))
end

-- a stand-in with the same shape: on_game_start registers a local shot callback; its local damage writes through the
-- module's persist_current_weapon
DAMAGE, JAMS = 0, 0
local function jam_stand_in()
	arti_jamming = from_script("arti_jamming", [[
		local M = {}
		function M.persist_current_weapon() DAMAGE = DAMAGE + 1 end
		local function calculate_jam() JAMS = JAMS + 1 end
		local function calculate_damage() M.persist_current_weapon() end
		local function actor_on_weapon_fired()
			calculate_jam()
			calculate_damage()
		end
		function M.on_game_start() RegisterScriptCallback("actor_on_weapon_fired", actor_on_weapon_fired) end
		return M
	]])
	return arti_jamming
end

-- the real z_3dss_silencer_parts_wear_patch: every roll of its extra wear succeeds over these stand-ins
local PARTS_SET = 0
local function load_parts_wear()
	z_3dss_silencer_condition = { get_parts_wear_multiplier = function() return 2 end }
	z_3dss_shared = { clamp = function(v, a, b) return math.max(a, math.min(b, v)) end }
	item_parts = {
		get_parts_con = function() return { trigger_1 = 80, barrel_1 = 90 } end,
		set_parts_con = function() PARTS_SET = PARTS_SET + 1 end,
	}
	arti_jamming = arti_jamming or {}
	arti_jamming.get_config = function() return 85 end
	arti_jamming.get_overheat_modifier = function() return 100 end
	rawset(_G, "z_3dss_silencer_parts_wear_patch", nil)
	return load_script("z_3dss_silencer_parts_wear_patch", (build_script("gamma", "z_3dss_silencer_parts_wear_patch")))
end
local function weapon()
	local w = { _cond = 0 }
	function w:weapon_in_grenade_mode() return false end
	function w:get_ammo_type() return 0 end
	function w:condition() return self._cond end
	function w:section() return "wpn_test" end
	function w:id() return 900 end
	return w
end
INI.wpn_test = { condition_shot_dec = 1 }

print("== no_part_wear: the adapters find their points on the real G.A.M.M.A. files")
do
	start_role("cooph")
	-- the shot's damage writes the parts only through the public persist_current_weapon, and nothing else calls it
	local fh = assert(io.open((build_script("gamma", "arti_jamming")), "rb"))
	local src = fh:read("*a"):gsub("\r", "")
	fh:close()
	local damage = src:match("\nlocal function calculate_damage%(.-\nend\n") or ""
	local _, calls = src:gsub("persist_current_weapon%(%)", "")
	check(src:find("\nfunction persist_current_weapon%(") ~= nil and damage:find("persist_current_weapon()", 1, true) ~= nil
		and not damage:find("set_parts_con", 1, true) and calls == 2,
		"the real arti_jamming writes a shot's wear only through its public persist_current_weapon (" .. calls .. ")")
	local jam = load_arti_jamming()
	local orig = jam.persist_current_weapon
	load_script(UNJAM)._test.guard_part_wear()
	check(type(orig) == "function" and jam.persist_current_weapon ~= orig, "the Unjam Reload adapter's wrapper is in its place")
	local wraps = 0
	for _, l in ipairs(coop_mods_core.wrapped) do if l == "arti_jamming.persist_current_weapon" then wraps = wraps + 1 end end
	check(wraps == 1, "one wrap, one label (" .. wraps .. ")")

	rawset(_G, "z_3dss_silencer_condition", nil)
	local silencer = load_script("z_3dss_silencer_condition", (build_script("gamma", "z_3dss_silencer_condition")))
	local multiplier = silencer.get_parts_wear_multiplier
	check(type(multiplier) == "function", "the real silencer module answers the parts wear multiplier")
	load_script(DSS)._test.guard_part_wear()
	check(silencer.get_parts_wear_multiplier ~= multiplier, "the 3DSS adapter's wrapper is in its place")
	FLAGS[0] = NO_PART_WEAR
	check(silencer.get_parts_wear_multiplier(weapon()) == 1, "the flag on: the multiplier is 1, the real one is not asked")
	FLAGS[0] = 0
end

print("== no_part_wear: his shots skip the part wear, the jam roll stays")
for _, role in ipairs(ROLES) do
	for _, mod_first in ipairs({ false, true }) do
		local tag = role .. (mod_first and ", the mod started first" or "")
		start_role(role)
		local jam = jam_stand_in()
		local patch = load_parts_wear()
		if mod_first then
			jam.on_game_start()
			patch.on_game_start()
		end
		load_script(UNJAM)._test.guard_part_wear()
		load_script(DSS)._test.guard_part_wear()
		if not mod_first then
			jam.on_game_start()
			patch.on_game_start()
		end
		check(axr_main.count("actor_on_weapon_fired") == 2, tag .. ": one shot callback of each mod (" .. axr_main.count("actor_on_weapon_fired") .. ")")
		local gun = weapon()
		DAMAGE, JAMS, PARTS_SET = 0, 0, 0
		SendScriptCallback("actor_on_weapon_fired", actor, gun)
		check(DAMAGE == 1 and JAMS == 1 and PARTS_SET == 1, tag .. ": the flag off: both wear paths run")
		FLAGS[self_peer(role)] = NO_PART_WEAR
		SendScriptCallback("actor_on_weapon_fired", actor, gun)
		check(DAMAGE == 1 and JAMS == 2 and PARTS_SET == 1, tag .. ": his flag on: no part wear, the jam roll stays")
		FLAGS[self_peer(role)] = NO_NEEDS
		SendScriptCallback("actor_on_weapon_fired", actor, gun)
		check(DAMAGE == 2 and PARTS_SET == 2, tag .. ": another flag of his is not this one")
		FLAGS[self_peer(role)] = NO_PART_WEAR
		coop.is_active = function() return false end
		SendScriptCallback("actor_on_weapon_fired", actor, gun)
		coop.is_active = function() return true end
		check(DAMAGE == 3 and PARTS_SET == 3, tag .. ": outside a session the mods wear as they do")
	end
end

print("== the adapters stay quiet without their mods")
do
	start_role("cooph")
	arti_jamming, z_3dss_silencer_parts_wear_patch, z_3dss_silencer_condition = nil, nil, nil
	load_script(UNJAM)._test.guard_part_wear()
	load_script(DSS)._test.guard_part_wear()
	check(#coop_mods_core.wrapped == 0, "no mod: nothing is wrapped (" .. table.concat(coop_mods_core.wrapped, ", ") .. ")")
end

done("debug_effects")
