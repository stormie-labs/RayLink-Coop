-- Run the build's Living Legend completion through the real parser, effects and protected task boundaries.
dofile("tests/lua/support/harness_quests.lua")
dofile("tests/lua/support/script_sets.lua")
local modes = dofile("tests/lua/support/modes.lua")
local flag, off = "bar_deactivate_radar_done", "turn_off_brain_scorcher"
local ll, beard = "lttz_ll_turn_off_brain_scorcher", "lttz_ll_visit_beard"
local rogue, smart = "stalker_rogue_squad", "zat_stalker_base_smart"
local function read(path)
	local file = assert(io.open(path, "rb"))
	local text = file:read("*a")
	file:close()
	return text
end
local root = stock_data_dir()
if script_variant() ~= "anomaly" then root = build_input_dir(script_variant()) .. "/../" end
local source = assert(read(root .. "configs/misc/task/tm_lostzone_ll.ltx"):match("%[" .. ll .. "%].-on_complete%s*=%s*([^\r\n]+)"))
local effects = read(game_script("xr_effects"))
local logic = read(game_script("xr_logic"))
local function run(code, file, env)
	return setfenv(assert(loadstring(code, "@" .. file)), env)()
end
string.trim = string.trim or function(s) return s:match("^%s*(.-)%s*$") end

