-- The party balance of a world (coop_game_balance, coop_trade_balance, the record's field). The world's decider publishes the
-- record's settings and its count of players (coop.sync session); every process reads them there: the money of a task is paid
-- where the world is decided, a trader restocks where he is written. Co-op: the host decides and writes the traders of the map.
-- Server: the world server decides and a map server writes its traders.
dofile("tests/lua/support/stubs.lua")

local function read(path)
	local fh = assert(io.open(path, "r"))
	local s = fh:read("*a")
	fh:close()
	return s
end

-- system.ltx as the game merges it: the stock's file, then the build's ![section] over it
local function ini_of(files)
	local sections = {}
	for _, path in ipairs(files) do
		local cur
		for line in read(path):gmatch("[^\n]+") do
			line = line:gsub(";.*$", ""):gsub("%s+$", "")
			local over, name = line:match("^(!?)%[([%w_]+)%]")
			if name then
				cur = sections[name]
				if not cur then
					cur = { keys = {}, order = {} }
					sections[name] = cur
				end
				assert(over == "" or #cur.order > 0, "an override of a section nobody made: " .. name)
			elseif cur then
				local k, v = line:match("^%s*([%w_%.]+)%s*=%s*(%S+)")
				if k then
					if cur.keys[k] == nil then cur.order[#cur.order + 1] = k end
					cur.keys[k] = v
				end
			end
		end
	end
	return {
		sections = sections,
		section_exist = function(_, s) return sections[s] ~= nil end,
		line_count = function(_, s) return #sections[s].order end,
		r_line = function(_, s, i) local k = sections[s].order[i + 1] return true, k, sections[s].keys[k] end,
	}
end

-- One process: its own copy of the scripts, its answers of the mode, one sync store for all.
local store = {}
local sync = {
	-- as the engine's: a copy of a flat table, a table inside it refused
	set = function(scope, key, value)
		if type(value) == "table" then
			local copy = {}
			for k, v in pairs(value) do
				if type(v) == "table" then return false, "a table inside a table" end
				copy[k] = v
			end
			value = copy
		end
		store[scope .. "/" .. key] = value
		return true
	end,
	get = function(scope, key) return store[scope .. "/" .. key] end,
}
local function process(answers, ini)
	local env = setmetatable({}, { __index = _G })
	env._G = env
	env.coop = { sync = sync, members = function() return answers.members or {} end,
		out_of_run = function() return answers.out == true end }
	env.coop_mode = {
		decides_world = function() return answers.decides == true end,
		seat_plays = function() return answers.seat_plays == true end,
		writes = function() return answers.writes == true end,
	}
	env.coop_game_settings = { active = function() return answers.record end }
	env.coop_route = { every = function() return true end }
	env.LOG = {}
	env.coop_util = { add_status = function() end,
		logger = function() return function(fmt, ...) env.LOG[#env.LOG + 1] = string.format(fmt, ...) end end }
	env.RegisterScriptCallback = function() end
	env.ini_sys = ini
	local function load(name)
		local m = setmetatable({}, { __index = env })
		setfenv(assert(loadfile("gamedata/scripts/" .. name .. ".script")), m)()
		env[name] = m
		return m
	end
	env.coop_game_balance = load("coop_game_balance")
	return env, load
end

local stock_ini = ini_of({ "gamedata/configs/mod_system_coop_balance.ltx" })
local gamma_ini = ini_of({ "gamedata/configs/mod_system_coop_balance.ltx", "gamedata_gamma/configs/mod_system_coop_balance_gamma.ltx" })

-------------------------------------------------------------------------------
print("== the settings: bounds, tenths, and nothing that is not one")
do
	local b = process({}, stock_ini).coop_game_balance
	check(b.normalize({ mode = "custom" }) == nil, "another mode does not opt in")
	check(b.normalize({ mode = "auto", money_step = 0 / 0 }).money_step == 0.5, "a value that is no number is the default")
	local f = b.normalize({ mode = "fixed", money_fixed = 9, ammo_fixed = 2.14 })
	check(f.money_fixed == 5 and f.ammo_fixed == 2.1 and f.medicine_fixed == 1, "fixed: bounded, in tenths, the omitted neutral")
end

-------------------------------------------------------------------------------
print("== co-op: the host decides the world and writes its traders")
do
	store = {}
	local members = {
		{ peer = 1, in_world = true }, { peer = 1, in_world = true }, { peer = 2, in_world = false }, { peer = 3, in_world = true },
	}
	local host = { decides = true, seat_plays = true, writes = true, members = members, record = {} }
	local env = process(host, stock_ini)
	local b = env.coop_game_balance
	b._test.publish_tick()
	check(b.multiplier("money") == 1 and store["session/balance"] == nil, "a world without a balance: nothing published, vanilla pay")
	host.record = { balance = b.normalize({ mode = "auto", money_step = 0.6, ammo_step = 2.4 }) }
	b._test.publish_tick()
	check(b.multiplier("money") == 1, "the record is read once per world")
	b._test.on_world_leaving()
	b._test.publish_tick()
	check(b.multiplier("money") == 2.2, "auto: the host and the distinct players in the world count")
	check(b.multiplier("ammo") == 5, "auto: the step per player is bounded")
	host.out = true
	b._test.publish_tick()
	check(b.multiplier("money") == 1.6, "a host out of the run does not count, and the change is published")
	local client = process({ decides = false, writes = false }, stock_ini).coop_game_balance
	host.out = false
	client._test.publish_tick()
	check(store["session/balance"].extra == 1, "a client publishes nothing")
	check(client.multiplier("money") == 1.6 and client.stock_bonuses().ammo == 2, "a client reads the host's balance")
end

-------------------------------------------------------------------------------
print("== server: the world server decides, a map server restocks")
do
	store = {}
	local world = { decides = true, seat_plays = false, writes = false,
		members = { { peer = 1, in_world = true }, { peer = 2, in_world = true } },
		record = { balance = { mode = "auto", ammo_step = 1 } } }
	local w = process(world, stock_ini).coop_game_balance
	w._test.publish_tick()
	check(w.multiplier("ammo") == 2, "the world server's own seat plays nobody: two players, one past the first")
	local map = process({ decides = false, writes = true, members = {}, record = nil }, stock_ini).coop_game_balance
	map._test.publish_tick()
	check(map.stock_bonuses() and map.stock_bonuses().ammo == 1, "a map server, with no record and no world members, reads the world's")
end

-------------------------------------------------------------------------------
print("== the categories are data: the stock's items, and a build's own over them")
do
	local names = {}
	for _, c in ipairs(process({}, stock_ini).coop_game_balance.categories) do names[c] = true end
	local wrong = nil
	for _, sec in ipairs({ "coop_balance_items", "coop_balance_prefixes" }) do
		for k, v in pairs(gamma_ini.sections[sec].keys) do
			if not names[v] or v == "money" then wrong = k .. " = " .. v end
		end
	end
	check(wrong == nil, "every line names a trader's category (" .. tostring(wrong) .. ")")
	local tb = select(2, process({}, stock_ini))("coop_trade_balance")
	check(tb._test.category_of("bandage") == "medicine" and tb._test.category_of("ammo_9x18_fmj") == "ammo"
		and tb._test.category_of("toolkit_p") == "kits" and tb._test.category_of("toolkit_s1") == "repair",
		"a named section, then a prefix; a name wins over its prefix")
	check(tb._test.category_of("upgr_w_1_external") == nil and tb._test.category_of("wpn_ak74") == nil,
		"Anomaly: a build's item and an unlisted one are of no category")
	local gb = select(2, process({}, gamma_ini))("coop_trade_balance")
	check(gb._test.category_of("upgr_w_1_external") == "kits" and gb._test.category_of("wpn_sil_osprey") == "silencers"
		and gb._test.category_of("bandage") == "medicine", "G.A.M.M.A.: its layer adds its items, the stock's stay")
end

-------------------------------------------------------------------------------
print("== a restock gets its extra units once, where the trader is written")
do
	store = {}
	local items = { { "ammo_9x18_fmj", "2, 1" }, { "bandage", "1, 0" }, { "toolkit_p", "1" }, { "wpn_ak74", "3, 1" } }
	local profile = { cfg_ltx = "test", resupply_time = { s = 0 } }
	local restock = false
	local cfg = {
		r_string_ex = function() return "supply_2" end,
		section_exist = function(_, name) return name == "supply_2" end,
		line_count = function() return #items end,
		r_line = function(_, _, i) return true, items[i + 1][1], items[i + 1][2] end,
	}
	local stock = {}
	local tm = {
		update = function() if restock then profile.resupply_time = { s = profile.resupply_time.s + 1 } end end,
		get_trade_profile = function() return profile end,
		get_trade_cfg = function() return cfg end,
	}
	local function trader_process(answers)
		local env, load = process(answers, stock_ini)
		env.trade_manager = tm
		env.coop_util.module = function(n) return n == "trade_manager" and tm or nil end
		env.coop_mods_core = {
			wrap = function(t, k, _, make) t[k] = make(t[k]) return true end,
			install = function(_, _, fn) fn() end,
		}
		env.xr_logic = { parse_condlist = function(_, _, _, s) return s end, pick_section_from_condlist = function(_, _, s) return s end }
		env.db = { actor = {} }
		env.alife_create_item = function(section) stock[section] = (stock[section] or 0) + 1 end
		return env, load("coop_trade_balance")
	end
	local world = { decides = true, record = { balance = { mode = "fixed", ammo_fixed = 2, medicine_fixed = 3, kits_fixed = 2 } } }
	process(world, stock_ini).coop_game_balance._test.publish_tick()
	local mapw = { writes = true }
	local _, tb = trader_process(mapw)
	local stock_update = tm.update
	tb.on_game_start()
	local npc = { id = function() return 42 end }
	check(tm.update ~= stock_update, "the joint with trade_manager.update is in place")
	tm.update(npc)
	check(next(stock) == nil, "a talk without a restock adds nothing")
	restock = true
	tm.update(npc)
	check(stock.ammo_9x18_fmj == 2 and stock.toolkit_p == 1, "a restock adds units by category")
	check(stock.bandage == nil and stock.wpn_ak74 == nil, "a line of chance 0 and an item of no category get nothing")
	restock = false
	tm.update(npc)
	check(stock.ammo_9x18_fmj == 2, "the same restock again adds nothing")
	restock = true
	mapw.writes = false
	tm.update(npc)
	check(stock.ammo_9x18_fmj == 2, "a process that does not write the trader adds nothing")
	mapw.writes = true
	tm.update(npc)
	check(stock.ammo_9x18_fmj == 4, "the next restock rolls a new shipment")
end

-------------------------------------------------------------------------------
print("== a build's sale price: a trader pays less for an item of its list, the same in every process")
do
	local function price_rule(answers, ini)
		local env, load = process(answers, ini)
		local rules = {}
		env.RegisterScriptCallback = function(name, fn) rules[name] = fn end
		env.coop_mods_core = { wrap = function() return true end, install = function() end }
		load("coop_trade_balance").on_game_start()
		return rules.on_get_item_cost
	end
	local plant = { section = function() return "decor_plant2" end }
	local bread = { section = function() return "bread" end }
	local processes = {
		{ "co-op: the host", { decides = true, writes = true } }, { "co-op: a client", {} },
		{ "server: the world server", { decides = true } }, { "server: a map server", { writes = true } },
		{ "server: a client", {} },
	}
	for _, p in ipairs(processes) do
		local rule = price_rule(p[2], gamma_ini)
		local sold, bought, other, over = {}, {}, {}, { new_cost = 150 }
		if rule then
			rule("condition_based", plant, { mode = 1 }, 300, sold)
			rule("condition_based", plant, { mode = 2 }, 300, bought)
			rule("condition_based", bread, { mode = 1 }, 300, other)
			rule("condition_based", plant, { mode = 1 }, 300, over)
		end
		check(rule ~= nil and sold.new_cost == 20 and over.new_cost == 10, p[1] .. ": the plant sells for a fifteenth, after another rule's price")
		check(bought.new_cost == nil and other.new_cost == nil, p[1] .. ": buying it and selling another item are as they were")
	end
	check(price_rule({ decides = true, writes = true }, stock_ini) == nil, "Anomaly: no list, no price rule")
end

-------------------------------------------------------------------------------
print("== RayLink Balance installed by hand: the built-in balance steps aside and says so once, not as an error")
do
	store = {}
	local host = { decides = true, seat_plays = true, members = {}, record = { balance = { mode = "fixed", money_fixed = 2, ammo_fixed = 2 } } }
	local env, load = process(host, gamma_ini)
	local files = {}
	env.getFS = function() return { exist = function(_, root, name) return root == "$game_scripts$" and files[name] or nil end } end
	local adapter = setmetatable({}, { __index = env })
	setfenv(assert(loadfile("gamedata_gamma/scripts/coop_mods_raylink_balance.script")), adapter)()
	adapter.on_game_start()
	local b = env.coop_game_balance
	b._test.publish_tick()
	check(b.multiplier("money") == 2 and #env.LOG == 0, "without the mod's script the built-in balance works, nothing said")
	files["gamma_party_balance.script"] = true
	adapter.on_game_start()
	check(b.multiplier("money") == 1 and b.stock_bonuses() == nil, "with it this process applies no built-in factor: no second bonus")
	check(#env.LOG == 1 and env.LOG[1]:find("RayLink Balance", 1, true) ~= nil, "the log names the mod that gives the balance, once")
	check(env.LOG[1] and env.LOG[1]:sub(1, 1) ~= "!", "a player who installed the mod is not reported as an error: the line has no '!'")
	adapter.on_game_start()
	check(#env.LOG == 1, "a second start says nothing new")
	store = {}
	b._test.on_world_leaving()
	b._test.publish_tick()
	check(store["session/balance"] == nil, "the world's decider with the mod publishes no built-in balance")
	local lines = #env.LOG
	b.print_status()
	check(#env.LOG == lines + 1 and env.LOG[#env.LOG]:find("off here: RayLink Balance", 1, true) ~= nil, "coop_status says it")
end

-------------------------------------------------------------------------------
print("== the record keeps the balance the world was made with")
do
	local env, load = process({}, stock_ini)
	env.string_format = string.format
	env.coop_game_schema = { default = function() return 0 end }
	local rs = load("coop_game_record")
	local saved
	local codec = { encode = function(v) saved = v return "record" end, decode = function() return saved end }
	local made = rs.new({}, { balance = { mode = "fixed", money_fixed = 9, ammo_fixed = 2.14 } })
	check(rs.encode(made, codec) == "record", "a new world's record with a balance is written")
	local loaded = rs.decode("record", codec)
	check(loaded.balance.mode == "fixed" and loaded.balance.money_fixed == 5 and loaded.balance.ammo_fixed == 2.1,
		"it comes back normalized at a load")
	local card = rs.clone(loaded)
	card.balance.money_fixed = 1
	check(loaded.balance.money_fixed == 5, "a card's copy does not change the world's balance")
	saved.balance = nil
	check(rs.decode("record", codec).balance == nil, "an older world's record has none")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
