-- The G.A.M.M.A. fate task "Radio Silence" (tasks_fate fate_task, simulation_task_52) fails after a level change while the
-- player who carries its PDA still loads (B3032, B4016: the PDA loss came before the clients appeared on the new level).
-- The stock functor at stage 4 asks utils_item.has_item_by_id for the PDA (stage 3 when nobody of the group holds it) and at
-- stage 3 fails the task when the PDA is not online (level.object_by_id). A player who is not in the world has no character
-- on this machine: nothing he carries is counted and nothing of it is online. The real tasks_fate runs through the real
-- coop_quests_party check wrapper, once per answer set:
--   hostplay   the co-op host decides; his guest (not the taker) carries the PDA and loads after the host: the task waits
--   srv_world  the world server decides; the carrier moves to another map server and loads there: the task waits
--   srv_map    a map server's check answers as the host's (host_party): the same wait
--   none       no session: the stock rule (a PDA in another character is lost), stage 3 and then fail
-- The wait ends when he is in the world (his character counts again) and, for one who stays out, after the longest wait.
-- Only the check of a task whose item (its target, an id of its var) a character out of the world holds waits: the other
-- tasks of the group are checked as usual while he loads.
local modes = dofile("tests/lua/support/modes.lua")
local name = modes.names()[1]
MODE = name == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

local world_mode = name == "srv_world"
local map_mode = name == "srv_map"
if world_mode or map_mode then
	coop.is_map_server = function() return map_mode end
	coop.is_dedicated = function() return world_mode end
	coop.levels = {
		split = function() return true end,
		my_level = function() return map_mode and 8 or 1 end,
		level_of_player = function() return 8 end,
		carried = function() return {} end,
	}
end
local carrier = nil -- the avatar of peer 1 while he is in the world, nil while he loads
coop.players = function()
	if MODE == "sp" then return {} end
	return { { id = 0, is_self = true, avatar_id = 0 }, { id = 1, avatar_id = carrier } }
end
coop.avatar_of = function(peer) return peer == 0 and 0 or carrier end

make_actor(vec3(0, 0, 0))
local character = spawn("coop_player_avatar", vec3(5, 0, 0), nil, { id = 501, offline = true })

local VARS = {}
function load_var(_, k, d) local v = VARS[k] if v == nil then return d end return v end
function save_var(_, k, v) VARS[k] = v end
local INFOS = {}
has_alife_info = function(info) return INFOS[info] == true end
-- stock utils_item.has_item_by_id(nil, id, sec): the actor's own item
utils_item = { has_item_by_id = function(npc, id, sec)
	local se = alife_object(id)
	return npc == nil and se ~= nil and se.parent_id == 0 and (sec == nil or se:section_name() == sec)
end }
-- coop_tasks_items.party_holds_id: a player character of this machine holds it (the actor, or a character of a player
-- who is in the world: his row has his avatar)
coop_tasks_items = { party_holds_id = function(id, sec)
	local se = alife_object(id)
	if not se or (sec and se:section_name() ~= sec) then return false end
	for _, p in ipairs(coop.players()) do
		if p.avatar_id ~= nil and p.avatar_id == se.parent_id then return true end
	end
	return false
end }

local function load_mod(mod)
	local path = build_script("gamma", mod)
	local file = assert(io.open(path, "rb"), path)
	local src = file:read("*a")
	file:close()
	local env = setmetatable({}, { __index = _G })
	local chunk = assert(loadstring(src, "@" .. path))
	setfenv(chunk, env)
	_G[mod] = env
	chunk()
	return env
end

load_script("coop_main").on_game_start()
local facade = load_script("coop_mode")
modes.install(facade, name, nil)
load_script("coop_mods_core").on_game_start()

xr_conditions, xr_effects, task_status_functor, task_functor = {}, {}, {}, {}
load_mod("tasks_fate")
-- the taker is the host's own player: the carrier is somebody else (the taker's own load is waited for already)
coop_tasks = {
	taker = function() return 0 end,
	taker_away = function() return false end,
	with_task_owner = function(_, fn) fn() end,
}
task_objects = { CGeneralTask = { check_task = function(tsk)
	tsk.last_check_task = task_status_functor[tsk.status_functor](tsk, tsk.id)
end } }
load_script("coop_quests_core")
if world_mode then load_script("coop_srv_quests_core").on_game_start() end
load_script("coop_quests_party").on_game_start()
SendScriptCallback("actor_on_first_update")

