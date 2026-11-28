-- G.A.M.M.A. Artefacts Reinvention (perk_based_artefacts) has one adapter: every attachment to the mod is
-- coop_mods_gamma_artefacts_reinvention's, and the mod-free bodies are its three part files (coop_artefacts_reinvention_perks,
-- _dots, _abilities), which name no mod script. Momopate's tweaks (G.A.M.M.A. Actor Damage Balancer) and Grok's ballistics
-- (G.A.M.M.A. Close Quarter Combat) reach the parts only through their own adapters. The mod is a fixture of the points the
-- adapter attaches to; the real mod functions run in test_mods_perk_dots, test_mods_perk_abilities and test_mods_perks_death.
-- Every answer set.
local modes = dofile("tests/lua/support/modes.lua")
local set = modes.names()[1]
MODE = set == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")

local ADAPTER = "coop_mods_gamma_artefacts_reinvention"
local PARTS = { "coop_artefacts_reinvention_abilities", "coop_artefacts_reinvention_dots", "coop_artefacts_reinvention_perks" }
-- the adapters that attach to the perks, in file-name order (axr_main starts them so)
local ADAPTERS = { "coop_mods_gamma_actor_damage_balancer", ADAPTER, "coop_mods_gamma_close_quarter_combat" }
local MIRROR = { actor_is_player = function() return true end, is_player_mirror = function() return true end,
	leads_here = function() return false end, decides_world = function() return false end }
-- the labels of the adapter's wraps of the mod's functions
local LABELS = { "perk_based_artefacts.process_artefacts",
	"perk_based_artefacts.artefact_on_monster_before_hit_functions.af_repei:coop_bleed",
	"perk_based_artefacts.artefact_on_npc_before_hit_functions.af_repei:coop_bleed",
	"perk_based_artefacts.af_chelust:coop_heal", "perk_based_artefacts.af_ball:coop_kick",
	"perk_based_artefacts.af_tapeworm.stun_func:coop_cmd", "perk_based_artefacts.add_timed_effect:coop_death_lamp",
	"perk_based_artefacts.af_serofim:coop_down" }

local function file_of(source) return tostring(source):match("([%w_]+)%.script$") end

-- the death rewrites read the mod's source through the game's file system: no loose file here
local stub_fs = getFS
function getFS()
	local fs = stub_fs()
	fs.update_path = function() return nil end
	return fs
end

local actor = make_actor()
local next_id = 700
local function creature(kind, alive)
	next_id = next_id + 1
	local _, o = spawn(kind == "stalker" and "stalker" or "dog_weak", vec3(1, 0, 0), nil,
		{ id = next_id, kind = kind, alive = alive })
	o.change_health = function() end
	return o
end

-- The points the adapter attaches to, each a function of the mod's own shape (the Thistle's bleeding effect keeps the
-- creature and the loss as upvalues; the mod's functions share has_alife_info as a file local).
local MOMO_TIMERS, EYE_ROLL = 0, nil
local function make_pba()
	local m = {}
	local function repei(_, _, _, _, victim)
		local npc, bleeding_hit = victim, -0.2
		momopate_pba_tweaks.s_event(3.5, function() npc:change_health(bleeding_hit) end)
	end
	local actor_is_dying = false
	local has_alife_info = function() return false end
	m.artefact_props = {
		af_kogot = { on_death = from_script("momopate_pba_tweaks", "return function(monster_id) end"), dice_roll = 7,
			valid_hits = {} },
		af_dragon_eye = { on_death = function() end, dice_roll = 5 },
		af_tapeworm = { stun_func = function() end },
	}
	m.process_artefacts = function(tbl)
		if tbl == m.artefact_on_npc_death_functions then EYE_ROLL = m.artefact_props.af_dragon_eye.dice_roll end
	end
	m.artefact_on_monster_before_hit_functions = { af_repei = repei }
	m.artefact_on_npc_before_hit_functions = { af_repei = repei }
	m.artefact_on_update_functions = { af_chelust = function() end }
	m.artefact_on_key_press_functions = { af_ball = function() end }
	m.artefact_on_before_death_functions = { af_serofim = function() return actor_is_dying end }
	m.artefact_on_npc_death_functions = { af_skull_miser = function() end }
	m.artefact_on_monster_death_functions = {}
	m.artefact_on_equip_functions = { af_fire_loop = function() end }
	m.add_timed_effect = function() end
	m.give_info, m.disable_info = function() end, function() end
	m.lucifer_active = function() return has_alife_info("lucifer_active") end
	m.timed_effects, m.callbacks = {}, {}
	return m
