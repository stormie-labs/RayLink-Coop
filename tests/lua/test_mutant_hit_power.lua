-- One rifle bullet of a player on a G.A.M.M.A. mutant: the power that reaches the engine's monster hit, per mode, against
-- single player for the same shot. Real grok_bo, momo_multihit_fix and coop_npc_compat as the build runs them; every
-- registered monster_on_before_hit handler runs on a process only when the router's rule for it runs there
-- (coop.route.of / coop.route.runs over the real route files), as the engine's callback router does.
-- Server and Co-op: the player's machine runs its handlers before it sends the hit (coop_requests_hits.cpp
-- client_hit_perks), the process that applies hits (the co-op host, the map server) runs its own on the hit that
-- names the player's character. The sum of the two must equal single player: grok's formula once, no NPC shooter's
-- rules, every bullet once, the second bone of one bullet dropped.
MODE = "client"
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
local function module(name, src)
	local m = setmetatable({}, { __index = _G })
	rawset(_G, name, m)
	local f = assert(loadstring(src or source(name), "@" .. name .. ".script"))
	setfenv(f, m)
	f()
	return m
end

-- The ammo the rifle fires, as the build's configs define it.
local AMMO = "ammo_5.45x39_fmj"
local function ammo_section()
	local dir = build_script("gamma", "grok_bo"):gsub("[\\/]scripts[\\/]grok_bo%.script$", "")
	local path = dir .. "\\configs\\items\\weapons\\weapon_ammo.ltx"
	local f = assert(io.open(path, "rb"), path)
	local text = f:read("*a")
	f:close()
	local body = assert(text:match("\n%[" .. AMMO:gsub("%.", "%%.") .. "%][^\n]*\n(.-)\n%["), AMMO .. " in " .. path)
	local t = {}
	for line in body:gmatch("[^\n]+") do
		local k, v = line:gsub(";.*$", ""):match("^%s*([%w_]+)%s*=%s*([%d%.%-]+)")
		if k then t[k] = tonumber(v) end
	end
	return t
end
INI[AMMO] = ammo_section()
check(INI[AMMO].k_air_resistance and INI[AMMO].k_hit, "the build's " .. AMMO .. " section is read")

hit = setmetatable({ fire_wound = 8, wound = 9, telepatic = 4, shock = 1 }, { __call = function(_, original)
	local copy = {}
	for key, value in pairs(original or {}) do copy[key] = value end
	return copy
end })

local actor = make_actor(vec3(0, 0, 0))
local _, remote = spawn("coop_player_avatar", vec3(0, 0, 0), nil, { kind = "stalker", id = PROXY })
-- The player's rifle: his own on his machine and in single player, its copy in his character's hands where hits apply.
local _, own_rifle = spawn("wpn_ak74", vec3(0, 0, 0), actor:id(), { kind = "weapon" })
local _, his_rifle = spawn("wpn_ak74", vec3(0, 0, 0), remote:id(), { kind = "weapon" })
local DIST = 20
local _, dog = spawn("pseudodog_normal", vec3(DIST, 0, 0), nil, { kind = "monster", alive = true })
local _, giant = spawn("gigant_normal", vec3(DIST, 0, 0), nil, { kind = "monster", alive = true })
for _, w in ipairs({ own_rifle, his_rifle }) do
	w.get_ammo_type = function() return 0 end
	w.weapon_is_silencer = function() return false end
end
for _, o in ipairs({ actor, remote, own_rifle, his_rifle, dog, giant }) do
	o.name = function(self) return self:section() .. self:id() end
end
dog.alive = function() return true end
giant.alive = function() return true end

-- What grok reads besides the hit: the build's ammo list of the weapon, its config, the game's difficulty.
ini_file = function() return {} end
IsGrenade = function() return false end
IsItem = function() return nil end
se_load_var = function() end
ui_wpn_params = { read_float = function() return 0.5 end }
utils_item = { get_ammo = function() return { AMMO } end }
local DIFFICULTY = 3
local state = { diff_game = { type = DIFFICULTY } }
alife_storage_manager = { get_state = function() return state end }
perk_based_artefacts = { process_artefacts = function() end }
grok_actor_damage_balancer = { actor_on_before_hit = function() end }

