-- Exercise the real task constructor, stock roll, and give and mirror routes over stubbed engine objects.
dofile("tests/lua/support/harness_quests.lua")
dofile("tests/lua/support/script_sets.lua")

local variant = script_variant()
local BRIDGE = 0x101
local ID, NPC, MUTANT, SQUAD = "yan_stalker_sakharov_task_4", 700, 701, 702
local OTHER_MUTANT, OTHER_SQUAD = 703, 704
local YANTAR, CORDON = "l08_yantar", "l01_escape"

local function read_section(path)
	local found, section = false, {}
	for line in io.lines(path) do
		local name = line:match("^%s*%[([^%]]+)%]")
		if name then
			if found then break end
			found = name == ID
		elseif found then
			local key, val = line:match("^%s*([^=%s]+)%s*=%s*(.-)%s*$")
			if key then section[key] = val end
		end
	end
	assert(found and section.target_functor and section.precondition, "task section must be read")
	return section
end

local datadir = variant == "gamma" and (variant_input_dir() .. "/..") or stock_data_dir()
local config = read_section(datadir .. "/configs/misc/task/tm_yantar.ltx")
assert(config.on_init == nil)
local stock_task_manager = game_script("task_manager")
local stock_task_objects = game_script("task_objects")
local stock_mutdata = game_script("tasks_recover_mutant_data")
local conditions_path = game_script("xr_conditions")
local dialog_path = variant == "anomaly" and game_script("axr_task_manager") or nil
local monkey = variant == "gamma" and game_script("monkey_tasks_recover_mutant_data") or nil
local board = variant == "gamma" and game_script("pda_taskboard") or nil

local function module(e, name, path)
	local mod = setmetatable({}, { __index = e })
	e[name] = mod
	setfenv(assert(loadfile(path)), mod)()
	return mod
end

local function install_class(mod)
	mod.class = function(name)
		local cls = {}
		cls.__index = cls
		mod[name] = setmetatable(cls, { __call = function(class, ...)
			local self = setmetatable({}, class)
			self:__init(...)
			return self
		end })
	end
end

-- Load the relevant stock function without starting the rest of its engine callbacks.
local function load_functions(path, env, first, after)
	local file = assert(io.open(path, "rb"))
	local text = file:read("*a")
	file:close()
	local start = assert(text:find("function " .. first, 1, true))
	local stop = assert(text:find("function " .. after, start, true))
	setfenv(assert(loadstring(text:sub(start, stop - 1), "@" .. path)), env)()
end

