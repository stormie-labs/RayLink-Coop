-- Dev 57 G4-4. Real FDDA callbacks over the Lua object, transport and mode fixtures.
local modes = dofile("tests/lua/support/modes.lua")
local mode = modes.names()[1]
MODE = mode == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

local actor = make_actor(vec3(0, 0, 0))
local _, remote = spawn("coop_player_avatar", vec3(0, 0, 0), nil, { id = 500 })
local function item(section, owner, charge, id)
	local _, obj = spawn(section, vec3(0, 0, 0), owner, { cond = charge, id = id })
	obj.name = function(self) return self:section() .. tostring(self:id()) end
	return obj
end

for _, callback in ipairs({ "actor_on_item_before_pickup", "game_object_on_net_destroy", "GUI_on_show", "GUI_on_hide",
	"on_key_press", "on_key_release", "on_key_hold", "ActorMenu_on_trade_started", "ActorMenu_on_trade_closed",
	"actor_on_feeling_anomaly", "actor_on_info_callback", "actor_item_to_ruck", "actor_item_to_slot", "actor_on_item_drop" }) do
	AddScriptCallback(callback)
end

local options = {
	["pickup/enable"] = true, ["pickup/speed"] = 1.2, ["pickup/multipickup"] = false,
	["skinning/enable"] = true, ["skinning/every_part_pickup"] = false,
}
liz_fdda_redone_mcm = { get_config = function(key) return options[key] end }
INI.batteries_dead, INI.detector_simple, INI.meat, INI.hide = {}, {}, {}, {}
ini_file = function()
	return {
		section_exist = function() return false end, line_count = function() return 0 end,
		r_sec_ex = function(_, _, _, default) return default end, r_float_ex = function() return nil end,
	}
end
game.translate_string = function(key) return key end
device = function() return { width = 1024, height = 768 } end
actor.active_slot = function() return 0 end
actor.active_detector = function() return nil end
actor.item_in_slot = function() return nil end
actor.take_item = function(_, obj) SE[obj:id()].parent_id = 0 end
EDDListType = { iActorBag = 1, iActorSlot = 2 }
AC_ID = 0
object_binder = { update = function() end }
class = function(name)
	local env = getfenv(2)
	return function() env[name] = {} end
end
_ITM = { device = {} }
clsid = { wpn_knife_s = 1 }
local fx = 0
actor_effects = { play_item_fx = function() fx = fx + 1 end }
utils_obj = { play_sound = function() end }
actor_menu = { set_msg = function() end }