end

-- A start as axr_main makes it: the mode layers, then the adapters in file-name order. opts.skip names an adapter that is not
-- started; opts.momo, opts.grok: Momopate's tweaks, Grok's ballistics are installed. Who wraps a point of the mod, and who
-- registers a frame handler, is noted with the file that calls.
local function boot(opts)
	MOMO_TIMERS, EYE_ROLL = 0, nil
	perk_based_artefacts = make_pba()
	momopate_pba_tweaks = opts.momo and { s_event = function() MOMO_TIMERS = MOMO_TIMERS + 1 end } or nil
	grok_bo = opts.grok and {} or nil
	load_script("coop_main").on_game_start()
	modes.install(load_script("coop_mode"), set)
	local core = load_script("coop_mods_core")
	core.on_game_start()
	-- fresh parts: what an adapter registered in an earlier start is not there
	for _, n in ipairs(PARTS) do
		if our_file("scripts", n .. ".script") then load_script(n) end
	end
	local pba = perk_based_artefacts
	local wraps, frames = {}, {}
	local wrap, register = core.wrap, RegisterScriptCallback
	core.wrap = function(tbl, key, label, make, ...)
		if tbl == pba or tostring(label):find("perk_based_artefacts.", 1, true) == 1 then
			wraps[#wraps + 1] = { label = label, key = key, made = make ~= nil,
				file = file_of(debug.getinfo(2, "S").source) }
		end
		return wrap(tbl, key, label, make, ...)
	end
	RegisterScriptCallback = function(name, f)
		if name == "actor_on_update" then frames[#frames + 1] = file_of(debug.getinfo(2, "S").source) end
		return register(name, f)
	end
	local started = {}
	for _, n in ipairs(ADAPTERS) do
		if opts.skip ~= n and our_file("scripts", n .. ".script") then started[#started + 1] = load_script(n) end
	end
	for _, m in ipairs(started) do m.on_game_start() end
	SendScriptCallback("actor_on_first_update")
	core.wrap, RegisterScriptCallback = wrap, register
	return { wraps = wraps, frames = frames, core = core }
end

local function death_rewrite_reason(core, label)
	for _, e in ipairs(core.unattached) do
		if e.label == label then return tostring(e.message) end
	end
	return nil
end

print("== artefacts reinvention " .. set)
local b = boot({ momo = true, grok = true })

-- 1. One adapter holds every attachment to the mod.
do
	local wrapped, elsewhere = {}, {}
	for _, w in ipairs(b.wraps) do
		if w.file == ADAPTER then
			if w.made then wrapped[w.label] = true end
		else
			elsewhere[#elsewhere + 1] = tostring(w.file) .. ": " .. tostring(w.label)
		end
	end
	local missing = {}
	for _, label in ipairs(LABELS) do
		if not wrapped[label] then missing[#missing + 1] = label end
	end
	check(#missing == 0, set .. ": the adapter wraps every point of the mod (missing: " .. table.concat(missing, ", ") .. ")")
	check(#elsewhere == 0, set .. ": one adapter holds every perk_based_artefacts attachment ("
		.. table.concat(elsewhere, "; ") .. ")")
end

-- 2. The part files name no mod script (tools/mod_names.txt).
do
	local scripts = {}
	for line in io.lines("tools/mod_names.txt") do
		local script = line:match("^script (%S+)")
		if script then scripts[#scripts + 1] = script end
	end
	for _, n in ipairs(PARTS) do
		local path = our_file("scripts", n .. ".script")
		local fh = path and io.open(path, "r")
		local src = fh and fh:read("*a") or ""
		if fh then fh:close() end
		local named = {}
		for _, script in ipairs(scripts) do
			if src:find("%f[%w_]" .. script:gsub("%p", "%%%0") .. "%f[^%w_]") then named[#named + 1] = script end
		end
		check(src ~= "" and #scripts > 0 and #named == 0, set .. ": " .. n .. " is a part file that names no mod script ("
			.. table.concat(named, ", ") .. ")")
	end
end

-- 6. One frame handler for the abilities' and the bleeding's ticks.
do
	local mine, parts = 0, 0
	for _, f in ipairs(b.frames) do
		if f == ADAPTER then mine = mine + 1 end
		for _, n in ipairs(PARTS) do
			if f == n then parts = parts + 1 end
		end
	end
	check(mine == 1 and parts == 0, set .. ": one actor_on_update for the perks (adapter " .. mine .. ", parts " .. parts .. ")")
end

-- 3. The death rewrites take Momopate's source only when the balancer's adapter allowed it.
local reason = death_rewrite_reason(b.core, "pba.claw_death")
check(reason ~= nil and not reason:find("unsupported source", 1, true),
	set .. ": with the balancer's adapter the rewrite reads Momopate's source (" .. tostring(reason) .. ")")
local without_adb = boot({ momo = true, grok = true, skip = "coop_mods_gamma_actor_damage_balancer" })
reason = death_rewrite_reason(without_adb.core, "pba.claw_death")
check(reason ~= nil and reason:find("unsupported source momopate_pba_tweaks.script", 1, true) ~= nil,
	set .. ": without it Momopate's source is no supported one (" .. tostring(reason) .. ")")

-- 4. and 5. On a player's machine: the bleeding capture and the stalker death.
local function as_owner() modes.install(coop_mode, set, MIRROR) end
local function bleed_once()
	local victim = creature("monster")
	perk_based_artefacts.artefact_on_monster_before_hit_functions.af_repei(actor, 1, {}, { "af_repei" }, victim,
		{ power = 1, type = 8, draftsman = actor })
	return MOMO_TIMERS
end
local function stalker_death()
	local victim = creature("stalker", false)
	perk_based_artefacts.process_artefacts(perk_based_artefacts.artefact_on_npc_death_functions, victim, actor)
	return EYE_ROLL
end
if set == "none" then
	check(bleed_once() == 1, "single player: the Thistle adds the mod's own timed effect")
	check(stalker_death() == 5, "single player: the stalker death runs as the mod's own")
else
	-- without the balancer's adapter Momopate's timer is the mod's own: its bleeding effect runs here
	as_owner()
	check(bleed_once() == 1, set .. ": without the balancer's adapter the Thistle capture leaves Momopate's timer alone")
	boot({ momo = true, grok = true })
	as_owner()
	check(bleed_once() == 0, set .. ": the Thistle capture covers Momopate's timer through the balancer's adapter")
	check(stalker_death() == math.huge,
		set .. ": the CQC adapter said Grok's ballistics supply the hits: a stalker death without one rolls no eye")
	boot({ momo = true, grok = true, skip = "coop_mods_gamma_close_quarter_combat" })
	as_owner()
	check(stalker_death() == 5, set .. ": without the CQC adapter's word the stalker death runs with the mod's own roll")
	boot({ momo = true, grok = false })
	as_owner()
	check(stalker_death() == 5, set .. ": without Grok's ballistics the stalker death runs with the mod's own roll")
end

check(b.core.stats.errors == 0, set .. ": no Lua errors (" .. b.core.stats.errors .. ")")
done("artefacts reinvention " .. set)
