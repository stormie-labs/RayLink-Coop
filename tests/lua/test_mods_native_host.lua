-- RayLink-native host adapter regressions; the original mod data remains in its own fields.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
make_actor(vec3(0, 0, 0))
local _, peer = spawn("coop_player_avatar", vec3(20, 0, 0), nil, { id = 500 })
peer._kind = "stalker"

INI.device_glowstick = { light_section = "glow_def" }
INI.glow_def = { color_r2 = "0.1,0.5,0.3,0.9" }
utils_stpk = { get_lamp_data = function() return {} end, set_lamp_data = function() end }
zz_glowstick_mcm = { spawn_glowstick = function() end, glowstick_binder = { update = function() end }, glowsticks = {} }
start_all()
local function from(name, t) coop_main.on_event("mods." .. name, coop_main.encode(t), 1) end

-- Characterization: a ground glowstick close to the requester is converted by the host.
local near_item = spawn("device_glowstick", vec3(20, 0, 1))
from("gs_throw", { s = "device_glowstick", i = near_item.id, t = false, c = 0.7,
	x = 20, y = 0, z = 1, dx = 0, dy = 0, dz = 1 })
check(SE[near_item.id] == nil and #CREATED == 1 and CREATED[1].sec == "lights_glowstick",
	"glowstick: nearby dropped item becomes one host lamp")

-- A forged dropped-item ID must not consume somebody else's distant world item.
local far_item = spawn("device_glowstick", vec3(100, 0, 0))
local made = #CREATED
from("gs_throw", { s = "device_glowstick", i = far_item.id, t = false, c = 0.7,
	x = 20, y = 0, z = 1, dx = 0, dy = 0, dz = 1 })
check(SE[far_item.id] ~= nil and #CREATED == made,
	"glowstick: distant dropped item cannot be converted at the requester")

check(coop_mods_core.stats.errors == 0, "native host adapters report no Lua errors")
done("MODS NATIVE HOST")
