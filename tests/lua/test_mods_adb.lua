-- Grok's actor damage balancer in a session (its adapter coop_mods_gamma_actor_damage_balancer, the step install_adb): it counts
-- the armour and the body part, and it stops at a bullet whose weapon is not on this machine. Run: tools\test_lua.cmd mods_adb
MODE = "client"
dofile("tests/lua/support/stubs_mods.lua")
local modes = dofile("tests/lua/support/modes.lua")
print("== the damage balancer and a player's shot")
make_actor(vec3(0, 0, 0))
hit = { fire_wound = 8, wound = 6, shock = 9, light_burn = 10, burn = 11, chemical_burn = 12 }
local slots, after_wear = {}
function db.actor:item_in_slot(slot) return slots[slot] end

local WEAPONS = {}
local BOOSTED, BEFORE = {}, 0
grok_actor_damage_balancer = {}
local g = grok_actor_damage_balancer
function g.shit_booster(shit, bone, ap)
	BOOSTED[#BOOSTED + 1] = { bone = bone, ap = ap }
	shit.power = 0
end
-- the stock's shape: no weapon here, no ammo: the bullet stays as it came
function g.actor_on_before_hit(shit, bone, flags)
	BEFORE = BEFORE + 1
	if shit.type >= hit.shock then
		for _, gear in pairs(slots) do gear:set_condition(gear:condition() - 0.125) end
		if after_wear then after_wear() end
		flags.ret_value = false
	end
	if shit.type ~= hit.fire_wound then
		shit.power = 0
		return
	end
	local w = level.object_by_id(shit.weapon_id)
	if w == nil or not IsWeapon(w) then return end
	g.shit_booster(shit, bone, 3)
end
RegisterScriptCallback("actor_on_before_hit", g.actor_on_before_hit)

modes.live(load_script("coop_mode"), load_script)
load_script("coop_mods_gamma_actor_damage_balancer")
coop_mods_gamma_actor_damage_balancer.on_game_start()
local on_hit = g.actor_on_before_hit

local _, gun = spawn("wpn_ak74", vec3(1, 0, 0), nil, { id = 700 })
gun._kind = "weapon"
local _, friend = spawn("coop_player_avatar", vec3(5, 0, 0), nil, { id = 500 })
friend._kind = "stalker"

local function shot(weapon_id, who)
	return { type = hit.fire_wound, power = 0.5, weapon_id = weapon_id, draftsman = who }
end

local s = shot(700, friend)
on_hit(s, 7, {})
check(#BOOSTED == 1 and BOOSTED[1].ap == 3 and BOOSTED[1].bone == 7 and s.power == 0, "the weapon is here: the stock counts it, on that bone, once")

friend.active_item = function() return gun end
s = shot(999, friend)
on_hit(s, 3, {})
check(s.weapon_id == 700 and #BOOSTED == 2 and BOOSTED[2].ap == 3 and BOOSTED[2].bone == 3, "not here: the shooter's hands stand in, the leg takes it")

friend.active_item = function() return nil end
s = shot(999, friend)
on_hit(s, 12, {})
check(#BOOSTED == 3 and BOOSTED[3].ap == 0 and BOOSTED[3].bone == 12 and s.power == 0, "no weapon at all: still on the body part, no armour piercing")

s = { type = hit.wound, power = 0.2, weapon_id = 500, draftsman = friend }
BOOSTED = {}
on_hit(s, 12, {})
check(#BOOSTED == 0 and s.power == 0, "a blow is the stock's own")

local _, coat = spawn("novice_outfit", vec3(0, 0, 0), nil, { id = 703 })
local _, helmet = spawn("helm_respirator", vec3(0, 0, 0), nil, { id = 704 })
local _, spare = spawn("novice_outfit", vec3(0, 0, 0), nil, { id = 705 })
slots[7], slots[12] = coat, helmet
local life = "alive"
coop.life_of = function(id) if id == 0 then return life end end
local function pulse(kind)
	local h, flags, calls = { type = kind, power = 0.4 }, {}, BEFORE
	on_hit(h, 0, flags)
	check(BEFORE == calls + 1 and h.power == 0 and flags.ret_value == false, "the anomaly handler still decides each pulse once")
end
pulse(hit.burn)
check(coat:condition() == 0.875 and helmet:condition() == 0.875, "the first hit still wears both items")
life = "wounded"
for _, kind in ipairs({ hit.burn, hit.shock, hit.light_burn, hit.chemical_burn }) do
	pulse(kind)
	check(coat:condition() == 0.875 and helmet:condition() == 0.875, "a pulse during the rescue countdown spares both items")
end
spare:set_condition(0.25)
after_wear = function() slots[7] = spare helmet:set_condition(1) end
pulse(hit.shock)
check(spare:condition() == 0.25 and helmet:condition() == 1, "neither a replacement nor a repair is overwritten")
after_wear, life = nil, "alive"
pulse(hit.shock)
check(spare:condition() == 0.125 and helmet:condition() == 0.875, "revival resumes ordinary wear")

local paw = load_script("coop_mods_paw")
paw.on_game_start()
local personal_without_paw = PERSONAL.script_zone
tasks_placeable_waypoints = {}
ui_paw_reticle = { UIPAWReticle = { GetTargetName = function() return "stock" end } }
paw.on_game_start()
check(personal_without_paw == nil and PERSONAL.script_zone == true, "the PAW adapter makes script_zone personal only with the waypoint mod")

print(string.format("%d passed, %d failed", PASSES or 0, FAILS or 0))
