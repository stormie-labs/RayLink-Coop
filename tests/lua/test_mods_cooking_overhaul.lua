-- Dev 57 G15-4: G.A.M.M.A. Cooking Overhaul through its adapter (coop_mods_gamma_cooking_overhaul), at the public entry
-- points of campfire_placeable as G.A.M.M.A. runs it. Per answer set: chopping and preparing take no shared time in a
-- session, a client's placement is set up and spent once by the decider; one adapter attaches the item use and the
-- placement before the time-neutral gathering and preparing.
local modes = dofile("tests/lua/support/modes.lua")
local name = modes.names()[1]
MODE = name == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

local function load_mod(mod)
	local file = build_script("gamma", mod)
	local chunk = assert(loadfile(file))
	local env = setmetatable({}, { __index = _G })
	_G[mod] = env
	setfenv(chunk, env)()
	return env
end

local level_name, clock, weather, fades = "l01_escape", 0, 0, 0
local takes_time, party, deny, broken, flat = false, true, false, false, true
local surge, psi = {}, {}
level.name = function() return level_name end
level.vertex_id = function() return 7 end
level.change_game_time = function(d, h, m) clock = clock + d * 1440 + h * 60 + m end
level.add_pp_effector = function() fades = fades + 1 end
level.map_has_object_spot = function() return 0 end
level.map_add_object_spot_ser = function() end
coop_settings = { rule = function(key)
	if key == "economy/travel_takes_time" then return takes_time end
	if key == "economy/party_fast_travel" then return party end
end }
surge_manager = { get_surge_manager = function() return surge end }
psi_storm_manager = { get_psi_storm_manager = function() return psi end }
level_weathers = { get_weather_manager = function()
	return { forced_weather_change = function() weather = weather + 1 end }
end }
ui_inventory = { UIInventory = { Name_Custom = function() end, Action_Custom = function() end } }
trader_autoinject = { update = function() end }
campfire_placeable_mcm = { get_config = function() return false end }
function hide_hud_inventory() end
function hide_hud_all() end
function SYS_GetParam(_, _, _, default) return default end
function random_float() return 1 end
function str_explode(s)
	local t = {}
	for part in s:gmatch("[^,]+") do t[#t + 1] = part end
	return t
end
VEC_ZERO = vec3(0, 0, 0)
ini_sys.section_for_each = function() end
xr_conditions = {}
xr_logic = {
	parse_condlist = function(_, _, _, value) return value end,
	pick_section_from_condlist = function(actor, _, rule)
		if rule == "gate" then return deny and "false" or "true" end
		actor.applied = (actor.applied or 0) + 1
	end,
}
local actor = make_actor()
local _, remote = spawn("actor", vec3(1, 0, 0), nil, { id = PROXY })
local _, other = spawn("actor", vec3(50, 0, 0), nil, { id = PROXY + 1 })
local stock_players, stock_avatar = coop.players, coop.avatar_of
local other_here = name == "srv_map"
coop.players = function()
	local players = stock_players()
	if name == "srv_map" then players[#players + 1] = { id = 2, avatar_id = other:id(), elsewhere = not other_here } end
	return players
end
coop.avatar_of = function(peer) return peer == 2 and other:id() or stock_avatar(peer) end
local function actor_capabilities(a)
	a.set_actor_direction = function(self, h) self.heading = h end
	a.set_actor_position = function(self, p)
		if broken then error("position setter failed") end
		self._pos = vector():set(p)
	end
	a.direction = function()
		local dir = vec3(1, 0, 0)
		dir.mul = function(v, n) return vec3(v.x * n, v.y * n, v.z * n) end
		return dir
	end
	a.position = function(self)
		local p = vector():set(self._pos)
		p.add = function(v, d) return vec3(v.x + d.x, v.y + d.y, v.z + d.z) end
		return p
	end
	a.eat = function(_, item) alife_release(item) end
	a.is_talking = function() return false end
end
actor_capabilities(actor)
actor_capabilities(remote)

local cp = load_mod("campfire_placeable")
cp.is_flat_surface = function() return flat end
local sim = alife()
function sim:actor() return SE[0] end
function sim:create(...) return alife_create(...) end
function alife() return sim end
-- Use the real router's rule for the callback source. The stock client timer is dropped.
local create_event = CreateTimeEvent
function CreateTimeEvent(ev, act, sec, f, ...)
	local domain = coop.route.of("time_event", f)
	if coop.route.runs(domain) then return create_event(ev, act, sec, f, ...) end
end
local function tick(ms)
	run_time_events(ms)
	SendScriptCallback("actor_on_update")
end

local LABELS = { "campfire_placeable.actor_on_item_use", "campfire_placeable.place_campfire",
	"campfire_placeable.gather_wood", "campfire_placeable.prepare_campfire" }
local function wrapped_labels()
	local out = {}
	for _, label in ipairs(coop_mods_core.wrapped) do
		if label:find("^campfire_placeable") then out[#out + 1] = label end
	end
	return table.concat(out, ",")
end

AddScriptCallback("actor_on_item_use")
cp.on_game_start()
-- The adapter starts once, after every other script: whatever start_all lists, it is not in that list here, so the
-- check below sees the others alone and the adapter's own start is the only one.
local ADAPTER = "coop_mods_gamma_cooking_overhaul"
for i = #MODS_FILES, 1, -1 do
	if MODS_FILES[i] == ADAPTER then table.remove(MODS_FILES, i) end
end
start_all()
coop_economy_group.on_game_start()
coop_economy_travel.on_game_start()
load_script("coop_hostplay_travel").on_game_start()
check(wrapped_labels() == "", "the item adapter and the others leave the campfire to its adapter")
-- a neighbour that named the adapter loaded it on its first use (one instance, as in the game): that one is started
local adapter = rawget(_G, ADAPTER) or (our_file("scripts", ADAPTER .. ".script") and load_script(ADAPTER))
local frames = axr_main.count("actor_on_update")
if adapter then adapter.on_game_start() end
check(wrapped_labels() == table.concat(LABELS, ","),
	"one adapter attaches the item use and the placement, then the time-neutral gathering and preparing")
check(axr_main.count("actor_on_update") == frames, "HOT-8: the adapter adds no frame callback while no spent item waits")

local function set_role(role)
	MODE, SELF = "host", 0
	coop.is_map_server = function() return role == "srv_map" end
	coop.is_dedicated = function() return role == "srv_world" end
	coop.levels = { split = function() return role:find("^srv") ~= nil end }
	if role == "none" then MODE = "sp" end
	if role == "client" or role == "srv_client" then
		MODE, SELF = "client", 1
		modes.live(coop_mode, load_script)
	else
		local overrides = role == "srv_map" and {
			where = function(peer) return (peer == 1 or peer == 2 and other_here) and "here" or "away" end,
			decider = function(peer) return (peer == 1 or peer == 2 and other_here) and "this" or "other" end,
		} or nil
		modes.install(coop_mode, role, overrides)
	end
end

local function chop_and_prepare()
	local before, created = clock, #CREATED
	local _, axe = spawn("wpn_axe", actor:position(), actor:id())
	cp.gather_wood(axe)
	cp.prepare_campfire()
	if name == "none" then
		check(clock > before, "m30:2 SP keeps stock chopping and preparation time")
	else
		check(clock == before, "m30:2 " .. MODE .. " chopping and preparation skip no time")
	end
	check(#CREATED == created + 2 and axe:condition() < 1, "m30:2 the same chop produces the fire and wears the axe once")
end

set_role(name)
if name == "hostplay" then
	chop_and_prepare()

	set_role("client")
	actor._pos = vec3(0, 0, 0)
	chop_and_prepare()
	local before = #RELEASED
	local _, fire = spawn("itm_campfire", actor:position(), actor:id())
	flat = false
	SendScriptCallback("actor_on_item_use", fire)
	check(sent("mods.cf_place") == nil and #RELEASED == before and sent_count("economy.propose") == 0,
		"m30:2 refused placement spends no item and opens no skip vote")
	flat = true
	SendScriptCallback("actor_on_item_use", fire)
	tick(2100)
	local _, place = sent("mods.cf_place")
	check(place and SE[fire:id()] ~= nil, "m30:2 client placement keeps the fire item until the decider places it")
	if place then
		set_role("hostplay")
		SE[fire:id()].parent_id = remote:id()
		local created = #CREATED
		local callbacks = axr_main.count("actor_on_update")
		deliver(place, 1)
		deliver(place, 1)
		check(SE[fire:id()] == nil and #CREATED == created + 1, "m30:2 the decider places and spends the client's fire item once")
		local waiting = axr_main.count("actor_on_update")
		check(coop_mods_core.spent(fire:id()) and waiting == callbacks,
			"HOT-8: the spent item waits in the one spent set of coop_mods_core, no frame callback is added for it ("
			.. callbacks .. ", " .. waiting .. ")")
		SendScriptCallback("actor_on_update")
		check(not coop_mods_core.spent(fire:id()) and axr_main.count("actor_on_update") == waiting,
			"the decider's frame forgets the spent item once it is gone, no frame callback comes or goes for it ("
			.. waiting .. ", " .. axr_main.count("actor_on_update") .. ")")
		-- an object that takes the freed id is another item: placing it is no replay
		local _, again = spawn("itm_campfire", actor:position(), remote:id(), { id = fire:id() })
		created = #CREATED
		deliver(place, 1)
		check(SE[again:id()] == nil and #CREATED == created + 1, "m30:2 an item that reuses a spent item's id is placed")
	end
elseif name == "srv_map" then
	set_role("srv_client")
	actor._pos = vec3(0, 0, 0)
	chop_and_prepare()
elseif name == "none" then
	chop_and_prepare()
end
done("mods_cooking_overhaul " .. name)
