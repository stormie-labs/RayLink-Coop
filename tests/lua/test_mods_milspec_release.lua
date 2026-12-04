-- Milspec PDA's kill tracker (ish_kill_tracker) adds a row to tracked_bodies for every NPC or monster that dies while there
-- is an actor; the stock purges it only when the PDA's kill spots are shown or hidden, or at the first update. A map
-- server's actor is a ghost that never opens a PDA, so there every death of the session stayed. The adapter's 1 s identity
-- check runs everywhere: where this process holds the ALife (the co-op host, a map server, the world server) a body that
-- is no longer in it is released, and its row goes; a player's mirror has no ALife to judge by and keeps the row.
local modes = dofile("tests/lua/support/modes.lua")
local mode = modes.names()[1]
MODE = mode == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")
make_actor()
modes.install(load_script("coop_mode"), mode)
local live = mode ~= "none"

local stock_invalid = {} -- id -> times the stock check ran
item_milpda = { fd = {}, found_npc_pda = {}, on_option_change = function() end,
	save_state = function() end, load_state = function() end, check_for_pda_progress = function() end,
	actor_on_first_update = function() end }
ish_kill_tracker = { tracked_bodies = {}, save_state = function() end, load_state = function() end,
	safename = function(obj) return obj and obj:name() end }
-- the stock check, as far as this test needs it: a body without a server entity is no longer a valid record
function ish_kill_tracker.invalid_body_record(id, row)
	stock_invalid[id] = (stock_invalid[id] or 0) + 1
	return alife_object(id) == nil
end

load_script("coop_main").on_game_start()
load_script("coop_mods_core").on_game_start()
local P = load_script("coop_mods_pdata")
P.on_game_start()
P.register_module("ish_kill_tracker")
load_script("coop_mods_milspec_pda").on_game_start()

local function tick()
	NOW = NOW + 1000
	SendScriptCallback("actor_on_update")
end
local function rows()
	local n = 0
	for _ in pairs(ish_kill_tracker.tracked_bodies) do n = n + 1 end
	return n
end
-- a body on this map, and the row new_kill writes for it (the stock's fields)
local function death(id)
	local se, obj = spawn("stalker", nil, nil, { id = id })
	obj.name = function() return "body_" .. id end
	ish_kill_tracker.tracked_bodies[id] = { kill_id = "k" .. id, tod = NOW / 1000, id = id, killer_id = 0, companion = false,
		comm = "bandit", k_comm = "The Zone", typ = 1, ktyp = 1, name = "Bandit " .. id, kname = "Wolf", level = "l01_escape",
		text = "Bandit " .. id .. " killed by Wolf at the old village, an hour ago" }
	return se
end

print("-- a body that lies here keeps its row")
death(2000)
tick()
check(ish_kill_tracker.tracked_bodies[2000] ~= nil, mode .. ": the row of a body still on the map stays")

print("-- the body is released")
local row = ish_kill_tracker.tracked_bodies[2000]
release_id(2000)
if live then
	check(ish_kill_tracker.invalid_body_record(2000, row) == true and stock_invalid[2000] == 1,
		mode .. ": the tracker's own check judges a released body here (this process holds the ALife)")
end
tick()
if live then
	check(ish_kill_tracker.tracked_bodies[2000] == nil, mode .. ": the released body's row goes at the next check")
else
	check(ish_kill_tracker.tracked_bodies[2000] ~= nil, "none: single player keeps the stock tracker as it is")
end

print("-- a long session: thousands of deaths, the bodies released later")
local N = 5000
collectgarbage("collect")
local before = collectgarbage("count")
local lying = {}
for i = 1, N do
	local id = 3000 + i
	death(id)
	lying[#lying + 1] = id
	if #lying > 40 then release_id(table.remove(lying, 1)) end -- the stock body release keeps the map's corpses few
	if i % 20 == 0 then tick() end
end
tick()
collectgarbage("collect")
local after = collectgarbage("count")
print(string.format("  Lua heap %.0f KB -> %.0f KB over %d deaths, %d tracker rows", before, after, N, rows()))
if live then
	check(rows() <= #lying, mode .. ": only the bodies still on the map have rows (" .. rows() .. ", " .. #lying .. " lying)")
end

print("-- a player's mirror has no ALife: a body it cannot see keeps its row")
if live then
	modes.install(coop_mode, mode, { actor_is_player = function() return true end, is_player_mirror = function() return true end,
		leads_here = function() return false end, decides_world = function() return false end,
		decider = function() return "other" end })
	local seen = death(9000)
	tick()
	release_id(seen.id) -- on a mirror alife_object answers nil for every body
	local mirror_row = ish_kill_tracker.tracked_bodies[9000]
	check(ish_kill_tracker.invalid_body_record(9000, mirror_row) == false, mode .. " mirror: a body out of sight is not judged gone")
	tick()
	check(ish_kill_tracker.tracked_bodies[9000] ~= nil, mode .. " mirror: its row stays")
end

done("milspec release " .. mode)
