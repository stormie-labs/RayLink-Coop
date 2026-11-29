dofile("tests/lua/support/harness_economy.lua")
dofile("tests/lua/support/script_sets.lua")
local modes = dofile("tests/lua/support/modes.lua")
local routes_file = game_script("txr_routes")

local DEFAULT = "esc_space_restrictor_to_garbage_1"
local CLOSED = "gen_space_restrictor_to_aes2"
local REVERSE = "aes2_space_restrictor_to_gen"
local MISSING = "missing_route"
local NO_SPOT = "route_without_spot"
local DEFAULT_ID, CLOSED_ID, REVERSE_ID = 10, 11, 12
local PREFIX_ID, SECTION_ID, NO_SPOT_ID, UNRESOLVED = 13, 14, 15, 65535
local SPOT, HINT = "level_changer", "st_route_test"
local sections = {
	[DEFAULT] = { spot = SPOT, hint = HINT },
	[CLOSED] = { spot = SPOT, hint = HINT },
	[REVERSE] = { spot = SPOT, hint = HINT },
	[MISSING] = { spot = SPOT },
	[NO_SPOT] = { hint = HINT },
}
local ids = { [DEFAULT] = DEFAULT_ID, [CLOSED] = CLOSED_ID, [REVERSE] = REVERSE_ID }

