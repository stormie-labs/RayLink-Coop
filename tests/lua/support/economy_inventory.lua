-- Inventory entry points and the engine balance on the three economy machines.
return function(A, B, POS, add_item, run_time_events, check)
	-- inventory menu
	local inv = setmetatable({ properties = {}, item_props = { Reset = function(_, pos, a, n, p) A.MENU = { a = a, n = n, p = p } end } },
		{ __index = A.ui_inventory.UIInventory })
	POS[0] = { x = 1, y = 0, z = 0 }
	POS[1] = { x = 0, y = 0, z = 0 }
	POS[2] = { x = 100, y = 0, z = 0 }
	A.MONEY = 2000
	local item = add_item(A, 860, "medkit", 0)
	inv:InitProperties(item, "actor_bag")
	check(inv.properties.coop_eco_give_1 and inv.properties.coop_eco_money_2, "menu entries added")
	check(inv:coop_eco_CondGive(item, "actor_bag", "", 1) and not inv:coop_eco_CondGive(item, "actor_bag", "", 2), "give: only players within reach")
	check(inv:coop_eco_NameGive(860, "actor_bag", "", 1):find("host") ~= nil, "give entry names the player")
	local visible = true
	inv.coop_ui_money_btn = { IsShown = function() return visible end }
	for _, bag in ipairs({ "actor_bag", "actor_equ", "actor_belt" }) do
		check(not inv:coop_eco_CondMoney(item, bag, "", 1) and not inv:coop_eco_CondMoney(item, bag, "", 2),
			bag .. ": no money actions when the envelope already lists both recipients")
	end
	check(inv:coop_eco_CondGive(item, "actor_bag", "", 1), "the envelope only replaces money, not item gifts")
	visible = false
	check(inv:coop_eco_CondMoney(item, "actor_bag", "", 2), "a hidden envelope leaves the fallback available")
	inv.coop_ui_money_btn = nil
	inv:coop_eco_ActionGive(860, "actor_bag", "", 1)
	check(A.TRANSFERS and A.TRANSFERS[1][1] == 860 and A.TRANSFERS[1][2] == 501, "item handed to the host's character (engine transfer)")
	check(inv:coop_eco_CondMoney(item, "actor_bag", "", 2), "money: every player")
	inv:coop_eco_ActionMoney(860, "actor_bag", "", 2)
	run_time_events(A)
	check(A.MENU and #A.MENU.a >= 3 and A.MENU.p[1][1] == 2, "amount list opens on the next update")
	local b_money = B.MONEY
	inv:coop_eco_GiveAmount(2, 500)
	check(A.MONEY == 1500 and B.MONEY == b_money + 500 and A.MONEY_CALLS[#A.MONEY_CALLS].peer == 2
		and A.MONEY_CALLS[#A.MONEY_CALLS].n == 500, "amount entry gives the money through the engine")
	-- the one amount list (the inventory's envelope button opens it too): the steps up to the money in pocket, then all of it
	A.MENU = nil
	A.coop_economy_money.open_amounts(inv, 2)
	check(A.MENU and #A.MENU.n == 4 and A.MENU.n[1] == "100 RU" and A.MENU.n[3] == "1000 RU" and A.MENU.n[4] == "All (1500 RU)"
		and A.MENU.a[1] == "coop_eco_GiveAmount" and A.MENU.p[4][1] == 2 and A.MENU.p[4][2] == 1500, "amount list: steps and all")
	A.MENU = nil
	A.MONEY = 0
	local tips = #A.TIPS
	A.coop_economy_money.open_amounts(inv, 2)
	check(A.MENU == nil and #A.TIPS == tips + 1 and A.TIPS[#A.TIPS]:find("no money", 1, true) ~= nil,
		"no money: no amount list, the player is told so")
end
