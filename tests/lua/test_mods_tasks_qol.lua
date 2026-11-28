-- Anomaly Coop Lua test: the adapter of 463- Tasks QoL Pack (coop_mods_tasks_qol), which provides nta_utils, the task
-- helpers of the New Tasks family. One adapter attaches the five helpers and the pulse light:
--   actor_in_range / entity_in_range without a point measure from the nearest standing player, not only from db.actor;
--   spawn_at_position / find_random_stalker do nothing on a player's machine (no stalker simulation there);
--   is_axe(killer) reads the killer's hand;
--   spawn_pulse records the pulse for the map's viewers (coop_world_fx_mods.show_pulse) and keeps the original call.
-- Without nta_utils nothing is attached and nothing is said. Every answer set: hostplay (the co-op host, and a co-op client
-- by override), srv_world, srv_map, none (single player).
local modes = dofile("tests/lua/support/modes.lua")
local SET = modes.names()[1]
MODE = SET == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")

local host = make_actor(vec3(0, 0, 0))
local _, near = spawn("coop_player_avatar", vec3(30, 0, 0), nil, { id = 500 })
local _, far = spawn("coop_player_avatar", vec3(300, 0, 0), nil, { id = 600 })
local seats = { { id = 1, avatar_id = 500 }, { id = 2, avatar_id = 600 } }
if SET == "hostplay" then table.insert(seats, 1, { id = 0, avatar_id = 0, is_self = true }) end
coop.players = function() return SET == "none" and {} or seats end
coop.self_id = function() return SET == "srv_map" and 257 or 0 end
local LIFE = {}
coop.life_of = function(id) return LIFE[id] or "alive" end

