-- Anomaly Coop Lua test: the MCM options of the G.A.M.M.A. declarations in a session, each mode on its own (OWN-2):
--   co-op   the host decides: it shares its values of the decider's options in coop.sync (scope "session"), a player's
--           machine reads them when its Lua state loads (a join, a level load) and after every change; the player keeps
--           his personal and choice options, tells his choices to the host, and the host uses them while it acts for him;
--           the MCM captions of the player say "set by the host" / "personal" / "your choice, the host applies it", the
--           host's in its game "game settings"
--   server  the world server decides: the same through its coop.sync; a map server reads the decider's values from the
--           scope too; it cannot read the players' scopes, the world tells it their choices (coop_mode.share_down), and a
--           player's choice on his map is applied by the map server; the captions say "the world server"
-- In both modes the decider (and a map server) takes a player's choice only as the option's MCM entry allows it (finite,
-- within min/max, true/false, one of its list); an option whose path no field key of coop.sync holds (over 128 bytes) is
-- left out on its own, by the player's machine and by the decider, and the rest still goes.
-- No settings message of its own: no coop_set / coop_set_req is ever sent. coop_settings, coop_option_class,
-- coop_option_choice over tests\lua\support\fake_sync.lua (the engine's coop.sync rules). Not shipped.
MODE = "host"
dofile("tests/lua/support/stubs.lua")
dofile("tests/lua/support/fake_sync.lua")
load_coop_main()
local encode, decode = coop_main.encode, coop_main.decode
local modes = dofile("tests/lua/support/modes.lua")
local decls = dofile("tests/lua/support/option_decls.lua")
local F = fake_sync
print("== option choice")

local function load_script(w, name)
	local path = "gamedata/scripts/" .. name .. ".script"
	local fh = assert(io.open(path, "r"), path)
	local src = fh:read("*a")
	fh:close()
	local m = setmetatable({}, { __index = w })
	m.this = m
	w[name] = m
	setfenv(assert(loadstring(src, "@" .. path)), m)()
	return m
end

local DECIDER = "SMR/smr_amain/stalker_pop_factor" -- declared [options_decider] (ZCP)
local PERSONAL = "dotmarks/dmarkmain/show_item_charge" -- declared [options_player] (DotMarks, B2031)
local CHOICE = "unusable_parts_handler/sell_parts" -- declared [options_player_choice]
local UNMARKED = "unlisted_addon/some_rule" -- no declaration, no word: the decider's by the default
-- choices with an MCM entry that bounds them (unusable_parts_handler/* and auto_looter/* are declared choices)
local TRACK = "unusable_parts_handler/weapon_part_condition_threshold" -- a slider 0..100
local LIST = "auto_looter/disassemble_ammo" -- a list of its values
local TEXT_NUMS = "auto_looter/text_numbers" -- a list of texts that read as numbers: compared as texts
local MADE = "auto_looter/made_list" -- a list a function makes: not checked, the type only
local UNDESCRIBED = "auto_looter/remote_looting_distance" -- no MCM entry on the machine that reads it
-- paths longer than a field key of coop.sync (128 bytes): a choice, and an option nobody declared (the decider's)
local LONG_CHOICE = "auto_looter/long_" .. string.rep("x", 120)
local LONG_DECIDER = "unlisted_addon/long_" .. string.rep("x", 120)
local TYPES = { [DECIDER] = 2, [PERSONAL] = 1, [CHOICE] = 1, [UNMARKED] = 2, [TRACK] = 2, [LIST] = 0, [TEXT_NUMS] = 0, [MADE] = 0, [UNDESCRIBED] = 2,
	[LONG_CHOICE] = 1, [LONG_DECIDER] = 2 } -- ini_file_ex: 1 boolean, 2 number
-- the MCM entries of the options (ui_mcm.get_opt_table), the same on every machine
local MCM_TREE = {
	[CHOICE] = { id = "sell_parts", type = "check", val = 1 },
	[TRACK] = { id = "weapon_part_condition_threshold", type = "track", val = 2, min = 0, max = 100, step = 1 },
	[LIST] = { id = "disassemble_ammo", type = "list", val = 0, content = { { "never", "n" }, { "always", "a" } } },
	[TEXT_NUMS] = { id = "text_numbers", type = "list", val = 0, content = { { "2" }, { "1" } } },
	[MADE] = { id = "made_list", type = "list", val = 0, content = { function() return { { "ok" } } end } },
}

local function copy(t)
	if type(t) ~= "table" then return t end
	local c = {}
	for k, v in pairs(t) do c[k] = v end
	return c
end

local SENT_NAMES = {} -- every event name any machine sent

-- A machine's Lua state. role: "host" (co-op host), "client" (a player's machine), "world" (world server), "map" (map
-- server). mode: "coop" | "server". m: its fake_sync machine. mcm: its axr_options.ltx [mcm]. extra: globals of the
-- machine before its scripts load.
local function make_world(mode, role, m, mcm, extra)
	local w = setmetatable({}, { __index = _G })
	w._G = w
	w.peer, w.now, w.callbacks, w.downs, w.fired = m.peer, 100000, {}, {}, 0
	w.printf = printf
	w.db = { actor = { id = function() return 0 end } }
	w.level = { present = function() return true end }
	w.game = { translate_string = function(id) return id end } -- no string table: the English fallbacks show
	w.coop = {
		is_active = function() return true end,
		is_live = function() return true end,
		is_host = function() return role == "host" or role == "world" end,
		is_client = function() return role == "client" or role == "map" end,
		players = function() return { { id = 0 }, { id = 1 } } end,
		send_event = function(name)
			SENT_NAMES[name] = (SENT_NAMES[name] or 0) + 1
			return true
		end,
		sync = m.sync,
	}
	w.coop_main = { encode = encode, decode = decode, add_event_handler = function() end }
	w.time_global = function() return w.now end
	w.RegisterScriptCallback = function(name, fn)
		w.callbacks[name] = w.callbacks[name] or {}
		table.insert(w.callbacks[name], fn)
	end
	w.SendScriptCallback = function(name, ...)
		if name == "on_option_change" then w.fired = w.fired + 1 end
		for _, fn in ipairs(w.callbacks[name] or {}) do fn(...) end
	end
	-- the server's share: what coop_srv_levels_share carries between the world and its map servers
	w.coop_quests_core = {
		share_down = function(name, get, set) w.downs[name] = { get = get, set = set } end,
		share_up = function() end,
	}
	-- luabind-like ini_file_ex: methods looked up on the class at call time
	w.ini_file_ex = {
		r_value = function(self, section, key, typ, def)
			local v = (self.data[section] or {})[key]
			if v == nil then return def end
			if typ == 1 then return v == "true" end
			if typ == 2 then return tonumber(v) or def end
			return v
		end,
		r_string_ex = function(self, section, key) return (self.data[section] or {})[key] end,
		w_value = function(self, section, key, value) self.data[section][key] = tostring(value) end,
		save = function() end,
	}
	w.axr_main = { config = setmetatable({ data = { options = {}, mcm = copy(mcm) } }, { __index = function(_, k) return w.ini_file_ex[k] end }) }
	dofile("tests/lua/support/settings_ini.lua")(w.axr_main.config, w.axr_main.config.data)
	w.ui_mcm = {
		get = function(id) return w.axr_main.config:r_value("mcm", id, TYPES[id] or 0) end,
		set = function(id, v) w.axr_main.config:w_value("mcm", id, v) end,
		check_opt_table = function(id) return MCM_TREE[id] ~= nil end,
		get_opt_table = function(id) return MCM_TREE[id] or {} end,
	}
	-- the MCM window: every option's caption in _Cap, keyed by its id with "_" for "/"
	local UI = {}
	function UI.Register() end
	function UI.CacheValue() end
	function UI.Update() end
	function UI.Reset_opt(self, tree, path)
		self._Cap = {}
		for _, v in ipairs(tree.gr) do
			if v.type ~= "desc" then
				local text = "cap:" .. v.id
				local tc = { GetText = function() return text end, SetText = function(_, t) text = t end }
				self._Cap[(path .. "/" .. v.id):gsub("/", "_")] = { TextControl = function() return tc end }
			end
		end
	end
	w.ui_mcm.UI_MCM = UI
	w.new_mcm_window = function() return setmetatable({}, { __index = function(_, k) return UI[k] end }) end
	-- the identity scope of coop_npc_players: the decider (or a map server) runs code as a player
	w.coop_npc_players = {
		in_identity = function() return w.acting_for ~= nil end,
		peer_of = function(obj) return obj.peer end,
		self_peer = function() return m.peer end,
	}
	w.as_player = function(p, f)
		local saved = w.db.actor
		w.acting_for, w.db.actor = p, { peer = p }
		local r = f()
		w.acting_for, w.db.actor = nil, saved
		return r
	end

	for k, v in pairs(extra or {}) do w[k] = v end
	load_script(w, "coop_util")
	load_script(w, "coop_trust")
	load_script(w, "coop_codec")
	local facade = load_script(w, "coop_mode")
	local set = mode == "coop" and "hostplay" or (role == "map" and "srv_map" or "srv_world")
	local answers = { applies = function() return true end }
	if role == "client" then
		answers.decides_world = function() return false end
		answers.actor_is_player = function() return true end
		answers.leads_here = function() return false end
		answers.is_player_mirror = function() return true end
	end
	modes.install(facade, set, answers)
	load_script(w, "coop_mods_core")
	load_script(w, "coop_settings_snapshot")
	decls.use(load_script(w, "coop_option_class"))
	load_script(w, "coop_option_values")
	load_script(w, "coop_option_choice").on_game_start()
	load_script(w, "coop_option_defaults") -- coop_settings' ui_mcm.set tells it of the player's choice
	w.cs = load_script(w, "coop_settings")
	w.cs.on_game_start()
	return w
end

local function tick(w, ms)
	w.now = w.now + (ms or 3500)
	w.SendScriptCallback("actor_on_update")
end

-- one round of the session: the decider ticks, coop.sync delivers, the others tick
local function round(decider, ...)
	tick(decider)
	F.pump()
	for _, w in ipairs({ ... }) do tick(w) end
	F.pump()
end

-- what coop_srv_levels_share carries: the world's table, encoded and decoded as on the wire, to a map server
local function carry_down(from, to, name)
	local v = from.downs[name].get()
	to.downs[name].set(from.coop_codec.des(from.coop_codec.ser(v)))
end

local function captions(w, path, ids)
	local tree = { gr = { { id = "slide", type = "slide" } } }
	for _, id in ipairs(ids) do tree.gr[#tree.gr + 1] = { id = id, type = "check" } end
	local win = w.new_mcm_window()
	win:Reset_opt(tree, path)
	local out = {}
	for _, id in ipairs(ids) do out[id] = win._Cap[(path .. "/" .. id):gsub("/", "_")]:TextControl():GetText() end
	return out
end

local function caption(w, full)
	local path, id = full:match("^(.*)/([^/]+)$")
	return captions(w, path, { id })[id]
end

local HOST_MCM = { [DECIDER] = "0.9", [PERSONAL] = "false", [CHOICE] = "false", [UNMARKED] = "7" }
local PLAYER_MCM = { [DECIDER] = "0.3", [PERSONAL] = "true", [CHOICE] = "true", [UNMARKED] = "2" }

local function run(mode)
	SENT_NAMES = {}
	local tag = "[" .. mode .. "] "
	local who = mode == "coop" and "the host" or "the world server"
	local hm, cm = F.machines(2)
	local H = make_world(mode, mode == "coop" and "host" or "world", hm, HOST_MCM)
	local C = make_world(mode, "client", cm, PLAYER_MCM)

	-- whose: the same answer on both machines, whatever the mode
	for _, w in ipairs({ H, C }) do
		check(w.cs.class_of("mcm", DECIDER) == "decider" and w.cs.class_of("mcm", PERSONAL) == "player"
			and w.cs.class_of("mcm", CHOICE) == "player_choice" and w.cs.class_of("mcm", UNMARKED) == "decider",
			tag .. "the classes of the declarations")
	end
	check(H.cs.is_game_owned("mcm", DECIDER) == true and H.cs.is_game_owned("mcm", UNMARKED) == false,
		tag .. "a declared decider option belongs to the world's record; one nobody declared stays the machine's (GS-1)")
	check(H.cs.is_game_owned("mcm", CHOICE) == false and H.cs.is_game_owned("mcm", PERSONAL) == false,
		tag .. "a choice and a personal option are no part of the record")

	-- the decider shares its values in coop.sync; the player's machine reads them
	check(C.ui_mcm.get(DECIDER) == 0.3, tag .. "before the decider shared anything the player reads his own value")
	round(H, C)
	local scope = hm.sync.keys("session", "settings.")
	local shared_decider, shared_personal = false, false
	for _, t in pairs(scope) do
		if t[DECIDER] == "0.9" then shared_decider = true end
		if t[PERSONAL] ~= nil or t[CHOICE] ~= nil then shared_personal = true end
	end
	check(shared_decider and not shared_personal, tag .. "the scope holds the decider's options, no personal or choice one")
	check(C.cs.host_value("mcm", DECIDER) == "0.9", tag .. "the decider's value arrived through coop.sync")
	check(C.ui_mcm.get(DECIDER) == 0.9, tag .. "the player reads " .. who .. "'s value, not his own 0.3")
	check(C.ui_mcm.get(UNMARKED) == 7, tag .. "an option nobody declared: " .. who .. "'s value")
	check(C.ui_mcm.get(PERSONAL) == true, tag .. "a personal option keeps the player's own value (B2031)")
	check(C.ui_mcm.get(CHOICE) == true, tag .. "a choice keeps the player's own value on his machine")
	check(C.fired == 1, tag .. "on_option_change ran once on the player's machine when the values came")
	C.ui_mcm.set(PERSONAL, false)
	check(C.axr_main.config.data.mcm[PERSONAL] == "false", tag .. "the player changes his personal option")
	C.ui_mcm.set(DECIDER, 0.1)
	check(C.axr_main.config.data.mcm[DECIDER] == "0.3", tag .. "a decider option cannot be changed on the player's machine")

	-- a change of the decider reaches the player once; nothing is set again while nothing changes
	H.axr_main.config.data.mcm[DECIDER] = "0.5"
	H.SendScriptCallback("on_option_change")
	C.fired = 0
	round(H, C)
	check(C.ui_mcm.get(DECIDER) == 0.5 and C.fired == 1, tag .. "the decider's change arrived, on_option_change once")
	local sets = hm.stats.lua_sets
	round(H, C)
	round(H, C)
	check(hm.stats.lua_sets == sets and C.fired == 1, tag .. "no key is set again while nothing changed")

	-- a player who joins later: the engine's copy of the scope before his world, read when his Lua state loads
	local lm = F.join()
	local L = make_world(mode, "client", lm, { [DECIDER] = "0.2" })
	check(L.ui_mcm.get(DECIDER) == 0.5, tag .. "a player who joins later reads the decider's value at once")
	-- a level load of the player: a new Lua state on the same machine reads the scope before any update
	local C2 = make_world(mode, "client", cm, PLAYER_MCM)
	check(C2.ui_mcm.get(DECIDER) == 0.5, tag .. "after a level load the decider's value is in force before any update")
	tick(C2)
	check(C2.fired == 1, tag .. "a new Lua state refreshes subscribers on first application")
	tick(C2)
	check(C2.fired == 1, tag .. "a second tick with the same values never repeats on_option_change")
	-- the decider's level load (the co-op host): its new Lua state takes the scope as it is, no stale key stays
	local H2 = make_world(mode, mode == "coop" and "host" or "world", hm, { [DECIDER] = "0.5", [UNMARKED] = "7" })
	tick(H2)
	F.pump()
	check(hm.stats.lua_sets == sets, tag .. "the decider's new Lua state sets nothing that is already shared")
	H = H2

	-- the player's choices go to his scope, the decider uses them while it acts for him
	C.SendScriptCallback("on_option_change")
	tick(C)
	F.pump()
	local mine = hm.sync.get("player:1", "settings.choice")
	check(mine and mine[CHOICE] == "true", tag .. "the player's machine told its choice to the decider")
	check(mine and mine[PERSONAL] == nil and mine[DECIDER] == nil, tag .. "only choices are told: no personal, no decider option")
	H.axr_main.config.data.mcm[CHOICE] = "false"
	check(H.ui_mcm.get(CHOICE) == false, tag .. "the decider acting for itself reads its own choice")
	check(H.as_player(1, function() return H.ui_mcm.get(CHOICE) end) == true,
		tag .. "the decider acting for the player reads his choice (ui_mcm.get)")
	check(H.as_player(1, function() return H.axr_main.config:r_value("mcm", CHOICE, 1) end) == true,
		tag .. "... and through axr_options (the ini_file_ex overlay)")
	check(H.as_player(1, function() return H.ui_mcm.get(DECIDER) end) == 0.5,
		tag .. "acting for the player does not give him the decider's options")
	check(H.coop_option_choice.choice_of(1, CHOICE) == "true" and H.coop_option_choice.choice_of(1, PERSONAL) == nil,
		tag .. "choice_of(peer, path)")
	-- a player's machine that tells a decider option as its choice is not believed
	F.as(cm, function() cm.sync.set("player", "settings.choice", { [CHOICE] = "true", [DECIDER] = "5" }) end)
	F.pump()
	check(H.coop_option_choice.choice_of(1, DECIDER) == nil and H.as_player(1, function() return H.ui_mcm.get(DECIDER) end) == 0.5,
		tag .. "a decider option told as a choice is dropped (coop_trust settings_choice)")

	-- the decider takes a choice only as the option allows it (its MCM entry): no number that is not finite, none out of
	-- the bounds of a slider, nothing but true/false for a flag, nothing out of a list; the mod reads the decider's own
	-- value then (coop_trust settings_choice_value)
	for _, p in ipairs({ TRACK, LIST, TEXT_NUMS, MADE, UNDESCRIBED }) do
		check(H.cs.class_of("mcm", p) == "player_choice", tag .. p .. " is a choice")
	end
	H.axr_main.config.data.mcm[TRACK] = "60"
	local bad = {
		{ TRACK, "1e308" }, { TRACK, "inf" }, { TRACK, "-inf" }, { TRACK, "nan" }, { TRACK, "-1" }, { TRACK, "101" },
		{ CHOICE, "1" }, { LIST, "sometimes" }, { TEXT_NUMS, "01" }, { TEXT_NUMS, "1.0" }, { UNDESCRIBED, "1e7" },
		{ UNDESCRIBED, "inf" },
	}
	for _, case in ipairs(bad) do
		F.as(cm, function() cm.sync.set("player", "settings.choice", { [case[1]] = case[2] }) end)
		F.pump()
		check(H.coop_option_choice.choice_of(1, case[1]) == nil,
			tag .. case[1] .. " = " .. case[2] .. ": the decider does not take it")
	end
	F.as(cm, function() cm.sync.set("player", "settings.choice", { [TRACK] = "1e308" }) end)
	F.pump()
	check(H.as_player(1, function() return H.ui_mcm.get(TRACK) end) == 60
		and H.as_player(1, function() return H.axr_main.config:r_value("mcm", TRACK, 2) end) == 60,
		tag .. "a slider value out of its bounds: the mod acting for the player reads the decider's own value")
	local good = { [TRACK] = "100", [CHOICE] = "false", [LIST] = "always", [TEXT_NUMS] = "1", [MADE] = "anything",
		[UNDESCRIBED] = "7.5" }
	F.as(cm, function() cm.sync.set("player", "settings.choice", good) end)
	F.pump()
	for p, raw in pairs(good) do
		check(H.coop_option_choice.choice_of(1, p) == raw, tag .. p .. " = " .. raw .. ": the option allows it, the decider takes it")
	end
	check(H.as_player(1, function() return H.ui_mcm.get(TRACK) end) == 100, tag .. "a slider value within bounds is the player's")
	F.as(cm, function() cm.sync.set("player", "settings.choice", { [CHOICE] = "true" }) end)
	F.pump()

	-- a choice with a path no field key of coop.sync holds is left out on its own: his other choices still reach the decider
	C.axr_main.config.data.mcm[LONG_CHOICE] = "true"
	C.axr_main.config.data.mcm[CHOICE] = "false"
	C.SendScriptCallback("on_option_change")
	tick(C)
	F.pump()
	mine = hm.sync.get("player:1", "settings.choice")
	check(mine and mine[CHOICE] == "false" and mine[LONG_CHOICE] == nil,
		tag .. "a choice with a path over 128 bytes is left out, the others reach the decider")
	local cs_state = C.coop_option_choice._test.state()
	check(cs_state.left_out == 1 and cs_state.refused == 0 and not cs_state.dirty,
		tag .. "the long one is counted, nothing is refused or sent again")
	C.axr_main.config.data.mcm[LONG_CHOICE] = nil
	C.axr_main.config.data.mcm[CHOICE] = "true"
	C.SendScriptCallback("on_option_change")
	tick(C)
	F.pump()

	-- an option of the decider with a path no field key of coop.sync holds is left out on its own: the rest of its part
	-- (the same root) still reaches the players
	H.axr_main.config.data.mcm[LONG_DECIDER] = "3"
	H.axr_main.config.data.mcm[UNMARKED] = "8"
	H.SendScriptCallback("on_option_change")
	round(H, C)
	check(C.ui_mcm.get(UNMARKED) == 8, tag .. "an option with a path over 128 bytes does not hold back the others of its part")
	local long_shared = false
	for _, t in pairs(hm.sync.keys("session", "settings.")) do
		if t[LONG_DECIDER] ~= nil then long_shared = true end
	end
	check(not long_shared and C.ui_mcm.get(LONG_DECIDER) == nil, tag .. "the long one is not shared: the player keeps his own")

	-- the captions of the player's MCM window say whose each option is
	check(caption(C, DECIDER) == "cap:stalker_pop_factor  [set by " .. who .. "]", tag .. "caption: set by " .. who)
	check(caption(C, PERSONAL) == "cap:show_item_charge  [personal]", tag .. "caption: personal")
	check(caption(C, CHOICE) == "cap:sell_parts  [your choice, " .. who .. " applies it]", tag .. "caption: the player's choice")
	check(caption(C, UNMARKED) == "cap:some_rule  [not classified: set by " .. who .. "]", tag .. "caption: not classified")
	return H, C, hm, cm
end

-------------------------------------------------------------------------------
-- Co-op
-------------------------------------------------------------------------------
do
	local H0, _, hm = run("coop")
	check(caption(H0, PERSONAL) == "cap:show_item_charge", "[coop] the host without a record of a game: no captions changed")
	-- the host in its game (a record, in a level): the options of the game, its personal ones, each player's choices
	local values = {}
	local H = make_world("coop", "host", hm, HOST_MCM, { coop_game_settings = {
		locked = function() return true end,
		value = function(src, k) return values[src .. "|" .. k] end,
		put = function(src, k, v) values[src .. "|" .. k] = tostring(v) end,
		active = function() return { values = values } end,
	} })
	check(caption(H, DECIDER) == "cap:stalker_pop_factor  [game settings]", "[coop] the host's caption: game settings")
	check(caption(H, UNMARKED) == "cap:some_rule  [not classified: your value goes to the players]",
		"[coop] the host's caption: not classified, its value goes to the players")
	check(caption(H, CHOICE) == "cap:sell_parts  [each player's own choice]", "[coop] the host's caption: each player's choice")
	check(caption(H, PERSONAL) == "cap:show_item_charge  [personal]", "[coop] the host's caption: personal")
end

-------------------------------------------------------------------------------
-- Server: a map server reads the decider's values, and applies a player's choice on its map
-------------------------------------------------------------------------------
do
	local W, C, wm = run("server")
	check(caption(W, PERSONAL) == "cap:show_item_charge", "[server] the world server (no person plays): no captions changed")
	local mm = F.join()
	local M = make_world("server", "map", mm, { [DECIDER] = "0.1", [CHOICE] = "false" })
	check(M.ui_mcm.get(DECIDER) == 0.5, "[server] a map server reads the world's value of a decider option from the scope")
	tick(M)
	F.pump()
	check(wm.sync.get("player:" .. mm.peer, "settings.choice") == nil, "[server] a map server tells no choices")
	check(M.as_player(1, function() return M.ui_mcm.get(CHOICE) end) == false,
		"[server] before the world told it, the map server has only its own value")
	carry_down(W, M, "settings_choice")
	check(M.as_player(1, function() return M.ui_mcm.get(CHOICE) end) == true,
		"[server] the player's choice is applied by the server of his map (ui_mcm.get as the player)")
	check(M.as_player(1, function() return M.axr_main.config:r_value("mcm", CHOICE, 1) end) == true,
		"[server] ... and through axr_options")
	check(M.ui_mcm.get(CHOICE) == false and M.as_player(1, function() return M.ui_mcm.get(DECIDER) end) == 0.5,
		"[server] outside the player's identity the map server's own value; his identity gives no decider option")
	local told = W.downs.settings_choice.get()
	check(told[1] and told[1][CHOICE] == "true" and told[1][DECIDER] == nil and told[0] == nil,
		"[server] the world tells only choices of options of this class, of the players that told some")
	-- a changed choice reaches the map server with the next share
	C.ui_mcm.set(CHOICE, false)
	C.SendScriptCallback("on_option_change")
	tick(C)
	F.pump()
	carry_down(W, M, "settings_choice")
	check(M.as_player(1, function() return M.ui_mcm.get(CHOICE) end) == false, "[server] the map server follows a changed choice")
	-- what a world could tell wrongly is dropped on the map server
	M.downs.settings_choice.set({ [1] = { [DECIDER] = "9", [CHOICE] = "true" }, bad = { [CHOICE] = "true" } })
	check(M.as_player(1, function() return M.ui_mcm.get(DECIDER) end) == 0.5 and M.coop_option_choice.choice_of(1, CHOICE) == "true",
		"[server] a told decider option and a bad peer are dropped on the map server")
	-- a value the option does not allow is not taken on the map server either
	M.downs.settings_choice.set({ [1] = { [TRACK] = "inf", [LIST] = "sometimes", [CHOICE] = "true" } })
	check(M.coop_option_choice.choice_of(1, TRACK) == nil and M.coop_option_choice.choice_of(1, LIST) == nil
		and M.coop_option_choice.choice_of(1, CHOICE) == "true",
		"[server] a told value out of the option's bounds or list is dropped on the map server, the others are taken")
end

check(SENT_NAMES.coop_set == nil and SENT_NAMES.coop_set_req == nil, "no settings message of its own is sent (coop.sync carries them)")

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
