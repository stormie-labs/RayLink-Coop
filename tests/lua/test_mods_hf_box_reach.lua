-- Hideout Furniture's hidden boxes are reached through their furniture. The mods keep the box of a workbench, a stove or an artefact
-- harvester 50 m under it (ui_furniture_workshop.CreateStash: pos.y - 50), and the decider measures a client's move into or out of
-- a container, and a removal from one, at the container (coop_requests_moves.cpp, 15 m): every move of a player's machine into the
-- workshop storage was refused as too far, only the host could use it. The decider that resolves a player's box (mods.hf_box, after
-- its own check that his character is at the furniture) links it to the furniture: coop.items.reach_through(box, furniture), both
-- in this process's numbering. A refused request or a resolver that names no object links nothing; nothing is linked where no
-- box is resolved (the world server, single player) or on a player's machine. Runs under every answer set. Not shipped.
-- Run: tools\test_lua.cmd mods_hf_box_reach
local modes = dofile("tests/lua/support/modes.lua")
local name = modes.names()[1]
MODE = name == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")

-- the engine's half: the links the decider's Lua made, and its answer
local links, link_answer = {}, true
coop.items = { reach_through = function(box, through)
	links[#links + 1] = { box = box, through = through }
	return link_answer
end }

make_actor(vec3(0, 0, 0))
spawn("coop_player_avatar", vec3(1, 0, 0), nil, { id = 500 })
local stash_answer = 650
bind_hf_base = { hf_binder_wrapper = { pickup = function() end }, get_wrapper = function() return nil end }
hf_obj_manager = { get_data = function() return nil end, update_data = function() end, delete_data = function() end }
placeable_furniture = { create_object = function() end, func_place_item = function() end, start_placing_item = function() end,
	pickup_obj = function() end }
ui_furniture_workshop = {
	GetStash = function() return stash_answer end,
	UseWorkshop = function() end,
	OpenWorkshop = function() return true end,
	UIFurnitureWorkshop = { AccessStash = function() end, Pickup = function() end },
}
hf_monkeypatches = {}
ui_inventory = { UIInventory = { LMode_TakeAll = function() end } }
function level.map_remove_object_spot() end

for _, n in ipairs(listed_present({ "coop_mods_gamma_light_sources", "coop_mods_hf_expansion", "coop_mods_hideout_cat",
	"coop_mods_serious_workshop", "coop_mods_trade_computer" })) do
	MODS_FILES[#MODS_FILES + 1] = n
end
table.sort(MODS_FILES)
start_all()
modes.install(coop_mode, name)

local _, bench = spawn("workshop_bench", vec3(1, 0, 0), nil, { id = 610 })
local _, far_bench = spawn("workshop_bench", vec3(200, 0, 0), nil, { id = 611 })
spawn("workshop_stash", vec3(1, -50, 0), nil, { id = 650, kind = "box" })

local function request(t)
	SENT, links = {}, {}
	NOW = NOW + 1000
	if name == "srv_map" then t._peer = 1 end
	coop_main.on_event("mods.hf_box", coop_main.encode(t), name == "srv_map" and 0 or 1)
	return sent("mods.hf_box_r")
end

if name == "hostplay" or name == "srv_map" then
	-- the decider: the box it names to the player is reached through the furniture the player stands at
	local t = request({ k = "workshop", o = bench:id() })
	check(t and t.b == 650, name .. ": the decider answers the resolved box")
	check(#links == 1 and links[1].box == 650 and links[1].through == bench:id(),
		name .. ": the resolved box is reached through its workbench (coop.items.reach_through(650, 610))")

	-- a resolver that names no object, and a player far from the furniture: no box, no link
	stash_answer = 0
	t = request({ k = "workshop", o = bench:id() })
	check(t and t.b == -1 and #links == 0, name .. ": a resolver id that names no object links nothing")
	stash_answer = 650
	t = request({ k = "workshop", o = far_bench:id() })
	check(t and t.b == -1 and #links == 0, name .. ": a player far from the furniture is refused, nothing is linked")

	-- the engine keeps no link: the player still gets his box (he sees it), and the decider says why his moves will be refused
	link_answer = false
	t = request({ k = "workshop", o = bench:id() })
	check(t and t.b == 650 and #links == 1, name .. ": a link the engine refused still answers the box")
	link_answer = true
end

if name == "srv_world" or name == "none" then
	-- no map of the player here (world server) or no session: nothing resolves a box, nothing is linked
	local t = request({ k = "workshop", o = bench:id() })
	check(t == nil and #links == 0, name .. ": no box is resolved or linked here")
end

if name == "hostplay" or name == "srv_map" then
	-- the player's machine asks and opens; it never links (its moves are checked by the decider)
	MODE, SELF = "client", 1
	modes.install(coop_mode, name, {
		writes = function() return false end, leads_here = function() return false end,
		decides_world = function() return false end, actor_is_player = function() return true end,
		is_player_mirror = function() return true end,
	})
	alife_storage_manager.get_state().workshop_stashes = {}
	SENT, links = {}, {}
	NOW = NOW + 11000
	ui_furniture_workshop.UseWorkshop(bench:id())
	local ask = sent("mods.hf_box")
	coop_main.on_event("mods.hf_box_r", coop_main.encode({ k = "workshop", o = ask and ask.o, b = 650 }), 0)
	run_time_events(1000)
	check(ask and #links == 0, name .. ": a player's machine links nothing")
end

done("mods_hf_box_reach@" .. name)
