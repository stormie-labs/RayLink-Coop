-- Destination discovery and orders use the production debug gate in both modes.
local fixture = dofile("tests/lua/support/debug_server.lua")

local function simulation(dedicated)
	local host = fixture.world({ dedicated = dedicated, levels = { [3] = 1 } })
	local E = host.env
	E.coop.world_epoch = function() return 7 end
	local maps = { [1] = "l01_escape", [2] = "l02_garbage" }
	E.alife = function()
		return { level_name = function(_, id) return maps[id] end }
	end
	E.game_graph = function()
		return {
			valid_vertex_id = function(_, id) return maps[id] ~= nil end,
			vertex = function(_, id)
				return { level_id = function() return id end, level_vertex_id = function() return 711 end,
					level_point = function() return vector():set(88, 2, 55) end }
			end,
		}
	end
	E.coop.debug.landmarks = function(map)
		if map == maps[1] then
			return {
				{ id = 1, spawn = 11, kind = "smart", name = "esc_base", gv = 1, x = 1, y = 2, z = 3 },
				{ id = 2, spawn = 12, kind = "smart", name = "esc_farm", gv = 1, x = 8, y = 2, z = 9 },
				{ id = 3, spawn = 13, kind = "camp", name = "esc_fire", gv = 1, x = 2, y = 2, z = 3 },
				{ id = 4, spawn = 14, kind = "exit", name = "gar_esc", gv = 1, from = maps[2], x = 3, y = 2, z = 1 },
				{ id = 5, spawn = 15, kind = "smart", name = "broken", gv = 1, x = 0/0, y = 2, z = 3 },
				{ id = 6, spawn = 16, kind = "smart", name = "wrong_map", gv = 2, x = 1, y = 2, z = 3 },
			}
		end
		if map == maps[2] then
			local many = {}
			for i = 1, 49 do
				many[i] = { id = 10 + i, spawn = 77 + i, kind = "smart", name = "gar_" .. i, gv = 2, x = 20 + i, y = 2, z = 5 }
			end
			return many
		end
		return {}
	end
	E.ini_file = function() return make_ini({ stalker_start_locations = {}, csky_start_locations = {} }) end
	E.coop_menu_char = {
		faction_starts = function()
			return { { id = "rookie_village", gvid = 1, lvid = 99, x = 1, y = 2, z = 4 } }
		end,
	}
	E.SIMBOARD = { smarts_by_names = { esc_base = { props = { base = 1 } } } }
	load_script(host, "coop_debug_destinations")
	return host
end

local function view(host, map)
	return fixture.ask(host, "coop.dbg.view", 3, { v = 1, cmd = "level_points", name = map })
end

local function go(host, peer, map, key)
	return fixture.ask(host, "coop.dbg.self", peer, { v = 1, cmd = "level", name = map, destination = key,
		x = -998, y = -9998, z = -9999, gv = 666 })
end

local function client_for(host)
	local guest = machine("client", 3, { [3] = 0 })
	fixture.engine(guest, { split = true })
	local E = guest.env
	guest.epoch, guest.character, guest.map = 7, 503, 1
	guest.to_host = function() return guest.character end
	E.coop.world_epoch = function() return guest.epoch end
	E.db.actor.game_vertex_id = function() return guest.map end
	E.coop_debug_ui = { lower = string.lower }
	E.ini_file = function() return make_ini({ l01_escape = { { "esc_base", "farm_label" } } }) end
	E.game.translate_string = function(id)
		return ({ farm_label = "South Farm", ui_st_rookie_village = "Rookie village",
			l02_garbage = "Garbage", st_coop_dbg_dest_from = "From %s" })[id] or id
	end
	E.coop.sync.request = function(name, args, cb)
		guest.calls = (guest.calls or 0) + 1
		cb(fixture.ask(host, name, 3, args))
		return true
	end
	E.alife = nil
	E.game_graph = host.env.game_graph
	load_script(guest, "coop_debug_cmds")
	local client = load_script(guest, "coop_debug_client")
	local travel = load_script(guest, "coop_debug_travel")
	client.on_game_start()
	return guest, client, travel
end

