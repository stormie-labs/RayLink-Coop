-- Anomaly Coop Lua test: the adapter of 197- New Storylines (coop_mods_new_storylines): operacia_monolith, hidden_threat and
-- utils_slht. Where the world is decided:
--   Operation Monolith's poll of the inventory (its actor_on_update) reads every player's items, not only db.actor's;
--   Hidden Threat starts at a rank read on db.actor: an army player at the rank starts it, its opening news his;
--   a storyline the stock disabled because nobody was of the army runs again when an army player joins;
--   utils_slht counts an army player (valid_faction_actor) and the nearest standing player at a smart (actor_in_smart).
-- The adapter registers no actor_on_update of its own: the tick service (coop_route.every) runs its poll, and the mod's own
-- registered handler is swapped for the wrapper at the first update. Every answer set: hostplay, srv_world, srv_map, none.
local modes = dofile("tests/lua/support/modes.lua")
local SET = modes.names()[1]
MODE = SET == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")

local host = make_actor(vec3(0, 0, 0))
local _, soldier = spawn("coop_player_avatar", vec3(30, 0, 0), nil, { id = 500 })
local seats = { { id = 1, avatar_id = 500 } }
if SET == "hostplay" then table.insert(seats, 1, { id = 0, avatar_id = 0, is_self = true }) end
local joined = true
coop.players = function()
	if SET == "none" or not joined then return SET == "hostplay" and { seats[1] } or {} end
	return seats
end
coop.self_id = function() return SET == "srv_map" and 257 or 0 end
local rank_reads = 0
local COMMUNITY, RANK = { [0] = "actor_stalker", [500] = "actor_army" }, { [0] = 100, [500] = 100 }
local GO = getmetatable(host)
function GO:character_community() return COMMUNITY[self:id()] or "stalker" end
function GO:character_rank()
	rank_reads = rank_reads + 1
	return RANK[self:id()] or 0
