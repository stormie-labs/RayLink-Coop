-- Anomaly Coop Lua test: the adapter of Fair Autocomplete Tasks Enhanced (coop_mods_fair_autocomplete). The mod judges every
-- running task with this process's own actor (its PDA, its task states, the kills its tracker credits to "the player"), so a
-- group's tasks are judged once, where the world is decided by a playing actor:
--   the check loop (started by actor_on_first_update and by load_state) runs on the co-op host and in single player, and
--     never on a co-op client, a world server or a map server;
--   there, a kill or a hit by another player's character (or by the weapon he holds) is the player's, as the host's own
--     kill is, so another player's kill does not read as a stolen task; an NPC's kill stays an NPC's;
--   single player keeps the stock answers.
-- Without the mod nothing is attached and nothing is said. Every answer set: hostplay (the co-op host, and a co-op client by
-- override), srv_world, srv_map, none (single player).
local modes = dofile("tests/lua/support/modes.lua")
local SET = modes.names()[1]
MODE = SET == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")

local host = make_actor(vec3(0, 0, 0))
-- the other player's character on the host: a stalker proxy (coop.players: peer 1, avatar 500)
local _, avatar = spawn("coop_player_avatar", vec3(30, 0, 0), nil, { id = 500 })
avatar._kind = "stalker"
local _, avatar_gun = spawn("wpn_ak74", vec3(30, 0, 0), 500)
local _, bandit = spawn("sim_default_bandit", vec3(60, 0, 0))
bandit._kind = "stalker"
local function victim()
	local _, o = spawn("sim_default_duty", vec3(40, 0, 0))
	o._kind = "stalker"
	return o
end

-- The mod's two files as it has them: the tracker counts only its own actor (id AC_ID, or the holder of the weapon), the core
-- starts its check loop on the first update and again on a load. FA_RUNS counts the loop's checks.
FA_RUNS = { n = 0 }
local function module(name, src)
	local m = setmetatable({}, { __index = _G })
	setfenv(assert(loadstring(src, "@" .. name .. ".script")), m)()
	return m
end
local TRACKER_SRC = [[
_player_kills = {}
_player_hits = {}
local function is_actor(obj)
	if not obj then return false end
	return obj:id() == AC_ID
end
local function resolve_to_owner(obj)
	if not obj then return obj end
	if obj:id() == AC_ID then return obj end
	local ok, parent = pcall(function() return obj:parent() end)
	if ok and parent then return parent end
	return obj
end
function record_hit(victim, shooter)
	if not victim or not shooter then return end
	shooter = resolve_to_owner(shooter)
	if not is_actor(shooter) then return end
	local v = victim:id()
	_player_hits[v] = _player_hits[v] or {}
	_player_hits[v][shooter:id()] = { is_player = true, hit_count = 1 }
end
function record_kill(victim, killer, is_monster)
	if not victim then return end
	killer = resolve_to_owner(killer)
	local victim_id = victim:id()
	local killer_id = killer and killer:id() or nil
	local is_player = is_actor(killer)
	local killer_attributed = false
	if killer and not is_player and killer_id ~= victim_id then
		killer_attributed = IsStalker(killer) or IsMonster(killer) or false
	end
	if not is_player and _player_hits[victim_id] then is_player = true end -- assist credit
	_player_kills[victim_id] = { killer_id = killer_id, killer_attributed = killer_attributed, is_player_kill = is_player,
		is_npc_kill = not is_player, is_monster = is_monster or false }
end
function npc_on_death_callback(npc, who) record_kill(npc, who, false) end
function npc_on_hit_callback(npc, amount, local_direction, who, bone_index)
	if not npc or not who then return end
	record_hit(npc, who)
end
function on_game_start()
	RegisterScriptCallback("npc_on_death_callback", npc_on_death_callback)
	RegisterScriptCallback("npc_on_hit_callback", npc_on_hit_callback)
end
]]
local CORE_SRC = [[
local _mod_ready = false
local function do_autocompletion()
	if not _mod_ready then return end
	FA_RUNS.n = FA_RUNS.n + 1
end
function actor_on_first_update()
	_mod_ready = true
	CreateTimeEvent("fair_autocomplete", "main_loop", 2.0, function()
		pcall(do_autocompletion)
		ResetTimeEvent("fair_autocomplete", "main_loop", 2.0)
		return false
	end)
end
function save_state(m_data) end
function load_state(m_data)
	_mod_ready = true
	RemoveTimeEvent("fair_autocomplete", "main_loop")
	CreateTimeEvent("fair_autocomplete", "main_loop", 2.0, function()
		pcall(do_autocompletion)
		ResetTimeEvent("fair_autocomplete", "main_loop", 2.0)
		return false
	end)
end
function on_game_start()
	RegisterScriptCallback("actor_on_first_update", actor_on_first_update)
	RegisterScriptCallback("save_state", save_state)
	RegisterScriptCallback("load_state", load_state)
end
]]
fair_autocomplete_kill_tracker = module("fair_autocomplete_kill_tracker", TRACKER_SRC)
z_fair_autocomplete_core = module("z_fair_autocomplete_core", CORE_SRC)
local FT, FC = fair_autocomplete_kill_tracker, z_fair_autocomplete_core

