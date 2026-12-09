local checks = 0
local function check(ok, message)
	assert(ok, message)
	checks = checks + 1
end

coop_game_balance = {}
setfenv(assert(loadfile("gamedata/scripts/coop_game_balance.script")),
	setmetatable(coop_game_balance, { __index = _G }))()
local balance = coop_game_balance
local host, together, out = true, true, false
local members = {
	{ peer = 0, in_world = true },
	{ peer = 1, in_world = true },
	{ peer = 1, in_world = true },
	{ peer = 2, in_world = false },
	{ peer = 3, in_world = true },
}
coop = { members = function() return members end, out_of_run = function() return out end }
coop_mode = {
	decides_world = function() return host end,
	group_travels = function() return together end,
	seat_plays = function() return true end,
	writes = function() return true end,
}
local record = {}
coop_game_settings = { active = function() return record end }
check(balance.multiplier("money") == 1, "an older world keeps vanilla payouts")
record.balance = balance.normalize({ mode = "auto", money_step = 0.6, ammo_step = 2.4 })
check(balance.multiplier("money") == 2.2, "automatic rewards count only distinct players in world")
check(balance.multiplier("ammo") == 5, "the per-player step is bounded")
out = true
check(balance.multiplier("money") == 1.6, "an out-of-run host does not count")
together = false
check(balance.multiplier("money") == 1, "a dedicated world ignores the settings")
together, host = true, false
check(balance.multiplier("money") == 1, "a mirror ignores the settings")
host = true
record.balance = balance.normalize({ mode = "fixed", money_fixed = 9, ammo_fixed = 2.14 })
check(balance.multiplier("money") == 5, "manual values are bounded")
check(balance.multiplier("ammo") == 2.1, "manual values use tenths")
check(balance.multiplier("medicine") == 1, "omitted fixed values stay neutral")
check(balance.normalize({ mode = "custom" }) == nil, "invalid mode does not opt in")
check(balance.normalize({ mode = "auto", money_step = 0/0 }).money_step == 0.5, "invalid numeric values use the default")

string_format = string.format
coop_game_schema = { default = function() return 0 end }
local rs = setmetatable({}, { __index = _G })
setfenv(assert(loadfile("gamedata/scripts/coop_game_record.script")), rs)()
local saved
local codec = {
	encode = function(value) saved = value return "record" end,
	decode = function() return saved end,
}
local created = rs.new({}, { balance = record.balance })
check(rs.encode(created, codec) == "record", "new game balance is serialized")
local loaded = rs.decode("record", codec)
check(loaded.balance.mode == "fixed" and loaded.balance.ammo_fixed == 2.1, "settings survive reload")
local clone = rs.clone(loaded)
clone.balance.money_fixed = 1
check(loaded.balance.money_fixed == 5, "card edits do not mutate the saved balance")
saved.balance = nil
check(rs.decode("record", codec).balance == nil, "legacy saves decode without enabling balance")

local items = {
	{ "ammo_test", "2, 1" },
	{ "bandage", "1, 0" },
	{ "toolkit_p", "1" },
	{ "wpn_ak", "3, 1" },
}
local profile = { cfg_ltx = "test", resupply_time = { s = 0 } }
local restock = false
local npc = { id = function() return 42 end }
local cfg = {
	r_string_ex = function() return "supply_2" end,
	section_exist = function(_, name) return name == "supply_2" end,
	line_count = function() return #items end,
	r_line = function(_, _, i) return true, unpack(items[i + 1]) end,
}
trade_manager = {
	update = function()
		if restock then profile.resupply_time = { s = profile.resupply_time.s + 1 } end
	end,
	get_trade_profile = function() return profile end,
	get_trade_cfg = function() return cfg end,
}
xr_logic = {
	parse_condlist = function(_, _, _, source) return source end,
	pick_section_from_condlist = function(_, _, source) return source end,
}
db = { actor = {} }
local stock = {}
alife_create_item = function(section) stock[section] = (stock[section] or 0) + 1 end
local trade = setmetatable({}, { __index = _G })
setfenv(assert(loadfile("gamedata/scripts/coop_trade_balance.script")), trade)()
trade.on_game_start()
record.balance = balance.normalize({ mode = "fixed", ammo_fixed = 2, medicine_fixed = 3, kits_fixed = 2 })
trade_manager.update(npc)
check(next(stock) == nil, "opening a trader without a restock does not increase inventory")
restock = true
trade_manager.update(npc)
check(stock.ammo_test == 2 and stock.toolkit_p == 1, "restock adds units to the matching categories")
check(stock.bandage == nil and stock.wpn_ak == nil, "zero probability and unmatched items remain unchanged")
trade.on_restock(npc)
check(stock.ammo_test == 2, "a build callback for the same restock is idempotent")
trade_manager.update(npc)
check(stock.ammo_test == 4, "the next restock rolls a new shipment")
together = false
trade_manager.update(npc)
trade.on_restock(npc)
check(stock.ammo_test == 4, "dedicated restocks neither spawn nor reroll extra stock")

print(checks .. " passed, 0 failed")