local TASK = "simulation_task_52"
local radio = spawn("radio", vec3(0, 0, 0), 0, { offline = true }) -- item 1: the actor's own
local pda = spawn("broken_pda", vec3(5, 0, 0), character.id, { offline = true }) -- item 2: in the carrier's character
VARS[TASK] = { map = "zaton", item_1_sec = "radio", item_2_sec = "broken_pda", item_2_id = pda.id, task_giver_comm = "stalker" }
INFOS[TASK .. "_target_found"], INFOS[TASK .. "_dead_spawned"], INFOS[TASK .. "_item_spawned"] = true, true, true
local own_object = db.actor.object
db.actor.object = function(self, sec) -- the radio: a record of the actor's inventory
	if sec == "radio" and alife_object(radio.id) and alife_object(radio.id).parent_id == 0 then return { id = function() return radio.id end } end
	return own_object(self, sec)
end

local tsk = { t = true, stage = 4, id = TASK, status_functor = "fate_task", task_giver_id = 1234 }
local function run_check() task_objects.CGeneralTask.check_task(tsk) return tsk.stage, tsk.last_check_task end

local party = name ~= "none"
if not party then
	run_check()
	local stage, verdict = run_check()
	check(stage == 3 and verdict == "fail", name .. ": control: the stock alone takes a PDA in another character for lost (stage "
		.. tostring(stage) .. ", " .. tostring(verdict) .. ")")
	done("quests_away_holder@" .. name)
	return
end

print("== the carrier loads: the task keeps its stage")
for i = 1, 3 do
	NOW = NOW + 1000
	run_check()
end
check(tsk.stage == 4 and tsk.last_check_task ~= "fail", name .. ": while the carrier of the PDA loads the task stays at stage 4 (stage "
	.. tostring(tsk.stage) .. ", " .. tostring(tsk.last_check_task) .. ")")
check(alife_object(pda.id) ~= nil, name .. ": the PDA is untouched")

print("== the carrier is in the world: his character counts, the task goes on")
carrier = character.id
NOW = NOW + 1000
run_check()
check(tsk.stage == 4 and tsk.last_check_task ~= "fail", name .. ": the carrier came: stage 4 stays (stage " .. tostring(tsk.stage) .. ")")

print("== the PDA really goes: the stock fails the task")
release_id(pda.id)
NOW = NOW + 1000
run_check()
NOW = NOW + 1000
local stage, verdict = run_check()
check(stage == 3 and verdict == "fail", name .. ": a PDA that is gone still fails the task (stage " .. tostring(stage) .. ", "
	.. tostring(verdict) .. ")")

print("== one who stays out does not hold the group's tasks for good")
tsk.stage, tsk.last_check_task = 4, nil
pda = spawn("broken_pda", vec3(5, 0, 0), character.id, { offline = true })
VARS[TASK].item_2_id = pda.id
carrier = nil
NOW = NOW + 1000
run_check()
check(tsk.stage == 4, name .. ": he went out: the check waits")
NOW = NOW + 10 * 60 * 1000
run_check()
NOW = NOW + 1000
stage, verdict = run_check()
check(stage == 3 and verdict == "fail", name .. ": out longer than the longest wait: the stock check runs again (stage "
	.. tostring(stage) .. ", " .. tostring(verdict) .. ")")

print("== while he loads, a task that has nothing of his is checked as usual")
local probes = 0
task_status_functor.probe_status = function() probes = probes + 1 end
local own_item = spawn("radio", vec3(0, 0, 0), 0, { offline = true }) -- the actor's own
local lying = spawn("broken_pda", vec3(9, 0, 0), nil, { offline = true }) -- in the world, nobody's
local held = spawn("broken_pda", vec3(5, 0, 0), character.id, { offline = true }) -- in his character
local probe = { t = true, stage = 1, id = "probe_task", status_functor = "probe_status", task_giver_id = 1234 }
carrier = character.id
NOW = NOW + 1000
run_check() -- he is in the world: the clock of the last wait is gone
carrier = nil
for _, case in ipairs({ { "nothing", {} }, { "the actor's own item", { item_1_id = own_item.id } },
	{ "an item lying in the world", { item_1_id = lying.id, target_id = lying.id } } }) do
	VARS["probe_task"] = case[2]
	probes = 0
	NOW = NOW + 1000
	task_objects.CGeneralTask.check_task(probe)
	check(probes == 1, name .. ": a player loads, a task about " .. case[1] .. " is checked (" .. probes .. " check(s))")
end
VARS["probe_task"] = { item_1_id = own_item.id, item_2_id = held.id }
probes = 0
NOW = NOW + 1000
task_objects.CGeneralTask.check_task(probe)
check(probes == 0, name .. ": a task about an item his character holds waits for him")
probe.current_target = held.id
VARS["probe_task"] = {}
NOW = NOW + 1000
task_objects.CGeneralTask.check_task(probe)
check(probes == 0, name .. ": ... also when the item is the task's target")
probe.current_target = nil
carrier = character.id
NOW = NOW + 1000
VARS["probe_task"] = { item_2_id = held.id }
task_objects.CGeneralTask.check_task(probe)
check(probes == 1, name .. ": he is in the world: that task is checked again")

done("quests_away_holder@" .. name)
