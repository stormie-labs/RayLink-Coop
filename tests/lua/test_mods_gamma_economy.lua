-- G.A.M.M.A. Economy has one adapter (coop_mods_gamma_economy): Nimble's clear, the RF bonus count, the RF Receiver
-- Hidden Packages, the packages' presence report and the companions' ammo rule all attach from it, and no common file
-- names the mod's scripts. Nimble's clear runs where the player's map is led (Co-op: the host; Server: the map server),
-- for an opener the trust check passes; a player's machine releases nothing. The deeper RF and Nimble flows stay covered by
-- test_credit_misc.lua, the personal count by test_mods_pdata_gamma.lua.
local modes = dofile("tests/lua/support/modes.lua")
local set = modes.names()[1]
MODE = set == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")
if set == "srv_world" then coop.is_dedicated = function() return true end end
if set == "srv_map" then coop.is_map_server = function() return true end end
make_actor(vec3(0, 0, 0))
modes.install(load_script("coop_mode"), set)
load_script("coop_main").on_game_start()
local C = load_script("coop_mods_core")
C.on_game_start()
load_script("coop_trust")
load_script("coop_mods_pdata").on_game_start()

local released = {}
local real_release = alife_release_id
function alife_release_id(id) released[id] = true return real_release(id) end
local stock_clear = 0
nimbleclearinventory = { npc_whitelist = { nimble = true }, release_itms = function() stock_clear = stock_clear + 1 end }
tb_rf_receiver_packages = { tb_bonus_items = 0, tb_relations = {}, tb_package_queue = {},
	tb_radio_thing = function() end, failsafepackagespawn = function() end, spawn_some_badguys = function() end,
	checkrelationchange = function() end, remindaboutpackage = function() end, actor_on_item_take = function() end,
	actor_on_update = function() end }
item_radio = { RF_targets = {}, RF_stashes = {}, add_target = function() end, clear_target = function() end }
local unload = function() return "stock" end
grok_companions_no_ammo = {}
local rf_update = tb_rf_receiver_packages.actor_on_update

local function missing_ammo_point()
	local missing = 0
	for _, point in ipairs(C.unattached) do
		if point.label == "compui.unload_ammo" and point.key == "unload_ammo" and point.mod == "grok_companions_no_ammo"
			and point.message and point.message:find("no function unload_ammo", 1, true) then
			missing = missing + 1
		end
	end
	return missing
end

local E = load_script("coop_mods_gamma_economy")
E.on_game_start()
check(missing_ammo_point() == 1, set .. ": the missing ammo hook is reported at startup")
grok_companions_no_ammo.unload_ammo = unload
SendScriptCallback("actor_on_first_update")

local function wrapped(label)
	for _, l in ipairs(C.wrapped) do if l == label then return true end end
	return false
end
local active = set ~= "none"
if active then
	for _, label in ipairs({ "g96.nimble.release_itms", "tb_rf_receiver_packages.tb_radio_thing",
		"tb_rf_receiver_packages.failsafepackagespawn", "tb_rf_receiver_packages.spawn_some_badguys",
		"g96.rf.checkrelationchange", "tb_rf_receiver_packages.remindaboutpackage" }) do
		check(wrapped(label), set .. ": the Economy adapter attaches " .. label)
	end
	-- arrive with the lead's stitches (U1: the packages' presence report; U4: the companions' ammo rule)
	check(wrapped("presence_gamma.rf_update") and tb_rf_receiver_packages.actor_on_update ~= rf_update,
		set .. ": the packages' presence report attaches from the Economy adapter")
	check(grok_companions_no_ammo.unload_ammo ~= unload, set .. ": the companions' ammo rule attaches from the Economy adapter")
end
check(C.upvalue(coop_mods_pdata.on_loaded, "loaded") ~= nil, set .. ": pdata has its post-load stage")

-- no common file names the mod's scripts any more
for _, name in ipairs({ "coop_credit_misc", "coop_mods_radio" }) do
	local path = our_file("scripts", name .. ".script")
	local fh = path and io.open(path, "r")
	local text = fh and fh:read("*a") or ""
	if fh then fh:close() end
	check(path ~= nil and not text:find("nimbleclearinventory", 1, true) and not text:find("tb_rf_receiver_packages", 1, true)
		and not text:find("grok_companions_no_ammo", 1, true), set .. ": " .. name .. " names no G.A.M.M.A. Economy script")
