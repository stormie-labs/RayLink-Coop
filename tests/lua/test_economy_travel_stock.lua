-- Anomaly Coop Lua test: the stock fast travel's trip event (coop_economy_travel_stock, a joint with the stock
-- game_fast_travel.script). The stock click handler sends no on_before_fast_travel, so in a plain Anomaly install a
-- Co-op client's trip to another map moved the whole group and a trip in a session moved the clock. The joint runs the
-- stock handler's steps with the event; coop_economy_travel answers it unchanged.
--   Co-op: the client's machine runs the click; the co-op layer's guard (coop_hostplay_travel) refuses his trip to
--   another map (only the host moves the group); the host's own trip to another map is the group's move; a trip in a
--   session takes no time on any machine.
--   Server: the player's machine runs the click; a trip to another map is his own (the engine moves him alone), it
--   takes no time (his clock is the world server's).
--   No session: nobody changes the trip, the stock behaviour stays (checked against the stock handler step by step).
--   G.A.M.M.A.: the build replaces game_fast_travel (Fair Fast Travel sends the event itself): the joint stays off.
-- The stock module is a stand-in with the stock lines the joint depends on, unlocalized by our declaration as the engine
-- does (support\unlocalize.lua). Not shipped.
dofile("tests/lua/support/harness_economy.lua")
local modes = dofile("tests/lua/support/modes.lua")
local unloc = dofile("tests/lua/support/unlocalize.lua")

-- The stock game_fast_travel.script lines the joint depends on: the settings, the weight helper, the click handler
-- and its registration.
local STOCK = [[
local enabled = 0
local combattravel = false
local weighttravel = false
local damagetravel = false
local stormtravel = false
local longnames = false
local markermessage = false
local notime = false
local tsmarts = nil

local function bbp_extra_weight()
	local w = 0

	local function itr(npc,itm)
		if (npc:is_on_belt(itm)) then
			w = w + (itm and ((ini_sys:r_float_ex(itm:section(),"additional_inventory_weight") or 0) * itm:condition()) or 0)
		end
	end
	db.actor:iterate_inventory(itr,db.actor)

	local bkpk = db.actor:item_in_slot(13)
	w = w + (bkpk and ini_sys:r_float_ex(bkpk:section(),"additional_inventory_weight") or 0)

	return w
end

local function map_spot_menu_property_clicked(property_ui,id,level_name,prop)
	local se_obj = alife_object(id)
	if not (se_obj) then
		return
	end

	if (longnames) then
		if (prop ~= (game.translate_string("st_pda_fast_travel_to").." "..game.translate_string(level_name).." "..game.translate_string(se_obj:name()))) then
			return
		end
	else
		if (prop ~= (game.translate_string("st_pda_fast_travel_to").." "..game.translate_string(se_obj:name()))) then
			return
		end
	end

	if not (combattravel) then
		if not (is_empty(xr_combat_ignore.fighting_with_actor_npcs)) then
			hide_hud_pda()
			actor_menu.set_msg(1, game.translate_string("st_travel_event"),4)
			return
		end
	end

	if not (weighttravel) then
		local suit = db.actor:item_in_slot(7)
		local diff = db.actor:get_total_weight() - db.actor:get_actor_max_walk_weight() - (suit and suit:get_additional_max_weight() or 0) - bbp_extra_weight()
		if diff > 0 then
			hide_hud_pda()
			actor_menu.set_msg(1, game.translate_string("st_travel_overloaded"),4)
			return
		end
	end

	if not (damagetravel) then
		local bleeding = db.actor.bleeding > 0
		local radiation = db.actor.radiation > 0
		if (bleeding or radiation) then
			if (bleeding and radiation) then
				actor_menu.set_msg(1, game.translate_string("st_sleep_bleeding_irradiated"),5)
			elseif (bleeding) then
				actor_menu.set_msg(1, game.translate_string("st_sleep_bleeding"),4)
			elseif (radiation) then
				actor_menu.set_msg(1, game.translate_string("st_sleep_irradiated"),4)
			end
			hide_hud_pda()
			return
		end
	end

	if not (stormtravel) then
		if (xr_conditions.surge_started() or psi_storm_manager.is_started()) then
			actor_menu.set_msg(1, game.translate_string("st_travel_event"),4)
			hide_hud_pda()
			return
		end
	end

	if not (notime) then
		local dist = db.actor:position():distance_to(se_obj.position)
		level.change_game_time(0,math.floor(dist/1000)+math.random(0,2),math.random(1,59))
		surge_manager.get_surge_manager().time_forwarded = true
		psi_storm_manager.get_psi_storm_manager().time_forwarded = true
		level_weathers.get_weather_manager():forced_weather_change()
	end

	if (se_obj.online) then
		db.actor:set_actor_position(se_obj.position)
		hide_hud_pda()
	else
		ChangeLevel(se_obj.position, se_obj.m_level_vertex_id, se_obj.m_game_vertex_id, VEC_ZERO, true)
	end
end

function on_game_start()
	RegisterScriptCallback("map_spot_menu_property_clicked",map_spot_menu_property_clicked)
end
]]

-- our unlocalizer declaration: [game_fast_travel] of gamedata\configs\unlocalizers\unlocalizer_coop_economy_travel.ltx
local function declared_names()
	local names, inside = {}, false
	for line in io.lines("gamedata/configs/unlocalizers/unlocalizer_coop_economy_travel.ltx") do
		line = line:gsub(";.*$", ""):match("^%s*(.-)%s*$")
		local sec = line:match("^%[(.-)%]$")
		if sec then
			inside = sec == "game_fast_travel"
		elseif inside and line ~= "" then
			names[line] = true
		end
	end
	return names
end
local NAMES = declared_names()

-- A mod's game_fast_travel.script in the shape of the fast travel mods: its handler, the weight helper and one setting
-- are globals of the file, the stock settings are not there; the handler sends the trip event itself.
local MOD_VERSION = [[
longnames = false

function bbp_extra_weight()
	return 0
end

function map_spot_menu_property_clicked(property_ui,id,level_name,prop)
	MOD_CLICKS = (MOD_CLICKS or 0) + 1
end

function on_game_start()
	RegisterScriptCallback("map_spot_menu_property_clicked",map_spot_menu_property_clicked)
end
]]

local function load_stock(W, names, source)
	local this = setmetatable({}, { __index = W })
	W.game_fast_travel = this
	local f = assert(loadstring(unloc.source(source or STOCK, names), "@game_fast_travel.script"))
	setfenv(f, this)
	f()
	return this
end

section("the declaration makes the stock handler and its settings reachable")
do
	PLAYERS, POS, WORLDS, QUEUE = { [0] = { nick = "host", proxy = 0 } }, { [0] = vec() }, {}, {}
	local W = make_world(0)
	local plain = load_stock(W, nil)
	check(rawget(plain, "map_spot_menu_property_clicked") == nil and rawget(plain, "notime") == nil,
		"without it the handler and the settings are file locals")
	local m = load_stock(W, NAMES)
	check(type(rawget(m, "map_spot_menu_property_clicked")) == "function" and type(rawget(m, "bbp_extra_weight")) == "function",
		"with it the handler and the weight helper are module fields")
	local settings = true
	for _, k in ipairs({ "combattravel", "weighttravel", "damagetravel", "stormtravel", "longnames", "notime" }) do
		settings = settings and rawget(m, k) == false
	end
	check(settings, "and the settings the handler reads are module fields")
end

-- the declaration of the build in system.ltx: the G.A.M.M.A. set's part (DLTX), or none (a plain install)
local function gamma_declaration()
	local keys, inside = {}, false
	for line in io.lines("gamedata_gamma/configs/mod_system_coop_stock_gamma.ltx") do
		line = line:gsub(";.*$", "")
		local sec = line:match("^%s*%[(.-)%]")
		if sec then
			inside = sec == "coop_stock_replaced"
		elseif inside then
			local k = line:match("^%s*([%w_]+)%s*=")
			if k then keys[k] = true end
		end
	end
	return keys
end
local GAMMA_DECL = gamma_declaration()

local function install_build(W, gamma)
	W.getFS = function()
		return { exist = function(_, alias, file) return alias == "$game_scripts$" and W[file:gsub("%.script$", "")] ~= nil and {} or nil end }
	end
	local decl = gamma and GAMMA_DECL or nil
	W.ini_sys = {
		r_float_ex = function() return 0 end,
		section_exist = function(_, s) return s == "coop_stock_replaced" and decl ~= nil end,
		line_exist = function(_, s, k) return s == "coop_stock_replaced" and decl ~= nil and decl[k] == true end,
	}
end

-- axr_main's registry: one entry per function; the router answers whether a function is registered
local function install_callbacks(W)
	W.RegisterScriptCallback = function(name, f)
		W.CB[name] = W.CB[name] or {}
		for _, g in ipairs(W.CB[name]) do
			if g == f then return end
		end
		table.insert(W.CB[name], f)
	end
	W.UnregisterScriptCallback = function(name, f)
		for i, g in ipairs(W.CB[name] or {}) do
			if g == f then
				table.remove(W.CB[name], i)
				return
			end
		end
	end
	W.coop_main.callback_registered = function(name, f)
		for _, g in ipairs(W.CB[name] or {}) do
			if g == f then return true end
		end
		return false
	end
	W.SendScriptCallback = function(name, ...) fire(W, name, ...) end
end

local function install_game(W)
	W.xr_combat_ignore = { fighting_with_actor_npcs = {} }
	W.is_empty = function(t) return next(t) == nil end
	W.HIDDEN = 0
	W.hide_hud_pda = function() W.HIDDEN = W.HIDDEN + 1 end
	W.SURGE, W.PSI = false, false
	W.xr_conditions = { surge_started = function() return W.SURGE end }
	W.SURGE_MGR, W.PSI_MGR, W.WEATHER = {}, {}, 0
	W.surge_manager = { get_surge_manager = function() return W.SURGE_MGR end }
	W.psi_storm_manager = { is_started = function() return W.PSI end, get_psi_storm_manager = function() return W.PSI_MGR end }
	W.level_weathers = { get_weather_manager = function() return { forced_weather_change = function() W.WEATHER = W.WEATHER + 1 end } end }
	W.VEC_ZERO = vec()
	W.CHANGED = nil
	W.ChangeLevel = function(pos, lv, gv) W.CHANGED = gv end
	local a = W.db.actor
	a.bleeding, a.radiation = 0, 0
	a.WEIGHT, a.MAX_WEIGHT = 10, 50
	a.item_in_slot = function() return nil end
	a.get_total_weight = function(self) return self.WEIGHT end
	a.get_actor_max_walk_weight = function(self) return self.MAX_WEIGHT end
	local translate = W.game.translate_string
	W.game.translate_string = function(id)
		if id == "st_coop_core_go_host_only" then return "Only the host can move the group." end
		return translate(id)
	end
end

-- role: "coop_client" | "coop_host" | "srv_player" | "none"; opts.gamma: the G.A.M.M.A. declaration is installed;
-- opts.stock_first: the stock on_game_start runs before the joint's; opts.source: the game_fast_travel.script that runs
local function setup(role, opts)
	opts = opts or {}
	local peer = (role == "coop_client" or role == "srv_player") and 1 or 0
	PLAYERS = { [0] = { nick = "host", proxy = 0 }, [1] = { nick = "client", proxy = 501 } }
	if role == "none" then PLAYERS = { [0] = { nick = "host", proxy = 0 } } end
	POS = { [0] = vec(0, 0, 0), [1] = vec(2, 0, 0) }
	WORLDS, QUEUE = {}, {}
	LEVEL = "l01"
	local W = make_world(peer)
	W.ACTIVE = role ~= "none"
	W.coop.levels = { split = function() return role == "srv_player" end }
	W.coop.is_dedicated = function() return false end
	W.coop.is_map_server = function() return false end
	modes.live(load_script(W, "coop_mode"), function(script) return load_script(W, script) end)
	install_build(W, opts.gamma)
	install_callbacks(W)
	install_game(W)
	load_script(W, "coop_mods_core")
	local near = add_entity(W, 11, "smart_test", nil, vec(100, 0, 0))
	local far = add_entity(W, 12, "smart_test", nil, vec(5000, 0, 0))
	far.online, far.m_level_vertex_id, far.m_game_vertex_id = false, 7, 20
	local stock = load_stock(W, NAMES, opts.source)
	local orig = stock.map_spot_menu_property_clicked
	for _, script in ipairs({ "coop_economy_core", "coop_economy_group", "coop_economy_travel", "coop_hostplay_travel" }) do
		local m = load_script(W, script)
		if m.on_game_start then m.on_game_start() end
	end
	if opts.stock_first then stock.on_game_start() end
	local ok, joint = pcall(load_script, W, "coop_economy_travel_stock")
	W.JOINT_LOADED = ok
	if ok then joint.on_game_start() end
	if not opts.stock_first then stock.on_game_start() end
	return W, stock, orig, near, far
end

local function click(W, point, text)
	local name = text or ("Travel to " .. point:name())
	fire(W, "map_spot_menu_property_clicked", {}, point.id, LEVEL, name)
end

local function handlers(W)
	return W.CB.map_spot_menu_property_clicked or {}
end

local function told(W, text)
	for _, t in ipairs(W.TIPS) do
		if t == text then return true end
	end
	for _, t in ipairs(W.HUD) do
		if t == text then return true end
	end
	return false
end

-------------------------------------------------------------------------------
section("plain Anomaly: the joint takes the stock handler's place, whatever the load order")
for _, stock_first in ipairs({ false, true }) do
	local order = stock_first and "the stock on_game_start first" or "the joint first"
	local W, stock, orig = setup("coop_client", { stock_first = stock_first })
	check(W.JOINT_LOADED, order .. ": the joint script loads")
	local list = handlers(W)
	check(#list == 1 and list[1] ~= orig and list[1] == stock.map_spot_menu_property_clicked,
		order .. ": one handler is registered, the joint's, and the module field is the joint")
	check(#W.coop_mods_core.unattached == 0 and W.coop_mods_core.wrapped[1] == "economy_travel_stock.clicked",
		order .. ": attached, listed in coop_status")
end

-------------------------------------------------------------------------------
-- Co-op
section("Co-op client: a trip to another map is refused, only the host moves the group")
do
	local W, _, _, near, far = setup("coop_client")
	click(W, far)
	check(W.CHANGED == nil, "no ChangeLevel: the group does not move")
	check(told(W, "Only the host can move the group."), "the client is told why")
	check(W.REFUSED_CGT == 0 and W.WEATHER == 0, "no time and no weather before the refusal")
	click(W, near)
	check(POS[1].x == 100, "a trip on his own map moves him")
	check(W.REFUSED_CGT == 0 and W.WEATHER == 0 and W.SURGE_MGR.time_forwarded == nil,
		"and takes no time: his machine does not try to move the clock or force the weather")
end

section("Co-op host with a player in the session: his trip to another map moves the group, without time")
do
	local W, _, _, _, far = setup("coop_host")
	click(W, far)
	check(W.CHANGED == 20, "ChangeLevel: the engine moves the group")
	check(W.CLOCK == 0 and W.WEATHER == 0, "the trip takes no game time")
end

-------------------------------------------------------------------------------
-- Server
section("Server, a player's machine: his trip to another map is his own, without time")
do
	local W, _, _, near, far = setup("srv_player")
	check(W.coop_mode.is_player_mirror() and not W.coop_mode.group_travels(), "a player's machine; the group does not travel")
	click(W, far)
	check(W.CHANGED == 20 and not told(W, "Only the host can move the group."), "ChangeLevel: he goes to the other map")
	check(W.REFUSED_CGT == 0 and W.WEATHER == 0, "the trip takes no time on his machine")
	click(W, near)
	check(POS[1].x == 100 and W.REFUSED_CGT == 0, "a trip on his map moves him, without time")
end

-------------------------------------------------------------------------------
section("no session: the joint does what the stock handler does")
do
	-- each case runs the stock handler and the joint on fresh worlds with the same state and the same random numbers
	local cases = {
		{ "a trip to another map", function(W) end, "far" },
		{ "a trip on the map", function(W) end, "near" },
		{ "the time setting on", function(W, s) s.notime = true end, "far" },
		{ "in combat", function(W) W.xr_combat_ignore.fighting_with_actor_npcs = { [5] = true } end, "far" },
		{ "in combat, travel in combat allowed", function(W, s)
			W.xr_combat_ignore.fighting_with_actor_npcs = { [5] = true }
			s.combattravel = true
		end, "near" },
		{ "overloaded", function(W) W.db.actor.WEIGHT = 80 end, "far" },
		{ "bleeding", function(W) W.db.actor.bleeding = 1 end, "far" },
		{ "irradiated", function(W) W.db.actor.radiation = 1 end, "far" },
		{ "bleeding and irradiated", function(W) W.db.actor.bleeding, W.db.actor.radiation = 1, 1 end, "far" },
		{ "damage allowed", function(W, s) W.db.actor.bleeding = 1 s.damagetravel = true end, "near" },
		{ "an emission", function(W) W.SURGE = true end, "far" },
		{ "a psi storm, storms allowed", function(W, s) W.PSI = true s.stormtravel = true end, "far" },
		{ "another row of the menu", function(W) end, "far", "Travel to elsewhere" },
		{ "long names", function(W, s) s.longnames = true end, "far", "long" },
		{ "long names, the short row", function(W, s) s.longnames = true end, "far" },
	}
	local function effects(W)
		local p = POS[W.PEER]
		return table.concat({ table.concat(W.HUD, "|"), W.HIDDEN, W.CLOCK, tostring(W.CHANGED), p.x, W.WEATHER,
			tostring(W.SURGE_MGR.time_forwarded), tostring(W.PSI_MGR.time_forwarded) }, ";")
	end
	for _, c in ipairs(cases) do
		local results = {}
		for run = 1, 2 do
			local W, stock, orig, near, far = setup("none")
			c[2](W, stock)
			local point = c[3] == "far" and far or near
			local text = c[4]
			if text == "long" then text = "Travel to " .. LEVEL .. " " .. point:name() end
			text = text or ("Travel to " .. point:name())
			math.randomseed(7)
			if run == 1 then
				orig({}, point.id, LEVEL, text)
			else
				click(W, point, text)
			end
			results[run] = effects(W)
		end
		check(results[1] == results[2], "no session, " .. c[1] .. ": the same as the stock handler (" .. results[2] .. ")")
	end
	local W, _, _, _, far = setup("none")
	click(W, far)
	check(W.CHANGED == 20 and W.CLOCK > 0 and W.WEATHER == 1, "a trip to another map moves the clock as the stock does")
end

-------------------------------------------------------------------------------
section("G.A.M.M.A.: the build replaces game_fast_travel, the joint stays off")
do
	local W, stock, orig = setup("coop_client", { gamma = true })
	local list = handlers(W)
	check(stock.map_spot_menu_property_clicked == orig and #list == 1 and list[1] == orig,
		"the build's own handler stays the module field and the registered handler")
	local e = W.coop_mods_core.unattached[1]
	check(#W.coop_mods_core.unattached == 1 and e.message
		== "stock game_fast_travel replaced in this build: joint not attached (economy_travel_stock.clicked/map_spot_menu_property_clicked)",
		"a neutral status row")
	check(not has(W.LOG, "^%[coop%-mods%] %[core%] !"), "no loud line")
end

-------------------------------------------------------------------------------
section("a mod's game_fast_travel in a build that declares nothing: the joint stays off")
-- A plain install with a fast travel mod, or a build installed without its set: no declaration, yet the running
-- script is the mod's and its handler is a global of the file. The same answers for every role: the mod's handler
-- sends the trip event itself.
for _, role in ipairs({ "coop_client", "coop_host", "srv_player", "none" }) do
	for _, stock_first in ipairs({ false, true }) do
		local what = role .. (stock_first and ", the mod's on_game_start first" or ", the joint first")
		local W, stock, orig, _, far = setup(role, { source = MOD_VERSION, stock_first = stock_first })
		local list = handlers(W)
		check(stock.map_spot_menu_property_clicked == orig and #list == 1 and list[1] == orig,
			what .. ": the mod's handler stays the module field and the registered handler")
		click(W, far)
		check(stock.MOD_CLICKS == 1 and W.CHANGED == nil, what .. ": a click runs the mod's handler, not the stock steps")
		local e = W.coop_mods_core.unattached[1]
		check(#W.coop_mods_core.unattached == 1 and e.message and e.message:sub(1, 2) ~= "! "
			and e.message:find("game_fast_travel is not the stock script", 1, true) ~= nil,
			what .. ": a neutral status row (" .. tostring(e and e.message) .. ")")
		check(not has(W.LOG, "^%[coop%-mods%] %[core%] !"), what .. ": no loud line")
	end
end

print(string.format("%d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then os.exit(1) end
