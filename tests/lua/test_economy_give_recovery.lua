-- Admission is common to the menu, mixed plans and the stock dialog.
dofile("tests/lua/support/harness_economy.lua")
local E = dofile("tests/lua/support/economy_give.lua")
local modes = E.modes
local mode = modes.names()[1] -- runs once per answer set
local map_install = E.map_install
local setup = E.setup
local put = E.put
local menu = E.menu
local number = E.number
local give_amount = E.give_amount
local events = E.events
local told = E.told
local wait = E.wait
local rounds_of = E.rounds_of
local last_tip = E.last_tip
local refused = E.refused

for _, route in ipairs({ "hostplay", "srv_map" }) do
	local function pair()
		local H, A = setup(2)
		if route == "srv_map" then
			map_install(H.coop_mode, route, { level_request = function(_, payload, from)
				if from ~= 0 then return "drop" end
				return "here", payload, CM_DECODE(payload)._peer, true
			end })
		end
		return H, A
	end
	do
		local H, A = pair()
		local ui = { upgr = { id = 978 }, effects = 0 }
		local buy = A.ui_inventory.UIInventory.RMode_UpgradeYes
		A.coop.can_give_item = function(id) return id == 978 and not A.LEAVING end
		A.LEAVING = true
		buy(ui)
		check(not ui.checked and not ui.installed and ui.effects == 0, route .. ": sealed stock upgrade dialog")
		A.LEAVING = false
		check(buy(ui) == "installed" and ui.checked and ui.installed and ui.effects == 1, route .. ": open stock upgrade dialog")
		A.coop.can_give_item = nil
		check(not pcall(buy, ui), route .. ": upgrade requires the engine admission export")
		put(978, "medkit", 1)
		check(not pcall(menu, A, 978, 2) and not pcall(A.coop_economy_give.give, {978}, {peer = 2}, 1),
			route .. ": admission is mandatory at both gift entry points")
		check(#events(A, "gift") == 0 and #(A.TRANSFERS or {}) == 0, route .. ": missing admission")
	end
	do
		local H, A = pair()
		A.coop.can_give_item = function() return not A.LEAVING end
		A.LEAVING = true
		put(976, "medkit", 1)
		put(977, "ammo_9x19_fmj", 1, 30)
		menu(A, 976, 2)
		give_amount(A, 977, 2, 30)
		check(#events(A, "gift") == 0 and #(A.TRANSFERS or {}) == 0 and not (last_tip(A) or ""):find("given to"),
			route .. ": sealed single and whole box have no success effect")
		A.LEAVING = false
		menu(A, 976, 2)
		check(#events(A, "gift") == 1 and #A.TRANSFERS == 1, route .. ": give once after cancel")
	end
end
section("the split box passes the item gate before anything changes")
for _, plan in ipairs({ "part", "mixed" }) do
	local H, A = setup(2)
	put(1601, "ammo_9x19_fmj", 1, 30) put(1602, "ammo_9x19_fmj", 1, 30)
	if plan == "mixed" then A.STACK[1601] = { 1602 } end
	local gate = {}
	A.coop.can_give_item = function(id)
		gate[#gate + 1] = id
		return id ~= (plan == "mixed" and 1602 or 1601)
	end
	local tips = #A.TIPS
	give_amount(A, 1601, 2, plan == "mixed" and 40 or 10)
	check(#events(A, "give_part") == 0 and #(A.TRANSFERS or {}) == 0 and A.OBJ[1601].ammo == 30 and A.OBJ[1602].ammo == 30
		and not A.SPLIT_HELD and #A.TIPS == tips, plan .. ": a gated split box changes nothing (" .. table.concat(gate, ",") .. ")")
end

print(string.format("\n%d passed, %d failed", CHECKS - FAILS, FAILS))
os.exit(FAILS == 0 and 0 or 1)