end

-- Nimble's clear on an opened corpse
local _, opener = spawn("coop_player_avatar", vec3(1, 0, 0), nil, { id = 500 })
coop.avatar_of = function(peer) return peer == 1 and 500 or nil end
coop.object_by_peer = function(peer) return peer == 1 and opener or nil end
local _, corpse = spawn("nimble", vec3(2, 0, 0), nil, { id = 920, kind = "stalker" })
corpse._alive = false
corpse.iterate_ruck = corpse.iterate_inventory
spawn("loot", vec3(2, 0, 0), corpse:id(), { id = 921 })
SendScriptCallback("coop_on_container_opened", 1, corpse:id())
local leads = coop_mode.leads_here()
local here = coop_mode.seat_plays(1) and coop_mode.where(1) == "here" and coop_mode.decider(1) == "this"
if active and leads and here then
	check(released[921] == true, set .. ": the map's leader clears the listed corpse its player opened")
else
	check(released[921] == nil, set .. ": nothing is released where the map is not led here (or for an opener away)")
end
nimbleclearinventory.release_itms()
check(stock_clear == (active and 0 or 1), set .. ": the stock clear runs only outside a session")

-- RF Receiver Hidden Packages: the world owner takes the package's map fact (g85_rf_near) only from a map server the mode
-- layer registered (coop_mode.from_level, LAYER-4), whatever its peer number: in Server the bridge of the package's map,
-- in Co-op none (the host leads the map himself).
if set == "hostplay" or set == "srv_world" then
	local tb = tb_rf_receiver_packages
	local pack = spawn("quest_tb_package_1", vec3(0, 0, 0), nil, { id = 70 })
	pack.name = function() return "quest_tb_package_10070" end
	tb.tb_target_item, tb.tb_package_active, tb.tb_package_in_level, tb.tb_badguy_spawned = 70, true, "l01_escape", false
	local players = coop.players
	coop.players = function() return { { id = 0, avatar_id = 0, is_self = true }, { id = 1, avatar_id = 500, level = 1 } } end
	local function orders(from)
		local before = sent_count("mods.g85_rf_ambush")
		coop_main.on_event("mods.g85_rf_near", coop_main.encode({ p = 70, c = 500, n = pack:name() }), from)
		return sent_count("mods.g85_rf_ambush") - before
	end
	check(orders(0x103) == 0, set .. ": a reserved seat that is no registered map server reports no RF package")
	if set == "srv_world" then
		check(orders(0x101) == 1, "srv_world: the registered map server of the package's map reports it, the world answers")
	else
		check(orders(0x101) == 0, "hostplay: no map server reports an RF package in Co-op")
	end
	coop.players = players
end

-- The companions' ammo rule: on a player's machine opening a companion's inventory asks the decider of his map
-- (coop_npc_companions_ui.request_no_ammo); the Co-op host and a map server clear it themselves (test_companions_ui).
if active then
	local _, comp = spawn("companion", vec3(1, 0, 0), nil, { id = 101, kind = "stalker" })
	comp.has_info = function(_, k) return k == "npcx_is_companion" end
	ui_inventory = { GUI = { GetPartner = function() return comp end } }
	MODE, SELF = "client", 1
	modes.install(coop_mode, set, {
		actor_is_player = function() return true end,
		is_player_mirror = function() return true end,
		leads_here = function() return false end,
	})
	local before = sent_count("mods.compui_no_ammo")
	grok_companions_no_ammo.unload_ammo("UIInventory")
	local req, packet = sent("mods.compui_no_ammo")
	check(sent_count("mods.compui_no_ammo") == before + 1 and req and req.i == C.hid(101) and packet.target == 0,
		set .. ": a player's machine asks the decider of his map to empty his companion's guns")
	grok_companions_no_ammo.unload_ammo("other")
	check(sent_count("mods.compui_no_ammo") == before + 1, set .. ": another window asks nothing")
end

grok_companions_no_ammo.unload_ammo = nil
SendScriptCallback("actor_on_first_update")
SendScriptCallback("actor_on_first_update")
check(missing_ammo_point() == 1, set .. ": a missing ammo hook reports its script and point once")

done("gamma economy " .. set)