MODS_FILES = { "coop_mods_core", "coop_mods_fair_autocomplete" }
local present = our_file("scripts", "coop_mods_fair_autocomplete.script") ~= nil
check(present, "coop_mods_fair_autocomplete is a file of the gamma set")
if not present then MODS_FILES = { "coop_mods_core" } end
start_all(function(facade) modes.install(facade, SET) end)
-- axr_main runs on_game_start in file order: the coop_mods_* adapters before the mod's own files
AddScriptCallback("npc_on_death_callback")
AddScriptCallback("npc_on_hit_callback")
FT.on_game_start()
FC.on_game_start()
local C = coop_mods_core
local tag = SET .. ": "

print("== " .. tag .. "one adapter attaches the loop starts and the kill credit")
local POINTS = { { FC, "z_fair_autocomplete_core", "actor_on_first_update" }, { FC, "z_fair_autocomplete_core", "load_state" },
	{ FT, "fair_autocomplete_kill_tracker", "record_kill" }, { FT, "fair_autocomplete_kill_tracker", "record_hit" } }
for _, p in ipairs(POINTS) do
	local label = p[2] .. "." .. p[3]
	local n = 0
	for _, l in ipairs(C.wrapped) do if l == label then n = n + 1 end end
	local info = debug.getinfo(p[1][p[3]], "S")
	check(n == 1 and tostring(info.source):find("coop_mods_fair_autocomplete.script", 1, true) ~= nil,
		tag .. label .. " is the adapter's wrap, once (" .. n .. ", " .. tostring(info.source) .. ")")
end
check(coop_main.callback_registered("actor_on_first_update", FC.actor_on_first_update) == true
	and coop_main.callback_registered("load_state", FC.load_state) == true,
	tag .. "the mod registered the adapter's loop starts by value")

-- The loop's checks over 10 s after the mod's start (first update, or a load).
local function loop_checks(start)
	TIMEEV = {}
	FA_RUNS.n = 0
	start()
	local started = TIMEEV["fair_autocomplete:main_loop"] ~= nil
	run_time_events(10000)
	return started, FA_RUNS.n
end
local function expect_loop(judge, who)
	local started, n = loop_checks(function() FC.actor_on_first_update() end)
	check(started == judge and (n > 0) == judge, tag .. who .. ": the first update " .. (judge and "starts" or "does not start")
		.. " the check loop (" .. tostring(started) .. ", " .. n .. " checks)")
	started, n = loop_checks(function() FC.load_state({}) end)
	check(started == judge and (n > 0) == judge, tag .. who .. ": a load " .. (judge and "starts" or "does not start")
		.. " the check loop (" .. tostring(started) .. ", " .. n .. " checks)")
end

local judge = SET == "hostplay" or SET == "none"
print("== " .. tag .. "the group's tasks are judged once, where the world is decided by a playing actor")
expect_loop(judge, SET == "hostplay" and "the co-op host" or SET == "none" and "single player" or SET == "srv_world"
	and "the world server (its actor is no player)" or "a map server (it decides no world)")
if SET == "hostplay" or SET == "srv_map" then
	MODE = "client"
	modes.install(coop_mode, SET, { is_player_mirror = function() return true end, leads_here = function() return false end,
		decides_world = function() return false end, actor_is_player = function() return true end })
	expect_loop(false, "a player's machine")
	MODE = "host"
	modes.install(coop_mode, SET)
end

print("== " .. tag .. "kills and hits: a player's are the player's where the tasks are judged")
local function kill(by)
	local v = victim()
	FT.npc_on_death_callback(v, by)
	return FT._player_kills[v:id()]
end
local r = kill(host)
check(r and r.is_player_kill and not r.killer_attributed, tag .. "this process's own actor: the player's kill")
r = kill(bandit)
check(r and r.is_npc_kill and r.killer_attributed and r.killer_id == bandit:id(),
	tag .. "an NPC's kill stays an NPC's, attributed to him")
local player_kill = SET == "hostplay"
r = kill(avatar)
check(r and r.is_player_kill == player_kill and r.killer_attributed == not player_kill, tag .. "another player's character: "
	.. (player_kill and "the player's kill, not a theft" or "the stock answer (no group here judges)"))
r = kill(avatar_gun)
check(r and r.is_player_kill == player_kill and r.killer_attributed == not player_kill, tag .. "the weapon he holds: "
	.. (player_kill and "the player's kill" or "the stock answer"))
do
	local v = victim()
	FT.npc_on_hit_callback(v, 0.3, nil, avatar, 0)
	FT.npc_on_death_callback(v, bandit)
	r = FT._player_kills[v:id()]
	check(r and r.is_player_kill == player_kill, tag .. "he wounded it, an NPC finished it: "
		.. (player_kill and "the player's assist" or "the stock answer"))
end
check(db.actor == host, tag .. "db.actor is this process's actor again")

print("== " .. tag .. "without the mod: nothing attached, nothing said")
fair_autocomplete_kill_tracker, z_fair_autocomplete_core = nil, nil
LOG = {}
local wrapped_before = #C.wrapped
local A = present and load_script("coop_mods_fair_autocomplete")
if A then A.on_game_start() end
local said = 0
for _, l in ipairs(LOG) do if l:find("fair_autocomplete", 1, true) then said = said + 1 end end
check(#C.wrapped == wrapped_before and said == 0, tag .. "absent mod: " .. (#C.wrapped - wrapped_before) ..
	" wrap(s), " .. said .. " line(s)")

done("mods_fair_autocomplete@" .. SET)
