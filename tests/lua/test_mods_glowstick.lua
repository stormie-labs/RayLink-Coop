-- A mirrored detector can disappear before its HUD motion completes.
MODE = "client"
dofile("tests/lua/support/stubs_mods.lua")
make_actor(vec3(20, 0, 0))
function device() return { cam_dir = vec3(0, 0, 1) } end
local section = "device_glowstick"
INI[section] = { light_section = "glow_def" }
local locked, equipped, hidden = false, 0, 0
function game.only_movekeys_allowed() return locked end
function game.only_allow_movekeys(on) locked = on end

local m = { glowsticks = {}, glowstick_binder = { update = function() end } }
zz_glowstick_mcm = setmetatable(m, { __index = _G })
m.start_glowstick_throw = from_script("zz_glowstick_mcm", "return function() game.only_allow_movekeys(true) end")
function m.spawn_glowstick() error("unexpected local throw") end
function m.equip_next(sec)
	check(sec == section, "next detector uses the thrown section")
	equipped = equipped + 1
	game.only_allow_movekeys(false)
end
m.actor_on_hud_animation_end = setfenv(function(item, sec, motion)
	if motion ~= "anm_throw_stick" then return end
	CreateTimeEvent("glowstick", "hide_anm", 0.007, function()
		hidden = hidden + 1
		equip_next(sec)
		return true
	end)
	alife_release_id(item:id())
end, m)
AddScriptCallback("actor_on_hud_animation_end")
RegisterScriptCallback("actor_on_hud_animation_end", m.actor_on_hud_animation_end)
load_script("coop_menu_watch")
coop_menu_watch.on_game_start()
start_all()
coop_route.on_game_start()
SendScriptCallback("actor_on_first_update")
SendScriptCallback("actor_on_update")

local function throw()
	SENT = {}
	equipped, hidden = 0, 0
	local se, obj = spawn(section, vec3(20, 0, 0), 0, { cond = 0.21 })
	m.start_glowstick_throw()
	m.spawn_glowstick(se.id, true)
	check(locked and sent_count("mods.gs_throw") == 1, "one request, input held until animation end")
	return se.id, obj
end

local id = throw()
alife_release_id(id)
run_time_events(1500)
check(not locked and equipped == 1, "early host removal completes local input and equip-next")
check(sent_count("mods.gs_throw") == 1, "local recovery cannot create another lamp")

local normal, item = throw()
SendScriptCallback("actor_on_hud_animation_end", item, section, "anm_throw_stick")
check(SE[normal] ~= nil, "only the host spends the detector")
alife_release_id(normal)
run_time_events(1500)
check(not locked and equipped == 1 and hidden == 1, "normal completion runs once")

local cancelled = throw()
run_time_events(1500)
check(not locked and equipped == 0 and SE[cancelled] ~= nil, "interrupted animation keeps the unspent item")

local displaced = throw()
alife_release_id(displaced)
local other = from_script("guitar_anim", "return function() game.only_allow_movekeys(true) end")
other()
run_time_events(1500)
check(locked and equipped == 0, "another animation owns input now")

local replaced = throw()
alife_release_id(replaced)
m.start_glowstick_throw()
run_time_events(1500)
check(locked and equipped == 0, "an older throw cannot release a newer lock from the same mod")
game.only_allow_movekeys(false)
done("mirrored glowstick")
