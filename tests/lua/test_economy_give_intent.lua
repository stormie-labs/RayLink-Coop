dofile("tests/lua/support/harness_economy.lua")
local E = dofile("tests/lua/support/economy_give.lua")

section("a lost request never debits the owner")
for _, role in ipairs({"hostplay", "srv_map"}) do
	local H, A = E.setup(2)
	local requests = 0
	A.coop.give_plan = function(to, id, n, whole, avatar)
		requests = requests + 1
		check(avatar ~= nil and to == 2 and id == 977 and n == 20 and #whole == 0, role .. ": one intent")
		return true
	end
	E.put(977, "ammo_9x19_fmj", 1, 30)
	E.give_amount(A, 977, 2, 20)
	QUEUE = {}
	check(A.OBJ[977].ammo == 30 and #H.MADE == 0, role .. ": loss before registration leaves (30,0)")
	check(requests == 1 and #E.events(A, "give_part") == 0, role .. ": no second channel")
	fire(A, "actor_on_net_destroy")
	check(A.OBJ[977].ammo == 30, role .. ": no recovery credit to lose or duplicate")
end

section("a wave of confirmed results reads names once without looking up positions")
for _, players in ipairs({ 2, 8, 16 }) do
	local _, A = E.setup(2)
	local rows, scans = {}, 0
	A.coop_util.players = function() return rows end
	A.coop_economy_core.players = function() error("display copied the player list") end
	for _, n in ipairs({ 1, 8, 32, 64 }) do
		local before = #A.TIPS
		scans, rows = 0, {}
		for i = 1, players do
			rows[i] = setmetatable({ nick = "receiver" .. i }, { __index = function(_, key)
				if key == "id" then scans = scans + 1 return i end
				error("unexpected row field " .. key)
			end })
		end
		for i = 1, n do fire(A, "coop_gift_result", 0, "ammo_9x19_fmj", 20, players) end
		check(#A.TIPS - before == n and string.find(A.TIPS[#A.TIPS], "receiver" .. players, 1, true),
			"all results reach the right player")
		check(scans == players, "one name lookup pass for " .. n .. " results and " .. players .. " players, got " .. scans)
	end
end

print(string.format("\n%d passed, %d failed", CHECKS - FAILS, FAILS))
os.exit(FAILS == 0 and 0 or 1)
