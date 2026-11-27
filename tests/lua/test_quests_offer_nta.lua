-- The offer of a New Tasks Addon task, per mode: who generates it has the mod's table that a single player has, and the
-- PDA taskboard row of a client shows the task's card as a single player's would (title, text, icon). A task the board
-- shows is one the giving process can give: taken, its own on_init runs there, and the intercept task's artefact is spawned
-- on the stalker its card named.
-- Sidorovich's two NTA tasks run the real mod code (GAMMA_SCRIPTS): nta_utils (prefetch_sim_stalkers at its first update,
-- find_random_stalker, dispatch_nta_task_details) and tasks_intercept_artifact (the precondition that rolls the stalker and
-- the artefact into the mod's own tables, its card, the on_init effect that spawns the artefact from those tables); the task
-- sections are the build's own (configs\misc\task\tm_new_tasks_addon.ltx beside GAMMA_SCRIPTS). Where the mod's first
-- update runs is decided by the real route files (coop_native over coop_routes.h), as in test_map_routes. The give is
-- coop_tasks' (the client's give request, ops.give on the process that gives tasks).
-- Run: tools\test_lua.cmd quests_offer_nta
dofile("tests/lua/support/harness_quests.lua")
dofile("tests/lua/support/mod_source.lua")
dofile("tests/lua/support/stubs.d/route.lua")
local modes = dofile("tests/lua/support/modes.lua")

local BS = string.char(92)
local REQ, DETAIL, LIST = "quests.offer_req", "quests.offer_t", "quests.offer"
local PLAYER, NPC, BRIDGE = 1, 15761, 0x101
local DEAD_NIGHT = "esc_m_trader_task_new_tasks_addon_dead_night"
local BETRAYAL = "esc_m_trader_task_cold_blooded_betrayal"
local STALKER_CLS = 7
local RAT = 4100 -- a renegade the intercept task can name

-- The build's task sections (a key = value reader of the two sections).
local function task_sections()
	local path = GAMMA_DIR .. BS .. ".." .. BS .. "configs" .. BS .. "misc" .. BS .. "task" .. BS .. "tm_new_tasks_addon.ltx"
	local fh = io.open(path, "r")
	assert(fh, "cannot read " .. path .. " (GAMMA_SCRIPTS)")
	local out, cur = {}, nil
	for line in fh:lines() do
		line = line:gsub(";.*$", "")
		local sec = line:match("^%s*%[([^%]]+)%]")
		if sec then
			cur = (sec == DEAD_NIGHT or sec == BETRAYAL) and {} or nil
			if cur then out[sec] = cur end
		elseif cur then
			local k, v = line:match("^%s*([^=%s]+)%s*=%s*(.-)%s*$")
			if k then cur[k] = v end
		end
	end
	fh:close()
	return out
end
local SECTIONS = task_sections()
check(SECTIONS[DEAD_NIGHT] and SECTIONS[DEAD_NIGHT].icon == "ui_icons_face_controller4", "the build's Dead Night section is read")
check(SECTIONS[BETRAYAL] and SECTIONS[BETRAYAL].precondition:find("intercept_artifact_check", 1, true),
	"the build's intercept task is read")

-------------------------------------------------------------------------------
-- The router (coop_router.cpp route_of, coop_routes.h Table::rule, runs_here) over the real route files
-------------------------------------------------------------------------------
route_stub_load()