for _, dedicated in ipairs({ false, true }) do
	local H = simulation(dedicated)
	local G, client, travel = client_for(H)
	local map = "l01_escape"
	local ok, res = view(H, map)
	check(ok and res.count == 5, "world supplies only valid points, including one shared start")
	local list = travel.list(map)
	check(#list == 5 and #travel.categories(map) == 6, "a remote client without ALife sees every kind")
	local base = travel.list(map, "FARM south", "base")
	check(#base == 1 and base[1].label == "South Farm", "smart names and multi-word search ignore case")
	check(#travel.list(map, "rookie", "start") == 1 and #travel.list(map, "Garbage", "exit") == 1,
		"the start and the other side of a crossing have localised names")
	check(#travel.list(map, "", "camp") == 1 and G.calls == 1, "filtering reuses the loaded page")
	local key = base[1].id
	check(not go(H, 3, map, "../../"), "a malformed destination is refused")
	check(not go(H, 3, "l02_garbage", key), "a stale point from a different map is refused")
	check(not go(H, 3, map, "no_such_key"), "an unknown point never becomes ordinary travel")
	check(#fixture.sent(H, "coop.dbg.order") == 0, "refusals move nobody")
	check(go(H, 3, map, key), "server authorises a real destination")
	local order = fixture.sent(H, "coop.dbg.order")[1]
	check(order.target == 3 and order.t.x == 1 and order.t.y == 2 and order.t.z == 3 and order.t.gv == 1,
		"only the requesting peer gets coordinates, which come from the server")
	check(go(H, 3, map, nil) and not fixture.sent(H, "coop.dbg.order")[2].t.destination,
		"ordinary level order is unchanged")
	local far = travel.list("l02_garbage")
	check(#far == 49 and G.calls >= 3, "pages cover a destination level before it is loaded")
	check(go(H, 3, "l02_garbage", far[1].id) == dedicated, "only the host can start a group trip")
	if not dedicated then
		check(go(H, 0, "l02_garbage", far[1].id), "host may request a trip for the normal vote")
		local orders = fixture.sent(H, "coop.dbg.order")
		local follow = orders[4]
		check(#orders == 4 and orders[3].target == 0 and follow.target == 3 and follow.t.follow
			and follow.t.cid == 503 and follow.t.gv == orders[3].t.gv
			and follow.t.x == orders[3].t.x + 1.5 and follow.t.z == orders[3].t.z, "the party receives a personal landing with the host's route")
	else
		check(#fixture.sent(H, "coop.dbg.order") == 3, "independent travel sends no party order")
	end
	H.dbg.on = false
	check(not view(H, map) and not go(H, 3, map, key), "server debug controls the list and the trip")
	H.dbg.on = true
	H.env.coop.debug.landmarks = function() return {} end
	check(not go(H, 3, map, key), "the server checks current ALife again on activation")
end

local H = simulation(true)
local G, client, travel = client_for(H)
local E = G.env
local a = E.db.actor
local moved = 0
a.set_actor_position = function(self, point)
	moved = moved + 1
	self._pos = point
end
local same = travel.list("l01_escape", "", "base")[1]
check(client.run("level", { level = "l01_escape", destination = same.id }), "F7 sends a point by id")
local order = fixture.sent(H, "coop.dbg.order")[1].t
check(order.destination == same.id, "client retains destination in command payload")
local probes = 0
E.coop.debug.stage_landing = function() return false end
E.coop.debug.cancel_landing = function() end
E.coop.debug.safe_point = function() probes = probes + 1 end
check(order.cid == 503 and order.origin == 1 and order.map == 1 and order.epoch == 7,
	"the order identifies the character, source map and world")
G.character = 520
client.on_order(order, 0)
G.character, G.map = 503, 2
client.on_order(order, 0)
G.map, G.epoch = 1, 8
client.on_order(order, 0)
G.epoch = 7
check(probes == 0, "an old character, source level or world cannot receive an order")
client.on_order(order, 2)
client.on_order(order, 0)
check(moved == 0 and client.feed()[1].kind == "err", "no movement from peers or into blocked geometry")
E.coop.debug.safe_point = function(x, y, z) return x + 1, y + 0.2, z end
client.on_order(order, 2)
check(moved == 0, "a player cannot order another player to travel")
client.on_order(order, 0)
check(moved == 1 and a:position().x == order.x + 1, "only the verified position is used")
G.timers[#G.timers].f()
check(client.feed()[1].kind == "ok", "the actor's new position confirms a same-map move")
local far = travel.list("l02_garbage")[1]
check(go(H, 3, "l02_garbage", far.id), "the server authorises a cross-map destination")
local other = fixture.sent(H, "coop.dbg.order")[2].t
local staged, changed, changes = nil, nil, 0
E.coop.debug.stage_landing = function(x, y, z, camp, gv)
	staged = {x, y, z, camp}
	return gv == 2
end
E.coop.debug.landing_busy = function() return staged ~= nil end
E.coop.debug.cancel_landing = function() staged = nil end
E.ChangeLevel = function(point, lv, gv, _, anim)
	changes = changes + 1
	changed = { point, lv, gv, anim }
end
client.on_order(other, 0)
check(changed and changed[1].x == 88 and changed[2] == 711 and changed[3] == 2 and changed[4] and moved == 1,
	"travel uses the ordinary level change at its graph vertex before final positioning")
local before = G.calls
local sent, code = client.run("level", { level = "l02_garbage", destination = other.destination })
check(sent == false and code == "busy" and G.calls == before, "a pending trip prevents a second request")
local later = {}
for k, v in pairs(other) do later[k] = v end
later.x = later.x + 100
client.on_order(later, 0)
check(changes == 1 and staged and staged[1] == other.x, "a second cross-map order cannot replace the first point")
local plain = 0
E.JumpToLevel = function() plain = plain + 1 return true end
client.on_order({ k = "level", name = "l02_garbage" }, 0)
client.on_order(order, 0)
check(plain == 0 and moved == 1 and staged, "ordinary and same-map orders cannot cancel the pending landing")
local tips = {}
local get_module = E.coop_util.module
E.coop_util.module = function(name)
	if name == "coop_economy_core" then return { tip = function(text) tips[#tips + 1] = text end } end
	return get_module(name)
end
E.coop.debug.take_landing = function()
	local point = staged
	staged = nil
	if point then return unpack(point) end
end
E.level.name = function() return "l02_garbage" end
G.fire("actor_on_net_destroy")
G.map = 2
G.dbg.on = false
G.fire("actor_on_first_update")
check(moved == 1 and staged, "an early first update waits until debug replication")
G.dbg.on = true
G.fire("coop_debug_changed", true)
G.fire("coop_debug_changed", true)
check(moved == 2 and a:position().x == other.x + 1, "one final placement after loading and debug replication")
a._pos = vector():set(-200, 1, 3)
G.timers[#G.timers].f()
check(client.feed()[1].kind == "err", "a failed arrival is not counted as success")
check(tips[#tips] == "st_coop_dbg_dest_unconfirmed", "HUD receives the result even with the helper initially unloaded")
local before_calls = G.calls
travel.reset()
G.dbg.on = false
G.fire("coop_debug_changed", false)
check(#travel.list("l02_garbage") == 0 and G.calls == before_calls, "a disabled panel never sends a query")
G.dbg.on = true
G.fire("coop_debug_changed", true)
check(#travel.list("l02_garbage") == 49, "a previously blocked panel recovers on debug activation")
G.map = 1
E.level.name = function() return "l01_escape" end
staged = nil
E.ChangeLevel = function() return false end
client.on_order(other, 0)
check(not staged and client.feed()[1].kind == "err", "a failed route releases the ticket")
E.ChangeLevel = function() return true end
client.on_order(other, 0)
check(staged ~= nil, "a fresh request is accepted after refusal")
staged = nil
client.on_order(order, 0)
local follow = {}
for k, v in pairs(other) do follow[k] = v end
follow.follow = true
E.ChangeLevel = function() changes = changes + 1 end
local before_follow = changes
client.on_order(follow, 3)
check(not staged, "a peer cannot stage a group landing")
client.on_order(follow, 0)
check(staged and changes == before_follow, "the server can stage a landing without voting for a player")
staged = nil
local tip_count = #tips
G.dbg.on = false
G.fire("coop_debug_changed", false)
G.timers[#G.timers].f()
check(#tips == tip_count, "permission loss invalidates a pending position confirmation")
G.dbg.on = true
G.fire("coop_debug_changed", true)
local replies = {}
E.coop.sync.request = function(_, args, cb)
	replies[#replies + 1] = cb
	return true
end
travel.reset()
check(#travel.list("l01_escape") == 0 and travel.status("l01_escape"), "loading is visible")
travel.list("l02_garbage")
replies[1](true, {count = 0})
check(travel.status("l02_garbage"), "an out-of-order page cannot replace a different map")
replies[2](false, "bad_args")
check(travel.status("l02_garbage") == client.error_text("bad_args"), "server refusal appears in the destination pane")
print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
