-- Anomaly Coop F3 task 17 temp test: nobody saves or loads by hand in a co-op session, the stock save modes are
-- neutralized, the host restores from the emergency autosaves coop_auto_N.
-- Real scripts: coop_saves, coop_core_player, coop_menu; real layouts ui_coop_chronicle.xml / ui_coop_saves.xml; real string
-- tables st_coop_saves.xml. The engine, the stock game_autosave_new / ui_main_menu and the file system are stand-ins
-- (menu_stubs.lua). Not shipped. Run: tools\test_lua.cmd saves
dofile("tests/lua/support/menu_stubs.lua")

XML_FILES["ui_coop_chronicle.xml"] = xml_paths(ROOT .. "configs/ui/ui_coop_chronicle.xml")
XML_FILES["ui_coop_saves.xml"] = xml_paths(ROOT .. "configs/ui/ui_coop_saves.xml")

local function read_file(path)
	local fh = io.open(path, "rb")
	if not fh then return nil end
	local s = fh:read("*a")
	fh:close()
	return s
end

local function strings_of(path)
	local t, n = {}, 0
	local src = read_file(path)
	if src then
		for id, text in src:gmatch('<string id="([^"]+)">%s*<text>(.-)</text>') do
			t[id] = text
			n = n + 1
		end
	end
	return t, n
end

-- strings: the real eng tables of the menu and of the saves
STRINGS = strings_of(ROOT .. "configs/text/eng/st_coop_menu.xml")
local SAVES_EN, SAVES_EN_N = strings_of(ROOT .. "configs/text/eng/st_coop_saves.xml")
for k, v in pairs(SAVES_EN) do STRINGS[k] = v end
STRINGS.l01_escape = "Cordon"
STRINGS.l02_garbage = "Garbage"
game = { translate_string = function(id) return STRINGS[id] or id end }

-- ------------------------------------------------------------------ session stand-in
MODE = "off"
INFO = {}
SUSPEND = {} -- every coop.autosave.suspend(on) call, in order
local function set_mode(m)
	MODE = m
	INFO = { phase = m == "off" and "off" or (m == "host" and "hosting" or "live"), active = m ~= "off", host = m == "host",
		client = m == "client", live = m ~= "off", nick = "me", max_players = 8, default_port = 27960, players = {} }