-- The handlers in the order they register, to run each where its rule runs it.
local registered = {}
local register = RegisterScriptCallback
function RegisterScriptCallback(name, f)
	if name == "monster_on_before_hit" then registered[#registered + 1] = f end
	return register(name, f)
end
AddScriptCallback("monster_on_before_hit")
AddScriptCallback("bullet_on_impact")

module("grok_bo")
module("momo_multihit_fix")
load_script("coop_main")
load_script("coop_mode")
load_script("coop_mods_core")
coop_main.on_game_start()
coop_mods_core.on_game_start()
local test_fs = getFS
function getFS()
	local fs = test_fs()
	fs.update_path = function(_, _, file)
		if file == "grok_bo.script" then return (build_script("gamma", "grok_bo")) end
	end
	return fs
end
local compat = load_script("coop_npc_compat")
-- axr_main loads every module first, then calls on_game_start in the order of the file names.
compat.on_game_start()
grok_bo.on_game_start()
momo_multihit_fix.on_game_start()
local function applied(what)
	for _, a in ipairs(compat._applied()) do
		if a == what then return true end
	end
	return false
end
check(applied("rewrite:grok_bo.monster_on_before_hit"), "grok's mutant handler is rewritten for every player's hit")

local function enter(name, mirror)
	MODE = mirror and "client" or (name == "none" and "sp" or "host")
	SELF = mirror and 1 or 0
	return modes.install(coop_mode, name, mirror and {
		actor_is_player = function() return true end, is_player_mirror = function() return true end,
		leads_here = function() return false end, decides_world = function() return false end,
	} or nil)
end

-- The engine's CBaseMonster__BeforeHitCallback on this process: every registered handler its rule runs here.
local function before_hit(target, h, bone)
	local flags = { ret_value = true }
	for _, f in ipairs(registered) do
		local domain = coop.route.of("monster_on_before_hit", f)
		if coop.route.runs(domain) then f(target, h, bone, flags) end
	end
	return h.power, flags.ret_value
end

local POWER = 0.6 -- the bullet's power as the shooter's game hands it to the hit (k_hit, hit_power, g_hit_pwr_modif)
local function shot(who, weapon, bullet, power)
	return { power = power or POWER, type = hit.fire_wound, draftsman = who, weapon_id = weapon:id(), bullet_id = bullet,
		direction = vec3(1, 0, 0), impulse = 1 }
end
local DIFF = { [1] = 1.3, [2] = 1.05, [3] = 0.90, [4] = 0.80 }
-- grok_bo.monster_on_before_hit for this shot, by hand: distance and air, mutant and ammo factors, the creature, the bone,
-- the barrel (no parts: whole) and the difficulty.
local function grok_by_hand(spec, bone_mult)
	local air = INI[AMMO].k_air_resistance
	return POWER / (1 + DIST / 200 * (air * 0.5 / (1 - air + 0.1))) * 0.85 * 0.85 * spec * bone_mult * DIFF[DIFFICULTY]
end
local function near(a, b) return math.abs(a - b) < 1e-9 end

-- Single player: the bullet flies, momo notes it (bullet_on_impact), then the hit.
local next_bullet = 100
local function sp_hit(target, bone, bullet)
	enter("none")
	SendScriptCallback("bullet_on_impact", { bullet_id = bullet, section = AMMO })
	return before_hit(target, shot(actor, own_rifle, bullet), bone)
end
-- A session: the player's machine first, then the process that applies the hit, with what the first one sends.
local function session_hit(name, target, bone, bullet)
	enter(name, true)
	SendScriptCallback("bullet_on_impact", { bullet_id = bullet, section = AMMO })
	local sent, keep = before_hit(target, shot(actor, own_rifle, bullet), bone)
	if not keep then return 0, false, sent end
	enter(name == "hostplay" and "hostplay" or "srv_map")
	local power, kept = before_hit(target, shot(remote, his_rifle, bullet, sent), bone)
	return power, kept, sent
end
local function bullet()
	next_bullet = next_bullet + 1
	return next_bullet
end

local SP = {}
do
	local b = bullet()
	SP.dog = sp_hit(dog, 11, b)
	SP.dog_bone2, SP.dog_bone2_kept = sp_hit(dog, 12, b)
	SP.giant = sp_hit(giant, 1, bullet())
end
check(near(SP.dog, grok_by_hand(1, 1)), string.format("single player: grok's formula on a pseudodog (%.6f, by hand %.6f)",
	SP.dog, grok_by_hand(1, 1)))
check(near(SP.giant, grok_by_hand(0.85, 2)), string.format("single player: grok's formula on a pseudogiant's weak bone (%.6f, by hand %.6f)",
	SP.giant, grok_by_hand(0.85, 2)))
check(SP.dog_bone2 == 0 and SP.dog_bone2_kept == false, "single player: momo drops the second bone of one bullet")

for _, name in ipairs(modes.names()) do
	print("== mutant hit power " .. name)
	if name == "hostplay" or name == "srv_map" then
		local b = bullet()
		local power, kept, sent = session_hit(name, dog, 11, b)
		print(string.format("   pseudodog: single player %.6f, %s %.6f (the player's machine sent %.6f)", SP.dog, name, power, sent))
		check(near(sent, POWER), name .. ": the player's machine sends the bullet's own power (grok runs where hits apply)")
		check(kept and near(power, SP.dog), name .. ": one bullet on a pseudodog takes what it takes in single player")
		local again, again_kept = session_hit(name, dog, 12, b)
		check(again == 0 and again_kept == false, name .. ": the second bone of the same bullet is dropped once")
		local all = true
		for _ = 1, 5 do
			local p, k = session_hit(name, dog, 11, bullet())
			all = all and k and near(p, SP.dog)
		end
		check(all, name .. ": five bullets in a row on one pseudodog: every one counts, each as in single player")
		local g = session_hit(name, giant, 1, bullet())
		print(string.format("   pseudogiant: single player %.6f, %s %.6f", SP.giant, name, g))
		check(near(g, SP.giant), name .. ": one bullet on a pseudogiant's weak bone takes what it takes in single player")
	elseif name == "srv_world" then
		-- The world server leads no map: a player's hit goes through it in a tunnel to the map server of his level, its Lua
		-- never sees it. What the player's machine sends is the same in both modes.
		enter("srv_world", true)
		SendScriptCallback("bullet_on_impact", { bullet_id = bullet(), section = AMMO })
		local sent, keep = before_hit(dog, shot(actor, own_rifle, next_bullet), 11)
		check(keep and near(sent, POWER), "srv_world set: the player's machine sends the bullet's own power")
	else
		local b = bullet()
		local p = sp_hit(dog, 11, b)
		check(near(p, SP.dog), "single player: the same shot again takes the same")
	end
end
done("mutant hit power")