end
character_community = function(obj) return obj:character_community() end
local INFO = {}
function has_alife_info(i) return INFO[i] == true end
function give_info(i) INFO[i] = true end
function disable_info(i) INFO[i] = nil end
local TIMERS = {}
local real_cte = CreateTimeEvent
function CreateTimeEvent(ev, act, t, f, ...)
	TIMERS[#TIMERS + 1] = ev .. ":" .. act
	return real_cte(ev, act, t, f, ...)
end

-- the three scripts, shaped as the mod has them (their file locals as upvalues)
local function script(name, src)
	local m = setmetatable({}, { __index = _G })
	_G[name] = m
	setfenv(assert(loadstring(src, "@" .. name .. ".script")), m)()
	return m
end
SEEN = {}
script("operacia_monolith", [[
function actor_on_update() SEEN[#SEEN + 1] = db.actor:object("af_monolith_shard") ~= nil end
function on_game_start() RegisterScriptCallback("actor_on_update", actor_on_update) end
]])
NEWS = {}
script("utils_slht", [[
function valid_faction_actor() return character_community(db.actor) == "actor_army" end
function actor_in_smart(smart, dist) return db.actor:position():distance_to_sqr(SIMBOARD.smarts_by_names[smart].position) <= (dist or 5) ^ 2 end
function HTCreateNews(sender, text) NEWS[#NEWS + 1] = text .. "@" .. db.actor:id() end
]])
script("hidden_threat", [[
local cond_rank = 5000
local function hidden_threat_update() UPDATES = (UPDATES or 0) + 1 return cond_rank end
local function actor_on_first_update() hidden_threat_update() end
function on_game_start() RegisterScriptCallback("actor_on_first_update", actor_on_first_update) end
]])
SIMBOARD = { smarts_by_names = { ht_smart = { position = vec3(33, 0, 0) } } }
local items = { [500] = { af_monolith_shard = true } }
GO.object = function(self, sec) return items[self:id()] and items[self:id()][sec] and self or nil end
coop_npc_logic = { register_actor_effect = function(name) EFFECTS = (EFFECTS or 0) + 1 end }

local present = our_file("scripts", "coop_mods_new_storylines.script") ~= nil
check(present, "coop_mods_new_storylines is a file of the gamma set")
MODS_FILES = present and { "coop_mods_core", "coop_mods_new_storylines" } or { "coop_mods_core" }
-- the frame handlers the adapter's file registers
local OWN = {}
local register = RegisterScriptCallback
function RegisterScriptCallback(name, f)
	local info = type(f) == "function" and debug.getinfo(f, "S")
	if name == "actor_on_update" and info and tostring(info.source):find("coop_mods_new_storylines", 1, true) then
		OWN[#OWN + 1] = f
	end
	return register(name, f)
end
local mod_handler
start_all(function(facade)
	modes.install(facade, SET)
	operacia_monolith.on_game_start()
	mod_handler = operacia_monolith.actor_on_update -- the handler the mod registered, before any adapter's start
end)
coop_route.on_game_start()
local tag = SET .. ": "
check(#OWN == 0, tag .. "no actor_on_update of the adapter's own at the start: the tick service runs its poll (" .. #OWN .. ")")
SendScriptCallback("actor_on_first_update")
check(#OWN == (present and 1 or 0) and (not present or (OWN[1] == operacia_monolith.actor_on_update
	and coop_main.callback_registered("actor_on_update", OWN[1]) and not coop_main.callback_registered("actor_on_update", mod_handler))),
	tag .. "the first update puts the wrapper in the mod's registered place, nothing else (" .. #OWN .. ")")
local decides = SET == "hostplay" or SET == "srv_world"

local is_active, start = coop.is_active, NOW
coop.is_active = function() return false end
NOW = start + 110
SendScriptCallback("actor_on_update")
check(rank_reads == 0, tag .. "Hidden Threat does not read rank before activation")
NOW, coop.is_active = start + 211, is_active
SendScriptCallback("actor_on_update")
check(rank_reads == (decides and 1 or 0), tag .. "Hidden Threat scans rank once on the deciding process at activation (got "
	.. rank_reads .. ")")

print("== " .. tag .. "Operation Monolith: the poll reads every player's items where the world is decided")
SEEN = {}
NOW = NOW + 2000
SendScriptCallback("actor_on_update")
check(#SEEN == 1 and SEEN[1] == decides, tag .. "the shard of the army player counts: " .. tostring(decides) .. " (" .. tostring(SEEN[1]) .. ")")
check(db.actor == host and db.actor.object == GO.object, tag .. "db.actor is the host's again, its object method its own")

print("== " .. tag .. "utils_slht: an army player is a faction actor, a player at the smart is in it")
check(utils_slht.valid_faction_actor() == decides, tag .. "valid_faction_actor with an army player: " .. tostring(decides))
check(utils_slht.actor_in_smart("ht_smart", 5) == decides, tag .. "a standing player 3 m from the smart: " .. tostring(decides))
coop.life_of = function(id) return id == 500 and "wounded" or "alive" end
check(utils_slht.actor_in_smart("ht_smart", 5) == false, tag .. "the player there is down: not in the smart")
coop.life_of = nil
check(EFFECTS == (present and 2 or nil), tag .. "the two cut scenes of the storyline are actor effects (" .. tostring(EFFECTS) .. ")")

print("== " .. tag .. "Hidden Threat: an army player at the rank starts it, with his news")
local function frame()
	NOW = NOW + 5000
	SendScriptCallback("actor_on_update")
end
frame()
check(not has_alife_info("hidden_threat_start"), tag .. "below the rank: not started")
RANK[500] = 6000
frame()
check(has_alife_info("hidden_threat_start") == decides, tag .. "at the rank: started " .. tostring(decides))
check(#NEWS == (decides and 1 or 0) and (not decides or NEWS[1] == "st_sl_hidden_threat_msg_start@500"),
	tag .. "the opening news is the army player's (" .. table.concat(NEWS, ",") .. ")")
check(db.actor == host, tag .. "db.actor is the host's again")

print("== " .. tag .. "a joining army player enables the disabled storyline again")
INFO = { hidden_threat_disabled = true }
joined = false
frame()
TIMERS = {}
joined = true
frame()
local timer = false
for _, t in ipairs(TIMERS) do if t == "cycle:stht_update" then timer = true end end
check(timer == decides and has_alife_info("hidden_threat_disabled") == not decides,
	tag .. "the storyline's update runs again: " .. tostring(decides) .. " (" .. table.concat(TIMERS, ",") .. ")")
TIMERS = {}
frame()
check(#TIMERS == 0, tag .. "once: nobody joined since (" .. table.concat(TIMERS, ",") .. ")")

done("mods_new_storylines@" .. SET)
