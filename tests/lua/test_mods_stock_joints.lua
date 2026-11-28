-- Anomaly Coop Lua test: the stock joints a build of mods replaces (coop_mods_fixes attach_true_isg, attach_squad_enemy,
-- attach_isg_check with isg_check, attach_device_restore). One body each: coop_mods_fixes attaches it to the stock version
-- under the label "<label> (stock)"; where the build replaces the script (its [coop_stock_replaced] declaration), that point
-- is a neutral status row and the build's adapter of the mod that provides the script attaches the same body to the build's
-- version under the plain label (G.A.M.M.A.: Darkasleif's Stop Selling Documents gives dialogs, G.A.M.M.A. Quests Rebalance
-- gives dialogs_lostzone; FDDA's item_device is tested in test_mods_fdda).
-- The scripts are the variant's own (script_sets.lua game_script): @anomaly the stock dialogs, dialogs_lostzone and
-- item_device, @gamma the build's. Every answer set runs: the process that decides the world answers for the players; a
-- co-op client and a map server keep the stock answer.
local modes = dofile("tests/lua/support/modes.lua")
local SET = modes.names()[1]
MODE = SET == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")
local unlocalize = dofile("tests/lua/support/unlocalize.lua")
local VARIANT = script_variant()

-- The variant's declaration of the stock scripts it replaces; a plain install declares none.
local REPLACED = nil
if VARIANT ~= "anomaly" then
	REPLACED = {}
	local inside = false
	for line in io.lines("gamedata_" .. VARIANT .. "/configs/mod_system_coop_stock_" .. VARIANT .. ".ltx") do
		line = line:gsub(";.*$", "")
		local sec = line:match("^%s*%[(.-)%]")
		if sec then
			inside = sec == "coop_stock_replaced"
		elseif inside then
			local k = line:match("^%s*([%w_]+)%s*=")
			if k then REPLACED[k] = true end
		end
	end
end
INI.coop_stock_replaced = REPLACED
function ini_sys:line_exist(s, k) return INI[s] ~= nil and INI[s][k] ~= nil end

-- the world: the host's actor of the stalkers, a player of the ISG (peer 1) and one of the army (peer 2)
local host = make_actor(vec3(0, 0, 0))
local _, isg = spawn("coop_player_avatar", vec3(5, 0, 0), nil, { id = 500 })
local _, army = spawn("coop_player_avatar", vec3(6, 0, 0), nil, { id = 600 })
local COMMUNITY = { [0] = "actor_stalker", [500] = "actor_isg", [600] = "actor_army" }
local GO = getmetatable(host)
function GO:character_community() return COMMUNITY[self:id()] or "stalker" end
character_community = function(obj) return obj:character_community() end
local seats = { { id = 1, avatar_id = 500 }, { id = 2, avatar_id = 600 } }
if SET == "hostplay" then table.insert(seats, 1, { id = 0, avatar_id = 0, is_self = true }) end
coop.players = function() return SET == "none" and {} or seats end
coop.self_id = function() return SET == "srv_map" and 257 or 0 end

-- the stock answers the scripts read
local INFO = {}
function has_alife_info(i) return INFO[i] == true end
function give_info(i) INFO[i] = true end
function disable_info(i) INFO[i] = nil end
get_actor_true_community = function() return "stalker" end
printdbg = function() end
local squads, enemies = {}, {}
function get_story_squad(sid) return squads[sid] end
xr_effects = {}
class = function(name)
	local env = getfenv(2)
	return function() env[name] = {} end
end
object_binder = { update = function() end }
device = function() return { width = 1024, height = 768 } end
_ITM = { device = {} }
clsid = { wpn_knife_s = 1 }
ini_file = function()
	return { section_exist = function() return false end, line_count = function() return 0 end,
		r_sec_ex = function(_, _, _, default) return default end, r_float_ex = function() return nil end }
end

-- A script as the variant runs it, compiled the engine's way (unlocalizers: ours of the common set, the build's).
local UNLOCAL = {}
for line in io.lines("gamedata/configs/unlocalizers/unlocalizer_coop_economy.ltx") do
	line = line:gsub(";.*$", ""):match("^%s*(.-)%s*$")
	local sec = line:match("^%[(.-)%]")
	if sec then UNLOCAL.at = sec:lower() elseif line ~= "" and UNLOCAL.at then
		UNLOCAL[UNLOCAL.at] = UNLOCAL[UNLOCAL.at] or {}
		UNLOCAL[UNLOCAL.at][line] = true
	end
