-- Dev 57 G15-4: 159- Extra level transitions - Demonized through its adapter (coop_mods_extra_level_transitions), at the
-- public entry points of the scripts G.A.M.M.A. runs. Per answer set: the gate and the cross-map transition, the dialog
-- on the player's machine, the decider's checks; the adapter attaches with its labels at its own start, and stays quiet
-- when the mod is absent.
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

local level_name, clock, weather, fades, changes = "l01_escape", 0, 0, 0, 0
local takes_time, party, deny, broken = false, true, false, false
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

local _, gate = spawn("test_extra_transition", vec3(0, 0, 0))
local _, cross = spawn("test_extra_transition_cross", vec3(0, 0, 0))
game_graph = function() return { vertex = function(_, id)
	return { level_id = function() return id == 42 and 2 or 1 end }
end } end
local sim = alife()
function sim:actor() return SE[0] end
function sim:create(...) return alife_create(...) end
function alife() return sim end
function get_story_se_item(sec) return sec == gate:section() and SE[gate:id()] or SE[cross:id()] end
function TeleportObject() end
utils_obj = { play_sound = function() end }
utils_stpk = { get_anom_zone_data = function() return { shapes = {} } end, set_anom_zone_data = function() end }
lc_extra_transitions_mcm = { op = { gr = { { id = "enable_time_advance", def = true } } } }

local lc = load_mod("lc_extra_transitions")
lc.lc_pool[gate:section()] = { to_pos = "100,0,0", to_gvid = "8", pos = "0,0,0", gvid = "8", spot = "gate",
	precondition = "gate", on_teleport = "effect" }
lc.lc_pool[cross:section()] = { to_pos = "200,0,0", to_gvid = "42", pos = "0,0,0", gvid = "8", spot = "gate",
	on_teleport = "effect" }
local tips = {}
local stock_translate = game.translate_string
game.translate_string = function(id)
	if id == "st_coop_core_go_host_only" then return "Localized group move refusal" end
	return stock_translate(id)
end
news_manager.send_tip = function(_, text) tips[#tips + 1] = text end
local shown, latest_dialog
Frect = function() return { set = function(self) return self end } end
strformat = string.format
ui_events = {}
function super() end
CUIScriptWnd = { SetWndRect = function() end, SetAutoDelete = function() end, Register = function() end, AddCallback = function() end }
function class(key)
	local env = getfenv(2)
	return function(base)
		local cls = setmetatable({}, { __index = base, __call = function(def)
			local obj = setmetatable({}, { __index = def })
			obj:__init()
			latest_dialog = obj
			return obj
		end })
		env[key] = cls
	end
end
function CUIMessageBoxEx()
	return { InitMessageBox = function() end, SetText = function() end,
		ShowDialog = function() shown = level.object_by_id(latest_dialog.obj_id) end }
end
load_mod("lc_extra_transitions_ui")

-- Use the real router's rule for the callback source. The stock client timer is dropped.
local create_event = CreateTimeEvent
function CreateTimeEvent(ev, act, sec, f, ...)
	local domain = coop.route.of("time_event", f)
	if coop.route.runs(domain) then return create_event(ev, act, sec, f, ...) end
end
local function finish_change()
	changes = changes + 1
	return true
end
function ChangeLevel(pos, vid, gid, dir, anim)
	if anim then return CreateTimeEvent(0, "delay_travel", 3, finish_change) end
	return finish_change()
end
local function tick(ms)
	run_time_events(ms)
	SendScriptCallback("actor_on_update")
end

-- is_actor_inside_lc is the member the build's xr_conditions carries for the mod (the mod's script puts it in here)
local LABELS = { "lc_extra_transitions.teleport_actor", "lc_extra_transitions.handle_nearby_actor",
	"lc_extra_transitions.is_actor_inside_lc", "lc_extra_transitions.actor_on_first_update",
	"lc_extra_transitions.delete_level_transitions" }