local function has_script_rule(key)
	if ROUTE_SCRIPT_RULES[key] then return true end
	for k in pairs(ROUTE_SCRIPT_RULES) do
		if k:sub(-1) == "*" and key:sub(1, #k - 1) == k:sub(1, -2) then return true end
	end
	return false
end

-- The domain of a handler: route(), raised to level for the behaviour of an object online on a level (level_behaviour).
local function domain_of(callback, f)
	local key = coop_native.script_key(debug.getinfo(f, "S").source or "")
	local d = coop_native.route(callback, key)
	if d == "host" and (ROUTE_LEVEL_SCRIPTS[key] or (not has_script_rule(key) and ROUTE_LEVEL_CALLBACKS[callback:lower()])) then
		d = "level"
	end
	return d, key
end

-- runs_here(domain, is_host, leads_level) by the process: the co-op host and a world server are the host of the router; a map
-- server leads its level; a player's machine is neither. Outside a session every handler runs.
local RUNS = {
	world = { host = true, level = true, owner = true, view = true },
	map = { level = true, owner = true, view = true },
	player = { owner = true, view = true },
}

-- RegisterScriptCallback of machine M as the router lets a handler run in process `proc` (nil: no session, everything runs).
local function route_callbacks(M, proc)
	local reg = M.env.RegisterScriptCallback
	M.routed = {}
	M.env.RegisterScriptCallback = function(name, f)
		if proc == nil then return reg(name, f) end
		local d, key = domain_of(name, f)
		M.routed[key .. ":" .. name] = d
		if RUNS[proc][d] then return reg(name, f) end
	end
end

-------------------------------------------------------------------------------
-- The mod, loaded from the build into machine M
-------------------------------------------------------------------------------
local function module_env(M, name)
	local env = setmetatable({}, { __index = M.env })
	M.env[name] = env
	rawset(_G, name, env) -- mod_chunk takes the module table by its global name
	return env
end

local function load_mod(M)
	local e = M.env
	-- the stalker world of ALife (server objects), what prefetch_sim_stalkers walks
	M.se = {
		[RAT] = { id = RAT, group_id = RAT + 1, _comm = "renegade", _name = "Rat", m_game_vertex_id = 10 },
	}
	local SE = {}
	SE.__index = SE
	function SE:clsid() return STALKER_CLS end
	function SE:alive() return true end
	function SE:section_name() return "sim_default_renegade_1" end
	function SE:character_name() return self._name end
	for _, se in pairs(M.se) do setmetatable(se, SE) end

	local nu = module_env(M, "nta_utils")
	nu.alife_object = function(id) return M.se[id] end
	nu.IsStalker = function(o, cls)
		if o == nil then return cls == STALKER_CLS end
		return e.IsStalker(o)
	end
	nu.get_object_story_id = function() return nil end
	nu.alife_character_community = function(se) return se._comm end
	nu.game_graph = function() return { vertex = function() return { level_id = function() return 1 end } end } end
	nu.alife = function() return { level_name = function() return "l01_escape" end } end
	nu.a_tab_utils = {
		has_value = function(t, v)
			for _, x in ipairs(t) do
				if x == v then return true end
			end
			return false
		end,
	}
	nu.southern_maps = { "l01_escape", "l02_garbage" }
	-- the mod's settings: its defaults at load, this process's MCM choice after load_settings (on_game_load)
	nu.load_defaults = function() return { ["repl_" .. DEAD_NIGHT] = false } end
	nu.ui_mcm = { get = function(path) return path == "new_tasks_addon/repl_" .. DEAD_NIGHT end }
	nu.mcm_config = nu.load_defaults()
	nu.sim_stalkers = nil
	local ok, why = mod_chunk(GAMMA_DIR .. BS .. "nta_utils.script", {
		"function prefetch_sim_stalkers()",
		"function find_random_stalker(factions, maps)",
		"function get_object_level_id(se_obj)",
		"local function load_settings()",
		"xr_effects.dispatch_nta_task_details = function(actor, npc, p)",
		"xr_conditions.check_nta_replayability = function(actor, npc, p)",
		"function actor_on_first_update()",
		"function on_game_start()",
	}, "nta_utils")
	assert(ok ~= nil or why == nil, why)

	local ia = module_env(M, "tasks_intercept_artifact")
	ia.art_sections = { {}, { "af_empty" }, { "af_baloon" } }
	ia.state = { artifact_id = {}, artifact_section = {}, stalker_id = {} }
	ia.target, ia.rolled_artifact, ia.target_rolled = {}, {}, {}
	ia.blacklist_helper = { GetNorthernMaps = function() return {} end, ShouldBlacklistNorth = function() return false end }
	-- ALife of this process for the on_init effect: the artefact goes into the inventory of the stalker's server object
	M.spawned = {}
	ia.alife_object = function(id) return M.se[id] end
	ia.alife_create_item = function(sec, parent)
		M.spawned[#M.spawned + 1] = { sec = sec, owner = type(parent) == "table" and parent.id or nil }
		return { id = 9000 + #M.spawned }
	end
	ok, why = mod_chunk(GAMMA_DIR .. BS .. "tasks_intercept_artifact.script", {
		"local function collect_targeted_factons(p)",
		"xr_conditions.intercept_artifact_check = function(actor,npc,p)",
		"xr_effects.dispatch_intercept_artifact_task_details = function(actor, npc, p)",
		"xr_effects.spawn_intercept_artifact_artifact = function(actor, npc, p)",
	}, "tasks_intercept_artifact")
	assert(ok ~= nil or why == nil, why)

	-- the PDA taskboard's own hook (z_taskboard_overrides on_game_start, on every process): the intercept task's time events
	-- go through the board's CreateTimeEventOverride, which passes them on while no board refresh runs
	local zo = module_env(M, "z_taskboard_overrides")
	zo.enable_override, zo.stolen_goods, zo.id_counter = false, {}, 1
	zo.scripts_to_override = { new_tasks_addon_tasks_utils = true, tasks_intercept_artifact = true }
	ok, why = mod_chunk(GAMMA_DIR .. BS .. "z_taskboard_overrides.script", {
		"function CreateTimeEventOverride(id1, id2, time, func, ...)",
		"function InstallOverride()",
	}, "z_taskboard_overrides")
	assert(ok ~= nil or why == nil, why)
	zo.InstallOverride()
	check(rawget(ia, "CreateTimeEvent") == zo.CreateTimeEventOverride,
		M.role .. ": the board's hook is on the intercept task's script")
	for _, name in ipairs({ "nta_utils", "tasks_intercept_artifact", "z_taskboard_overrides" }) do rawset(_G, name, nil) end

	for sec, keys in pairs(SECTIONS) do M.ini[sec] = keys end
	M.npc_tasks = { [NPC] = { BETRAYAL, DEAD_NIGHT } }
	-- axr_task_manager.generate_available_tasks as the stock has it for these: a task is offered when its precondition says
	-- "true" (the precondition runs the mod's checks; an error in one propagates, as in the game)
	local tm = e.axr_task_manager
	tm.generate_available_tasks = function(npc, is_sim)
		M.gen_calls = (M.gen_calls or 0) + 1
		local list = {}
		for _, tid in ipairs(M.npc_tasks[npc:id()] or {}) do
			local pre = M.ini[tid] and M.ini[tid].precondition
			if not pre or e.xr_logic.pick_section_from_condlist(e.db.actor, npc, stock_condlist(pre)) == "true" then
				list[#list + 1] = tid
			end
		end
		tm.available_tasks[npc:id()] = list
	end
	-- the task's on_init where the task manager gives it (task_objects CGeneralTask:give_task picks its condlist on the actor)
	M.init_fx = {}
	for sec, keys in pairs(SECTIONS) do
		M.init_fx[sec] = function()
			e.xr_logic.pick_section_from_condlist(e.db.actor, e.db.actor, stock_condlist(keys.on_init))
		end
	end
	e.game.translate_string = function(s) return "T(" .. tostring(s) .. ")" end
end

-------------------------------------------------------------------------------
-- Machines
-------------------------------------------------------------------------------
-- proc: the router's view of the process ("world", "map", "player"; nil: no session)
local function boot(M, mode, proc, board)
	M.players = { { id = PLAYER, avatar_id = 500 } }
	M.new_obj(500, "coop_player_avatar", vec(1, 0, 0), { _stalker = true })
	M.npc = M.new_obj(NPC, "esc_m_trader", vec(5, 0, 0), { _stalker = true, _name = "esc_m_trader" })
	local api = M.env.coop
	if mode == "srv_world" then
		M.bridge = BRIDGE
		api.is_dedicated = function() return true end
		api.levels = {
			bridge_of_player = function(peer) if peer == PLAYER then return M.bridge end end,
			map_servers = function() return { { bridge = BRIDGE } } end,
		}
	elseif mode == "srv_map" then
		api.is_map_server = function() return true end
	elseif mode == "srv_player" then
		api.levels = { split = function() return true end }
	elseif mode == "none" then
		M.active = false
	end
	if board then
		M.stock_prepares = 0
		M.env.pda_taskboard = {
			-- the board's own answer for a row whose card nothing stole on this machine (pda_taskboard.get_details)
			get_details = function() return nil end,
			prepare_task = function() M.stock_prepares = M.stock_prepares + 1 end,
			get_long_task_description = function(task_data) return "long " .. tostring(task_data.task_id) end,
			get_nearby_npcs = function() return { M.npc } end,
			refresh_tasks = function() end,
		}
		M.env.ui_pda_taskboard_tab = { pda_taskboard_tab = {} }
	end
	-- the harness transport with the production codec on both legs of a relay
	local main = M.env.coop_main
	load_script(M, "coop_route")
	local codec = load_script(M, "coop_main")
	main.encode, main.decode = codec.encode, codec.decode
	M.env.coop_main = main
	modes.live(load_script(M, "coop_mode"), function(name) return load_script(M, name) end)
	load_mod(M)
	local reg = M.env.RegisterScriptCallback
	route_callbacks(M, proc)
	M.env.nta_utils.on_game_start()
	M.env.RegisterScriptCallback = reg
	load_script(M, "coop_trust")
	load_script(M, "coop_quests_core").on_game_start()
	load_script(M, "coop_tasks").on_game_start()
	load_script(M, "coop_quests_offer").on_game_start()
	-- the mod's adapter, started as axr_main starts it: it declares what the mod's tasks need of the offers
	load_script(M, "coop_mods_core")
	load_script(M, "coop_mods_nta").on_game_start()
	fire(M, "on_game_load")
	fire(M, "actor_on_first_update")
	return M
end

-- What a single player has when an NPC's offers are made: the mod's settings read and its table of stalkers filled.
local function has_mod_data(M, label)
	local nu = M.env.nta_utils
	check(nu.mcm_config["repl_" .. DEAD_NIGHT] == true,
		label .. ": the mod's settings are this process's MCM choice (on_game_load, route "
		.. tostring(M.routed and M.routed["nta_utils:on_game_load"]) .. ")")
	check(type(nu.sim_stalkers) == "table" and type(nu.sim_stalkers.renegade) == "table" and nu.sim_stalkers.renegade[1] == RAT,
		label .. ": the mod's first update filled its table of stalkers (route "
		.. tostring(M.routed and M.routed["nta_utils:actor_on_first_update"]) .. ")")
end

local function payload(M, msg) return msg and M.env.coop_main.decode(msg.payload) end

local function last_of(M, name)
	for i = #M.sent, 1, -1 do
		if M.sent[i].name == name then return payload(M, M.sent[i]) end
	end
end

-- Dead Night's card in single player: the talk line the mod's own dispatch draws one frame later, on the stock (what his talk
-- window shows). A client's board row carries the same title, text and icon.
local function single_player_card()
	MACHINES, QUEUE = {}, {}
	local solo = boot(machine("host", 0), "none", nil)
	solo.talk_msgs = nil
	solo.env.xr_effects.dispatch_nta_task_details(solo.actor, solo.npc, { DEAD_NIGHT })
	check(solo.talk_msgs == nil, "single player: the card is not drawn at once")
	run_timers(solo)
	local m = solo.talk_msgs and solo.talk_msgs[1]
	check(m ~= nil, "single player: the card is drawn a frame later")
	return m and { task_title = m[1], task_details = m[2], task_icon = m[3] } or {}
end

local SP = single_player_card()
check(SP.task_icon == "ui_icons_face_controller4" and SP.task_title == "T(esc_m_trader_task_new_tasks_addon_dead_night_name)"
	and SP.task_details == "T(dead_night_details)", "single player's card: the task's title, its details and its icon")

local function same_row(row, want)
	return type(row) == "table" and row.task_title == want.task_title and row.task_details == want.task_details
		and row.task_icon == want.task_icon
end

local function row_text(row)
	if type(row) ~= "table" then return tostring(row) end
	return string.format("%s | %s | %s", tostring(row.task_title), tostring(row.task_details), tostring(row.task_icon))
end

-- The client's board asks for Sidorovich's offers and shows the rows (coop_quests_offer patch_taskboard). intercept: the
-- process that made the offers gives the tasks too, so the intercept task is on the board; false: only Dead Night is.
local function board_rows(client, label, intercept)
	local offers = client.env.coop_quests_offer
	local done = 0
	check(offers.request_offers({ client.npc }, function() done = done + 1 end, true), label .. ": the board asks for the offers")
	pump()
	check(done == 1, label .. ": the answer finished the board's batch")
	local manager = client.env.axr_task_manager
	client.gen_calls = nil
	manager.generate_available_tasks(client.npc)
	local list = manager.available_tasks[NPC] or {}
	local want = intercept and (BETRAYAL .. "," .. DEAD_NIGHT) or DEAD_NIGHT
	check(client.gen_calls == nil and table.concat(list, ",") == want,
		label .. ": the board's list is the host's, " .. want .. " (" .. table.concat(list, ",") .. ")")
	local row = { npc_id = NPC, task_id = DEAD_NIGHT }
	client.env.pda_taskboard.prepare_task(row)
	check(client.stock_prepares == 0, label .. ": the task's own script does not run on the client")
	local d = client.env.pda_taskboard.get_details(row)
	check(same_row(d, SP), label .. ": Dead Night's row is single player's card (" .. row_text(d) .. ")")
	local b = client.env.pda_taskboard.get_details({ npc_id = NPC, task_id = BETRAYAL })
	if intercept then
		check(type(b) == "table" and b.task_icon == SECTIONS[BETRAYAL].icon
			and b.task_title == "T(" .. SECTIONS[BETRAYAL].title .. ")" and tostring(b.task_details):find("Rat", 1, true) ~= nil,
			label .. ": the intercept task's row is its card, the stalker the host's table named (" .. row_text(b) .. ")")
	else
		check(b == nil, label .. ": no row of the intercept task (" .. row_text(b) .. ")")
	end
	return list
end

-- The client takes task `tid` from Sidorovich (the accept of a board row or of the dialog: task_manager give_task). His give
-- request goes to the process that gives tasks (coop_tasks ops.give); its task manager runs the task's own on_init.
local function take(client, giver, tid)
	client.tm:give_task(tid, NPC)
	pump()
	return giver.tm.task_info[tid] ~= nil
end

-- What the intercept task's on_init did on process M: the artefact the card named (the build's tier 2 here: af_empty) in its
-- lead box, spawned on the stalker the card named, and the mod's state of the task names both.
local function intercept_spawned(M, label)
	local s = M.spawned[#M.spawned]
	local st = M.env.tasks_intercept_artifact.state[BETRAYAL]
	check(#M.spawned == 1 and s.sec == "af_empty_lead_box" and s.owner == RAT and type(st) == "table" and st.stalker_id == RAT
		and st.artifact_section == "af_empty_lead_box",
		label .. ": the artefact of the card is spawned on the stalker of the card (" .. tostring(s and s.sec) .. " on "
		.. tostring(s and s.owner) .. ", " .. #M.spawned .. " spawned)")
end

-- The first line of M's log after line `from` that says a Lua error, nil: none.
local function error_line(M, from)
	for i = from + 1, #M.log do
		if M.log[i]:find("attempt to", 1, true) then return M.log[i] end
	end
end

-- Every task of the board is given by process `giver`, with its own on_init.
local function take_board(client, giver, list, label)
	for _, tid in ipairs(list) do
		local from = #giver.log
		local given = take(client, giver, tid)
		local err = error_line(giver, from)
		check(given and err == nil, label .. ": the giving process gave " .. tid .. " (" .. tostring(err) .. ")")
	end
end

-------------------------------------------------------------------------------
-- Per mode
-------------------------------------------------------------------------------
-- Co-op: the host decides and has the map; it is the host of the router, the mod's start-up runs there. The client's board
-- rows are the host's offers.
local function coop()
	local host = boot(machine("host", 0), "hostplay", "world")
	has_mod_data(host, "co-op host")
	local client = machine("client", PLAYER)
	boot(client, "hostplay", "player", true)
	check(client.env.nta_utils.sim_stalkers == nil, "co-op client: the mod's first update does not run on a player's machine")
	board_rows(client, "co-op client", true)
	host.infos[DEAD_NIGHT .. "_completed"] = true
	NOW = NOW + 2000
	local list = board_rows(client, "co-op client, Dead Night done before", true)
	check(not has_log(host, "offer generation failed"), "co-op host: no failed offer")
	-- the host made the offers and gives the tasks: its own tables hold the roll the card showed, as a single player's do
	take_board(client, host, list, "co-op")
	intercept_spawned(host, "co-op host")
	check(not has_log(host, "is not offered here"), "co-op host: no task is left out of its offers")
end

-- Server, the player's map led by a map server: the world server relays the board's request to it, it generates over the
-- real NPC. It is no host of the router: a host handler does not run there, a level handler does.
local function map_server()
	local world = boot(machine("host", 0), "srv_world", "world")
	local map = machine("client", BRIDGE)
	map.env.coop.send_event = function(name, p, target)
		map.sent[#map.sent + 1] = { name = name, payload = p, target = target }
		-- coop_script.cpp server_on_script_event relays events from a bridge to the addressed player with origin 0
		for _, M in ipairs(MACHINES) do
			if M.self_peer == target then QUEUE[#QUEUE + 1] = { to = M, name = name, payload = p, from = 0 } end
		end
		return true
	end
	boot(map, "srv_map", "map")
	map.env.coop_srv_quests_far = { with_level_of = function() error("a map request tried to open a far view") end }
	has_mod_data(map, "map server")
	local client = machine("client", PLAYER)
	boot(client, "srv_player", "player", true)
	-- The map server makes the offers, the world server gives the tasks. The intercept task's precondition rolls its stalker
	-- and its artefact into the mod's own tables of the process that runs it, and the offer carries only the task's pstor vars:
	-- the world server's give would spawn from empty tables. The map server leaves it out of its offers (the adapter declares
	-- the condition, coop_mods_nta).
	board_rows(client, "server client", false)
	check(world.gen_calls == nil and map.gen_calls == 1, "server: the map server generated, the world server did not")
	-- a finished Dead Night comes back as this process's MCM allows (check_nta_replayability reads the settings)
	map.infos[DEAD_NIGHT .. "_completed"] = true
	NOW = NOW + 2000
	local list = board_rows(client, "server client, Dead Night done before", false)
	check(not has_log(map, "offer generation failed") and not has_log(map, "sim_stalkers"),
		"map server: no failed offer (" .. tostring(has_log(map, "offer generation failed")) .. ")")
	take_board(client, world, list, "server")
	check(#world.spawned == 0 and #map.spawned == 0, "server: nothing of the intercept task is spawned")
	check(has_log(map, "task " .. BETRAYAL .. " of NPC " .. NPC .. " is not offered here: its precondition intercept_artifact_check"),
		"map server: its line names the task left out and the condition the adapter declared")
end

-- Server, a world server without a bridge for the player yet: it answers over its far view (it is the host of the router).
local function world_server()
	local world = boot(machine("host", 0), "srv_world", "world")
	world.bridge = nil
	world.env.coop_srv_quests_far = {
		in_scope = function() return {} end,
		with_level_of = function(_, fn, ...) return fn(...) end,
	}
	has_mod_data(world, "world server")
	world.handlers[REQ](world.env.coop_main.encode({ n = NPC, k = "dyn", q = 12, b = true }), PLAYER)
	local list = last_of(world, LIST)
	check(list and list.l == BETRAYAL .. "," .. DEAD_NIGHT and list.e == nil,
		"world server: both tasks offered over the far view")
	local card
	for _, s in ipairs(world.sent) do
		local t = s.name == DETAIL and payload(world, s)
		if t and t.i == DEAD_NIGHT then card = t.m and world.env.coop_quests_core.des(t.m) end
	end
	local m = card and card[1]
	check(m and same_row({ task_title = m.c, task_details = m.t, task_icon = m.i }, SP),
		"world server: Dead Night's offer carries single player's card")
	-- it made the offer over the far view and gives the task: its own tables hold the roll its card showed
	local from = #world.log
	world.handlers["coop_tq"](world.env.coop_tasks_base.pack({ op = "give", i = BETRAYAL, g = NPC }), PLAYER)
	local err = error_line(world, from)
	check(world.tm.task_info[BETRAYAL] ~= nil and err == nil,
		"world server: it gives the intercept task it offered (" .. tostring(err) .. ")")
	intercept_spawned(world, "world server")
	check(not has_log(world, "is not offered here"), "world server: no task is left out of its offers")
end

-- Single player: nothing of ours, the stock offers.
local function single()
	local solo = boot(machine("host", 0), "none", nil)
	has_mod_data(solo, "single player")
	solo.env.axr_task_manager.generate_available_tasks(solo.npc)
	local list = solo.env.axr_task_manager.available_tasks[NPC]
	check(list and #list == 2, "single player: Sidorovich offers both tasks")
	solo.infos[DEAD_NIGHT .. "_completed"] = true
	solo.env.axr_task_manager.generate_available_tasks(solo.npc)
	list = solo.env.axr_task_manager.available_tasks[NPC]
	check(list and #list == 2, "single player: a finished Dead Night comes back as the MCM allows")
	check(not solo.env.coop_quests_offer.request_offer(solo.npc, nil, true), "single player: the board sends no request")
	solo.tm:give_task(BETRAYAL, NPC)
	check(solo.tm.task_info[BETRAYAL] ~= nil, "single player: the intercept task is given")
	intercept_spawned(solo, "single player")
end

local tests = { hostplay = coop, srv_world = world_server, srv_map = map_server, none = single }
for _, name in ipairs(modes.names()) do
	print("== " .. name)
	MACHINES, QUEUE = {}, {}
	tests[name]()
end
print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
