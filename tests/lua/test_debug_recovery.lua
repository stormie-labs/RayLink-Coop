-- Exercise recovery through the same player requests as the debug panel.
local fixture = dofile("tests/lua/support/debug_server.lua")

local function request(machine, peer, cmd)
	return fixture.ask(machine, "coop.dbg.self", peer, { v = 1, cmd = cmd })
end

local function graph_on(machine, map)
	local vertices = {}
	machine.env.game_graph = function()
		return {
			valid_vertex_id = function(_, id) return vertices[id] ~= nil end,
			vertex = function(_, id) return assert(vertices[id], "unknown vertex lookup") end,
		}
	end
	return function(actor, id, level_id)
		local point = vector():set(id, 5, 9)
		actor.game_vertex_id = function() return id end
		vertices[id] = {
			level_point = function() return point end,
			level_id = function() return level_id or map end,
		}
		return point
	end
end

local H = fixture.world()
local vertex = graph_on(H, fixture.LEVEL_HOST)
local host = vertex(H.env.db.actor, 20)
local guest = vertex(H.objects[503], 21)
for _, case in ipairs({ { 0, host }, { 3, guest } }) do
	local before = #H.teleports
	local ok = request(H, case[1], "unstuck")
	local move = H.teleports[before + 1]
	check(ok and #H.teleports == before + 1 and move[1] == case[1] and move[2] == case[2],
		"unstuck uses peer " .. case[1] .. "'s own graph point")
end
local before = #H.teleports
H.objects[503].game_vertex_id = function() return 65535 end
local ok, why = request(H, 3, "unstuck")
check(ok == false and why == "bad_vertex" and #H.teleports == before, "unknown vertex refuses without moving")
vertex(H.objects[503], 22, fixture.LEVEL_MK)
ok, why = request(H, 3, "unstuck")
check(ok == false and why == "other_level" and #H.teleports == before, "foreign level refuses without moving")

H.dbg.on = false
ok, why = request(H, 3, "workshop")
check(ok == false and why == "debug_off", "the world refuses Workshop while debug is off")
H.dbg.on = true
check(request(H, 3, "workshop") == true, "the world authorizes Workshop for the requester")

local world = fixture.world({ dedicated = true })
local map = fixture.map_authority()
local ground = graph_on(map, fixture.LEVEL_MK)(map.objects[900], 33)
ok, why = request(world, 3, "unstuck")
check(ok and why == "forwarded", "the world forwards unstuck to the player's map server")
pump()
local move = map.teleports[1]
check(#world.teleports == 0 and #map.teleports == 1 and move[1] == 3 and move[2] == ground,
	"only the assigned map server moves its player")

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
