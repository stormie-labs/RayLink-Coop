-- The rank of the armour drop: the drop validator runs with the rank of the player whose kill it is, where this process
-- writes his character. coop_credit_rank (common) is a joint with the stock death_manager.validate_drop; where a build
-- replaces death_manager (G.A.M.M.A. Economy) the joint stays off and the build's adapter of G.A.M.M.A. Helmets need
-- armor repair kits (coop_mods_gamma_helmet_repair_kits) scopes the validator that mod's gate keeps. Once per variant
-- (the death_manager it runs) and per mode.
local modes = dofile("tests/lua/support/modes.lua")
local mode = modes.names()[1]
MODE = mode == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/mod_source.lua")
dofile("tests/lua/support/script_sets.lua")
local VARIANT = script_variant()
local PLAIN = VARIANT == "anomaly"
local LABEL = "g93.death_manager.validate_drop"
dofile("tests/lua/support/stock_replaced.lua").answer(ini_sys, VARIANT)
local on_map = mode == "hostplay" or mode == "srv_map"
coop.is_map_server = function() return mode == "srv_map" end
coop.is_dedicated = function() return mode == "srv_world" end
coop.avatar_of = function(peer) return ({ [0] = 0, [1] = 500, [2] = 502 })[peer] end
coop.peer_of_avatar = function(id) return ({ [0] = 0, [500] = 1, [502] = 2 })[id] end

local actor = make_actor()
local _, first = spawn("coop_player_npc", vec3(1, 0, 0), nil, { id = 500, kind = "stalker" })
local _, second = spawn("coop_player_npc", vec3(2, 0, 0), nil, { id = 502, kind = "stalker" })
actor.character_rank = function() return 0 end
first.character_rank = function() return 1000 end
second.character_rank = function() return 0 end

-- The variant's validator over its own module fields: the stock rank formula, and on G.A.M.M.A. its rare-armour roll.
local eco_mode, chance, roll = 2, 100, 40
local mod_math = setmetatable({ random = function() return roll end }, { __index = math })
local harness_alife = alife
local function own_sim()
	local sim = harness_alife()
	sim.actor = function() return { rank = function() return actor:character_rank() end } end
	return sim
end
INI.test_armour = { cost = 35000 }
INI.army_nosorog_outfit = { cost = 35000 }
game_difficulties = { get_eco_factor = function() return eco_mode end }
death_manager = { alife = own_sim, math = mod_math, o_cost_start = 25000, o_rank_multi = 20, o_helm_multi = 3 }
assert(mod_chunk(game_script("death_manager"), { "function validate_drop(" }, "death_manager",
	"rare_armors = { army_nosorog_outfit = true }; return true"))
local validator = death_manager.validate_drop
if not PLAIN then
	outfit_drop_mcm = {
		math = mod_math, ValidateDrop = death_manager.validate_drop,
		get_config = function() return chance end, print_dbg = function() end,
		SYS_GetParam = function() return "outfit_medium" end,
	}
	assert(mod_chunk(game_script("outfit_drop_mcm"), { "function death_manager.validate_drop(" }, "outfit_drop_mcm",
		"return true"))
end
local gate = death_manager.validate_drop

load_script("coop_main").on_game_start()
-- The world server writes no character that stands on a map server; a map authority and the co-op host write the kill's.
modes.install(load_script("coop_mode"), mode, mode == "srv_world" and { writes = function(id) return id == 0 end } or nil)
load_script("coop_mods_core").on_game_start()
load_script("coop_credit_rank").on_game_start()
if PLAIN then
	check(our_file("scripts", "coop_mods_gamma_helmet_repair_kits.script") == nil,
		"a plain install's set has no adapter of Helmets need armor repair kits")
else
	load_script("coop_mods_gamma_helmet_repair_kits").on_game_start()
end

local function point(key)
	for _, e in ipairs(coop_mods_core.unattached) do
		if e.label == LABEL and e.key == key then return e end
	end
end
local function wrapped_count()
	local n = 0
	for _, label in ipairs(coop_mods_core.wrapped) do if label == LABEL then n = n + 1 end end
	return n
end

local function drop(who, section)
	local ok, result = coop_mods_core.as_player(who, death_manager.validate_drop, section)
	assert(ok, result)
	return result
end

if mode == "none" then
	check(not death_manager.validate_drop("test_armour") and not drop(first, "test_armour"),
		"single player keeps the original rank threshold: no session, no player's rank")
else
	if PLAIN then
		check(death_manager.validate_drop ~= validator and wrapped_count() == 1 and point("validate_drop") == nil,
			"a plain install attaches the joint to the stock death_manager.validate_drop")
	else
		local off = point("validate_drop")
		check(death_manager.validate_drop == gate and off and off.message
			and off.message:find("stock death_manager replaced in this build", 1, true) ~= nil,
			"the stock joint stays off where the build replaces death_manager: the gate is the mod's own")
		check(outfit_drop_mcm.ValidateDrop ~= validator and wrapped_count() == 1 and point("ValidateDrop") == nil,
			"the build's adapter scopes the validator the Helmets gate keeps, once")
	end
	if on_map then
		check(drop(first, "test_armour") and not drop(second, "test_armour") and not death_manager.validate_drop("test_armour"),
			mode .. ": progressive drops use the rank of the kill's player")
		if not PLAIN then
			-- the highest roll despawns rare armour whatever chance a release gives it
			local usual = roll
			roll = 100
			check(not drop(first, "army_nosorog_outfit"), mode .. ": rare armour still uses its rarity roll")
			roll = usual
			chance = 0
			check(not drop(first, "test_armour"), mode .. ": the MCM veto still applies")
			chance = 100
		end
		eco_mode = 3
		check(drop(second, "test_armour"), mode .. ": full drops are independent of rank")
		eco_mode = 2
	else
		check(not drop(first, "test_armour"), mode .. ": a process that does not write the player's character keeps its own rank")
	end
end

-- A build whose Helmets gate script is gone: the stock joint stays off there too, so the adapter's own point has to be
-- loud (MOD-8), once, in the log and in coop_status, naming the mod's script.
if not PLAIN then
	outfit_drop_mcm = nil
	LOG = {}
	load_script("coop_mods_gamma_helmet_repair_kits").on_game_start()
	local loud = 0
	for _, line in ipairs(LOG) do
		if line:find("! mod outfit_drop_mcm", 1, true) then loud = loud + 1 end
	end
	local missed = point("ValidateDrop")
	check(loud == 1 and missed ~= nil and missed.message ~= nil
		and missed.message:find("! mod outfit_drop_mcm changed: script absent", 1, true) ~= nil,
		mode .. ": without the Helmets gate script the adapter says once that it did not attach, naming the mod")
end

done("credit_rank@" .. mode .. "@" .. VARIANT)