local function setup(mode, omit_hint)
	local decider = mode == "hostplay" or mode == "srv_world"
	local peer = decider and 0 or 1
	BRIDGES, PLAYERS, WORLDS, QUEUE = {}, { [0] = { proxy = 0 }, [1] = { proxy = 501 } }, {}, {}
	POS = { [0] = vec(), [1] = vec() }
	local W = make_world(peer)
	if mode == "none" then W.ACTIVE = false end
	W.UnregisterScriptCallback = function(name, f)
		for i, cb in ipairs(W.CB[name] or {}) do
			if cb == f then table.remove(W.CB[name], i) return end
		end
	end
	W.FLAGS, W.SPOTS, W.ADDS, W.REMOVES, W.SCANS, W.WALKS = {}, {}, {}, {}, {}, 0
	local ini = {}
	function ini:section_for_each(f)
		for name in pairs(sections) do if f(name) then break end end
	end
	function ini:line_exist(name, key)
		if omit_hint and name == REVERSE and key == "hint" then return false end
		return sections[name] ~= nil and sections[name][key] ~= nil
	end
	function ini:r_string_ex(name, key) return sections[name][key] end
	W.ini_file = function(path)
		if path == "sr_teleport_sections.ltx" then return ini end
		return { line_exist = function() return false end }
	end
	W.mlr_utils = {
		load_var = function(key) return W.FLAGS[key] end,
		save_var = function(key, value) W.FLAGS[key] = value end,
	}
	for name, id in pairs(ids) do add_entity(W, id, "space_restrictor").name = function() return name end end
	add_entity(W, PREFIX_ID, "space_restrictor").name = function() return CLOSED .. "_extra" end
	add_entity(W, SECTION_ID, MISSING)
	add_entity(W, NO_SPOT_ID, "space_restrictor").name = function() return NO_SPOT end
	local sim = W.alife()
	function sim:iterate_objects(f)
		W.WALKS = W.WALKS + 1
		for _, se in pairs(W.SE) do if f(se) then break end end
	end
	W.alife = function() return sim end
	W.get_story_object_id = function(name) return (name == CLOSED and W.NO_STORY_ID) and UNRESOLVED or ids[name] end
	W.game.translate_string = function(key) return "translated " .. key end
	W.level.map_has_object_spot = function(id, spot) return W.SPOTS[id] and W.SPOTS[id].spot == spot and 1 or 0 end
	W.level.map_add_object_spot_ser = function(id, spot, hint)
		assert(type(hint) == "string", "map_add_object_spot_ser requires a string hint")
		-- Model a stock story lookup whose spot never materializes on a world object.
		if id == UNRESOLVED then return end
		W.ADDS[#W.ADDS + 1] = id
		W.SPOTS[id] = { spot = spot, hint = hint }
	end
	W.level.map_remove_object_spot = function(id)
		W.REMOVES[#W.REMOVES + 1] = id
		W.SPOTS[id] = nil
	end
	W.txr_routes = setmetatable({}, { __index = W })
	setfenv(assert(loadfile(routes_file)), W.txr_routes)()
	local scan = W.txr_routes.scan_route
	W.txr_routes.scan_route = function(name)
		W.SCANS[#W.SCANS + 1] = name
		return scan(name)
	end
	modes.install(load_script(W, "coop_mode"), mode)
	load_script(W, "coop_economy_core")
	load_script(W, "coop_economy_group")
	load_script(W, "coop_economy_travel")
	W.SPOTS[DEFAULT_ID] = { spot = SPOT, hint = W.game.translate_string(HINT) }
	return W
end

local function first_update(W, opened)
	W.MDATA.opened_routes = opened
	fire(W, "on_game_load")
	fire(W, "actor_on_first_update")
	tick(W)
end

local function relay(W, from)
	W.coop_main.on_event("economy.route", CM_ENCODE({ a = "gen", b = "aes2" }), from)
	check(not W.HANDLER_ERRORS, "route relay runs without handler errors")
end

for _, mode in ipairs(modes.names()) do
	if mode == "hostplay" or mode == "srv_world" then
		section(mode .. ": fresh world with Open Routes on")
		local W = setup(mode)
		if mode == "srv_world" then
			-- The world can finish loading before the session starts.
			W.MDATA.opened_routes = true
			fire(W, "on_game_load")
			fire(W, "actor_on_first_update")
		end
		W.coop_economy_travel.on_game_start()
		check(W.WALKS == 0 and not W.SPOTS[CLOSED_ID], "no reconciliation before first update")
		if mode == "srv_world" then tick(W) else first_update(W, true) end
		check(W.SPOTS[DEFAULT_ID] and W.SPOTS[CLOSED_ID] and W.SPOTS[REVERSE_ID], "default and non-default PDA spots appear")
		check(W.SPOTS[CLOSED_ID] and W.SPOTS[CLOSED_ID].hint == "translated " .. HINT, "uses configured spot and translated hint")
		check(#W.ADDS == 2 and not W.SPOTS[PREFIX_ID] and not W.SPOTS[SECTION_ID] and not W.SPOTS[NO_SPOT_ID],
			"adds only new configured spots on exact object names")
		fire(W, "actor_on_first_update")
		tick(W)
		check(W.WALKS == 1, "first and ordinary updates do not run a second ALife pass")
		W.coop_economy_travel.print_status()
		check(log_count(W, MISSING) == 1 and has(W.LOG, "route spots missing 1"), "missing restrictor logged once and counted in status")

		section(mode .. ": reload preserves existing spots")
		W.SPOTS[CLOSED_ID], W.SPOTS[REVERSE_ID] = { spot = SPOT }, { spot = SPOT }
		W.ADDS, W.REMOVES, W.WALKS = {}, {}, 0
		first_update(W, true)
		check(W.WALKS == 1 and #W.ADDS == 0 and #W.REMOVES == 0, "load reconciles once without re-adding or removing saved spots")
		check(log_count(W, MISSING) == 1, "reload does not log the same missing restrictor again")

		section(mode .. ": fresh world with Open Routes off")
		W = setup(mode)
		W.coop_economy_travel.on_game_start()
		first_update(W, false)
		check(W.WALKS == 1 and W.SPOTS[DEFAULT_ID] and not W.SPOTS[CLOSED_ID] and not W.SPOTS[REVERSE_ID],
			"only the default exit has a PDA spot")
		W.SPOTS[CLOSED_ID] = { spot = SPOT }
		first_update(W, false)
		check(#W.REMOVES == 1 and W.REMOVES[1] == CLOSED_ID, "removes a stale spot for a closed route")

		section(mode .. ": relayed opening")
		W.FLAGS["routes_" .. REVERSE] = true
		W.SPOTS[REVERSE_ID] = { spot = SPOT }
		W.NO_STORY_ID, W.SCANS, W.WALKS = true, {}, 0
		relay(W, 1)
		check(W.FLAGS["routes_" .. CLOSED] == true, "stock call saves the newly opened flag")
		check(#W.ADDS == 1 and W.ADDS[1] == CLOSED_ID, "reconcile adds exactly the newly opened spot using its cached id")
		check(W.WALKS == 0 and #W.SCANS == 1 and W.SCANS[1] == CLOSED, "relay evaluates only the changed section, with no ALife pass")
		W.NO_STORY_ID, W.SCANS = false, {}
		relay(W, 1)
		check(#W.ADDS == 1 and W.WALKS == 0 and #W.SCANS == 0, "already-open relay does not reconcile or scan")

		fire(W, "actor_on_net_destroy")
		W.FLAGS["routes_" .. CLOSED], W.SPOTS[CLOSED_ID], W.NO_STORY_ID = false, nil, true
		relay(W, 1)
		check(not W.SPOTS[CLOSED_ID] and #W.SCANS == 0, "teardown clears cached ids before another load")

		section(mode .. ": hosting starts after world load")
		W = setup(mode)
		W.ACTIVE = false
		modes.install(W.coop_mode, "none")
		W.coop_economy_travel.on_game_start()
		first_update(W, true)
		check(W.WALKS == 0 and not W.SPOTS[CLOSED_ID], "does not reconcile before hosting")
		W.ACTIVE = true
		modes.install(W.coop_mode, mode)
		tick(W)
		check(W.WALKS == 1 and W.SPOTS[CLOSED_ID], "first update after hosting starts walks ALife and adds the spot")
		tick(W)
		check(W.WALKS == 1, "later updates do not walk ALife again")

		section(mode .. ": direct opening with unresolved story id")
		W = setup(mode)
		W.coop_economy_travel.on_game_start()
		first_update(W, false)
		W.FLAGS["routes_" .. REVERSE] = true
		W.SPOTS[REVERSE_ID] = { spot = SPOT }
		W.NO_STORY_ID, W.SCANS, W.WALKS = true, {}, 0
		W.txr_routes.open_route("gen", "aes2", true)
		check(W.FLAGS["routes_" .. CLOSED] == true, "direct stock call saves the newly opened flag")
		check(#W.ADDS == 1 and W.ADDS[1] == CLOSED_ID and W.WALKS == 0,
			"direct open adds exactly the missing spot without walking ALife")

		section(mode .. ": route spot without a configured hint")
		W = setup(mode, true)
		W.coop_economy_travel.on_game_start()
		local ok, err = pcall(first_update, W, true)
		check(ok and W.SPOTS[REVERSE_ID] and W.SPOTS[REVERSE_ID].hint == "", "missing hint is passed as an empty string"
			.. (ok and "" or ": " .. tostring(err)))
	else
		section(mode .. ": non-deciding process does not reconcile")
		local W = setup(mode)
		W.coop_economy_travel.on_game_start()
		first_update(W, true)
		check(W.WALKS == 0 and #W.SCANS == 0 and #W.ADDS == 0, "first update does not reconcile")
		W.NO_STORY_ID = true
		relay(W, 0)
		check(W.WALKS == 0 and #W.SCANS == 0 and not W.SPOTS[CLOSED_ID], "relay does not reconcile for a non-decider")
	end
end

print(string.format("%d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then os.exit(1) end
