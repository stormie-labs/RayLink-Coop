-- The post-load stage of coop_mods_pdata (on_loaded): the adapters that put a mod's live variables in line with the
-- personal keys register there instead of wrapping our pdata module. Every handler runs once after each stock load of the
-- script storage: after the pass on a player's machine (Co-op client, Server player client), and as the "no pass" stage
-- where the world's process loads its own save (the Co-op host, the Server world). No fixed order is asserted: the
-- handlers write disjoint keys, so the restored table is the same for any registration order.
local native_loadstring, native_loadfile = loadstring, loadfile
local total_passed, total_failed = 0, 0

-- The adapters whose mods keep personal state that the pass restores, in file-name order.
local ADAPTERS = { "coop_mods_dao", "coop_mods_dotmarks", "coop_mods_gamma_economy", "coop_mods_laser_settings",
	"coop_mods_milspec_pda", "coop_mods_trade_computer" }
local LABELS = { "drx_da_main.pdata_restore", "dotmarks_main.pdata_restore", "tb_rf_receiver_packages.pdata_restore",
	"zzz_bas_laser_control.pdata_restore", "item_milpda.pdata_restore", "bind_trading_computer.pdata_restore" }

local function scenario(role)
	local client = role == "hostplay_client" or role == "srv_client"
	MODE = client and "client" or "host"
	dofile("tests/lua/support/stubs_mods.lua")
	if role == "srv_world" then coop.is_dedicated = function() return true end end
	make_actor()
	local modes = dofile("tests/lua/support/modes.lua")
	local set = ({ hostplay_client = "hostplay", srv_client = "srv_map", hostplay = "hostplay", srv_world = "srv_world" })[role]
	modes.install(load_script("coop_mode"), set, client and {
		actor_is_player = function() return true end, is_player_mirror = function() return true end,
		leads_here = function() return false end, decides_world = function() return false end,
		decider = function() return "other" end,
	} or nil)
	load_script("coop_main").on_game_start()
	local C = load_script("coop_mods_core")
	C.on_game_start()
	local P = load_script("coop_mods_pdata")
	P.on_game_start()

	-- the API
	local seen = 0
	check(P.on_loaded("test.first", function() seen = seen + 1 end) == true, role .. ": a new label registers")
	check(P.on_loaded("test.first", function() seen = seen + 100 end) == false, role .. ": a taken label replaces nothing")
	check(P.on_loaded("", function() end) == false and P.on_loaded("test.bad", "x") == false, role .. ": bad arguments refused")

	-- the mods, in the shapes the adapters read
	local function module_with(source)
		local m = setmetatable({}, { __index = _G })
		local f = assert(native_loadstring(source))
		setfenv(f, m)
		f()
		return m
	end
	tb_rf_receiver_packages = { tb_bonus_items = 0, tb_relations = {}, tb_package_queue = {},
		tb_radio_thing = function() end, failsafepackagespawn = function() end, spawn_some_badguys = function() end,
		checkrelationchange = function() end, remindaboutpackage = function() end, actor_on_item_take = function() end }
	item_radio = { RF_targets = {}, RF_stashes = {}, add_target = function() end, clear_target = function() end }
	zzz_bas_laser_control = module_with([[
		local saved_lasers = {}
		function save_state(m) m.saved_lasers_id = saved_lasers end
		function load_state(m) saved_lasers = m.saved_lasers_id or m.saved_lasers or {} end
		function peek() return saved_lasers end
	]])
	drx_da_main = { opened_articles = { encyclopedia_anomalies = {} } }
	bind_trading_computer = { get_last_selected_trader = function() return nil end, set_last_selected_trader = function() end }
	dotmarks_main = { cfg = { write_to_save = true, invboxes = {}, dropped_items = {} }, is_invbox_found = function() end,
		is_invbox_searched = function() end, is_concealed_stash_marker = function() end }
	ui_hud_dotmarks = { validate_object_tables = function() end }
	item_milpda = { fd = { army = { req = 4, progress = 0 } }, found_npc_pda = {}, save_state = function() end,
		check_for_pda_progress = function() end, actor_on_first_update = function() end }
	ish_kill_tracker = { tracked_bodies = {}, save_state = function() end, invalid_body_record = function() end,
		load_state = function() end }

	for _, name in ipairs(ADAPTERS) do
		if our_file("scripts", name .. ".script") then
			local ok, err = pcall(function() load_script(name).on_game_start() end)
			check(ok, role .. ": " .. name .. " starts (" .. tostring(err) .. ")")
		end
	end
	local list = C.upvalue(P.on_loaded, "loaded")
	check(type(list) == "table", role .. ": the post-load list is pdata's own")
	list = list or {}
	local by_label = {}
	for _, h in ipairs(list) do by_label[h.label] = h end
	for _, label in ipairs(LABELS) do check(by_label[label] ~= nil, role .. ": " .. label .. " is registered") end

	-- no wrap of our pdata module stands in for the stage
	local own = debug.getinfo(P.apply_loaded, "S").source
	check(own:find("coop_mods_pdata", 1, true) ~= nil, role .. ": apply_loaded is pdata's own function, not a wrapper")
	for _, label in ipairs(C.wrapped) do
		check(not label:find("apply_loaded", 1, true) and not label:find("pdata_restore", 1, true)
			and label ~= "pda.on_before_load_state", role .. ": no wrap of the load stage (" .. label .. ")")
	end

	-- every handler runs once after a stock load, with the pass on a player's machine, as the no-pass stage elsewhere
	local calls = {}
	for _, h in ipairs(list) do
		local fn, label = h.fn, h.label
		h.fn = function(m, passed)
			calls[label] = calls[label] or {}
			calls[label][#calls[label] + 1] = passed
			return fn(m, passed)
		end
	end
	local function stock_load(data)
		STASH.coop_mods_pdata = nil
		alife_storage_manager.CALifeStorageManager_load(data)
	end
	stock_load({ coop_mods_pdata = { ["500"] = { t = "own", d = { tb_bonus_items = 5 } } } })
	for _, h in ipairs(list) do
		local c = calls[h.label] or {}
		check(#c == 1 and c[1] == client, role .. ": " .. h.label .. " ran once after the load, passed = " .. tostring(client))
	end
	check(seen == 1, role .. ": the first registration kept its handler")
	if client then
		check(tb_rf_receiver_packages.tb_bonus_items == 5, role .. ": the player's own RF count is live after the pass")
	end
	-- a later load in the same session (a level change, a load after the session started) restores again
	stock_load({})
	for _, h in ipairs(list) do
		local c = calls[h.label] or {}
		check(#c == 2 and c[2] == client, role .. ": " .. h.label .. " ran again on the next load")
	end
	-- the stage of a load no pass handled: on a player's machine only when the pass itself failed
	if client then
		local real = P.apply_loaded
		local env = getfenv(real)
		rawset(env, "apply_loaded", function() error("pass failed", 0) end)
		stock_load({})
		rawset(env, "apply_loaded", real)
		for _, h in ipairs(list) do
			local c = calls[h.label] or {}
			check(#c == 3 and c[3] == false, role .. ": " .. h.label .. " gets the no-pass stage when the pass failed")
		end
	end
	for _, h in ipairs(list) do
		if h.label == "test.first" then h.fn = function() end end
	end

	-- written keys are pairwise disjoint, and the restored table does not depend on the registration order
	local function base()
		return {
			tb_bonus_items = 3, tb_radio_1_3_has_run_once = true,
			drx_da_opened_articles = { encyclopedia_anomalies = { seen = true } },
			saved_lasers_id = { [5] = true }, saved_lasers = { [6] = true },
			coop_gamma_trading_choices = { [40] = 800 },
			coop_dotmarks_pdata = { invboxes = {}, dropped_items = {} },
			dotmarks = { invboxes = {}, dropped_items = {} },
			milpda = { faction_data = { army = { progress = 2 } }, found_npc_pda = {}, tracked_bodies = {} },
			world = { keep = true },
		}
	end
	local function same(a, b)
		if type(a) ~= "table" or type(b) ~= "table" then return a == b end
		for k, v in pairs(a) do if not same(v, b[k]) then return false end end
		for k in pairs(b) do if a[k] == nil then return false end end
		return true
	end
	local function written(m, before)
		local keys = {}
		for k in pairs(before) do if not same(before[k], m[k]) then keys[k] = true end end
		for k in pairs(m) do if before[k] == nil then keys[k] = true end end
		return keys
	end
	local handlers = {}
	for _, h in ipairs(list) do
		if h.label ~= "test.first" then handlers[#handlers + 1] = h end
	end
	for _, passed in ipairs({ true, false }) do
		local owner = {}
		for _, h in ipairs(handlers) do
			local m = base()
			h.fn(m, passed)
			for k in pairs(written(m, base())) do
				check(owner[k] == nil, string.format("%s: %s and %s both write %s (passed %s)", role, tostring(owner[k]),
					h.label, k, tostring(passed)))
				owner[k] = owner[k] or h.label
			end
		end
		local forward, reverse = base(), base()
		for i = 1, #handlers do handlers[i].fn(forward, passed) end
		for i = #handlers, 1, -1 do handlers[i].fn(reverse, passed) end
		check(same(forward, reverse), role .. ": the restored table is the same in either registration order (passed "
			.. tostring(passed) .. ")")
	end
	return PASSES, FAILS
end

for _, role in ipairs({ "hostplay_client", "srv_client", "hostplay", "srv_world" }) do
	local env = {}
	for k, v in pairs(_G) do env[k] = v end
	env._G = env
	env.loadstring = function(...)
		local f, e = native_loadstring(...)
		if f then setfenv(f, env) end
		return f, e
	end
	env.dofile = function(path)
		local f = assert(native_loadfile(path)); setfenv(f, env); return f()
	end
	local ok, p, f = pcall(setfenv(scenario, env), role)
	if not ok then
		print("  FAIL " .. role .. " runtime: " .. tostring(p))
		p, f = 0, 1
	end
	total_passed, total_failed = total_passed + p, total_failed + f
end
print(string.format("PDATA ON LOADED: %d passed, %d failed", total_passed, total_failed))
if total_failed > 0 then error("PDATA ON LOADED FAILED") end