end
set_mode("off")
coop = {
	is_active = function() return MODE ~= "off" end,
	is_host = function() return MODE == "host" end,
	is_client = function() return MODE == "client" end,
	is_live = function() return MODE ~= "off" end,
	saves_open = function() return SAVES_OPEN == true end,
	life_of = function() return LIFE or "alive" end,
	session_info = function() return INFO end,
	-- the engine's pause of the host's autosaves (coop_autosave.cpp): the window holds it, a lease the engine ends itself
	autosave = { suspend = function(on) SUSPEND[#SUSPEND + 1] = on; return true end },
}

-- ------------------------------------------------------------------ callbacks, time events, console
CB = {}
function RegisterScriptCallback(n, f)
	CB[n] = CB[n] or {}
	for _, g in ipairs(CB[n]) do if g == f then return end end -- set semantics, like axr_main.callback_set
	table.insert(CB[n], f)
end
function UnregisterScriptCallback() end
function SendScriptCallback(n, ...) for _, f in ipairs(CB[n] or {}) do f(...) end end
TE, RESETS = {}, {}
function CreateTimeEvent(ev, act, timer, f) TE[ev .. ":" .. act] = { f = f, timer = timer } end
function ResetTimeEvent(ev, act, timer) RESETS[#RESETS + 1] = ev .. ":" .. act end
EXEC = {}
function exec_console_cmd(cmd) EXEC[#EXEC + 1] = cmd end
local function exec_has(prefix)
	for _, c in ipairs(EXEC) do if c:sub(1, #prefix) == prefix then return true end end
	return false
end
HUD = {}
actor_menu = { set_msg = function(_, text) HUD[#HUD + 1] = text end }
LEVEL = true
level = { present = function() return LEVEL end }
db = { actor = { alive = function() return true end } }
axr_main = { config = config_stub() }
CONSOLE = {}
function get_console_cmd(typ, name) return CONSOLE[name] end
FRAME = 1
function device() return { width = 1920, height = 1080, time_continual = function() return NOW end, frame = FRAME } end

-- ------------------------------------------------------------------ the saves folder
FS = { FS_ListFiles = 1, FS_RootOnly = 2, FS_sort_by_modif_down = 5 }
function bit_or(a, b) return a + b end
-- file name (with .scop) -> { modif = sort key, stamp = "dd/mm/yyyy hh:mm", size = bytes, level =, h, mi, d, m, y,
-- bad = the header is bad, truncated = the body is cut: CSavedGameWrapper asserts (FATAL in the engine) }
SAVES = {}
local function add_save(file, modif, extra)
	local s = { file = file, modif = modif, stamp = string.format("23/10/2026 01:%02d", modif % 60), level = "l01_escape",
		y = 2012, m = 3, d = 15, h = 7, mi = 5, size = 4000000 }
	for k, v in pairs(extra or {}) do s[k] = v end
	SAVES[#SAVES + 1] = s
	return s
end
local function save_named(file)
	for _, s in ipairs(SAVES) do if s.file == file then return s end end
end
SORTED = 0
function getFS()
	return {
		file_list_open_ex = function(_, alias, flags, mask)
			local items = {}
			for _, s in ipairs(SAVES) do items[#items + 1] = s end
			local list = {}
			function list:Size() return #items end
			function list:Sort(mode)
				SORTED = SORTED + 1
				if mode == FS.FS_sort_by_modif_down then
					table.sort(items, function(a, b) return a.modif > b.modif end)
				end
			end
			function list:GetAt(i)
				local s = items[i + 1]
				return { NameFull = function() return s.file end, ModifDigitOnly = function() return s.stamp end,
						Size = function() return s.size end }
			end
			return list
		end,
	}
end
function valid_saved_game(name)
	local s = save_named(name .. ".scop")
	return s ~= nil and not s.bad
end
WRAPPED = {}
function CSavedGameWrapper(name)
	WRAPPED[#WRAPPED + 1] = name
	local s = assert(save_named(name .. ".scop"), "R_ASSERT: no saved game " .. name)
	if s.truncated then error("R_ASSERT: Can't find chunk OBJECT_CHUNK_DATA in " .. name) end
	local o = {}
	function o:level_name() return s.level end
	function o:game_time()
		return { get = function(_, y, m, d, h, mi, sec, ms) return s.y, s.m, s.d, s.h, s.mi, 0, 0 end }
	end
	return o
end

-- ------------------------------------------------------------------ stock modules: ui_main_menu, game_autosave_new
MM = {}
ui_main_menu = { main_menu = {} }
MENU_MSG = {}
ui_main_menu.main_menu.SetMsg = function(self, text, sec) MENU_MSG[#MENU_MSG + 1] = text end
ui_main_menu.main_menu.OnButton_load_clicked = function(self) MM[#MM + 1] = "load" end
ui_main_menu.main_menu.OnButton_last_save = function(self) MM[#MM + 1] = "last" end
ui_main_menu.main_menu.OnButton_save_clicked = function(self) MM[#MM + 1] = "save" end
local STOCK_MM = { load = ui_main_menu.main_menu.OnButton_load_clicked, last = ui_main_menu.main_menu.OnButton_last_save }

OPT = { ["other/autosave_timer_new"] = 1 }
ui_options = { get = function(k) return OPT[k] end }
function user_name() return "Strelok" end

-- game_autosave_new.script of the stock Anomaly 1.5.3, verbatim
local STOCK_AUTOSAVE = [[
function on_game_start()
	RegisterScriptCallback("actor_on_first_update",actor_on_first_update)
end

local last_save
function actor_on_first_update()
	last_save = time_global()
	CreateTimeEvent("actor","autosave_new",60,autosave)
end

function option_updated()
	if level.present() then
		last_save = time_global()
	end
end

function autosave()
	local timer = tonumber(ui_options.get("other/autosave_timer_new"))

	if timer and timer >= 1 then
		if (time_global() - last_save) > (timer * 60 * 1000) then
			exec_console_cmd("save " .. (user_name() or "") .. " - tempsave")
			last_save = time_global()
		end
	end

	ResetTimeEvent("actor","autosave_new",60)
	return false
end
]]
local function load_text_module(name, src)
	local header = 'local this = {} ' .. name .. ' = this setmetatable(this, {__index = _G}) setfenv(1, this) '
	assert(loadstring(header .. src, "@" .. name .. ".script"))()
	return _G[name]
end
load_text_module("game_autosave_new", STOCK_AUTOSAVE)
local STOCK_AUTOSAVE_FN = game_autosave_new.autosave

-- coop_main stand-in for coop_core_player (event handlers by name)
HANDLERS = {}
coop_main = {
	add_event_handler = function(name, f) HANDLERS[name] = f end,
	encode = function(t) return t end,
	decode = function(s) return s end,
}

-------------------------------------------------------------------------------
print("== files exist")
local modes = dofile("tests/lua/support/modes.lua")
modes.live(load_module("coop_mode"), load_module)
local saves = load_module("coop_saves")
check(type(saves) == "table", "coop_saves loads")
check(type(saves.list_autosaves) == "function" and type(saves.restore) == "function", "list_autosaves and restore exist")
saves.on_game_start()
saves.on_game_start() -- a second game start in the same Lua state: nothing doubles
check(#(CB.on_before_save_input or {}) == 1 and #(CB.on_before_load_input or {}) == 1, "one save handler and one load handler")

-------------------------------------------------------------------------------
print("== save_input_refused_host_and_client")
for _, who in ipairs({ "host", "client" }) do
	set_mode(who)
	local want = STRINGS["st_coop_saves_auto_" .. who]
	check(want ~= nil and want ~= "", "string st_coop_saves_auto_" .. who .. " exists")
	for _, typ in ipairs({ 1, 2, 3 }) do
		HUD = {}
		local flags = { ret = false }
		SendScriptCallback("on_before_save_input", flags, typ, "Save")
		check(flags.ret == true, who .. ": save input type " .. typ .. " refused")
		check(#HUD == 1 and HUD[1] == want, who .. ": type " .. typ .. " shows st_coop_saves_auto_" .. who)
	end
end

print("== rollback_mode_saves_as_in_stock")
do
	local asked = {}
	coop_mods_core = { to_host = function(verb) asked[#asked + 1] = verb return true end }
	SAVES_OPEN = true
	set_mode("host")
	HUD = {}
	local flags = { ret = false }
	SendScriptCallback("on_before_save_input", flags, 2, "Save")
	check(flags.ret == false and #HUD == 0, "rollback: the host's F5 goes through")
	flags = { ret = false }
	SendScriptCallback("on_before_load_input", 66, 0, flags)
	check(flags.ret == false, "rollback: the host's F7 goes through")
	LIFE = "wounded"
	HUD = {}
	flags = { ret = false }
	SendScriptCallback("on_before_save_input", flags, 2, "Save")
	check(flags.ret == true and HUD[1] == STRINGS.st_coop_saves_not_alive, "rollback: a host who is down does not save")
	LIFE = nil
	check(not STRINGS.st_coop_rollback_warn:find("%%d"), "the real strformat knows %s only")
	coop_rollback = { pending = function() return true end }
	flags = { ret = false }
	SendScriptCallback("on_before_save_input", flags, 2, "Save")
	check(flags.ret == true, "rollback: no save while the group goes back")
	flags = { ret = false }
	SendScriptCallback("on_before_load_input", 66, 0, flags)
	check(flags.ret == true, "rollback: no other load while the group goes back")
	coop_rollback = nil
	set_mode("client")
	HUD = {}
	flags = { ret = false }
	SendScriptCallback("on_before_save_input", flags, 2, "Save")
	check(flags.ret == true and asked[1] == "save_req", "rollback: a client's F5 asks the host")
	check(#HUD == 1 and HUD[1] == STRINGS.st_coop_saves_asked, "rollback: and says so")
	HUD = {}
	flags = { ret = false }
	SendScriptCallback("on_before_save_input", flags, 1, "Save")
	check(flags.ret == true and #asked == 1 and HUD[1] == STRINGS.st_coop_saves_host_only, "rollback: a client's Save window asks nothing")
	HUD = {}
	flags = { ret = false }
	SendScriptCallback("on_before_load_input", 66, 0, flags)
	check(flags.ret == true and HUD[1] == STRINGS.st_coop_saves_host_only, "rollback: a client does not load")
	SAVES_OPEN = false
	coop_mods_core = nil
end

print("== load_input_refused")
for _, who in ipairs({ "host", "client" }) do
	set_mode(who)
	HUD = {}
	local flags = { ret = false }
	SendScriptCallback("on_before_load_input", 65, 33, flags)
	check(flags.ret == true, who .. ": quick load refused")
	check(#HUD == 1 and HUD[1] == STRINGS["st_coop_saves_load_" .. who] and HUD[1] ~= "st_coop_saves_load_" .. who,
		who .. ": the hint is st_coop_saves_load_" .. who)
end

print("== main menu entries refuse in a session")
for _, who in ipairs({ "host", "client" }) do
	set_mode(who)
	MM, HUD, MENU_MSG = {}, {}, {}
	ui_main_menu.main_menu:OnButton_load_clicked()
	ui_main_menu.main_menu:OnButton_last_save()
	ui_main_menu.main_menu:OnButton_save_clicked()
	check(#MM == 0, who .. ": Load, Last save and Save of an old menu do nothing")
	check(#MENU_MSG == 3 and MENU_MSG[1] == STRINGS["st_coop_saves_load_" .. who] and MENU_MSG[2] == MENU_MSG[1]
		and MENU_MSG[3] == STRINGS["st_coop_saves_auto_" .. who] and #HUD == 0,
		who .. ": and say why, on the menu's own message line (the HUD is not drawn under the menu), also for a mouse click")
end

print("== hint goes where the player looks")
set_mode("host")
HUD, MENU_MSG = {}, {}
-- F5 pressed in the open in-game menu: main_menu:OnKeyboard sends main_menu_on_keyboard first, in the same frame
FRAME = FRAME + 1
SendScriptCallback("main_menu_on_keyboard", 63, 1, ui_main_menu.main_menu, true)
SendScriptCallback("on_before_save_input", { ret = false }, 2, "Save")
check(#MENU_MSG == 1 and MENU_MSG[1] == STRINGS.st_coop_saves_auto_host and #HUD == 0, "F5 in the menu: the hint is on the menu's line")
-- one key, one hint: the menu object is dropped after it was used
SendScriptCallback("on_before_save_input", { ret = false }, 2, "Save")
check(#MENU_MSG == 1 and #HUD == 1, "the menu is not used a second time for the same key")
-- the menu was closed (Esc), F5 is pressed in the game in a later frame: over the game, the old menu object is not touched
HUD = {}
SendScriptCallback("main_menu_on_keyboard", 1, 1, ui_main_menu.main_menu, true)
FRAME = FRAME + 1
SendScriptCallback("on_before_save_input", { ret = false }, 2, "Save")
check(#MENU_MSG == 1 and #HUD == 1 and HUD[1] == STRINGS.st_coop_saves_auto_host, "F5 in the game, a frame later: the hint is over the game")
-- a menu without SetMsg falls back to the HUD
HUD = {}
FRAME = FRAME + 1
SendScriptCallback("main_menu_on_keyboard", 63, 1, {}, true)
SendScriptCallback("on_before_save_input", { ret = false }, 3, "Save")
check(#HUD == 1, "a menu without SetMsg: the HUD hint")

print("== no_session_untouched")
set_mode("off")
HUD, MM = {}, {}
local f1, f2 = { ret = false }, { ret = false }
SendScriptCallback("on_before_save_input", f1, 2, "Save")
SendScriptCallback("on_before_load_input", 65, 33, f2)
check(f1.ret == false and f2.ret == false and #HUD == 0, "no session: flags untouched, no hint")
ui_main_menu.main_menu:OnButton_load_clicked()
ui_main_menu.main_menu:OnButton_last_save()
ui_main_menu.main_menu:OnButton_save_clicked()
check(#MM == 3 and MM[1] == "load" and MM[2] == "last" and MM[3] == "save", "no session: the stock Load / Last save / Save run")
-- a flags table that already says ret = true is not touched either
local f3 = { ret = true }
SendScriptCallback("on_before_save_input", f3, 2, "Save")
check(f3.ret == true, "no session: ret stays as another script set it")
-- pending host (host_when_ready) is not a session: the stock load must work for "host after load"
INFO = { active = false, pending_host = 27960, host = false, client = false }
local f4 = { ret = false }
SendScriptCallback("on_before_load_input", 65, 33, f4)
check(f4.ret == false, "a pending host (nothing active yet) may still load")

print("== autosave_new_neutralized")
check(game_autosave_new.autosave ~= STOCK_AUTOSAVE_FN and type(game_autosave_new.autosave) == "function", "autosave is wrapped")
local wrapper = game_autosave_new.autosave
saves.on_game_start()
check(game_autosave_new.autosave == wrapper, "wrapped once")
-- the way the stock script starts its tick (the function value is taken when the event is created, after our wrap)
local function tick_after(ms)
	TE, RESETS, EXEC = {}, {}, {}
	NOW = 100000
	game_autosave_new.actor_on_first_update()
	NOW = NOW + ms
	return TE["actor:autosave_new"].f()
end
set_mode("host")
local r = tick_after(61000)
check(TE["actor:autosave_new"].f == wrapper, "the time event holds the wrapper")
check(not exec_has("save"), "host: timer expired, no save command")
check(r == false and #RESETS == 1 and RESETS[1] == "actor:autosave_new", "host: the tick is rescheduled like the stock one")
set_mode("client")
tick_after(61000)
check(not exec_has("save"), "client: timer expired, no save command")
set_mode("off")
tick_after(30000)
check(not exec_has("save"), "no session: timer not expired yet, no save")
tick_after(61000)
check(exec_has("save Strelok - tempsave"), "no session: the stock autosave still works")
OPT["other/autosave_timer_new"] = 0
tick_after(61000 * 5)
check(not exec_has("save"), "no session, timer 0: nothing")
OPT["other/autosave_timer_new"] = 1
-- no game_autosave_new in this build: no error, and a log line
do
	local keep = _G.game_autosave_new
	_G.game_autosave_new = nil
	LOG = {}
	local ok = pcall(saves.on_game_start)
	check(ok, "no game_autosave_new: on_game_start survives")
	check(log_has("game_autosave_new"), "and says so in the log")
	_G.game_autosave_new = keep
end

print("== stock timer restarts when the session ends")
-- in the session the stock tick does not run its save, so its last_save stays old: right after the session it would write a
-- tempsave at once. The end of the session restarts the stock timer (game_autosave_new.option_updated).
set_mode("host")
TE, RESETS, EXEC = {}, {}, {}
NOW = 100000
game_autosave_new.actor_on_first_update()
SendScriptCallback("actor_on_update")
NOW = NOW + 61000 * 3
TE["actor:autosave_new"].f()
check(not exec_has("save"), "in the session: three minutes, no save")
set_mode("off")
SendScriptCallback("actor_on_update")
TE["actor:autosave_new"].f()
check(not exec_has("save"), "the session just ended: the stock timer counts from now, no tempsave at once")
NOW = NOW + 61000
TE["actor:autosave_new"].f()
check(exec_has("save Strelok - tempsave"), "a minute later the stock timer works again")

print("== client_quicksave_request_gone")
local cp = load_module("coop_core_player")
cp.on_game_start()
check(cp.request_quicksave == nil, "coop_core_player has no request_quicksave")
check(HANDLERS["core.save_req"] == nil and HANDLERS["core.save_res"] == nil, "the events core.save_req / core.save_res are not handled")
check(HANDLERS["core.moving"] == nil, "coop_core_player sends no level-move event of its own: the engine moves the group")
check(pcall(cp.print_status), "print_status still works")
local opts = load_module("coop_menu_options")
local have_quicksave = false
for _, g in ipairs(opts.build_page().gr) do
	for _, o in ipairs(g.gr) do if o.id == "client_quicksave" then have_quicksave = true end end
end
check(not have_quicksave, "the options page has no client_quicksave check box")
local src_cp = read_file(ROOT .. "scripts/coop_core_player.script")
check(not src_cp:find("save_req", 1, true) and not src_cp:find("request_quicksave", 1, true) and not src_cp:find("core/client_quicksave", 1, true),
	"coop_core_player.script: no save request code left")

-------------------------------------------------------------------------------
print("== restore_list")
SAVES = {}
add_save("coop_auto_1.scop", 100)
add_save("quicksave.scop", 400)
add_save("Strelok - quicksave_1.scop", 450)
add_save("coop_auto_2.scop", 300, { level = "l02_garbage", h = 21, mi = 40 })
add_save("coop_auto_x.scop", 500)
add_save("coop_auto_03.scop", 510)
add_save("Coop_Auto_4.scop", 520)
add_save("coop_auto_5.scop.bak", 530)
set_mode("host")
WRAPPED, SORTED = {}, 0
local list = saves.list_autosaves()
check(SORTED >= 1, "the folder is asked newest first")
local names = {}
for i, e in ipairs(list) do names[i] = e.name end
check(table.concat(names, ",") == "coop_auto_2,coop_auto_1", "coop_auto_2 (newer), coop_auto_1; quicksave and other names left out (" .. table.concat(names, ",") .. ")")
check(list[1].slot == 2 and list[1].file_time == "23/10/2026 01:00" and list[1].size == 4000000 and list[1].damaged == false
	and list[2].slot == 1, "listed: name, slot, file_time, size")
check(list[1].level == nil and list[1].game_time_str == nil and #WRAPPED == 0,
	"the list opens no save: no level, no game time, no CSavedGameWrapper")
local d = saves.details(list[1])
check(d == list[1] and d.level == "l02_garbage" and d.level_text == "Garbage" and d.game_time_str == "15/03/2012 21:40"
	and #WRAPPED == 1 and WRAPPED[1] == "coop_auto_2", "details(entry): level, level_text, game_time_str, only for that entry")
saves.details(list[1])
check(#WRAPPED == 1, "details are read once")
saves.details(list[2])
check(list[2].level == "l01_escape" and list[2].level_text == "Cordon" and list[2].game_time_str == "15/03/2012 07:05" and #WRAPPED == 2,
	"second entry on its own request")
SAVES = {}
check(#saves.list_autosaves() == 0, "no autosave at all (the engine module is not there yet): an empty list, no error")
add_save("quicksave.scop", 1)
check(#saves.list_autosaves() == 0, "only a quicksave: still empty")

print("== restore_list: a truncated or damaged file")
SAVES = {}
add_save("coop_auto_1.scop", 100)
add_save("coop_auto_2.scop", 300, { size = 40, truncated = true }) -- cut right after the header: far below any real save
add_save("coop_auto_3.scop", 200, { bad = true, truncated = true }) -- big enough, but the header is not a saved game
add_save("coop_auto_4.scop", 150, { truncated = true }) -- header and size look fine, the body is cut (the stock assert)
WRAPPED = {}
list = saves.list_autosaves()
names = {}
for i, e in ipairs(list) do names[i] = e.name end
check(table.concat(names, ",") == "coop_auto_2,coop_auto_3,coop_auto_4,coop_auto_1", "all four are listed, newest first (" .. table.concat(names, ",") .. ")")
check(list[1].damaged == true and list[2].damaged == false and list[3].damaged == false and list[4].damaged == false,
	"too small: damaged at once; the others only show when they are looked at")
check(#WRAPPED == 0, "opening the list builds no CSavedGameWrapper, whatever the files look like")
saves.details(list[1])
check(#WRAPPED == 0 and list[1].level == nil, "a file below the smallest plausible size is never opened")
saves.details(list[2])
check(#WRAPPED == 0 and list[2].damaged == true, "a header that is not a saved game: damaged, never opened")
local okd = pcall(saves.details, list[3])
check(okd and list[3].damaged == true and #WRAPPED == 1 and WRAPPED[1] == "coop_auto_4",
	"a wrapper that fails (a Lua error here): no error out, the entry is damaged")
saves.details(list[4])
check(list[4].damaged == false and list[4].level == "l01_escape" and #WRAPPED == 2, "the good one next to them is read normally")

print("== restore")
SAVES = {}
add_save("coop_auto_1.scop", 100)
add_save("coop_auto_2.scop", 300)
add_save("quicksave.scop", 400)
add_save("coop_auto_3.scop", 200, { size = 12 })
add_save("coop_auto_4.scop", 250, { bad = true })
set_mode("host")
EXEC = {}
local ok, why = saves.restore("coop_auto_2")
check(ok == true and EXEC[#EXEC] == "load coop_auto_2", "host: load coop_auto_2")
EXEC = {}
for _, bad in ipairs({ "quicksave", "coop_auto_9", "coop_auto_2 ; quit", "coop_auto_02", "", 5 }) do
	ok, why = saves.restore(bad)
	check(ok == false and #EXEC == 0, "restore refuses '" .. tostring(bad) .. "' (" .. tostring(why) .. ")")
end
ok, why = saves.restore("coop_auto_3")
check(ok == false and why == "damaged" and #EXEC == 0, "restore refuses a file that is too small (" .. tostring(why) .. ")")
ok, why = saves.restore("coop_auto_4")
check(ok == false and why == "damaged" and #EXEC == 0, "restore refuses a file with a bad header (" .. tostring(why) .. ")")
ok, why = saves.restore("coop_auto_9")
check(ok == false and why == "missing", "restore refuses a file that is not in the folder")
set_mode("client")
ok, why = saves.restore("coop_auto_2")
check(ok == false and why == "not_host" and #EXEC == 0, "client: restore refused")
set_mode("off")
ok, why = saves.restore("coop_auto_2")
check(ok == false and why == "not_host" and #EXEC == 0, "no session: restore refused")

-------------------------------------------------------------------------------
print("== Restore button and window")
MENU = { calls = {} }
function MENU:ShowDialog() self.shown = true end
function MENU:HideDialog() self.shown = false end
function MENU:Show(b) self.visible = b end
MENU.cb = {}
function MENU:AddCallback(n, ev, f, obj) self.cb[n .. "#" .. ev] = { f = f, obj = obj } end
MENU.shown = true
local cm = load_module("coop_menu")
local function open_window()
	MENU.shown = true
	cm.on_main_menu_init(MENU)
	MENU.cb["btn_coop#17"].f(MENU)
	return MENU.coop_menu_dlg
end

set_mode("off")
local dlg = open_window()
check(dlg ~= nil, "the Co-op window opens")
-- The window goes back from its timeline (tests\lua\test_menu.lua); the list window of this script is reached by open_restore.
local function open_list()
	dlg.restore_dlg = saves.open_restore(dlg)
end
set_mode("host")

-- open the list
SAVES = {}
add_save("coop_auto_1.scop", 100)
add_save("quicksave.scop", 400)
add_save("coop_auto_2.scop", 300, { level = "l02_garbage" })
EXEC, WRAPPED = {}, {}
open_list()
local rd = dlg.restore_dlg
check(rd ~= nil and rd.shown, "the restore window opens")
check(not dlg.shown, "over the Co-op window")
check(#MISSING_PATHS == 0, "every xml path exists (" .. table.concat(MISSING_PATHS, ", ") .. ")")
check(rd.rows[1].shown and rd.rows[2].shown and not rd.rows[3].shown, "two rows, newest first")
check(rd.rows[1].text:find("coop_auto_2", 1, true) and rd.rows[1].text:find("23/10/2026 01:00", 1, true)
	and rd.rows[2].text:find("coop_auto_1", 1, true) and rd.rows[2].text:find("23/10/2026 01:40", 1, true),
	"row text: name and the time the file was written")
check(not rd.rows[1].text:find("Garbage", 1, true) and #WRAPPED == 0, "opening the window reads no save (no level in the rows)")
check(rd.empty.shown == false, "the empty note is hidden")
check(rd.btn_confirm.enabled == false and rd.confirm.text == "", "nothing selected: no confirm")
click(rd, "btn_confirm")
check(#EXEC == 0, "confirm without a selection loads nothing")
click(rd, "btn_row_2")
check(rd.btn_confirm.enabled == true and rd.confirm.text:find("coop_auto_1", 1, true) ~= nil, "a selected row asks for confirmation")
check(#WRAPPED == 1 and WRAPPED[1] == "coop_auto_1", "the details of the selected row are read, only that one")
check(#EXEC == 0, "selecting alone loads nothing")
click(rd, "btn_row_1")
check(rd.confirm.text:find("coop_auto_2", 1, true) ~= nil and rd.confirm.text:find("Garbage", 1, true) ~= nil
	and rd.confirm.text:find("15/03/2012 07:05", 1, true) ~= nil and rd.confirm.text:find("23/10/2026 01:00", 1, true) ~= nil,
	"the confirmation names the chosen save, its level, its game time and when the file was written")
click(rd, "btn_row_2")
check(#WRAPPED == 2, "a row looked at again is not read again")
-- back
click(rd, "btn_back")
check(not rd.shown and dlg.shown and dlg.visible ~= false, "Back returns to the Co-op window")
-- open again, confirm
open_list()
rd = dlg.restore_dlg
click(rd, "btn_row_1")
click(rd, "btn_confirm")
check(#EXEC == 1 and EXEC[1] == "load coop_auto_2", "confirm: load coop_auto_2")
check(not rd.shown, "the restore window is closed after the load")

-- a damaged file in the list: shown as damaged, never opened, cannot be confirmed
SAVES = {}
add_save("coop_auto_1.scop", 100)
add_save("coop_auto_2.scop", 300, { size = 40, truncated = true })
add_save("coop_auto_3.scop", 200, { bad = true, truncated = true })
EXEC, WRAPPED = {}, {}
set_mode("host")
open_list()
rd = dlg.restore_dlg
check(rd.rows[1].text:find(STRINGS.st_coop_saves_restore_row_damaged, 1, true) ~= nil
	and not rd.rows[3].text:find(STRINGS.st_coop_saves_restore_row_damaged, 1, true), "a file that is too small is marked in its row")
check(#WRAPPED == 0, "the window with a damaged newest file builds no wrapper")
click(rd, "btn_row_1")
check(rd.confirm.text == STRINGS.st_coop_saves_restore_failed_damaged and rd.btn_confirm.enabled == false and #WRAPPED == 0,
	"selecting it: the reason, no confirm, still no wrapper")
click(rd, "btn_confirm")
check(#EXEC == 0, "nothing to confirm")
click(rd, "btn_row_2")
check(rd.confirm.text == STRINGS.st_coop_saves_restore_failed_damaged and rd.btn_confirm.enabled == false and #WRAPPED == 0
	and rd.rows[2].text:find(STRINGS.st_coop_saves_restore_row_damaged, 1, true) ~= nil,
	"a bad header shows up on selection: damaged, no wrapper, the row is marked")
click(rd, "btn_row_3")
check(rd.btn_confirm.enabled == true and #WRAPPED == 1, "the good one is still restorable after the bad ones")
click(rd, "btn_back")
SAVES = {}
add_save("coop_auto_1.scop", 100)
add_save("coop_auto_2.scop", 300)

-- the file is gone / the session ended between the list and the confirm
set_mode("host")
open_list()
rd = dlg.restore_dlg
click(rd, "btn_row_1")
SAVES = {}
EXEC = {}
click(rd, "btn_confirm")
check(#EXEC == 0 and rd.confirm.text == STRINGS.st_coop_saves_restore_failed_missing, "a vanished file: no load, the reason shown")
check(rd.shown, "the window stays open")
add_save("coop_auto_2.scop", 300)
set_mode("client")
click(rd, "btn_confirm")
check(#EXEC == 0 and rd.confirm.text == STRINGS.st_coop_saves_restore_failed_not_host, "session turned into a client: refused")
click(rd, "btn_back")

-- no autosaves yet
set_mode("host")
SAVES = {}
dlg:Refresh()
open_list()
rd = dlg.restore_dlg
check(rd.empty.shown and not rd.rows[1].shown and rd.btn_confirm.enabled == false, "no autosaves yet: the note, no rows")
check(rd.empty.text ~= "" or STRINGS.st_coop_saves_restore_none ~= nil, "the empty note has a string")
-- escape goes back
rd:OnKeyboard(DIK_keys.DIK_ESCAPE, ui_events.WINDOW_KEY_PRESSED)
check(not rd.shown and dlg.shown, "Escape in the restore window goes back")

print("== window closes the stale menu when the session started while it was open")
set_mode("off")
dlg = open_window()
set_mode("host")
EXEC = {}
MENU.shown = false
dlg:Close()
check(exec_has("main_menu off") and MENU.shown == false, "session started under the open menu: Close ends the menu, not back to the old list")
set_mode("host")
dlg = open_window() -- the menu was opened inside a session: its list is already right
EXEC = {}
MENU.shown = false
dlg:Close()
check(not exec_has("main_menu off") and MENU.shown == true, "menu opened inside the session: Close goes back to it")
set_mode("off")
dlg = open_window()
EXEC = {}
MENU.shown = false
dlg:Close()
check(not exec_has("main_menu off") and MENU.shown == true, "no session: Close goes back as before")
-- a client who connected from the in-game menu: the world changes under it anyway, the old menu is left as it was
set_mode("off")
dlg = open_window()
set_mode("client")
EXEC = {}
MENU.shown = false
dlg:Close()
check(not exec_has("main_menu off") and MENU.shown == true, "a client connecting from the in-game menu: Close goes back as before")

print("== the autosaves pause while the restore window is open (F3 T12 fix round 1, review I1)")
SAVES = {}
add_save("coop_auto_1.scop", 100)
add_save("coop_auto_2.scop", 300)
set_mode("host")
SUSPEND, EXEC = {}, {}
open_list()
rd = dlg.restore_dlg
check(SUSPEND[#SUSPEND] == true, "opening the window pauses the autosaves")
local n_susp = #SUSPEND
rd:Update()
check(#SUSPEND == n_susp + 1 and SUSPEND[#SUSPEND] == true, "the window renews the pause every frame")
click(rd, "btn_row_1")
check(SUSPEND[#SUSPEND] == true and #EXEC == 0, "selecting a row keeps the pause")
click(rd, "btn_back")
check(SUSPEND[#SUSPEND] == false, "Back lets the pause go")

-- closed some other way (the main menu switched off, a hide from outside): nothing renews the pause, the engine's lease ends it
open_list()
rd = dlg.restore_dlg
rd:HideDialog()
n_susp = #SUSPEND
rd:Update()
check(#SUSPEND == n_susp, "a window that is not shown renews nothing")

-- the load: the pause is let go after the command is given (the engine starts the interval afresh)
open_list()
rd = dlg.restore_dlg
click(rd, "btn_row_1")
EXEC = {}
click(rd, "btn_confirm")
check(EXEC[1] == "load coop_auto_2" and SUSPEND[#SUSPEND] == false, "after the load command the pause is let go")

-- restore() alone, without the window
SUSPEND, EXEC = {}, {}
local okr = saves.restore("coop_auto_2")
check(okr == true and SUSPEND[#SUSPEND] == false, "restore() lets the pause go")
SUSPEND, EXEC = {}, {}
okr = saves.restore("coop_auto_9")
check(okr == false and #SUSPEND == 0, "a refused restore touches nothing")

-- an exe whose coop table has no autosave: the window works as before
local autosave_api = coop.autosave
coop.autosave = nil
open_list()
rd = dlg.restore_dlg
check(rd ~= nil and rd.shown, "no coop.autosave: the window still opens")
rd:Update()
click(rd, "btn_back")
check(not rd.shown, "and closes")
coop.autosave = autosave_api

-------------------------------------------------------------------------------
print("== strings and layout")
local HEADER = '<?xml version="1.0" encoding="windows-1251"?>'
local function uniform_line_ends(text)
	local _, crlf = text:gsub("\r\n", "")
	local _, lf = text:gsub("\n", "")
	return crlf == 0 or crlf == lf
end
local eng_ids, rus_ids = {}, {}
for _, lang in ipairs({ "eng", "rus" }) do
	local path = ROOT .. "configs/text/" .. lang .. "/st_coop_saves.xml"
	local raw = read_file(path)
	check(raw ~= nil, lang .. ": st_coop_saves.xml exists")
	if raw then
		check(raw:sub(1, #HEADER) == HEADER, lang .. ": windows-1251 header")
		check(uniform_line_ends(raw), lang .. ": uniform line ends")
		local t, n = strings_of(path)
		check(n == 27, lang .. ": " .. n .. " strings")
		for id, text in pairs(t) do
			(lang == "eng" and eng_ids or rus_ids)[id] = true
			if text:find("^%s*$") then check(false, lang .. ": " .. id .. " is empty") end
			if lang == "rus" then
				if not text:find("[\192-\255]") or text:find("[\208\209][\128-\191]") then
					check(false, "rus: " .. id .. " is not cp1251 Cyrillic")
				end
			elseif text:find("[\128-\255]") then
				check(false, "eng: " .. id .. " has non-ASCII bytes")
			end
		end
	end
end
local diff = {}
for id in pairs(eng_ids) do if not rus_ids[id] then diff[#diff + 1] = id end end
for id in pairs(rus_ids) do if not eng_ids[id] then diff[#diff + 1] = id end end
check(#diff == 0, "rus and eng have the same ids (" .. table.concat(diff, ",") .. ")")
local rus_raw = read_file(ROOT .. "configs/text/rus/st_coop_saves.xml") or ""
check(rus_raw:find("\202\238\238\239\229\240\224\242\232\226", 1, true) ~= nil, "rus: the hints start with the cp1251 word for Co-op")

-- every id the scripts and layouts use
local used = {}
local function collect(path, pat, prefix)
	local src = read_file(path) or ""
	for key in src:gmatch(pat) do
		if key:sub(-1) ~= "_" then used[(prefix or "") .. key] = path end -- a prefix completed at run time: the reasons below
	end
end
collect(ROOT .. "scripts/coop_saves.script", 'text%("([%w_]+)"', "st_coop_saves_")
collect(ROOT .. "scripts/coop_saves.script", 'hint%("([%w_]+)"', "st_coop_saves_")
collect(ROOT .. "scripts/coop_saves.script", '"(st_coop_saves_[%w_]+)"')
collect(ROOT .. "configs/ui/ui_coop_saves.xml", ">(st_coop_[%w_]+)<")
collect(ROOT .. "scripts/coop_menu.script", 'text%("([%w_]+)"', "st_coop_saves_")
local absent, n_used = {}, 0
for id, where in pairs(used) do
	n_used = n_used + 1
	if not eng_ids[id] and not (strings_of(ROOT .. "configs/text/eng/st_coop_menu.xml"))[id] then absent[#absent + 1] = id .. " (" .. where .. ")" end
end
check(n_used >= 6 and #absent == 0, n_used .. " ids used by the scripts and layouts exist (" .. table.concat(absent, ", ") .. ")")
-- the failure reasons restore() can give all have a string
for _, why in ipairs({ "not_host", "bad_name", "missing", "damaged" }) do
	check(eng_ids["st_coop_saves_restore_failed_" .. why], "string for the restore failure '" .. why .. "'")
end
-- and the reasons delete() can give (the Co-op window shows them)
for _, why in ipairs({ "in_session", "running", "bad_name", "not_of_game", "missing", "locked" }) do
	check(eng_ids["st_coop_saves_delete_failed_" .. why], "string for the delete failure '" .. why .. "'")
end

print("== domains")
local dom = ini_over(ROOT .. "configs/coop_domains_checkpoints.ltx")
check(dom:line_exist("view", "coop_saves"), "coop_saves is a view script (runs on every machine)")

print("== engine: the menu list")
local engine_src = read_file("engine/src/xrGame/ui/UIMMShniaga.cpp")
if engine_src then
	check(engine_src:find("coop::mgr().active()", 1, true) ~= nil, "UIMMShniaga.cpp asks the co-op session")
	for _, name in ipairs({ "btn_save", "btn_load", "btn_lastsave" }) do
		check(engine_src:find('"' .. name .. '"', 1, true) ~= nil, "UIMMShniaga.cpp hides " .. name)
	end
	check(engine_src:find("btn_originals", 1, true) == nil and engine_src:find("btn_options", 1, true) == nil,
		"and only the save and load entries")
else
	print("  (engine sources not found: skipped)")
end

print("== the ring of a game: coop.autosave.parse_slot, the local rule on an old exe")
do
	SAVES = {}
	add_save("coop_auto_6ae366d4-db00_2.scop", 500)
	add_save("coop_auto_3.scop", 400)
	add_save("quicksave.scop", 300)
	add_save("coop_auto_tmp.scop", 200)
	local function names()
		local t = {}
		for _, e in ipairs(saves.list_autosaves()) do t[e.name] = e.slot end
		return t
	end
	local n = names()
	check(n.coop_auto_3 == 3 and n["coop_auto_6ae366d4-db00_2"] == nil and n.quicksave == nil, "an exe without parse_slot: the old ring, the local rule")
	coop.autosave.parse_slot = function(stem) return stem:match("^coop_auto_6ae366d4%-db00_(%d+)$") and tonumber(stem:match("(%d+)$")) or nil end
	n = names()
	check(n["coop_auto_6ae366d4-db00_2"] == 2 and n.coop_auto_3 == nil, "with the game set: the engine's rule, the running game's ring")
	set_mode("host")
	EXEC = {}
	local ok3, why3 = saves.restore("quicksave")
	check(ok3 == false and why3 == "bad_name" and #EXEC == 0, "restore without a game: autosaves only")
	check(saves.restore("coop_auto_6ae366d4-db00_2") == true and EXEC[#EXEC] == "load coop_auto_6ae366d4-db00_2", "a slot of the ring")
	coop_game_settings = { game_of_save = function(stem) return (stem == "quicksave" or stem == "coop_auto_3") and "g1" or nil end }
	ok3, why3 = saves.restore("quicksave", "g2")
	check(ok3 == false and why3 == "bad_name", "a save of another game is refused")
	check(saves.restore("quicksave", "g1") == true and EXEC[#EXEC] == "load quicksave", "a save of the running game goes back like an autosave")
	check(saves.restore("coop_auto_3", "g1") == true and EXEC[#EXEC] == "load coop_auto_3", "and so does an old slot of the same game: the chronicle shows it through its block")
	coop.autosave.parse_slot = function() error("boom") end
	check(names().coop_auto_3 == 3, "a parse_slot that fails: the local rule")
	coop.autosave.parse_slot = nil
	coop_game_settings = nil
	set_mode("off")
	check(type(saves.hold) == "function", "the pause of the autosaves is there for the window's confirmation")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
