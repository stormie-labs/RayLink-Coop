-- Anomaly Coop Lua test: the agent rescue task's precondition, validate_spy_task of tasks_agent_rescue (stock, and the
-- G.A.M.M.A. copy of 463- Tasks QoL Pack), is the host's question. It scans the stalker simulation's squads for the spy and
-- rolls him into the script's own table, which the task's on_job_descr (setup_spy_task) reads where the task is given: on
-- the host. A client's copy of a squad can stand on a game vertex whose level its game graph does not name
-- (alife():level_name answers nil), and the stock then passes nil to string.find: the precondition raises on the client.
--   - on a client the precondition is false (as the other host-cache preconditions of coop_quests_story): no error, no roll;
--   - on the host it answers the stock's way and rolls the spy.
-- Run per script variant (the stock file and every build's copy).
-- Run: tools\test_lua.cmd quests_client_spy_check
dofile("tests/lua/support/harness_quests.lua")
dofile("tests/lua/support/script_sets.lua")

local SCRIPTS = { "coop_mode", "coop_hostplay_mode", "coop_quests_core", "coop_tasks", "coop_quests_offer", "coop_quests_party",
	"coop_quests_story" }
local TASK = "agent_rescue_t"
-- precondition = validate_spy_task(<task> : <giver faction> : <factions are enemies> : <scripted squads> : <scan mode 5, all>)
local PARAMS = { TASK, "stalker", "true", "false", "5" }
local SQUAD, VERTEX = 900, 77

-- The rescue script loaded as the engine loads a script: a module over this machine's globals.
local PATH = game_script("tasks_agent_rescue")
local function load_rescue(M)
	local fh = assert(io.open(PATH, "rb"))
	local src = fh:read("*a")
	fh:close()
	local f = assert(loadstring(src, "@tasks_agent_rescue.script"))
	local mod = setmetatable({}, { __index = M.env })
	M.env.tasks_agent_rescue = mod
	setfenv(f, mod)
	f()
end

-- One bandit squad of three; `level` is what this machine's game graph names the level of its game vertex (nil: none).
local function setup_world(M, level)
	local e = M.env
	e.printl, e.printdbg, e.printe = function() end, function() end, function() end
	e.is_empty = function(t) return next(t) == nil end
	e.parse_list = function() return { bandit = true } end
	e.game_relations = { is_factions_enemies = function() return false end }
	e.simulation_objects = { config = { r_value = function() return "l02_garbage,l03_agroprom" end }, base_smarts = {} }
	e.blacklist_helper = { GetMcmDropdownValue = function() return 0 end, GetNorthernMaps = function() return {} end,
		ShouldBlacklistNorth = function() return false end, GetSouthernMaps = function() return {} end }
	e.alife = function() return { level_name = function() return level end } end
	e.game_graph = function()
		return { vertex = function(_, gv) return { level_id = function() return gv == VERTEX and 12 or 1 end } end }
	end
	e.SIMBOARD.squads = { [SQUAD] = true }
	e.SIMBOARD.smarts = {}
	local squad = { id = SQUAD, m_game_vertex_id = VERTEX, online = false, player_id = "bandit",
		npc_count = function() return 3 end, get_script_target = function() return nil end, name = function() return "sq" end }
	local alife_object = e.alife_object
	e.alife_object = function(id)
		if id == SQUAD then return squad end
		return alife_object(id)
	end
	load_rescue(M)
end

local function boot(M)
	for _, n in ipairs(SCRIPTS) do load_script(M, n) end
	for _, n in ipairs(SCRIPTS) do M.env[n].on_game_start() end
	fire(M, "actor_on_first_update")
end

print("== setup (" .. PATH .. ")")
local Hm = machine("host", 0)
local Cm = machine("client", 1)
setup_world(Hm, "l02_garbage")
setup_world(Cm, nil) -- the client's game graph names no level for the squad's vertex
Hm.new_obj(500, "coop_player_avatar", vec(4, 0, 0), { _stalker = true })
Cm.new_obj(500, "coop_player_avatar", vec(0, 0, 0), { _stalker = true })
Hm.players = { { id = 0, is_self = true, avatar_id = 0 }, { id = 1, is_self = false, avatar_id = 500 } }
Cm.players = { { id = 1, is_self = true, avatar_id = 0 }, { id = 0, is_self = false, avatar_id = 500 } }

print("== the stock precondition on a client raises")
do
	local ok, err = pcall(Cm.env.xr_conditions.validate_spy_task, Cm.actor, nil, PARAMS)
	check(not ok and tostring(err):find("find", 1, true) ~= nil,
		"a squad on a level the client's graph does not name: string.find gets nil (" .. tostring(err) .. ")")
end

boot(Hm)
boot(Cm)

print("== in a session: the host's question")
do
	local ok, r = pcall(Cm.env.xr_conditions.validate_spy_task, Cm.actor, nil, PARAMS)
	check(ok and r == false, "client: the rescue precondition is false, without an error (" .. tostring(ok) .. ", " .. tostring(r) .. ")")
	ok, r = pcall(Hm.env.xr_conditions.validate_spy_task, Hm.actor, nil, PARAMS)
	check(ok and r == true, "host: the stock answer, the spy's squad found (" .. tostring(ok) .. ", " .. tostring(r) .. ")")
	ok, r = pcall(Hm.env.xr_conditions.validate_spy_task, Hm.actor, nil, PARAMS)
	check(ok and r == true, "host: asked again, the rolled squad answers (" .. tostring(ok) .. ", " .. tostring(r) .. ")")
end

print(string.format("quests_client_spy_check: %d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then error("quests_client_spy_check FAILED") end