local function scenario(name, kind)
	local stress = kind == "long" or kind == "spent"
	local variant = kind
	if stress then kind = "error" end
	local client = kind == "client"
	local m = machine(client and "client" or "host", client and 1 or 0)
	local e = m.env
	local function no() return false end
	local set = modes.install(load_script(m, "coop_mode"), name, client and {
		decides_world = no, leads_here = no, is_player_mirror = function() return true end,
		actor_is_player = function() return true end,
	} or nil)
	m.active = name ~= "none"
	m.players = { { id = 0, is_self = true, avatar_id = 0 } }
	local enabled = false
	e.coop_debug_server = { debug_on = function() return enabled end }
	e.xr_logic = setmetatable({}, { __index = e })
	run(logic, "xr_logic.script", e.xr_logic)
	setmetatable(e.xr_effects, { __index = e })
	for _, key in ipairs({ "create_squad", "give_task" }) do
		run(assert(effects:match("function " .. key .. "%(.-\nend")), "xr_effects.script", e.xr_effects)
	end
	local order = {}
	local function mark(step) order[#order + 1] = step end
	e.xr_effects.complete_task_inc_goodwill = function() mark("goodwill") end
	e.xr_effects.stalker_ceasefire = function() mark("ceasefire") end
	local actor = e.db.actor
	actor.has_info = function(_, id) return m.infos[id] == true end
	local give = actor.give_info_portion
	actor.give_info_portion = function(self, info)
		if info == ll .. "_task_done" then mark("done") end
		give(self, info)
	end
	e.ini_sys = { section_exist = function() return true end, r_string_ex = function() return "stalker_rogue" end }
	e.story_objects = { object_id_by_story_id = {} }
	e.coop.levels = { split = function() return name == "srv_world" end }
	local squad = { id = 70, squad_members = function() return function() end end }
	e.alife_object = function(id) if id == 70 then return squad end end
	e.alife = function() return {} end
	e.SIMBOARD = { smarts_by_names = { [smart] = {} }, squads = {} }
	if kind == "existing" then e.story_objects.object_id_by_story_id.stalker_rogue = 70 end
	function e.SIMBOARD:create_squad(target, section)
		mark("create")
		if kind == "early" then return end
		if kind == "error" then return e.fail_squad() end
		e.story_objects.object_id_by_story_id.stalker_rogue = 70
		self.squads[70] = squad
		return squad
	end
	if kind == "missing" then
		e.SIMBOARD.smarts_by_names[smart] = nil
		e.simulation_board = e.SIMBOARD
		local code = assert(read(game_script("sim_board")):match("function simulation_board:create_squad%(.-\nend"))
		run(code, "sim_board.script", e)
	end
	run('function fail_squad() error("squad fixture" .. string.rep("x", error_size)) end', "origin_squad.lua", e)
	run('function fail_give() error("give fixture") end', "origin_give.lua", e)
	m.init_fx = { [beard] = function() mark("give") if kind == "give" then e.fail_give() end end }
	for _, module in ipairs({ "coop_quests_core", "coop_reward_group", "coop_tasks", "coop_quests_story", "coop_conditions_stock" }) do
		local s = load_script(m, module)
		if s.on_game_start then s.on_game_start() end
	end
	load_script(m, "coop_debug_story").on_game_start()
	fire(m, "actor_on_first_update")
	fire(m, "actor_on_info_callback", actor, flag)
	check(not has_log(m, "scorcher info="), name .. " debug off")
	enabled = true
	fire(m, "coop_debug_changed", true)
	fire(m, "actor_on_info_callback", actor, "other")
	check(not has_log(m, "scorcher info="), name .. " unrelated info")
	fire(m, "actor_on_info_callback", actor, flag)
	check(has_log(m, "scorcher info=" .. flag) == m.active, name .. " switch info")
	if not m.active then return end
	e.error_size = variant == "long" and 2000 or 0
	local tm = e.task_manager.get_task_manager()
	local parsed = e.xr_logic.parse_condlist(nil, ll, "on_complete", source)
	m.on_complete = { [ll] = function() e.xr_logic.pick_section_from_condlist(actor, nil, parsed) end }
	for _, id in ipairs({ off, ll, beard }) do m.ini[id] = {} end
	if client or not set.decides_world() then
		m.tm.task_info[ll] = { id = ll }
		for _ = 1, 2 do e.task_manager.task_callback({ get_id = function() return ll end }, e.task.completed) end
		check(#order == 0 and not has_log(m, "scorcher enter "), name .. " " .. kind .. " cannot replay a world reward")
		return
	end
	for _, id in ipairs({ off, ll }) do
		if id == ll and variant == "spent" then
			for i = 1, 100 do e.coop_debug_story.message(true, "noise %d", i) end
		end
		tm:give_task(id)
		e.task_manager.task_callback(m.engine_tasks[id], e.task.completed)
		check(variant == "spent" or has_log(m, "scorcher enter " .. id), name .. " enters " .. id)
	end
	e.task_manager.task_callback(m.engine_tasks[ll], e.task.completed)
	local label = name .. " " .. variant
	local failed = kind == "give" or kind == "error" or kind == "missing"
	check(has_log(m, "scorcher return " .. off) and has_log(m, "scorcher return " .. ll) ~= failed, label .. " callback outcome")
	check(m.on_init[beard] == 1 and (variant == "spent" or has_log(m, "scorcher give " .. beard)), label .. " follow-up once")
	local expected = "goodwill,give" .. ((kind == "give" or kind == "existing" or kind == "missing") and "" or ",create") .. (failed and "" or ",done,ceasefire")
	check(table.concat(order, ",") == expected, label .. " stock order and no replay: " .. table.concat(order, ","))
	if kind == "missing" then
		check(has_log(m, "sim_board.script:") and has_log(m, "spawn_smart"), label .. " real missing smart failure")
	elseif failed then
		local origin = kind == "error" and "squad" or "give"
		check(has_log(m, "stack traceback") and has_log(m, "origin_" .. origin .. ".lua:1: in") and has_log(m, origin .. " fixture"),
			label .. " original stack before unwind")
	end
	if kind ~= "give" then
		check((variant == "spent" or has_log(m, "scorcher create " .. rogue .. " smart=" .. smart)) and has_log(m, "scorcher result=" .. (kind == "missing" and "error" or kind)), label .. " creation outcome")
	end
	check(not e.coop_tasks.in_reward_scope() and not e.coop_quests_core.in_condlist(), label .. " scopes restored")
end
for _, name in ipairs(modes.names()) do
	scenario(name, "created")
	if name == "hostplay" or name == "srv_world" then
		for _, kind in ipairs({ "client", "give", "error", "long", "spent", "early", "missing" }) do scenario(name, kind) end
	end
	if name == "srv_world" then scenario(name, "existing") end
end
print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