local function wrapped_labels()
	local out = {}
	for _, label in ipairs(coop_mods_core.wrapped) do
		if label:find("^lc_extra_transitions") then out[#out + 1] = label end
	end
	return table.concat(out, ",")
end

lc.on_game_start()
-- The adapter starts once, after every other script: whatever start_all lists, it is not in that list here, so the
-- check below sees the others alone and the adapter's own start is the only one.
local ADAPTER = "coop_mods_extra_level_transitions"
for i = #MODS_FILES, 1, -1 do
	if MODS_FILES[i] == ADAPTER then table.remove(MODS_FILES, i) end
end
start_all()
coop_economy_group.on_game_start()
coop_economy_travel.on_game_start()
load_script("coop_hostplay_travel").on_game_start()
check(wrapped_labels() == "", "no other script attaches to the transitions before their adapter starts")
-- a neighbour that named the adapter loaded it on its first use (one instance, as in the game): that one is started
local adapter = rawget(_G, ADAPTER) or (our_file("scripts", ADAPTER .. ".script") and load_script(ADAPTER))
if adapter then adapter.on_game_start() end
check(wrapped_labels() == table.concat(LABELS, ","),
	"the adapter attaches at its own start with the labels and in the order the transitions had")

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

local request, result, prompt = "mods.g15_lc_req", "mods.g15_lc_result", "mods.g15_lc_prompt"
local function event(verb, data, from)
	deliver({ name = verb, payload = coop_main.encode(data) }, from)
end
local function move_phase()
	tick(3100)
end
local function answer_latest(authority_role)
	local _, req = sent(request)
	if not req then return end
	set_role(authority_role)
	if authority_role == "srv_map" then
		local data = coop_main.decode(req.payload)
		data._peer = 1
		event(request, data, 0)
	else
		deliver(req, 1)
	end
	local _, answer = sent(result)
	set_role(authority_role == "srv_map" and "srv_client" or "client")
	if answer then deliver(answer, 0) end
end

set_role(name)
if name == "hostplay" then
	lc.teleport_actor(actor, gate)
	move_phase()
	check(actor._pos.x == 100, "m31:4 Co-op host moves to the extra transition destination")
	check(sent_count("economy.tp") == 1, "m31:4 the group receives the travel offer")
	local _, group_offer = sent("economy.tp")
	if group_offer then
		set_role("client")
		actor._pos = vec3(0, 0, 0)
		local accept
		ui_dyn_msg_box = { msg_box_ui = function(_, _, _, yes)
			accept = yes
			return {}
		end }
		deliver(group_offer, 0)
		check(accept and actor._pos.x == 0, "m31:4 a group offer waits for the other player's choice")
		if accept then accept() end
		check(math.abs(actor._pos.x - 100) <= 0.5, "m31:4 accepting the offer moves the other player")
		set_role("hostplay")
	end
	check(clock == 0 and weather == 0 and not surge.time_forwarded and not psi.time_forwarded,
		"m31:4 disabled travel time skips the whole clock, surge, psi and weather block")
	actor._pos = vec3(0, 0, 0)
	takes_time = true
	lc.teleport_actor(actor, gate)
	move_phase()
	check(clock > 0 and weather == 1 and surge.time_forwarded and psi.time_forwarded,
		"m31:4 enabled group travel applies clock and managers once")
	actor._pos = vec3(0, 0, 0)
	party = false
	local before_clock = clock
	lc.teleport_actor(actor, gate)
	move_phase()
	check(actor._pos.x == 100 and sent_count("economy.tp") == 2 and clock == before_clock and weather == 1,
		"m31:4 solo travel leaves the other players and the clock alone")
	party = true

	set_role("client")
	actor._pos = vec3(0, 0, 0)
	takes_time = false
	deny = true
	lc.teleport_actor(actor, gate)
	answer_latest("hostplay")
	move_phase()
	check(actor._pos.x == 0, "m31:5 a refusal never moves the client")
	deny = false
	lc.teleport_actor(actor, gate)
	answer_latest("hostplay")
	move_phase()
	check(actor._pos.x == 100 and remote._pos.x == 1, "m31:5 refusal releases the lock and the owner moves on retry")
	actor._pos = vec3(0, 0, 0)
	lc.teleport_actor(actor, gate)
	NOW = NOW + 11000
	answer_latest("hostplay")
	move_phase()
	check(actor._pos.x == 0, "m31:5 an approval after the wait expired cannot move the owner")

	local requests, effects, before_fades, before_tips = sent_count(request), remote.applied, fades, #tips
	lc.teleport_actor(actor, cross)
	check(sent_count(request) == requests, "#444 cross-map refusal happens before an authorization request")
	check(#tips == before_tips + 1 and tips[#tips] == "Localized group move refusal",
		"#444 the client sees the translated host-only tip")
	if sent_count(request) > requests then answer_latest("hostplay") end
	move_phase()
	check(changes == 0 and remote.applied == effects and fades == before_fades,
		"#444 the cross-map refusal prevents movement, transition effects and fade")

	set_role("hostplay")
	local before_changes, host_tips = changes, #tips
	lc.teleport_actor(actor, cross)
	move_phase()
	check(changes == before_changes + 1 and #tips == host_tips, "#444 the host can still use the cross-map extra transition")

	-- A plain cross-map gate needs just the group board. Its logic polls while the actor
	-- stays inside, even after a cancellation. A fresh approach can offer the trip again.
	local cfg = lc.lc_pool[cross:section()]
	local effect, old_takes_time = cfg.on_teleport, takes_time
	cfg.on_teleport, takes_time = nil, false
	actor._pos, shown = vec3(0, 0, 0), nil
	local before, before_fades, before_clock = changes, fades, clock
	local life_of = coop.life_of
	coop.life_of = function() return "wounded" end
	lc.handle_nearby_actor(actor, cross)
	check(changes == before and not shown, "a downed player cannot start a trip or occupy the gate")
	coop.life_of = life_of
	lc.handle_nearby_actor(actor, cross)
	check(not shown and changes == before + 1, "the only question at a plain map gate is the group board")
	tick(5100)
	lc.handle_nearby_actor(actor, cross)
	check(changes == before + 1 and not shown, "staying inside does not repeat a cancelled offer")
	check(clock == before_clock and fades == before_fades, "no fade or time cost before agreement")
	actor._pos = vec3(50, 0, 0)
	tick(300)
	actor._pos = vec3(0, 0, 0)
	lc.handle_nearby_actor(actor, cross)
	check(not shown and changes == before + 2, "leaving and coming back permits one new offer")
	actor._pos = vec3(50, 0, 0)
	tick(300)
	cfg.on_teleport, takes_time = effect, old_takes_time

	-- A gate with a scripted consequence still asks before applying the effect.
	actor._pos, shown = vec3(0, 0, 0), nil
	local prompts, tips_before = sent_count(prompt), #tips
	lc.handle_nearby_actor(actor, cross)
	check(shown == cross and #tips == tips_before, "G073 a host confirms a scripted effect before its execution")
	local _, client_prompt = sent(prompt)
	check(sent_count(prompt) == prompts + 1 and client_prompt and client_prompt.target == 1,
		"G073 the client next to it is prompted on his own machine")
	set_role("client")
	shown, tips_before = nil, #tips
	if client_prompt then deliver(client_prompt, 0) end
	check(shown == nil and #tips == tips_before + 1 and tips[#tips] == "Localized group move refusal",
		"G073 the co-op client gets the host-only tip instead of the cross-map dialog")
	set_role("hostplay")
	lc.handle_nearby_actor(actor, gate)
	local _, gate_prompt = sent(prompt)
	set_role("client")
	shown, tips_before = nil, #tips
	if gate_prompt then deliver(gate_prompt, 0) end
	check(shown == gate and #tips == tips_before, "G073 the co-op client still gets the same-map transition's dialog")
	set_role("hostplay")
elseif name == "srv_map" then
	actor._pos = vec3(50, 0, 0)
	check(xr_conditions.is_actor_inside_lc(actor, gate), "m31:5 transition detects the player next to it on a map server")
	lc.handle_nearby_actor(actor, gate)
	local _, offer = sent(prompt)
	check(offer and offer.target == 1 and shown == nil, "m31:5 map server addresses the dialog to the player, not its ghost")
	set_role("srv_client")
	actor._pos = vec3(0, 0, 0)
	if offer then deliver(offer, 0) end
	check(shown == gate, "m31:5 the server player's machine shows its own transition dialog")
	takes_time = true
	deny = true
	if latest_dialog then latest_dialog:OnMsgOk() else lc.teleport_actor(actor, gate) end
	answer_latest("srv_map")
	move_phase()
	check(actor._pos.x == 0 and remote.applied == nil, "m31:5 map server refusal applies neither the move nor the condition effect")

	deny, broken = false, true
	lc.teleport_actor(actor, gate)
	answer_latest("srv_map")
	local ok = pcall(move_phase)
	check(ok and actor._pos.x == 0, "m31:5 owner movement errors are contained")
	broken = false
	lc.teleport_actor(actor, gate)
	answer_latest("srv_map")
	move_phase()
	check(actor._pos.x == 100 and remote._pos.x == 1, "m31:5 server client retries after a movement error and moves its own actor")
	check(clock == 0 and weather == 0 and sent_count("economy.tp") == 0 and other._pos.x == 50,
		"m31:4 server travel never applies shared clock or offers")

	actor._pos = vec3(0, 0, 0)
	local before_effects = remote.applied
	lc.teleport_actor(actor, cross)
	answer_latest("srv_map")
	move_phase()
	check(changes == 1 and remote.applied == before_effects + 1 and #tips == 0,
		"m31:5 the server player's cross-map trip keeps its effects and issues the move after the same delay")
	-- G073: a Server player travels between maps himself, so his machine still asks before the cross-map trip.
	set_role("srv_map")
	local prompts = sent_count(prompt)
	lc.handle_nearby_actor(actor, cross)
	local _, cross_offer = sent(prompt)
	set_role("srv_client")
	actor._pos, shown = vec3(0, 0, 0), nil
	local tips_before = #tips
	if sent_count(prompt) > prompts and cross_offer then deliver(cross_offer, 0) end
	check(shown == cross and #tips == tips_before, "G073 a Server client still gets the cross-map transition's dialog")
	set_role("srv_map")
	other_here = false
	local before_effect = remote.applied
	local t = { i = gate:id(), t = 12, _peer = 2 }
	event(request, t, 0)
	local verdict, reply = sent(result)
	check(verdict and verdict.ok == false and reply.target == 2 and remote.applied == before_effect,
		"m31:5 requests from a player of another map cannot affect this map")
	local before_created = #CREATED
	get_story_se_item = function() return nil end
	SendScriptCallback("actor_on_first_update")
	check(#CREATED == before_created, "m31:5 map servers do not create copies of the world transitions")
elseif name == "srv_world" then
	event(request, { i = gate:id(), t = 11 }, 1)
	local t, out = sent(request)
	check(out and out.target == 0x101 and t._peer == 1 and not sent(result),
		"m31:5 world server forwards the transport sender and leaves object decisions to the map")
	check(clock == 0 and actor._pos.x == 0 and remote.applied == nil, "world server touches neither clock nor player's map")
	local before_created = #CREATED
	get_story_se_item = function() return nil end
	SendScriptCallback("actor_on_first_update")
	check(#CREATED == before_created + 2, "m31:5 the world authority creates the configured transitions")
else
	lc.teleport_actor(actor, gate)
	move_phase()
	check(actor._pos.x == 100 and clock > 0 and weather == 1, "m31:4 SP retains stock travel time, weather and movement")
	check(not sent(request) and not sent("economy.tp"), "SP sends no co-op events")
end
-- The mod absent: a fresh copy of the adapter starts and says nothing.
local said = #LOG
lc_extra_transitions, lc_extra_transitions_ui = nil, nil
local before_wrapped = #coop_mods_core.wrapped
load_script("coop_mods_extra_level_transitions").on_game_start()
local loud = 0
for i = said + 1, #LOG do
	if LOG[i]:find("lc_extra_transitions", 1, true) and LOG[i]:find("! ", 1, true) then loud = loud + 1 end
end
check(loud == 0 and #coop_mods_core.wrapped == before_wrapped, "the mod absent: the adapter attaches nothing and stays quiet")
done("mods_extra_level_transitions " .. name)
