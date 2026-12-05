-- Default keys. Stock Anomaly binds reload to R (configs\default_controls.ltx, "bind wpn_reload kR"); the engine applies
-- that file on every start before the player's user.ltx (x_ray.cpp execUserScript, xr_level_controller.cpp
-- CCC_DefControls). Our scripts never move a stock action: the only key they bind by default is the ping's F8 on
-- chat_team, a multiplayer action single player never uses, and F8 is free in the stock defaults.
-- Testers on vanilla Anomaly had reload on F10. Nothing of ours binds F10: "bind wpn_reload kF10" is G.A.M.M.A.'s
-- Weapon Parts Overhaul (its R is custom22, which reloads through level.press_action). A user.ltx saved by a G.A.M.M.A.
-- game carries that line into whichever game loads the file next.
local modes = dofile("tests/lua/support/modes.lua")
local mode = modes.names()[1]
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
axr_main.callback_add("actor_on_net_destroy")

-- Anomaly 1.5.3 configs\default_controls.ltx, the bind lines in their order. The engine binds "editor kF11" first.
local STOCK = {
	{ "editor", "kF11" },
	{ "accel", "kLSHIFT" }, { "active_jobs", "kP" }, { "artefact", "k7" }, { "back", "kS" }, { "buy_menu", "kB" },
	{ "cam_zoom_out", "kRBRACKET" }, { "cam_zoom_in", "kT" }, { "console", "kGRAVE" }, { "crouch", "kLCONTROL" },
	{ "down", "kDOWN" }, { "drop", "kG" }, { "forward", "kW" }, { "inventory", "kI" }, { "jump", "kSPACE" },
	{ "left", "kLEFT" }, { "llookout", "kQ" }, { "lstrafe", "kA" }, { "pause", "kPAUSE" }, { "quick_use_1", "kF1" },
	{ "quick_use_2", "kF2" }, { "quick_use_3", "kF3" }, { "quick_use_4", "kF4" }, { "quit", "kESCAPE" },
	{ "right", "kRIGHT" }, { "rlookout", "kE" }, { "rstrafe", "kD" }, { "scores", "kTAB" }, { "screenshot", "kF12" },
	{ "sprint_toggle", "kX" }, { "quick_save", "kF5" }, { "quick_load", "kF9" }, { "torch", "kL" },
	{ "show_detector", "kO" }, { "up", "kUP" }, { "use", "kF" }, { "wpn_1", "k1" }, { "wpn_2", "k2" }, { "wpn_3", "k3" },
	{ "wpn_4", "k4" }, { "wpn_5", "k5" }, { "wpn_6", "k6" }, { "wpn_fire", "mouse1" }, { "wpn_firemode_next", "k0" },
	{ "wpn_firemode_prev", "k9" }, { "wpn_func", "kV" }, { "wpn_next", "kY" }, { "wpn_reload", "kR" },
	{ "wpn_zoom", "mouse2" }, { "night_vision", "kN" }, { "custom1", "kNUMPAD1" }, { "custom2", "kNUMPAD2" },
	{ "custom3", "kNUMPAD3" }, { "custom4", "kNUMPAD4" }, { "custom5", "kNUMPAD5" }, { "custom6", "kNUMPAD0" },
	{ "custom13", "k7" }, { "custom14", "k8" }, { "custom15", "kU" }, { "custom17", "kF7" }, { "custom18", "mouse3" },
	{ "safemode", "kB" },
}
-- Engine actions our scripts may bind by default, with the reason: the stock game never uses them.
local OURS = { chat_team = "multiplayer team chat: the co-op ping (coop_hud_ping)" }