end
UNLOCAL.at = nil
local function game(name)
	local path = game_script(name)
	local names = {}
	for k in pairs(UNLOCAL[name] or {}) do names[k] = true end
	if VARIANT ~= "anomaly" then
		for k in pairs(unlocalize.listed(VARIANT)[name] or {}) do names[k] = true end
	end
	local fh = assert(io.open(path, "rb"))
	local src = unlocalize.source(fh:read("*a"), names)
	fh:close()
	local header = 'local this = {} ' .. name .. ' = this setmetatable(this, {__index = _G}) setfenv(1, this) '
	local f = assert(loadstring(header .. src, "@" .. path))
	setfenv(f, _G)
	f()
	return rawget(_G, name)
end
local DLG = game("dialogs")
local DL = game("dialogs_lostzone")
local DEV = game("item_device")
local STOCK_ISG = DLG.actor_true_isg
local STOCK_ENEMY = xr_effects.lttz_set_squad_enemy_to_actor
local STOCK_UPDATE = DEV.device_binder.update
check(type(STOCK_ISG) == "function" and type(STOCK_ENEMY) == "function" and type(STOCK_UPDATE) == "function"
	and type(coop_mods_core) == "table", VARIANT .. ": the variant's dialogs, dialogs_lostzone and item_device load")