local actions = {}
lam2 = {
	states = { success = 1 },
	is_running = function() return #actions > 0 end,
	get_action_with_tag = function(tag)
		for _, action in ipairs(actions) do if action.tag == tag then return action end end
	end,
	get_template_action_play_animation = function() return {} end,
	get_template_action_wait_for_seconds = function() return { name = "close_wait" } end,
	add_action = function(action) actions[#actions + 1] = action end,
	log = function() end,
}

local queued = {}
local defer_give = false
ui_mutant_loot = setmetatable({ start = function() end, UIMutantLoot = {} }, { __index = _G })
function ui_mutant_loot.UIMutantLoot:Loot()
	for _, section in ipairs(self.sections) do alife_create_item(section, db.actor) end
	SendScriptCallback("GUI_on_hide", "UIMutantLoot")
end
setfenv(ui_mutant_loot.UIMutantLoot.Loot, ui_mutant_loot)
local stock_create, stock_release, stock_alife = alife_create_item, alife_release, alife
local fail_create, fail_release, creates = false, false, 0
local fail_give = nil -- a section whose create gives nothing back (an engine refusal of the give)
function alife_create_item(section, owner, props)
	if section == fail_give then return nil end
	if section == "batteries_dead" then
		if fail_create then return nil end
		creates = creates + 1
	end
	local se = stock_create(section, owner, props)
	if defer_give then
		queued[#queued + 1] = OBJ[se.id]
		OBJ[se.id] = nil
	end
	return se
end
function alife_release(obj)
	local id = type(obj.id) == "number" and obj.id or obj:id()
	if fail_release == id then return false end
	stock_release(obj)
	return true
end
function alife_process_item(_, id, props) OBJ[id]:set_condition(props.cond) end
-- The engine's create(false)/register path writes a condition into the spawn before publishing it.
utils_stpk = {
	get_item_data = function(se) return { condition = se.cond } end,
	set_item_data = function(data, se) se.cond = data.condition end,
}
function alife()
	local sim = stock_alife()
	function sim:create(section, _, _, _, parent)
		return INI[section] and { section = section, parent = parent }
	end
	function sim:register(se)
		return alife_create_item(se.section, OBJ[se.parent], { cond = se.cond })
	end
	return sim
end

local function deliver(obj)
	OBJ[obj:id()] = obj
	SendScriptCallback("actor_on_item_take", obj)
end
-- The engine's unlocalizer (engine\src\xrServerEntities\script_storage.cpp): a column-0 "local x = v" of a listed name
-- becomes "x = v" ("local x": "x = nil") before the script compiles, so x is a module field, not an upvalue.
local function unlocalize(src, names)
	local out = {}
	for line in (src .. "\n"):gmatch("([^\n]*)\n") do
		local l = line:gsub("\r$", "")
		local rest = l:match("^local[ \t]+(.*)$")
		if rest and not rest:match("^function[ \t]") then
			local body = rest:gsub("%-%-.*$", "")
			local has_value = body:find("=", 1, true) ~= nil
			for v in (body:match("^([^=]*)") or ""):gmatch("[^,]+") do
				if names[v:match("^%s*(.-)%s*$")] then
					l = rest
					if not has_value then
						local code, comment = l:match("^(.-)(%-%-.*)$")
						l = code and (code .. "= nil " .. comment) or (l .. " = nil")
					end
					break
				end
			end
		end
		out[#out + 1] = l
	end
	return table.concat(out, "\n")
end
-- The names an unlocalizer .ltx lists under [script].
local function unlocal_names(ltx, script)
	local names, inside = {}, false
	local fh = assert(io.open(ltx, "r"))
	for line in fh:lines() do
		line = line:gsub("\r$", ""):gsub(";.*$", ""):match("^%s*(.-)%s*$")
		local section = line:match("^%[(.-)%]")
		if section then
			inside = section:lower() == script
		elseif inside and line ~= "" then
			names[line] = true
		end
	end
	fh:close()
	return names
end
local function corpus(name, unlocal)
	local path = build_script("gamma", name)
	local file
	if unlocal then
		local fh = assert(io.open(path, "rb"))
		local src = fh:read("*a")
		fh:close()
		file = assert(loadstring(unlocalize(src, unlocal), "@" .. name .. ".script"))
	else
		file = assert(loadfile(path))
	end
	local env = setmetatable({}, { __index = _G })
	_G[name] = env
	setfenv(file, env)()
	return env
end
-- Regression: our gamedata\configs\unlocalizers\unlocalizer_coop_economy.ltx [item_device] has the engine turn
-- item_device's file local dev_condition into a module field. Load item_device in that shape, as the game does.
local D = corpus("item_device",
	unlocal_names(assert(our_file("configs", "unlocalizers/unlocalizer_coop_economy.ltx")), "item_device"))
assert(type(rawget(D, "dev_condition")) == "table", "the unlocalized item_device keeps dev_condition as a module field")
-- item_device's [id] = condition table (its load_state replaces it, so read it anew).
local function stored(id) return rawget(D, "dev_condition")[id] end
local P = corpus("liz_fdda_redone_item_pickup")
local S = corpus("liz_fdda_redone_mutant_skinning")

-- This item_device is FDDA's (447- FDDA Redone): G.A.M.M.A. declares the stock scripts its mods replace, so the common
-- stock joint of coop_mods_fixes stays off and the FDDA adapter attaches the same body to FDDA's version.
INI.coop_stock_replaced = {}
do
	local inside = false
	for line in io.lines("gamedata_gamma/configs/mod_system_coop_stock_gamma.ltx") do
		line = line:gsub(";.*$", "")
		local sec = line:match("^%s*%[(.-)%]")
		if sec then
			inside = sec == "coop_stock_replaced"
		elseif inside then
			local k = line:match("^%s*([%w_]+)%s*=")
			if k then INI.coop_stock_replaced[k] = true end
		end
	end
end
function ini_sys:line_exist(s, k) return INI[s] ~= nil and INI[s][k] ~= nil end
-- Beef's NVG gain, kept in the mod's locals: one of FDDA's personal records
z_beefs_nvgs = setmetatable({}, { __index = _G })
setfenv(assert(loadstring("local nvg_gain_current, gain_directionality = 2, true\n"
	.. "function gain() return nvg_gain_current, gain_directionality end\n", "@z_beefs_nvgs.script")), z_beefs_nvgs)()

-- Both the live adapter's first update and the frame handler can resolve the saved helmet once it reaches the actor.
liz_fdda_redone_headgear_animations_hotkey = setmetatable({}, { __index = _G })
setfenv(assert(loadstring([[
local lastHelmet
function set_last_helmet(item) lastHelmet = item end
function toggle_helmet() return lastHelmet end
function on_save_state() end
]], "@liz_fdda_redone_headgear_animations_hotkey.script")), liz_fdda_redone_headgear_animations_hotkey)()

start_all()
local mode_set = modes.install(coop_mode, mode)
local X = load_script("coop_mods_xchg")
X.on_game_start()
D.on_game_start()
D.dev_critical.detector_simple = 0.05
D.dev_consumption.detector_simple = {}
P.on_game_start()
P.initialize()
S.on_game_start()
S.initialize()
S.get_template_action_mutant_skin = function(obj)
	return { name = "skin", target = obj }
end
S.get_template_action_mutant_loot = function(obj)
	return { name = "part", target = obj }
end
-- FDDA's personal records are coop_mods_pdata's: its one late restore serves every adapter's record
local personal = {}
local personal_state = coop_mods_pdata.personal_state
coop_mods_pdata.personal_state = function(tag, key, ...)
	personal[#personal + 1] = tostring(tag) .. ":" .. tostring(key)
	return personal_state(tag, key, ...)
end
local updates_before = axr_main.count("actor_on_update")
if our_file("scripts", "coop_mods_fdda.script") then load_script("coop_mods_fdda").on_game_start() end
coop_mods_pdata.personal_state = personal_state
check(axr_main.count("actor_on_update") == updates_before + 1,
	mode .. ": FDDA has one frame callback with the helmet installed (" .. (axr_main.count("actor_on_update") - updates_before) .. ")")
check(table.concat(personal, ",") == "xchg_fdda:lastHelmetId,xchg_fdda:coop_misc_nvg_state",
	mode .. ": the NVG gain goes through coop_mods_pdata.personal_state under the tag xchg_fdda (" .. table.concat(personal, ",") .. ")")
do
	local updates = axr_main.count("actor_on_update")
	local is_active = coop.is_active
	coop.is_active = function() return false end
	SendScriptCallback("load_state", { coop_misc_nvg_state = { gain = 1.5, direction = true } })
	coop.is_active = is_active
	check(axr_main.count("actor_on_update") == updates, mode .. ": a save loaded before the session adds no frame callback ("
		.. (axr_main.count("actor_on_update") - updates) .. ")")
end
-- the binder's first update: the body of coop_mods_fixes, attached by this adapter to FDDA's item_device under its label
do
	local C = coop_mods_core
	local n, stock, line = 0, 0, nil
	for _, l in ipairs(C.wrapped) do
		if l == "item_device.device_binder.update" then n = n + 1 end
		if l == "item_device.device_binder.update (stock)" then stock = stock + 1 end
	end
	for _, e in ipairs(C.unattached) do
		if e.label == "item_device.device_binder.update (stock)" then line = e.message end
	end
	local info = debug.getinfo(D.device_binder.update, "S")
	check(n == 1 and stock == 0 and info and tostring(info.source):find("coop_mods_fixes.script", 1, true) ~= nil,
		mode .. ": the device restore is coop_mods_fixes' body, attached once by the FDDA adapter (" .. n .. ", " .. stock .. ", "
		.. tostring(info and info.source) .. ")")
	check(line == "stock item_device replaced in this build: joint not attached (item_device.device_binder.update (stock)/update)",
		mode .. ": the common stock joint is a neutral row (" .. tostring(line) .. ")")
end
local function tick(ms)
	NOW = NOW + (ms or 50)
	SendScriptCallback("actor_on_update")
end
SendScriptCallback("actor_on_first_update")
tick()

local function request(op, dev, battery, dev_charge, battery_charge)
	local msg = { k = "fdda_battery", o = "1:7:" .. op, d = dev:id(), b = battery and battery:id(),
		dc = dev_charge or dev:condition(), bc = battery_charge or (battery and battery:condition()) }
	if mode == "srv_map" then msg._peer = 1 end
	coop_main.on_event("mods.xchg", coop_main.encode(msg), mode == "srv_map" and 0 or 1)
end
local function answer()
	local reply, wire = sent("mods.xchg_r")
	return reply or {}, wire and wire.target
end
local function close_animation()
	for _, action in ipairs(actions) do
		if action.name == "close_wait" and action.on_exit then action:on_exit() end
	end
end
local function count_actions(name, target)
	local n = 0
	for _, action in ipairs(actions) do
		if action.name == name and (target == nil or rawequal(action.target, target)) then
			n = n + 1
		end
	end
	return n
end
local function loot(corpse, sections)
	local ui = setmetatable({ id = corpse:id(), obj = corpse, sections = sections }, { __index = ui_mutant_loot.UIMutantLoot })
	ui_mutant_loot.GUI = ui
	SendScriptCallback("GUI_on_show", "UIMutantLoot")
	ui:Loot(true)
end
local function pickup(obj)
	SendScriptCallback("actor_on_item_before_pickup", obj, {})
	return actions[#actions]
end
local function mark(id)
	local marks = coop_mods_core.find_local(P, "items_in_pickup")
	return marks and marks[id]
end
-- A skinning window that ends without its animation: the number of its lines after the first `from` and the last of them.
local function unanimated(from)
	local n, line = 0, ""
	for i = from + 1, #LOG do
		if LOG[i]:find("no animation, the window closed", 1, true) then n, line = n + 1, LOG[i] end
	end
	return n, line
end
-- The text of that line: how the window ended and the number of its parts and gives per reason.
local DEADLINE, EARLY = "at its 10 s deadline", "before its deadline"
local function lost(ended, t)
	return string.format("no animation, the window closed %s: %d part(s) without a leased id, %d leased part(s) the decider "
		.. "did not confirm, %d not in this inventory, %d with the body gone or renamed, %d destroyed, %d not made, %d cut off",
		ended, t.unleased or 0, t.unconfirmed or 0, t.missing or 0, t.no_body or 0, t.destroyed or 0, t.not_made or 0,
		t.cut_off or 0)
end

if mode == "hostplay" or mode == "srv_map" then
	local dev, batt = item("detector_simple", 500, 0.3), item("batteries_dead", 500, 0.9)
	local dev_id, batt_id = dev:id(), batt:id()
	local released = #RELEASED
	request(1, dev, batt, 0.3, 0.9)
	request(1, dev, batt, 0.3, 0.9)
	local reply, target = answer()
	check(reply.ok == true and target == 1 and creates == 1 and #RELEASED == released + 1 and SE[batt_id] == nil
		and dev:condition() == 0.9 and CREATED[#CREATED].cond == 0.3, mode .. ": swap commits once and returns the extracted charge")
	check(stored(dev_id) == nil, mode .. ": R32 setter has no exchange-side charge copy")
	D.dev_condition[dev_id] = 0.3
	D.device_binder.update({ object = dev }, 0)
	check(dev:condition() == 0.9, mode .. ": stock binder cannot restore stale charge over the engine's item state")

	local d2, b2 = item("detector_simple", 500, 0.4), item("batteries_dead", 500, 0.8)
	fail_create = true
	request(2, d2, b2)
	check(answer().why == "create" and d2:condition() == 0.4 and SE[b2:id()] and X.reserved(d2:id()) == nil,
		mode .. ": failed create rolls back without spending or draining")
	fail_create = false
	fail_release = b2:id()
	request(3, d2, b2)
	local output = CREATED[#CREATED] or {}
	check(answer().why == "release" and d2:condition() == 0.4 and SE[b2:id()] and output.id and SE[output.id] == nil,
		mode .. ": failed release restores the charge and removes the output")
	check(stored(d2:id()) == nil, mode .. ": charge rollback uses the setter only")
	fail_release = false

	local other = item("detector_simple", 0, 0.4)
	local before = creates
	coop_trust._test.reset({ default = "log" })
	request(4, other, b2)
	local trust = coop_trust.status().xchg_fdda_battery or {}
	check(answer().why == "owner" and creates == before and trust.failed == 1 and trust.refused == 0,
		mode .. ": log mode records the claim but never reserves another player's item")
	coop_trust._test.reset({ default = "refuse" })
	request(14, other, b2)
	trust = coop_trust.status().xchg_fdda_battery or {}
	check(answer().why == "owner" and creates == before and other:condition() == 0.4 and trust.refused == 1,
		mode .. ": foreign owner refused through trust")
	request(5, d2, b2, 0.2, 0.8)
	check(answer().why == "charge" and creates == before, mode .. ": stale source charge refused")
	request(6, d2, nil)
	check(answer().ok == true and math.abs(d2:condition() - 0.0001) < 0.00001 and CREATED[#CREATED].cond == 0.4,
		mode .. ": extraction commits only after creating a charged battery")
	check(X.reserved(dev_id) == nil, mode .. ": device reservation is released")
	coop_trust._test.reset({ default = "log" })
	local stale = item("detector_simple", 500, 0.6)
	request(7, stale, nil, 0.3)
	trust = coop_trust.status().xchg_fdda_battery or {}
	check(answer().ok == true and trust.failed == 1 and trust.refused == 0 and CREATED[#CREATED].cond == 0.6,
		mode .. ": log mode uses the authoritative charge when the client's observation is stale")

	if mode == "hostplay" then
		local own = item("detector_simple", 0, 0.4)
		local count = fx
		D.func_battery(own)
		check(math.abs(own:condition() - 0.0001) < 0.00001 and fx == count + 1 and X.stats.asked == 1,
			"hostplay: own extraction uses the same operation directly")
	end
elseif mode == "srv_world" then
	local dev = item("detector_simple", 500, 0.3)
	request(1, dev)
	local relayed, wire = sent("mods.xchg")
	check(relayed and relayed._peer == 1 and wire.target == mode_set.bridge and creates == 0,
		"srv_world: world server relays the request without touching the inventory")
end

if mode == "srv_map" or mode == "hostplay" then
	MODE, SELF = "client", 1
	modes.install(coop_mode, mode, {
		actor_is_player = function() return true end, leads_here = function() return false end,
		is_player_mirror = function() return true end, decides_world = function() return false end,
	})
end
if mode == "hostplay" or mode == "srv_map" then
	local d1, d2, input = item("detector_simple", 0, 0.3), item("detector_simple", 0, 0.4), item("batteries_dead", 0, 0.9)
	local sound_before, sent_before = fx, sent_count("mods.xchg")
	local function drag(device)
		SendScriptCallback("ActorMenu_on_item_drag_drop", input, device, EDDListType.iActorBag, EDDListType.iActorSlot)
	end
	drag(d1)
	drag(d2)
	local wire_request = sent("mods.xchg")
	check(sent_count("mods.xchg") == sent_before + 1 and wire_request.d == d1:id() and wire_request.b == input:id()
		and d1:condition() == 0.3 and fx == sound_before,
		mode .. ": lagged client reserves its input across different device requests")
	if wire_request then
		coop_main.on_event("mods.xchg_r", coop_main.encode({ o = wire_request.o, ok = true, ["r.charge"] = 0.9 }), 0)
	end
	check(d1:condition() == 0.3 and d2:condition() == 0.4 and fx == sound_before + 1,
		mode .. ": receipt plays the effect once without setting a mirror's charge")
	check(stored(d1:id()) == nil and stored(d2:id()) == nil,
		mode .. ": receipt does not shadow the item's condition")
	d1:set_condition(0.9) -- simulate WP6's authoritative baseline reaching the owner

	do
		local stops = 0
		lam2.abort = function() stops, actions = stops + 1, {} end
		actions = { { tag = "body_search" } }
		SendScriptCallback("coop_on_world_leaving", 2)
		check(stops == 1 and not lam2.is_running(), mode .. ": leaving the world aborts the search")
		actions = { { tag = "body_search" } }
		SendScriptCallback("game_object_on_net_destroy", actor)
		check(stops == 2 and not lam2.is_running(), mode .. ": actor destruction needs no close callback")
		actions = { { tag = "body_search" } }
		local active = coop.is_active
		coop.is_active = function() return false end
		tick()
		actions = { { tag = "body_search" } }
		tick()
		check(stops == 3 and lam2.is_running(), mode .. ": disconnect aborts once and leaves single player alone")
		coop.is_active = active
		actions = {}
		tick()
	end

	local first, second = item("meat"), item("hide")
	local a = pickup(first)
	tick(1001)
	local b = pickup(second)
	if a then a:on_skip() end
	check(a and b and not rawequal(a, b) and not mark(first:id()) and mark(second:id()),
		mode .. ": pickup cancel clears only the cancelled action's mark")
	actions = {}
	tick(1001)
	local missing = item("hide")
	local missing_action = pickup(missing)
	release_id(missing:id())
	if missing_action then missing_action:on_take() end
	check(missing_action and not mark(missing:id()), mode .. ": missing item clears the mark at the midpoint")
	actions = {}
	tick(1001)
	local old = item("meat")
	local c = pickup(old)
	SendScriptCallback("game_object_on_net_destroy", old)
	release_id(old:id())
	local replacement = item("meat", nil, nil, old:id())
	if c then c:on_take() end
	check(SE[replacement:id()].parent_id == 65535, mode .. ": recycled id does not pick up the replacement")
	actions = {}
	tick(1001)
	local claimed = item("meat")
	local claimed_action = pickup(claimed)
	SE[claimed:id()].parent_id = remote:id()
	if claimed_action then claimed_action:on_take() end
	check(SE[claimed:id()].parent_id == remote:id() and not mark(claimed:id()),
		mode .. ": pickup refuses an item another player already owns")

	local corpse = item("dead_boar")
	defer_give = true
	actions = {}
	loot(corpse, { "meat", "meat" })
	deliver(item("meat", actor:id()))
	check(count_actions("skin") == 0 and count_actions("part") == 0,
		mode .. ": skinning ignores unrelated inventory arrivals of the same section")
	close_animation()
	tick(500)
	deliver(queued[1])
	tick()
	deliver(queued[2])
	tick()
	check(count_actions("skin") == 1 and count_actions("part") == 1,
		mode .. ": delayed loot still animates once with every_part_pickup off")

	actions, queued = {}, {}
	options["skinning/every_part_pickup"] = true
	S.initialize()
	loot(corpse, { "meat", "meat" })
	close_animation()
	tick(500)
	deliver(queued[1])
	tick()
	deliver(queued[2])
	tick()
	check(count_actions("skin") == 1 and count_actions("part") == 2,
		mode .. ": every_part_pickup animates each expected part")

	actions, queued = {}, {}
	local subscriptions = axr_main.count("actor_on_item_take")
	local logged = #LOG
	loot(corpse, { "meat" })
	tick(9999)
	check(axr_main.count("actor_on_item_take") == subscriptions + 1,
		mode .. ": only the concrete give remains subscribed before timeout")
	tick(1)
	deliver(queued[1])
	tick()
	check(axr_main.count("actor_on_item_take") == subscriptions and count_actions("skin") == 0 and count_actions("part") == 0,
		mode .. ": skinning subscription ends at 10 seconds and ignores late results")
	local n, line = unanimated(logged)
	check(n == 1 and line:find(lost(DEADLINE, { missing = 1 }), 1, true),
		mode .. ": a window whose part never came here says so once at its timeout")

	actions, queued = {}, {}
	local leases = 0
	local waiting = true
	coop.lease_ids = function() return leases end
	coop.lease_waiting = function() return waiting end
	logged = #LOG
	loot(corpse, { "meat" })
	tick(200)
	check(#queued == 0, mode .. ": skinning waits for a lease to correlate the actual give")
	leases = 1
	tick()
	if queued[1] then deliver(queued[1]) end
	tick()
	check(#queued == 1 and count_actions("part") == 0,
		mode .. ": provisional leased loot is ignored until confirmed")
	waiting = false
	tick()
	check(count_actions("skin") == 1 and count_actions("part") == 1,
		mode .. ": the approved leased result animates once")
	tick(10000)
	check(unanimated(logged) == 0, mode .. ": a window that animated logs nothing at its timeout")

	actions, queued = {}, {}
	leases = 0
	logged = #LOG
	loot(corpse, { "meat" })
	tick(10000)
	if queued[1] then deliver(queued[1]) end
	check(#queued == 1 and count_actions("part") == 0 and axr_main.count("actor_on_item_take") == subscriptions,
		mode .. ": at lease timeout the original grant is issued without an ambiguous animation")
	n, line = unanimated(logged)
	check(n == 1 and line:find(lost(DEADLINE, { unleased = 1 }), 1, true),
		mode .. ": a window whose gives waited for a leased id says so once at its timeout")

	actions, queued = {}, {}
	leases, waiting = 1, true
	logged = #LOG
	loot(corpse, { "meat" })
	tick()
	if queued[1] then deliver(queued[1]) end
	tick(10000)
	n, line = unanimated(logged)
	check(count_actions("part") == 0 and n == 1 and line:find(lost(DEADLINE, { unconfirmed = 1 }), 1, true),
		mode .. ": a window whose leased part the decider never confirmed says so once at its timeout")
	waiting = false

	-- A window that ends before its deadline without the animation says why once, as at the deadline. `ended()` gives the
	-- window time to say more (its deadline included) and returns its lines.
	local function ended(from)
		tick(10000)
		return unanimated(from)
	end
	local function window(corpse_obj, sections)
		actions, queued = {}, {}
		logged = #LOG
		loot(corpse_obj, sections)
	end

	local renamed = item("dead_boar")
	window(renamed, { "meat" })
	renamed.name = function() return "dead_boar_other" end
	if queued[1] then deliver(queued[1]) end
	tick()
	n, line = ended(logged)
	check(#queued == 1 and count_actions("part") == 0 and n == 1 and line:find(lost(EARLY, { no_body = 1 }), 1, true),
		mode .. ": a part that comes while the body has another name says so once")

	local gone = item("dead_boar")
	window(gone, { "meat" })
	OBJ[gone:id()] = nil
	if queued[1] then deliver(queued[1]) end
	tick()
	n, line = ended(logged)
	check(#queued == 1 and count_actions("part") == 0 and n == 1 and line:find(lost(EARLY, { no_body = 1 }), 1, true),
		mode .. ": a part that comes when the body is no longer here says so once")

	local burnt = item("dead_boar")
	window(burnt, { "meat" })
	SendScriptCallback("game_object_on_net_destroy", burnt)
	if queued[1] then deliver(queued[1]) end
	tick()
	n, line = ended(logged)
	check(#queued == 1 and count_actions("part") == 0 and n == 1 and line:find(lost(EARLY, { no_body = 1 }), 1, true),
		mode .. ": a part that comes after the body was destroyed says so once")

	window(corpse, { "meat" })
	if queued[1] then SendScriptCallback("game_object_on_net_destroy", queued[1]) end
	tick()
	n, line = ended(logged)
	check(#queued == 1 and count_actions("part") == 0 and n == 1 and line:find(lost(EARLY, { destroyed = 1 }), 1, true),
		mode .. ": a part destroyed before it came says so once")

	fail_give = "meat"
	window(corpse, { "meat", "hide" })
	fail_give = nil
	if queued[1] then deliver(queued[1]) end
	tick()
	n, line = ended(logged)
	check(#queued == 1 and count_actions("part") == 1 and n == 0,
		mode .. ": a window that animated says nothing of a give that was not made")

	fail_give = "meat"
	window(corpse, { "meat" })
	fail_give = nil
	n, line = ended(logged)
	check(#queued == 0 and n == 1 and line:find(lost(EARLY, { not_made = 1 }), 1, true),
		mode .. ": a give whose create gave nothing back says so once")

	leases = 0
	fail_give = "meat"
	window(corpse, { "meat" })
	leases = 1
	tick()
	fail_give = nil
	n, line = ended(logged)
	check(#queued == 0 and n == 1 and line:find(lost(EARLY, { not_made = 1 }), 1, true),
		mode .. ": a give that waited for a leased id and whose create gave nothing back says so once")

	local world = 1
	coop.world_epoch = function() return world end
	window(corpse, { "meat" })
	world = 2
	tick()
	coop.world_epoch = nil
	n, line = ended(logged)
	check(#queued == 1 and count_actions("part") == 0 and n == 1 and line:find(lost(EARLY, { cut_off = 1 }), 1, true),
		mode .. ": a window dropped when the world changed says so once")

	window(corpse, {})
	check(ended(logged) == 0, mode .. ": a window that gave nothing has nothing to say")
elseif mode == "none" then
	local dev, batt = item("detector_simple", 0, 0.3), item("batteries_dead", 0, 0.9)
	SendScriptCallback("ActorMenu_on_item_drag_drop", batt, dev, EDDListType.iActorBag, EDDListType.iActorSlot)
	check(dev:condition() == 0.9 and creates == 1 and fx == 1 and X.stats.asked == 0, "single player uses original drag/drop")
	local picked = item("meat")
	local a = pickup(picked)
	if a then a:on_take() end
	check(a and SE[picked:id()].parent_id == 0, "single player uses original pickup action")
	actions = {}
	loot(item("dead_boar"), { "meat" })
	check(count_actions("close_wait") == 1, "single player uses original skinning subscription timer")
end

if mode == "srv_map" then
	local function server_skinning(label, leased_id, lease_at_click)
		local creates_on_map = {}
		local lease = lease_at_click and leased_id or nil
		local pending = true
		local part
		coop.lease_ids = function() return lease and 1 or 0 end
		coop.lease_waiting = function(id) return pending and id == leased_id end
		-- The creator captures the engine give and the map server's confirmation arrives separately.
		local function map_create(section, owner)
			local id = lease
			lease = nil
			local se, obj = spawn(section, owner:position(), owner:id(), { id = id })
			creates_on_map[#creates_on_map + 1] = se
			OBJ[se.id] = nil
			if id then
				part = obj
				return se
			end
		end
		local function create_part(section, owner)
			return map_create(section, owner)
		end
		ui_mutant_loot.alife_create_item = create_part

		actions = {}
		local body = item("dead_boar")
		loot(body, { "meat" })
		check(ui_mutant_loot.GUI.id == body:id() and rawget(ui_mutant_loot, "alife_create_item") == create_part,
			label .. " restores the module creator for the matching loot window")
		if not lease_at_click then
			tick()
			check(#creates_on_map == 0, label .. " waits for a lease before creating a part")
			lease = leased_id
			tick()
		end
		local made = creates_on_map[1]
		check(#creates_on_map == 1 and made.id == leased_id and made._sec == "meat" and made.parent_id == actor:id(),
			label .. " creates one part on the map server under the leased ID")

		deliver(item("meat", actor:id()))
		tick()
		check(count_actions("skin") == 0, label .. " ignores an unrelated item of the same section")
		if part then
			deliver(part)
		end
		tick()
		check(count_actions("skin") == 0, label .. " waits for confirmation of the provisional part")
		pending = false
		tick()
		if part then
			deliver(part)
		end
		tick()
		check(#creates_on_map == 1 and count_actions("skin") == 1 and count_actions("skin", body) == 1,
			label .. " queues exactly one mutant_skin for the matching corpse after confirmation")
	end

	server_skinning("Server with a lease at click", 6000, true)
	server_skinning("Server with a lease after click", 6001, false)
	ui_mutant_loot.alife_create_item = nil
end

done("mods_fdda@" .. mode)