local function setup(M, offer_detail_error)
	local e = M.env
	M.ini[ID] = config
	M.npc = M.new_obj(NPC, "yan_stalker_sakharov", vec(3, 0, 0), { _stalker = true })
	M.new_obj(MUTANT, "pseudodog", vec(12, 0, 0))
	M.new_obj(OTHER_MUTANT, "pseudodog", vec(13, 0, 0))
	M.new_obj(500, "coop_player_avatar", vec(2, 0, 0), { _stalker = true })
	e.db.storage[NPC] = { object = M.npc }
	M.players = {
		{ id = 0, is_self = M.self_peer == 0, avatar_id = M.self_peer == 0 and 0 or 500 },
		{ id = 1, is_self = M.self_peer == 1, avatar_id = M.self_peer == 1 and 0 or 500 },
	}
	e.level.name = function() return YANTAR end
	e.level.map_add_object_spot = function() end
	e.SIMBOARD.squads = {}
	e.parse_list = function() return {} end

	local function squad(target, vertex)
		return {
			m_game_vertex_id = vertex,
			player_id = "monster",
			name = function() return "simulation_dogs" end,
			squad_members = function() return pairs({ [{ id = target }] = true }) end,
		}
	end
	local squads = { [SQUAD] = squad(MUTANT, 8), [OTHER_SQUAD] = squad(OTHER_MUTANT, 1) }
	e.game_graph = function()
		return { vertex = function(_, id) return { level_id = function() return id end } end }
	end
	local map_names = { [1] = CORDON, [8] = YANTAR }
	e.alife = function()
		return {
			object = function(_, id) return squads[id] or e.alife_object(id) end,
			level_name = function(_, id) return map_names[id] end,
		}
	end
	local ini = e.task_manager.task_ini
	ini.r_float_ex = function(self, id, key) return tonumber(self:r_string_ex(id, key)) end
	ini.r_bool_ex = function(self, id, key, default) return default end
	ini.line_exist = function(self, id, key) return self:r_string_ex(id, key) ~= nil end
	ini.r_string_to_condlist = function(self, id, key)
		local line = self:r_string_ex(id, key)
		return line and stock_condlist(line) or nil
	end
	e.xr_logic.parse_condlist = function(_, _, _, src) return stock_condlist(src) end
	e.ini_file = function() return ini end
	e.task.additional, e.task.storyline = 1, 0
	e.task_functor.condlist = function(_, _, value) return value end
	e.CGameTask = function()
		return setmetatable({ state = "in", get_id = function(self) return self.id end }, {
			__index = function(_, key)
				if key == "add_complete_func" or key == "add_fail_func" then return function() end end
				local field = key:match("^set_(.+)$")
				if field then return function(self, v) self[field] = v end end
			end,
		})
	end
	M.gives = 0
	M.actor.give_task = function(_, t)
		M.gives = M.gives + 1
		M.engine_tasks[t.id] = t
	end
	M.msgs = {}
	e.actor_menu = { set_msg = function(_, text) M.msgs[#M.msgs + 1] = text end }

	local function load_class(name, path)
		local mod = setmetatable({}, { __index = e })
		e[name] = mod
		install_class(mod)
		setfenv(assert(loadfile(path)), mod)()
		return mod
	end
	load_class("task_objects", stock_task_objects)
	local tm = load_class("task_manager", stock_task_manager)
	M.tm = tm.get_task_manager()
	module(e, "tasks_recover_mutant_data", stock_mutdata)
	if monkey and offer_detail_error then module(e, "monkey_tasks_recover_mutant_data", monkey) end
	load_functions(conditions_path, setmetatable(e.xr_conditions, { __index = e }),
		"has_completed_task_prerequisites", "has_given_task")
	e.axr_task_manager.generate_available_tasks = function(npc)
		local available = {}
		if tm.get_task_manager().task_info[ID] == nil and e.xr_conditions.has_completed_task_prerequisites(nil, nil, { ID }) then
			available[1] = ID
		end
		e.axr_task_manager.available_tasks[npc:id()] = available
	end
	if dialog_path then
		e.axr_task_manager.get_first_available_task = function() return ID end
		load_functions(dialog_path, setmetatable(e.axr_task_manager, { __index = e }),
			"npc_give_first_available_ordered_task", "get_task_job_description")
	end
	if board then
		e.ui_pda_taskboard_tab = { pda_taskboard_tab = {} }
		e.pda_taskboard_mcm = { op = { gr = { { id = "scanning_range", def = 200 } } } }
		module(e, "pda_taskboard", board)
	end
end

local function boot(M, server)
	local names = {
		"coop_mode", "coop_hostplay_mode", "coop_srv_mode", "coop_quests_core", "coop_trust", "coop_quests_trust",
		"coop_tasks", "coop_quests_offer", "coop_quests_party", "coop_quests_story", "coop_quests_stock",
	}
	if server then
		names[#names + 1] = "coop_srv_quests_core"
		names[#names + 1] = "coop_srv_tasks"
	end
	for _, name in ipairs(names) do load_script(M, name) end
	for _, name in ipairs(names) do
		local mod = M.env[name]
		if mod.on_game_start then mod.on_game_start() end
	end
	fire(M, "actor_on_first_update")
	if server then fire(M, "actor_on_update") end
end

local function roll(M)
	local state = {}
	M.env.tasks_recover_mutant_data.save_state(state)
	return state.recover_mutant_data_mdata[ID]
end

local function server_levels(world, client, map)
	for _, M in ipairs({ world, client, map }) do
		M.env.coop.levels = {
			split = function() return true end,
			my_level = function() return M == world and 1 or 8 end,
			level_of_player = function(peer) if peer == 1 then return 8 end end,
			bridge_of_player = function(peer) if peer == 1 then return BRIDGE end end,
			map_servers = function() return { { bridge = BRIDGE, level = 8 } } end,
		}
	end
	world.env.coop.is_dedicated = function() return true end
	map.env.coop.is_map_server = function() return true end
	world.env.level.name = function() return CORDON end
	-- Model the engine's far view so the real give runs in the requester's level scope.
	world.env.coop_srv_quests_far = {
		with_level_of = function(peer, fn, ...)
			assert(peer == 1)
			local home = world.env.level.name
			world.env.level.name = function() return YANTAR end
			local result = { pcall(fn, ...) }
			world.env.level.name = home
			if not result[1] then error(result[2], 0) end
			return unpack(result, 2)
		end,
	}
	-- The engine relays a map server's answer to the player with world origin.
	local send = map.env.coop.send_event
	map.env.coop.send_event = function(name, payload, target)
		if target ~= 1 then return send(name, payload, target) end
		map.sent[#map.sent + 1] = { name = name, payload = payload, target = target }
		QUEUE[#QUEUE + 1] = { to = client, name = name, payload = payload, from = 0 }
		return true
	end
end

local function start(server)
	MACHINES = {}
	local decider, client = machine("host", 0), machine("client", 1)
	setup(decider, not server)
	setup(client, false)
	local source = decider
	if server then
		source = machine("client", BRIDGE)
		-- Keep the stock callback as the final binding here so the board receives a location to compare.
		setup(source, false)
		server_levels(decider, client, source)
	end
	source.env.SIMBOARD.squads[SQUAD] = true
	boot(decider, server)
	boot(client, server)
	if server then boot(source, server) end
	assert(client.env.coop_quests_offer.request_offer(client.npc, nil, board ~= nil))
	pump()

	check(roll(source) and roll(source).mutant_id == MUTANT, "the offer rolls a local mutant")
	local offers = decider.env.coop_quests_offer.offers_of(1, ID)
	check(offers and next(offers[1]) == nil, "the deciding process has the offer with no persistent task vars")
	if server then
		check(roll(decider) == nil, "the map server's roll is absent from the world server")
	elseif monkey then
		check(has_log(decider, "! offer line:") and has_log(decider, "monkey_tasks_recover_mutant_data.script:7:"),
			"a Tasks QoL offer-detail error still leaves an offer")
	end
	if board then
		local tasks = client.env.axr_task_manager
		tasks.generate_available_tasks(client.npc, false)
		check(tasks.available_tasks[NPC][1] == ID, "the relayed offer remains available on the Taskboard")
	end
	return decider, client
end

local function accept(client)
	if board then
		client.env.pda_taskboard.accept_task(ID, NPC)
	else
		client.env.axr_task_manager.npc_give_first_available_ordered_task(client.npc, false)
	end
	local pending = client.tm.task_info[ID]
	check(pending and pending.pending_at ~= nil, "the client has a pending journal task")
	pump()
end

local function issued(decider, client, target, refusals)
	local task = decider.tm.task_info[ID]
	local mirror = client.tm.task_info[ID]
	check(decider.gives == 1 and task and decider.engine_tasks[ID], "the decider issues one engine task")
	check(task and task.current_target == target and decider.env.alife_object(target), "the issued task has the expected ALife target")
	check(mirror and mirror.pending_at == nil and #client.msgs == refusals, "the player receives a confirmed journal task with no new refusal")
end

local function roll_in_level(server)
	print("== recover a missing roll")
	local decider, client = start(server)
	local details = server and board and client.env.pda_taskboard.get_details({ task_id = ID, npc_id = NPC })
	if server then
		-- The world would prefer the Cordon mutant outside the requester's level scope.
		decider.env.SIMBOARD.squads = { [SQUAD] = true, [OTHER_SQUAD] = true }
	else
		decider.env.xr_effects.recover_mutant_data_unset(nil, nil, { ID })
	end
	accept(client)
	issued(decider, client, MUTANT, 0)
	if server and board then
		local chosen = roll(decider)
		check(chosen and details and details.task_details == "T(st_location) T(" .. chosen.target_level .. ")",
			"the relayed Taskboard location matches the issued target's level")
	end
	if has_log(decider, "tasks_recover_mutant_data.script:122:") then
		print("  cause: stock stage-zero target indexed the missing roll")
	end
end

local function keep_roll()
	print("== keep a valid roll")
	local decider, client = start(false)
	-- A new roll would pick the other mutant.
	decider.env.SIMBOARD.squads = { [OTHER_SQUAD] = true }
	accept(client)
	issued(decider, client, MUTANT, 0)
end

local function replace_stale_roll()
	print("== replace a stale roll")
	local decider, client = start(false)
	local e = decider.env
	local lookup = e.alife_object
	e.alife_object = function(id)
		if id ~= MUTANT then return lookup(id) end
	end
	e.SIMBOARD.squads = { [OTHER_SQUAD] = true }
	accept(client)
	issued(decider, client, OTHER_MUTANT, 0)
end

local function refuse_and_retry(server)
	print("== refuse cleanly and allow a retry")
	local decider, client = start(server)
	if not server then decider.env.xr_effects.recover_mutant_data_unset(nil, nil, { ID }) end
	decider.env.SIMBOARD.squads = {}
	accept(client)
	check(decider.gives == 0 and not decider.tm.task_info[ID] and not decider.engine_tasks[ID]
		and decider.env.coop_tasks.taker(ID) == 0, "no eligible mutant leaves no task or client taker on the decider")
	check(has_log(decider, "refused: no eligible task target") and not has_log(decider, "request give"),
		"the decider refuses with a reason and no constructor error")
	check(not client.tm.task_info[ID] and client.msgs[1] == "T(st_coop_news_task_not_given)",
		"the ordinary refusal removes the pending task and informs the player")
	decider.env.SIMBOARD.squads[SQUAD] = true
	NOW = NOW + 1100
	accept(client)
	issued(decider, client, MUTANT, 1)
end

return function(server)
	roll_in_level(server)
	if not server then
		keep_roll()
		replace_stale_roll()
	end
	refuse_and_retry(server)
	print(string.format("%d passed, %d failed", PASSES, FAILS))
	if FAILS > 0 then os.exit(1) end
end