-- The engine's binding table as CCC_Bind keeps it: one key per action and slot; a key bound to an action leaves every
-- other action (no single player / multiplayer pair here: chat_team is a "both" action).
local ACTION_ID, ACTION_NAME, KEY_DIK, DIK_KEY = {}, {}, {}, {}
local function action_id(name)
	if not ACTION_ID[name] then
		ACTION_NAME[#ACTION_NAME + 1] = name
		ACTION_ID[name] = #ACTION_NAME
	end
	return ACTION_ID[name]
end
local function dik(key)
	if not KEY_DIK[key] then
		local n = 0
		for _ in pairs(KEY_DIK) do n = n + 1 end
		KEY_DIK[key] = 200 + n
		DIK_KEY[200 + n] = key
	end
	return KEY_DIK[key]
end
local NO_ACTION = 999
local bound = {} -- action name -> key name
local function engine_bind(action, key)
	for other, k in pairs(bound) do
		if k == key and other ~= action then bound[other] = nil end
	end
	bound[action] = key
end
local function default_controls()
	bound = {}
	for _, b in ipairs(STOCK) do engine_bind(b[1], b[2]) end
end

-- 1. The stock defaults: reload is R, and the keys our scripts bind by default are free in them.
default_controls()
local STOCK_BOUND = {}
for action, key in pairs(bound) do STOCK_BOUND[action] = key end
check(STOCK_BOUND.wpn_reload == "kR", "stock defaults: reload is R")
local stock_key = {}
for _, b in ipairs(STOCK) do stock_key[b[2]] = b[1] end

-- 2. Every console command in our scripts that changes a binding: only our actions, only keys free in stock.
local BS = string.char(92)
local function scripts(dir)
	local out = {}
	local pipe = assert(io.popen("dir /b /on " .. dir:gsub("/", BS) .. BS .. "*.script 2>nul"))
	for line in pipe:lines() do
		line = line:gsub("\r", "")
		if line:match("%.script$") then out[#out + 1] = dir .. "/" .. line end
	end
	pipe:close()
	return out
end
local function read(path)
	local f = assert(io.open(path, "rb"), "cannot open " .. path)
	local text = f:read("*a")
	f:close()
	return text
end
-- Console commands that touch bindings, found in Lua source without its comments: { cmd, action, key, where }.
-- A key given by a name (`"bind x " .. NAME`) is the file's `NAME = "kKEY"`; a key that cannot be told is nil.
local function binding_commands(text, where)
	text = text:gsub("%-%-%[(=*)%[.-%]%1%]", ""):gsub("%-%-[^\n]*", "")
	local found = {}
	for cmd, rest in text:gmatch('"([%w_]+) ([^\n]*)') do
		if cmd == "bind" or cmd == "bind_sec" or cmd == "unbind" or cmd == "unbind_sec" then
			local action, tail = rest:match("^([%w_]+)%s*(.*)$")
			local key = tail and tail:match("^(k[%w]+)%s*\"") or tail and tail:match("^(mouse%d)%s*\"")
			if not key and tail then
				local name = tail:match('^"%s*%.%.%s*([%a_][%w_]*)')
				key = name and text:match("\n%s*" .. name .. '%s*=%s*"([%w]+)"')
			end
			found[#found + 1] = { cmd = cmd, action = action, key = key, where = where }
		end
	end
	for cmd in text:gmatch('"(unbindall)"') do found[#found + 1] = { cmd = cmd, where = where } end
	for cmd in text:gmatch('"(default_controls)"') do found[#found + 1] = { cmd = cmd, where = where } end
	return found
end
local function violations(list)
	local bad = {}
	for _, c in ipairs(list) do
		local why
		if c.cmd ~= "bind" and c.cmd ~= "bind_sec" then
			why = "changes the player's bindings (" .. c.cmd .. ")"
		elseif not (c.action and OURS[c.action]) then
			why = "binds the stock action " .. tostring(c.action)
		elseif not c.key then
			why = "binds " .. c.action .. " to a key this test cannot tell"
		elseif stock_key[c.key] then
			why = "binds " .. c.action .. " to " .. c.key .. ", the stock key of " .. stock_key[c.key]
		end
		if why then bad[#bad + 1] = c.where .. ": " .. why end
	end
	return bad
end

-- The scan sees a bind that moves reload (the line G.A.M.M.A. runs), a key taken by name, and none in a comment.
local probe = binding_commands([[
-- exec_console_cmd("bind wpn_reload kF10") in a comment
KEY = "kF5"
exec_console_cmd("bind wpn_reload kF10")
exec_console_cmd("bind chat_team " .. KEY)
exec_console_cmd("default_controls")
]], "probe")
local probe_bad = violations(probe)
check(#probe == 3 and probe[1].action == "wpn_reload" and probe[1].key == "kF10" and probe[2].key == "kF5",
	"the scan reads a literal key and a key given by name, and skips comments")
check(#probe_bad == 3, "the scan refuses a stock action, a stock key and a reset of the controls")

local ours = {}
for _, dir in ipairs({ "gamedata/scripts", "gamedata_gamma/scripts" }) do
	for _, path in ipairs(scripts(dir)) do
		for _, c in ipairs(binding_commands(read(path), path)) do ours[#ours + 1] = c end
	end
end
local bad = violations(ours)
for _, line in ipairs(bad) do print("  " .. line) end
check(#bad == 0, "our scripts bind no stock action and no stock key by default")
local ping_bind
for _, c in ipairs(ours) do
	if c.action == "chat_team" and c.where:match("coop_hud_ping") then ping_bind = c end
end
check(ping_bind and ping_bind.key == "kF8", "the scan finds the ping's default F8 (the scan reads our scripts)")

-- 3. The engine: wpn_reload is the reload action, the stock defaults load before the player's file, and the engine
-- itself binds nothing but the stock "editor kF11".
local controller = read("engine/src/xrGame/xr_level_controller.cpp")
check(controller:find('{"wpn_reload", kWPN_RELOAD, _both}', 1, true) ~= nil, "engine: wpn_reload is kWPN_RELOAD")
check(controller:find('"$game_config$", "default_controls.ltx"', 1, true) ~= nil,
	"engine: default_controls loads the game's default_controls.ltx")
local engine_binds = {}
for cmd in controller:gmatch('Execute%("(bind[^"]*)"%)') do engine_binds[#engine_binds + 1] = cmd end
check(#engine_binds == 1 and engine_binds[1] == "bind editor kF11", "engine: its only own binding is editor F11")
local xray = read("engine/src/xrEngine/x_ray.cpp")
local defaults_at = xray:find('Console->Execute("default_controls");', 1, true)
local user_at = xray:find("Console->ExecuteScript(Console->ConfigFile);", 1, true)
check(defaults_at and user_at and defaults_at < user_at, "engine: the stock defaults, then the player's user.ltx")

-- 4. The ping in a live session on the stock defaults: chat_team gets F8, every stock action keeps its key.
key_bindings = { kCHAT_TEAM = action_id("chat_team"), kWPN_RELOAD = action_id("wpn_reload") }
DIK_keys = { DIK_F8 = dik("kF8"), DIK_F15 = dik("kF15") }
function dik_to_bind(d)
	local key = DIK_KEY[d]
	for action, k in pairs(bound) do
		if k == key then return action_id(action) end
	end
	return NO_ACTION
end
function bind_to_dik(id)
	local key = bound[ACTION_NAME[id]]
	return key and dik(key) or 0
end
local console = {}
function exec_console_cmd(cmd)
	console[#console + 1] = cmd
	local action, key = cmd:match("^bind ([%w_]+) ([%w]+)$")
	if action then engine_bind(action, key) end
end
CUIScriptWnd = {}
function class(name)
	local env = getfenv(2)
	return function(base) env[name] = setmetatable({}, { __index = base }) end
end
get_hud = function() return { AddDialogToRender = function() end, RemoveDialogToRender = function() end } end

start_all()
modes.install(coop_mode, mode)
local ping = load_script("coop_hud_ping")
ping.on_game_start()

local function same_as_stock(except)
	for action, key in pairs(STOCK_BOUND) do
		if action ~= except and bound[action] ~= key then return false, action end
	end
	return true
end

default_controls()
SendScriptCallback("actor_on_first_update")
NOW = NOW + 1000
SendScriptCallback("actor_on_update")
local live = coop.is_live and coop.is_live()
if live then
	check(#console == 1 and console[1] == "bind chat_team kF8" and bound.chat_team == "kF8",
		"a live session on the stock defaults: the ping key is F8")
else
	check(#console == 0, "no live session: no key is bound")
end
local ok, moved = same_as_stock()
check(ok, "every stock action keeps its stock key, reload R among them" .. (moved and (" (moved: " .. moved .. ")") or ""))
check(bound.wpn_reload == "kR", "reload stays on R")

-- A user.ltx from a G.A.M.M.A. game (reload on F10, R on custom22, the ping key on mouse 4): left as the player has it.
SendScriptCallback("actor_on_net_destroy")
default_controls()
engine_bind("wpn_reload", "kF10")
engine_bind("custom22", "kR")
engine_bind("chat_team", "mouse4")
local n0 = #console
SendScriptCallback("actor_on_first_update")
NOW = NOW + 1000
SendScriptCallback("actor_on_update")
check(#console == n0 and bound.wpn_reload == "kF10" and bound.chat_team == "mouse4",
	"the player's own file is never rewritten: no command, his keys stay")
done("default keys " .. mode)
