local callbacks, modules = {}, {}
local active, needs, no_parts, now = true, false, false, 1000
local thirst_on, sleep_on, jams, worn, suppressor_worn = true, false, 0, 0, 0
local passed, failed = 0, 0

local function check(ok, label)
	if ok then passed = passed + 1 else failed = failed + 1 end
	print((ok and "  ok   " or "  FAIL ") .. label)
end

local function load_script(name)
	local env = setmetatable({}, { __index = _G })
	setfenv(assert(loadfile("gamedata/scripts/" .. name .. ".script")), env)()
	return env
end

function RegisterScriptCallback(name, callback)
	callbacks[name] = callbacks[name] or {}
	table.insert(callbacks[name], callback)
end

local function fire(name)
	for _, fn in ipairs(callbacks[name] or {}) do fn() end
end

function time_global() return now end
coop = { is_active = function() return active end }
coop_debug_client = {
	active = function() return active end,
	flag_on = function(name)
		return (name == "no_needs" and needs) or (name == "no_part_wear" and no_parts)
	end,
}
modules.game_difficulties = { get_game_factor = function(name) return name == "thirst" end }
modules.actor_status_thirst = { toggle_feature = function(on) thirst_on = on end }
modules.actor_status_sleep = { toggle_feature = function(on) sleep_on = on end }

local function calculate_damage() worn = worn + 1 end
local function actor_on_weapon_fired()
	jams = jams + 1
	calculate_damage()
end
modules.arti_jamming = { on_game_start = function()
	RegisterScriptCallback("actor_on_weapon_fired", actor_on_weapon_fired)
end }
local function damage_random_part() suppressor_worn = suppressor_worn + 1 end
local function wear_barrel() suppressor_worn = suppressor_worn + 1 end
local function suppressor_shot()
	damage_random_part()
	wear_barrel()
end
modules.z_3dss_silencer_parts_wear_patch = { on_game_start = function()
	RegisterScriptCallback("actor_on_weapon_fired", suppressor_shot)
end }

coop_mods_core = load_script("coop_mods_core")
coop_mods_core.mod = function(name) return modules[name] end
coop_mods_core.install = function(_, name, fn) if name == "debug_needs" then fn() end end
coop_mods_core.status_line = function() end
coop_mods_core.bind_hook = function() end
coop_mods_core.report = function() end
coop_util = load_script("coop_util")
load_script("coop_mods_fixes").on_game_start()
local item_state = load_script("coop_mods_item_state")
item_state.guard_debug_part_wear(modules.arti_jamming, "calculate_damage")
item_state.guard_debug_part_wear(modules.z_3dss_silencer_parts_wear_patch, "damage_random_part", false)
item_state.guard_debug_part_wear(modules.z_3dss_silencer_parts_wear_patch, "wear_barrel", false)
modules.arti_jamming.on_game_start()
modules.z_3dss_silencer_parts_wear_patch.on_game_start()

needs = true
fire("coop_debug_changed")
check(thirst_on == false and sleep_on == false, "needs flag disables the installed status features")
thirst_on = true
fire("actor_on_update")
check(thirst_on == false, "applying options cannot leave thirst enabled while the debug flag is on")
needs = false
fire("coop_debug_changed")
check(thirst_on == true and sleep_on == false, "turning the flag off restores each configured feature")
needs = true
fire("coop_debug_changed")
fire("actor_on_net_destroy")
check(thirst_on == true and sleep_on == false, "leaving the character restores configured needs")

fire("actor_on_weapon_fired")
check(jams == 1 and worn == 1 and suppressor_worn == 2, "ordinary shots keep both mod wear paths")
no_parts = true
fire("actor_on_weapon_fired")
check(jams == 2 and worn == 1 and suppressor_worn == 2, "debug skips both wear paths and keeps jam evaluation")
active = false
fire("actor_on_weapon_fired")
check(jams == 3 and worn == 2 and suppressor_worn == 4, "single-player shots use the original mod behavior")

print(string.format("%d passed, %d failed", passed, failed))
if failed > 0 then os.exit(1) end
