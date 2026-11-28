local modes = dofile("tests/lua/support/modes.lua")
dofile("tests/lua/support/mod_source.lua")

setfenv(assert(loadfile("tests/lua/support/stubs.lua")), getfenv(1))("shared") -- our_scripts

-- the adapters each build installs: a plain install the common set's, G.A.M.M.A. its own set's too (tools\sets.txt)
local ADAPTERS = { vanilla = our_scripts("coop_mods_", "anomaly"), gamma = our_scripts("coop_mods_", "gamma") }
assert(#ADAPTERS.vanilla > 1 and #ADAPTERS.gamma > #ADAPTERS.vanilla, "cannot enumerate the adapters")

-- The stock exports a plain install's adapters use during startup; pack overrides stay in the lazy loader. A joint with a
-- stock script is common code, since a plain install runs that script too: the plain install's run checks that its
-- adapters read every export listed here, so a joint moved to a build's set fails there. A fresh table per build: the
-- adapters wrap into it.
local function stock_modules()
	local function noop() end
	return {
		actor_status_sleep = {},
		axr_companions = { is_assigned_item = noop, OnItemAfterMove = noop },
		bind_container = { access_inventory = noop, containers = {} },
		bind_stalker = { actor_binder = { load = noop, load_state = noop } },
		death_manager = { create_release_item = noop },
		game_relations = { reset_all_relations = noop },
		inventory_upgrades = { save_state = noop, has_repair_info = noop },
		item_backpack = { actor_on_item_use = noop, actor_on_item_take_from_box = noop, UICreateStash = { OnAccept = noop } },
		item_device = { device_binder = { update = noop } },
		item_radio = { add_target = noop, clear_target = noop },
		itms_manager = { use_place = noop, use_deployable_mgun = noop },
		level_environment = {},
		mob_trade = { GetTalkingNpc = noop, ActorMenu_on_trade_started = noop, ActorMenu_on_trade_closed = noop },
		surge_manager = { CSurgeManager = { hit_power = noop } },
		tasks_guide = { is_guider_companion = noop, is_not_guider_companion = noop },
		ui_options = { cont_vid_mode = noop },
		ui_pda_radio_tab = { radio_ch = {}, radio_session = {} },
		-- the stock sleep has no Immersive Sleep: the joint of coop_mods_fixes stays inactive and reads no class
		ui_sleep_dialog = {},
		utils_item = { detach_addon = noop },
		xr_corpse_detection = { set_valuable_loot = noop },
	}
end

-- the names "module.export" of every export of stock_modules(), sorted
local function stock_exports()
	local out = {}
	for name, module in pairs(stock_modules()) do
		for key in pairs(module) do out[#out + 1] = name .. "." .. key end
	end
	table.sort(out)
	return out
end

-- A view of a stock module that notes in reads every export an adapter reads or writes ("module.export"); one view per
-- table, so a class keeps its identity.
local function recorded(path, t, reads, views)
	if views[t] then return views[t] end
	local view = setmetatable({}, {
		__index = function(_, k)
			local key = path .. "." .. tostring(k)
			reads[key] = true
			local v = t[k]
			if type(v) == "table" then return recorded(key, v, reads, views) end
			return v
		end,
		__newindex = function(_, k, v)
			reads[path .. "." .. tostring(k)] = true
			t[k] = v
		end,
	})
	views[t] = view
	return view
end

local function install_stock(env, gamma, reads)
	local views = {}
	for name, module in pairs(stock_modules()) do
		if not gamma or not have_file(gamma .. "/" .. name .. ".script") then
			env[name] = reads and recorded(name, module, reads, views) or module
		end
	end
	env.spairs = pairs
end

local function new_build(gamma, reads)
	-- Each build needs its own globals, callbacks and ledger so lazy loading cannot leak mods between builds.
	local env = {}
	for key, value in pairs(_G) do env[key] = value end
	env._G = env
	env.MODE = "host"
	env.MODS_SCRIPT_DIR = gamma
	env.dofile = function(path) return setfenv(assert(loadfile(path)), env)() end
	env.dofile("tests/lua/support/stubs_mods.lua")
	env.MODS_FILES = gamma and ADAPTERS.gamma or ADAPTERS.vanilla
	install_stock(env, gamma, reads)
	env.make_actor(env.vec3(0, 0, 0))
	return env
end

local function origin()
	for depth = 2, 30 do
		local info = debug.getinfo(depth, "Sl")
		if not info then break end
		local adapter = info.source:match("[/\\](coop_mods_[%w_]+)%.script$")
		if adapter and adapter ~= "coop_mods_core" then return adapter, info.currentline end
	end
	return "coop_mods_core", "?"
end

local passes, fails = 0, 0
local CORE = "[coop-mods] [core] "
local NEUTRAL = " optional in this build:"
local SUMMARY = " adapter point(s) inactive:"

local function check_vanilla_status(env)
	local summaries, summary, individual = 0, nil, 0
	for _, line in ipairs(env.LOG) do
		if line:sub(1, #CORE) == CORE and line:find(SUMMARY, 1, true) then
			summaries = summaries + 1
			summary = line
		end
		if line:find(NEUTRAL, 1, true) then individual = individual + 1 end
	end

	env.LOG = {}
	env.coop_main.print_status()
	local status, status_total = {}, 0
	for _, line in ipairs(env.LOG) do
		if line:sub(1, #CORE) == CORE and line:find(NEUTRAL, 1, true) then
			status[line] = (status[line] or 0) + 1
			status_total = status_total + 1
		end
	end
	local ledger_total, all_listed = 0, true
	for _, point in ipairs(env.coop_mods_core.unattached) do
		if point.message and point.message:find(NEUTRAL, 1, true) then
			ledger_total = ledger_total + 1
			if status[CORE .. point.message] ~= 1 then all_listed = false end
		end
	end
	local radio = CORE .. "mod item_radio optional in this build: item_radio has no init_or_get_stalker_pda_freq,"
		.. " adapter inactive (radio.pda_frequency/init_or_get_stalker_pda_freq)"
	env.check(status[radio] == 1 and all_listed and status_total == ledger_total,
		"vanilla: coop_status lists every inactive point once, including radio.pda_frequency (" .. status_total .. " lines)")

	local expected = CORE .. status_total .. SUMMARY .. " their mods or stock scripts are not in this build (coop_status lists them)"
	env.check(summaries == 1 and summary == expected and status_total > 0 and individual == 0,
		"vanilla: one startup summary for all inactive status entries (" .. summaries .. " summaries, "
		.. status_total .. " status entries, " .. individual .. " individual startup lines)")
end

local function check_plain_joints(env, reads)
	local exports, unread = stock_exports(), {}
	for _, export in ipairs(exports) do
		if not reads[export] then unread[#unread + 1] = export end
	end
	env.check(#unread == 0, "vanilla: the adapters of a plain install read every stock export it has (" .. #exports
		.. " exports; unread: " .. table.concat(unread, ", ") .. ")")
end

local function run_build(build, mode, env, reads)
	print("== attachment startup: " .. build .. " / " .. mode)
	local startup, marked = {}, {}
	local marked_count = 0
	local printf = env.printf
	env.printf = function(fmt, ...)
		printf(fmt, ...)
		local line = env.LOG[#env.LOG]
		local message = line:match("^%[coop%-mods%] %[[^%]]+%] (.*)")
		if message and (message:sub(1, 2) == "! " or message:find("optional in this build:", 1, true)
			or message:find("the adapter attached (", 1, true)) then
			local adapter, source_line = origin()
			local location = adapter .. ".script:" .. source_line
			startup[adapter] = startup[adapter] or {}
			local record = location .. " " .. line
			startup[adapter][#startup[adapter] + 1] = record
			if message:sub(1, 2) == "! " then
				marked[message] = true
				marked_count = marked_count + 1
			end
		end
	end
	env.printe = env.printf
	env.start_all(function(facade) modes.install(facade, mode) end)
	env.printf, env.printe = printf, printf
	for _, adapter in ipairs(env.MODS_FILES) do
		local records = startup[adapter] or {}
		print(string.format("%s (%d)", adapter, #records))
		for _, record in ipairs(records) do print("  " .. record) end
	end
	local missed = 0
	for _, point in ipairs(env.coop_mods_core.unattached) do
		if point.message and point.message:sub(1, 2) == "! " then
			missed = missed + 1
			if not marked[point.message] then
				print("  status only " .. point.label .. "/" .. tostring(point.key) .. " " .. point.message)
			end
		end
	end
	env.check(marked_count == 0 and missed == 0, build .. ": no marked startup logs or missed attachment points ("
		.. marked_count .. " marked lines, " .. missed .. " final ledger misses)")
	if build == "vanilla" then check_vanilla_status(env) end
	if reads then check_plain_joints(env, reads) end
	passes, fails = passes + env.PASSES, fails + env.FAILS
end

local function gamma_build()
	if not have_file(GAMMA_DIR .. "/perk_based_artefacts.script") then
		return nil, "GAMMA_SCRIPTS has no readable G.A.M.M.A. perk_based_artefacts.script"
	end
	-- A real mod must initialize before a missing export can be blamed on its adapter.
	local probe = new_build(GAMMA_DIR)
	local ok, reason = pcall(probe.load_script, "perk_based_artefacts")
	if not ok then
		local binding = tostring(reason):match("attempt to call global '([%w_]+)' %(a nil value%)")
		if binding == "particles_object" or binding == "class" or binding == "ini_file_ex" then
			return nil, "the harness lacks the engine binding required by the G.A.M.M.A. scripts: " .. tostring(reason)
		end
		fails = fails + 1
		print("  FAIL G.A.M.M.A. script initialization: " .. tostring(reason))
	end
	return new_build(GAMMA_DIR)
end

for _, mode in ipairs(modes.names()) do
	local reads = {}
	run_build("vanilla", mode, new_build(nil, reads), reads)
	local gamma, reason = gamma_build()
	if gamma then
		run_build("G.A.M.M.A.", mode, gamma)
	else
		print("SKIP G.A.M.M.A. startup: " .. reason)
	end
end
print(string.format("ATTACH BUILDS: %d passed, %d failed", passes, fails))
if fails > 0 then error("ATTACH BUILDS FAILED") end