local BUILD = VARIANT ~= "anomaly" and { "coop_mods_gamma_quests_rebalance", "coop_mods_stop_selling_documents" } or {}
MODS_FILES = { "coop_mods_core", "coop_mods_fixes" }
for _, n in ipairs(BUILD) do
	if our_file("scripts", n .. ".script") then MODS_FILES[#MODS_FILES + 1] = n end
end
start_all(function(facade) modes.install(facade, SET) end)
-- the tick service (coop_route.every): coop_mods_fixes asked it for its poll at its on_game_start
coop_route.on_game_start()
local C = coop_mods_core
local tag = SET .. "@" .. VARIANT .. ": "

local function source_of(f)
	local info = type(f) == "function" and debug.getinfo(f, "S")
	return info and tostring(info.source) or "?"
end
local function count(label)
	local n = 0
	for _, l in ipairs(C.wrapped) do if l == label then n = n + 1 end end
	return n
end
local function row(label)
	for _, e in ipairs(C.unattached) do
		if e.label == label then return e.message or "" end
	end
end

-- The four points: the label of the joint on the stock version, and the build's adapter's label of the same body.
local POINTS = {
	{ "dialogs.actor_true_isg", "dialogs", "actor_true_isg", function() return DLG.actor_true_isg end },
	{ "xr_effects.lttz_set_squad_enemy_to_actor", "dialogs_lostzone", "lttz_set_squad_enemy_to_actor",
		function() return xr_effects.lttz_set_squad_enemy_to_actor end },
	{ "dialogs_lostzone.actor_on_first_update", "dialogs_lostzone", "actor_on_first_update" },
	{ "item_device.device_binder.update", "item_device", "update", function() return DEV.device_binder.update end },
}
print("== " .. tag .. "where each joint attaches")
for _, p in ipairs(POINTS) do
	local label, script, key, current = p[1], p[2], p[3], p[4]
	local stock_label = label .. " (stock)"
	if not REPLACED then
		local wraps = p[4] and count(stock_label) or 1
		check(wraps == 1 and row(stock_label) == nil, tag .. stock_label .. " attaches from coop_mods_fixes (" .. wraps .. ")")
		if current then
			check(source_of(current()):find("coop_mods_fixes.script", 1, true) ~= nil,
				tag .. label .. ": the stock function is coop_mods_fixes' joint (" .. source_of(current()) .. ")")
		end
		check(count(label) == 0, tag .. label .. ": no build adapter attaches in a plain install")
	else
		local line = row(stock_label)
		check(REPLACED[script] and line == string.format("stock %s replaced in this build: joint not attached (%s/%s)", script,
			stock_label, key), tag .. stock_label .. " is a neutral row (" .. tostring(line) .. ")")
		check(count(stock_label) == 0, tag .. stock_label .. ": not attached over the build's version")
		if script ~= "item_device" then
			local wraps = current and count(label) or (row(label) == nil and 1 or 0)
			check(wraps == 1 and row(label) == nil, tag .. label .. ": the build's adapter attaches it once (" .. wraps .. ")")
			if current then
				check(source_of(current()):find("coop_mods_fixes.script", 1, true) ~= nil,
					tag .. label .. ": the build's version runs coop_mods_fixes' body (" .. source_of(current()) .. ")")
			end
		end
	end
end
for _, l in ipairs(LOG) do
	if l:find("! ", 1, true) and (l:find("dialogs", 1, true) or l:find("item_device", 1, true) or l:find("lttz", 1, true)) then
		check(false, tag .. "no loud line for a joint: " .. l)
	end
end

local decides = coop_mode.decides_world() and SET ~= "none"
print("== " .. tag .. "an ISG player makes actor_true_isg true where the world is decided")
check(STOCK_ISG() == false, tag .. "the stock answer for the host's stalker is no")
check(DLG.actor_true_isg() == decides, tag .. "with an ISG player: " .. tostring(decides) .. " (" .. tostring(DLG.actor_true_isg()) .. ")")
COMMUNITY[500] = "actor_stalker"
check(DLG.actor_true_isg() == false, tag .. "without one: the stock answer")
COMMUNITY[500] = "actor_isg"

print("== " .. tag .. "the squad turns on each other player too")
local members = { 801 }
squads.lttz_squad = { squad_members = function()
	local i = 0
	return function() i = i + 1 return members[i] and { id = members[i] } end
end }
local _, npc = spawn("stalker", vec3(9, 0, 0), nil, { id = 801 })
local turned = {}
npc.force_set_goodwill = function(_, _, who) turned[#turned + 1] = who:id() end
xr_effects.lttz_set_squad_enemy_to_actor(host, nil, { "lttz_squad" })
table.sort(turned)
local want = decides and "0,500,600" or "0"
check(table.concat(turned, ",") == want, tag .. "the squad's enemies: " .. table.concat(turned, ",") .. " (" .. want ..
	(decides and ": the stock call, then each other player once)" or ": the stock call only)"))
check(db.actor == host, tag .. "db.actor is the host's again")

print("== " .. tag .. "a joining ISG player gets the leader's squad")
local spawned = {}
xr_effects.create_squad = function(_, _, p) spawned[#spawned + 1] = p[1] end
xr_effects.clear_smart_terrain = function() end
local function leaders()
	local n = 0
	for _, s in ipairs(spawned) do if s == "ds_isg_leader_squad" then n = n + 1 end end
	return n
end
local seated = seats
seats = SET == "hostplay" and { seated[1] } or {}
NOW = NOW + 10000
SendScriptCallback("actor_on_update")
check(leaders() == 0, tag .. "alone: no ISG player, no leader's squad (" .. leaders() .. ")")
seats = seated
NOW = NOW + 10000
SendScriptCallback("actor_on_update")
check(leaders() == (decides and 1 or 0) and has_alife_info("lttz_hb_spawned_ds_isg_leader_squad") == decides,
	tag .. "the ISG player joined: the leader's squad " .. (decides and "once" or "not here") .. " (" .. leaders() .. ")")
NOW = NOW + 10000
SendScriptCallback("actor_on_update")
check(leaders() == (decides and 1 or 0), tag .. "no second squad while nobody joins (" .. leaders() .. ")")

if not REPLACED then
	print("== " .. tag .. "a device's saved charge does not overwrite the engine's item state at its first update")
	local _, dev = spawn("detector_simple", vec3(0, 0, 0), 0, { cond = 0.9 })
	dev.name = function(self) return "dev" .. self:id() end
	rawget(DEV, "dev_condition")[dev:id()] = 0.3
	DEV.device_binder.update({ object = dev }, 0)
	local session = C.active()
	check(dev:condition() == (session and 0.9 or 0.3), tag .. "the charge after the first update: " .. tostring(dev:condition()))
end

done("mods_stock_joints@" .. SET .. "@" .. VARIANT)
