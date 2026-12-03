-- Hideout Furniture's hidden boxes (mods.hf_box / mods.hf_box_r): the box id on the wire is an object id in host numbering.
-- The decider answers only an id that names an object (else -1, nothing counted); a player's machine caches and opens only an
-- id that maps to an object here: an invalid id or one that maps to no object (the actor pair) is refused, never cached
-- as the workbench's box and never opened. Runs the decider half under the co-op host and the map server, the player's half
-- under both modes. Not shipped. Run: tools\test_lua.cmd mods_hf_box_ids
local modes = dofile("tests/lua/support/modes.lua")
local name = modes.names()[1]
MODE = name == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")

make_actor(vec3(0, 0, 0))
spawn("coop_player_avatar", vec3(1, 0, 0), nil, { id = 500 })
local stash_answer, opened, resolved = 650, {}, 0
bind_hf_base = { hf_binder_wrapper = { pickup = function() end }, get_wrapper = function() return nil end }
hf_obj_manager = { get_data = function() return nil end, update_data = function() end, delete_data = function() end }
placeable_furniture = { create_object = function() end, func_place_item = function() end, start_placing_item = function() end,
	pickup_obj = function() end }
ui_furniture_workshop = {
	GetStash = function() resolved = resolved + 1; return stash_answer end,
	UseWorkshop = function() end,
	OpenWorkshop = function(id) opened[#opened + 1] = id; return true end,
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
spawn("workshop_stash", vec3(1, -50, 0), nil, { id = 650, kind = "box" })

local function request(t)
	SENT = {}
	NOW = NOW + 1000
	if name == "srv_map" then t._peer = 1 end
	coop_main.on_event("mods.hf_box", coop_main.encode(t), name == "srv_map" and 0 or 1)
	return sent("mods.hf_box_r")
end

if name == "hostplay" or name == "srv_map" then
	-- the decider: an answer names an object or is -1
	for _, bad in ipairs({ 0, 1.5, 65535, -3 }) do
		stash_answer = bad
		local t = request({ k = "workshop", o = bench:id() })
		check(t and t.b == -1, name .. ": a resolver id " .. tostring(bad) .. " that names no object goes out as -1")
	end
	stash_answer = 650
	local t = request({ k = "workshop", o = bench:id() })
	check(t and t.b == coop_mods_core.hid(650) and t.b == 650 and t.o == bench:id(),
		name .. ": the decider answers the resolved box in host numbering")
end

if name == "srv_world" or name == "none" then
	-- no map of the player here (world server) or no session: nothing resolves a box and nothing answers
	local t = request({ k = "workshop", o = bench:id() })
	check(t == nil and resolved == 0, name .. ": no box is resolved or answered here")
end

if name == "hostplay" or name == "srv_map" then
	-- the player's machine: Serious Workshop's UseWorkshop asks for the box and opens the workshop on it
	MODE, SELF = "client", 1
	modes.install(coop_mode, name, {
		writes = function() return false end, leads_here = function() return false end,
		decides_world = function() return false end, actor_is_player = function() return true end,
		is_player_mirror = function() return true end,
	})
	local m = alife_storage_manager.get_state()
	m.workshop_stashes = {}
	local function answer(b)
		SENT, HUD = {}, nil
		NOW = NOW + 11000
		ui_furniture_workshop.UseWorkshop(bench:id())
		local ask = sent("mods.hf_box")
		coop_main.on_event("mods.hf_box_r", coop_main.encode({ k = "workshop", o = ask and ask.o, b = b }), 0)
		run_time_events(1000)
		return ask
	end
	for _, bad in ipairs({ 0, PROXY, 1.5 }) do
		local ask = answer(bad)
		check(ask and ask.o == bench:id() and m.workshop_stashes[bench:id()] == nil and #opened == 0 and HUD ~= nil,
			name .. ": a box id " .. tostring(bad) .. " that maps to no box here is refused, not cached and not opened")
	end
	answer(650)
	check(m.workshop_stashes[bench:id()] == 650 and #opened == 1 and opened[1] == 650,
		name .. ": a valid box is cached as the workbench's and the workshop opens on it once")
end

done("mods_hf_box_ids@" .. name)