-- nta_utils as the mod has it (its helpers read db.actor)
local LIGHTS = {}
function script_light()
	local l = { set_position = function(self, p) self.pos = p end, update = function() end }
	LIGHTS[#LIGHTS + 1] = l
	return l
end
local function utils()
	local m = setmetatable({}, { __index = _G })
	setfenv(assert(loadstring([[
function actor_in_range(vector, dist) return db.actor:position():distance_to(vector) < dist end
function entity_in_range(id, dist, vector)
	local v = vector or db.actor:position()
	local se = alife_object(id)
	if not se then return false end
	return se.position:distance_to(v) < dist
end
function spawn_at_position(section, pos) return alife_create(section, pos).id end
function find_random_stalker() return { id = 777 } end
function is_axe()
	local item = db.actor:active_item()
	return item and string.find(item:section(), "axe")
end
function spawn_pulse(pos)
	local l = script_light()
	l:set_position(pos)
	return "stock pulse"
end
]], "@nta_utils.script")), m)()
	return m
end
nta_utils = utils()
local GO = getmetatable(host)
function GO:active_item() return self._held end
local function held(sec) return { section = function() return sec end } end

MODS_FILES = { "coop_mods_core", "coop_mods_tasks_qol" }
local present = our_file("scripts", "coop_mods_tasks_qol.script") ~= nil
check(present, "coop_mods_tasks_qol is a file of the gamma set")
if not present then MODS_FILES = { "coop_mods_core" } end
start_all(function(facade) modes.install(facade, SET) end)
local C = coop_mods_core
local tag = SET .. ": "

local HELPERS = { "actor_in_range", "entity_in_range", "spawn_at_position", "find_random_stalker", "is_axe" }
print("== " .. tag .. "one adapter attaches the five helpers and the pulse light")
for _, name in ipairs({ unpack(HELPERS) }) do
	local info = debug.getinfo(nta_utils[name], "S")
	local n = 0
	for _, l in ipairs(C.wrapped) do if l == "nta_utils." .. name then n = n + 1 end end
	check(n == 1 and tostring(info.source):find("coop_mods_tasks_qol.script", 1, true) ~= nil,
		tag .. "nta_utils." .. name .. " is the Tasks QoL adapter's wrap, once (" .. n .. ", " .. tostring(info.source) .. ")")
end
do
	local info = debug.getinfo(nta_utils.spawn_pulse, "S")
	local n = 0
	for _, l in ipairs(C.wrapped) do if l == "nta_utils.spawn_pulse light" then n = n + 1 end end
	check(n == 1 and tostring(info.source):find("coop_mods_tasks_qol.script", 1, true) ~= nil,
		tag .. "the pulse light is the Tasks QoL adapter's wrap, once (" .. n .. ", " .. tostring(info.source) .. ")")
end

local decides = SET == "hostplay" or SET == "srv_world"
print("== " .. tag .. "the range helpers measure from the nearest standing player")
local spot = vec3(35, 0, 0)
check(nta_utils.actor_in_range(spot, 10) == decides, tag .. "a player 5 m from the point: " .. tostring(decides))
LIFE[500] = "wounded"
check(nta_utils.actor_in_range(spot, 10) == false, tag .. "the player there is down: nobody in range")
LIFE[500] = nil
local se_squad = alife_create("squad", vec3(32, 0, 0))
check(nta_utils.entity_in_range(se_squad.id, 10) == decides, tag .. "a squad 2 m from a player: " .. tostring(decides))
check(nta_utils.entity_in_range(se_squad.id, 10, vec3(0, 0, 0)) == false, tag .. "with a point given: the original answer")
check(nta_utils.actor_in_range(vec3(1, 0, 0), 10) == (SET ~= "srv_world"), tag .. (SET == "srv_world"
	and "the world server's own actor is no player: not in range" or "this process's actor near the point: in range"))

print("== " .. tag .. "is_axe reads the killer's hand")
host._held, near._held = nil, held("wpn_axe")
check((nta_utils.is_axe(near) and true or false) == decides, tag .. "a player's axe counts where the world is decided: "
	.. tostring(decides))
check(not nta_utils.is_axe(), tag .. "no killer given: the host's hand, as the stock")
check(db.actor == host, tag .. "db.actor is the host's again")

print("== " .. tag .. "a player's machine spawns nothing and queries no stalker")
local before = #CREATED
local id = nta_utils.spawn_at_position("stalker", vec3(1, 0, 0))
check(SET == "none" or (type(id) == "number" and #CREATED == before + 1), tag .. "this process spawns the task's NPC")
check(nta_utils.find_random_stalker() ~= nil, tag .. "and queries its stalker simulation")
if SET == "hostplay" or SET == "srv_map" then
	MODE = "client"
	modes.install(coop_mode, SET, { is_player_mirror = function() return true end, leads_here = function() return false end,
		decides_world = function() return false end, actor_is_player = function() return true end })
	before = #CREATED
	check(nta_utils.spawn_at_position("stalker", vec3(1, 0, 0)) == nil and #CREATED == before,
		tag .. "a player's machine cannot spawn an NTA NPC")
	check(nta_utils.find_random_stalker() == nil, tag .. "a player's machine cannot query the stalker simulation")
	MODE = "host"
	modes.install(coop_mode, SET)
end

print("== " .. tag .. "the pulse: recorded for the map's viewers, the original call kept")
LIGHTS = {}
local r = nta_utils.spawn_pulse(vec3(7, 6, 5))
check(r == "stock pulse", tag .. "the original call runs")
if SET == "srv_world" or SET == "srv_map" then
	check(#LIGHTS == 0, tag .. "a headless server makes no stock light (" .. #LIGHTS .. ")")
elseif SET == "hostplay" then
	check(#LIGHTS == 1 and LIGHTS[1].pos and LIGHTS[1].pos.x == 7, tag .. "the playing host draws the stock light")
end

print("== " .. tag .. "without nta_utils: nothing attached, nothing said")
nta_utils = nil
LOG = {}
local wrapped_before = #C.wrapped
local Q = load_script("coop_mods_tasks_qol")
if Q then Q.on_game_start() end
local said = 0
for _, l in ipairs(LOG) do if l:find("nta_utils", 1, true) then said = said + 1 end end
check(#C.wrapped == wrapped_before and said == 0, tag .. "absent nta_utils: " .. (#C.wrapped - wrapped_before) ..
	" wrap(s), " .. said .. " line(s)")

done("mods_tasks_qol@" .. SET)
