-- Anomaly Coop Lua test harness (not shipped): a build's values of a player's own MCM options (coop_option_class,
-- coop_option_defaults). The declarations of the test, two machines' files in memory and on the disk, the engine's ini
-- objects, the build's real ui_mcm.get / set, Lua states of a game and two games on one machine, the G.A.M.M.A.
-- declaration's menu entries and the mod's own reading of the option. Returns its functions and values; the state the
-- tests set or read as it changes (the faults, the counters) is a field of the returned table.
local H = {}
MODE = "host"
dofile("tests/lua/support/stubs.lua")
install_sync_stubs(coop)
dofile("tests/lua/support/script_sets.lua")
dofile("tests/lua/support/mod_source.lua")
local modes = dofile("tests/lua/support/modes.lua")
local decls = dofile("tests/lua/support/option_decls.lua")
local SCRATCH = dofile("tests/lua/support/scratch.lua")

load_script_file("coop_util")
load_script_file("coop_mode")
local oc = load_script_file("coop_option_class")
local ov = load_script_file("coop_option_values")
load_script_file("coop_option_choice")


-------------------------------------------------------------------------------
-- The declarations of the test: files in the scratch folder, read through ini_file as the game reads configs\
-------------------------------------------------------------------------------
local scratch_files = {}
local ini_file0 = ini_file
ini_file = function(name)
	local path = scratch_files[name]
	if not path then return ini_file0(name) end
	local real = our_file
	our_file = function(kind, n)
		if n == name then return path end
		return real(kind, n)
	end
	local ok, ini = pcall(ini_file0, name)
	our_file = real
	assert(ok, ini)
	return ini
end

local function declaration(name, lines)
	local path = SCRATCH .. name
	local fh = assert(io.open(path, "wb"))
	fh:write(table.concat(lines, "\n"))
	fh:close()
	scratch_files[name] = path
	return name
end

local function logged(...)
	local parts = { ... }
	for _, line in ipairs(LOG) do
		local all = true
		for _, p in ipairs(parts) do
			if not line:find(p, 1, true) then all = false end
		end
		if all then return true end
	end
	return false
end

local A = declaration("coop_content_test_look.ltx", {
	"[content]", "name = Test Look",
	"[options_player]", "tdef/look/*",
	"[options_decider]", "tdef/rule/*",
	"[options_player_default]",
	"tdef/look/shine = bool false mod true             ; the build's value",
	"tdef/look/glow = number 3 mod 5 in 1..10",
	"tdef/look/level = number 2.0 mod 1 in 1|2      ; a number list: kept as the number",
	"tdef/look/mode = text 1 mod 2 in 2|1",
	"tdef/look/bare = false                   ; no type",
	"tdef/look/table = table {}               ; a type outside the scheme",
	"tdef/look/num = number 3 mod 1                 ; a number without bounds or list",
	"tdef/look/opacity = number 999 mod 5 in 1..10  ; beyond its own bounds",
	"tdef/look/item = text 01 mod 2 in 2|1          ; not one of its own values",
	"tdef/look/flag = bool maybe mod true",
	"tdef/look/flag2 = bool true mod false in 0..1      ; true or false take no bounds",
	"tdef/look/wrong = number 5 mod 4 in 10..1      ; bounds upside down",
	"tdef/rule/loot = number 2 mod 1 in 0..100      ; the decider's option: refused",
	"tdef/look/* = bool false mod true                 ; a prefix: refused",
	"tdef/look/empty =",
	"tdef/look/no_mod = bool false",
	"tdef/look/bad_mod = number 3 mod 11 in 1..10",
})
local B = declaration("coop_content_test_other.ltx", {
	"[content]", "name = Test Other",
	"[options_player_default]",
	"tdef/look/shine = bool true mod true              ; declared twice: the first file's value stays",
})
-- the same build later: its value of the option changed
local A2 = declaration("coop_content_test_look_later.ltx", {
	"[content]", "name = Test Look",
	"[options_player]", "tdef/look/*",
	"[options_decider]", "tdef/rule/*",
	"[options_player_default]",
	"tdef/look/shine = bool true mod true",
})
-- one value only, as the G.A.M.M.A. declaration has
local S = declaration("coop_content_test_single.ltx", {
	"[content]", "name = Test Single",
	"[options_player]", "tdef/look/*",
	"[options_player_default]",
	"tdef/look/shine = bool false mod true",
})
-- a text option without a list
local T = declaration("coop_content_test_text.ltx", {
	"[content]", "name = Test Text",
	"[options_player]", "tdef/look/*",
	"[options_player_default]",
	"tdef/look/name = text x y mod x",
})

-- the declared lines refused when the declarations are read, each with its reason
local REFUSED = {
	{ "tdef/look/bare", "not '<type> <value>'" },
	{ "tdef/look/table", "not '<type> <value>'" },
	{ "tdef/look/num", "a number takes its bounds" },
	{ "tdef/look/opacity", "out of the option's bounds 1..10" },
	{ "tdef/look/item", "not one of the option's values" },
	{ "tdef/look/flag", "not true or false" },
	{ "tdef/look/flag2", "true or false take no bounds" },
	{ "tdef/look/wrong", "bounds not '<min>..<max>'" },
	{ "tdef/rule/loot", "not player" },
	{ "tdef/look/*", "one exact MCM path" },
	{ "tdef/look/empty", "one exact MCM path" },
	{ "tdef/look/no_mod", "mod default" },
	{ "tdef/look/bad_mod", "out of the option's bounds" },
	{ "tdef/look/shine", "declared twice" },
}


-------------------------------------------------------------------------------
-- 3. A machine: axr_options.ltx and the module's own file, each in memory (the ini object) and on the disk apart
-------------------------------------------------------------------------------
local function ltx_text(data)
	local out = {}
	local sections = {}
	for s in pairs(data) do sections[#sections + 1] = s end
	table.sort(sections)
	for _, s in ipairs(sections) do
		out[#out + 1] = "[" .. s .. "]"
		local keys = {}
		for k in pairs(data[s]) do keys[#keys + 1] = k end
		table.sort(keys)
		for _, k in ipairs(keys) do out[#out + 1] = k .. " = " .. data[s][k] end
	end
	return table.concat(out, "\r\n") .. "\r\n"
end

local function ltx_read(path)
	local fh = io.open(path, "rb")
	if not fh then return {} end
	local text = fh:read("*a")
	fh:close()
	local data, current = {}, nil
	for line in text:gmatch("[^\r\n]+") do
		local s = line:match("^%[(.-)%]")
		if s then
			current = {}
			data[s] = current
		else
			local k, v = line:match("^(.-) = (.*)$")
			if k then current[k] = v end
		end
	end
	return data
end

local function ltx_write(path, data)
	local fh = assert(io.open(path, "wb"))
	fh:write(ltx_text(data))
	fh:close()
end

-- The build's ini_file_ex of axr_options.ltx (GAMMA's _g_patches: an ini_file, no cache): save_as is the engine's
-- (true / false: written or not), save calls it and drops the answer. `fail`: "refuse" the disk refuses the write,
-- "raise" the save raises, "silent" save_as answers nothing. `raise_on`: a write of this key raises.
local BASE = {}
function BASE.r_value(self, s, k, typ, def)
	if self.read_raise_on == k then error("the read of " .. k .. " failed") end
	local v = self.data[s] and self.data[s][k]
	if v == nil then return def end
	if typ == 1 then return v == "true" or v == "1" or v == "yes" or v == "on" end
	if typ == 2 then return tonumber(v) or def end
	return v
end
function BASE.w_value(self, s, k, val)
	if self.raise_on == k then error("the write of " .. k .. " failed") end
	self.writes = self.writes + 1
	self.data[s] = self.data[s] or {}
	self.data[s][k] = val ~= nil and tostring(val) or ""
end
function BASE.save_as(self, fname)
	self.saves = self.saves + 1
	if self.fail == "raise" then error("the disk is gone") end
	if self.fail == "refuse" then return false end
	if self.meanwhile then self.meanwhile() end -- another game writes while this one saves
	ltx_write(fname, self.data)
	if self.fail == "silent" then return nil end
	return true
end
function BASE.save(self) BASE.save_as(self, self.fname) end
function BASE.r_string_ex(self, s, k) return self.data[s] and self.data[s][k] or nil end
function BASE.line_exist(self, s, k)
	if self.read_raise_on == k then error("the read of " .. k .. " failed") end
	return self.data[s] ~= nil and self.data[s][k] ~= nil
end
function BASE.section_exist(self, s) return self.data[s] ~= nil end
function BASE.r_string(self, s, k)
	if self.read_raise_on == k then error("the read of " .. k .. " failed") end
	return self.data[s][k]
end

ini_file_ex = {}
local function stock_class() -- a new Lua state: the class as the build defines it, before coop_settings hooks it
	for k in pairs(ini_file_ex) do ini_file_ex[k] = nil end
	for k, v in pairs(BASE) do ini_file_ex[k] = v end
end
local MT = { __index = function(_, k) return ini_file_ex[k] end } -- luabind: methods looked up on the class at call time

-- The module's own file: its text read from the disk (io.open) and parsed by the engine (create_ini_file, no cached
-- copy), written by save_as, its reads of the text counted in OWN_READS. MARKS_FAIL: "refuse" the disk refuses every
-- save; "read" a read of the section or a line raises, "line" of a line only; "open" the file cannot be opened. w_string of a name the section has stops the
-- engine (CInifile::w_string, R_ASSERT2 on eOverrideNames): counted in NATIVE_STOPS, and set_override_names is not taken
-- into account, so nothing may rely on it.
local OWN = "coop_option_defaults.ltx"
H.GAME_CONFIG = SCRATCH -- $game_config$ of the machine in play
H.MARKS_FAIL = nil
H.NATIVE_STOPS, H.OVERRIDE_ASKED, H.OWN_SAVES, H.OWN_READS = 0, 0, 0, 0
H.OWN_CACHE = nil -- the engine's cached text of the own file in the game in play
local function ltx_parse(text)
	local data, current = {}, nil
	for line in text:gmatch("[^\r\n]+") do
		local sec = line:match("^%[(.-)%]")
		if sec then
			current = data[sec] or {}
			data[sec] = current
		elseif current then
			local k, v = line:match("^(.-) = (.*)$")
			if k then current[k] = v end
		end
	end
	return data
end
create_ini_file = function(text)
	local ini = { data = ltx_parse(text), readonly = true }
	function ini.set_override_names(_, v) if v then H.OVERRIDE_ASKED = H.OVERRIDE_ASKED + 1 end end
	function ini.set_readonly(self, v) self.readonly = v end
	function ini.save_at_end() end
	function ini.section_exist(self, s)
		if H.MARKS_FAIL == "read" then error("the ini cannot be read") end
		return self.data[s] ~= nil
	end
	function ini.line_exist(self, s, k)
		if H.MARKS_FAIL == "read" or H.MARKS_FAIL == "line" then error("the ini cannot be read") end
		return self.data[s] ~= nil and self.data[s][k] ~= nil
	end
	function ini.r_string(self, s, k) return self.data[s][k] end
	function ini.w_string(self, s, k, v)
		assert(not self.readonly, "the ini is read only")
		if self.data[s] and self.data[s][k] ~= nil then
			H.NATIVE_STOPS = H.NATIVE_STOPS + 1
			error("name[" .. k .. "] already exist in section[" .. s .. "]")
		end
		self.data[s] = self.data[s] or {}
		self.data[s][k] = v
	end
	function ini.remove_line(self, s, k)
		assert(self.data[s] and self.data[s][k] ~= nil, "Cannot find line")
		self.data[s][k] = nil
	end
	function ini.save_as(self, fname)
		H.OWN_SAVES = H.OWN_SAVES + 1
		if H.MARKS_FAIL == "refuse" then
			return false
		end
		H.OWN_CACHE = nil -- CInifile::save_as drops the cached copy of the file it writes
		ltx_write(fname, self.data)
		return true
	end
	return ini
end
local ini_file_decls = ini_file
-- ini_file by name: the engine's cached copy (CInifile::CachedData, one a process): the file as the disk had it at the
-- first open in this game; only this game's own save_as of the file drops the copy, another game's save does not
-- axr_options.ltx by name: the engine reads the disk again at each open (OptionsFileAccess drops the cached copy of that
-- file). The object saves the disk's text it read plus its own writes; the save follows the game's axr_options.ltx
-- (axr_main.config): its `fail`, its `meanwhile`, its count of saves; its `raise_on` raises the first write of that key
-- into the object, `raise_always` every one. w_string of a name the section has stops the engine
-- (no override names relied on), a write of a read-only object too.
local OPENED = {} -- every such object: none may stay writable and saving at its end (the engine saves it when collected)
H.WRITABLE_SAVING = 0 -- objects made writable while they still save at their end (a collection then saves them)
local function options_ini()
	local cfg = axr_main.config
	local ini = { data = ltx_read(H.GAME_CONFIG .. "axr_options.ltx"), readonly = true, at_end = true }
	OPENED[#OPENED + 1] = ini
	function ini.save_at_end(self, v) self.at_end = v end
	function ini.set_readonly(self, v)
		if not v and self.at_end then H.WRITABLE_SAVING = H.WRITABLE_SAVING + 1 end
		self.readonly = v
	end
	function ini.set_override_names() end
	function ini.section_exist(self, s) return self.data[s] ~= nil end
	function ini.line_exist(self, s, k) return self.data[s] ~= nil and self.data[s][k] ~= nil end
	function ini.r_string(self, s, k) return self.data[s][k] end
	function ini.remove_line(self, s, k)
		assert(self.data[s] and self.data[s][k] ~= nil, "Cannot find line")
		self.data[s][k] = nil
	end
	function ini.w_string(self, s, k, v)
		assert(not self.readonly, "the ini is read only")
		if cfg.raise_always == k or (cfg.raise_on == k and not self.raised) then
			self.raised = true
			error("the write of " .. k .. " failed")
		end
		if self.data[s] and self.data[s][k] ~= nil then
			H.NATIVE_STOPS = H.NATIVE_STOPS + 1
			error("name[" .. k .. "] already exist in section[" .. s .. "]")
		end
		self.data[s] = self.data[s] or {}
		self.data[s][k] = v
	end
	function ini.save_as(self, fname)
		cfg.saves = cfg.saves + 1
		if cfg.fail == "raise" then error("the disk is gone") end
		if cfg.fail == "refuse" then return false end
		if cfg.meanwhile then cfg.meanwhile() end -- another game writes while this one saves
		ltx_write(fname, self.data)
		if cfg.fail == "silent" then return nil end
		return true
	end
	return ini
end
ini_file = function(name)
	if name == "axr_options.ltx" then return options_ini() end
	if name ~= OWN then return ini_file_decls(name) end
	if H.MARKS_FAIL == "open" then error("the file cannot be opened") end
	if not H.OWN_CACHE then
		local fh = io.open(H.GAME_CONFIG .. OWN, "rb")
		H.OWN_CACHE = fh and fh:read("*a") or ""
		if fh then fh:close() end
	end
	return create_ini_file(H.OWN_CACHE)
end
local io_open = io.open
H.OWN_READ_HOOK = nil -- runs before a read of the own file's text (another game acts at that moment)
io.open = function(path, mode)
	if H.MARKS_FAIL == "open" and type(path) == "string" and path:sub(-#OWN) == OWN then
		return nil, path .. ": Permission denied", 13
	end
	if type(path) == "string" and path:sub(-#OWN) == OWN and mode == "rb" then
		H.OWN_READS = H.OWN_READS + 1
		if H.OWN_READ_HOOK then H.OWN_READ_HOOK() end
	end
	return io_open(path, mode)
end
getFS = function()
	return { update_path = function(_, root, rest) assert(root == "$game_config$") return H.GAME_CONFIG .. rest end }
end

local machines = 0
local function new_cfg(fname, data)
	local cfg = setmetatable({ fname = fname, data = data, writes = 0, saves = 0 }, MT)
	cfg.ini = cfg -- GAMMA's ini_file_ex is the ini itself
	return cfg
end
-- a machine whose axr_options.ltx holds `data` ({ section = { key = raw } }); its $game_config$ is in play from now on
local function machine(data)
	machines = machines + 1
	H.GAME_CONFIG = SCRATCH .. "m" .. machines .. "_"
	H.MARKS_FAIL = nil
	os.remove(H.GAME_CONFIG .. OWN) -- a scratch folder of an earlier run may hold one
	local copy = {}
	for s, keys in pairs(data or {}) do
		copy[s] = {}
		for k, v in pairs(keys) do copy[s][k] = v end
	end
	ltx_write(H.GAME_CONFIG .. "axr_options.ltx", copy)
	return new_cfg(H.GAME_CONFIG .. "axr_options.ltx", copy)
end
-- the game started again: the ini reads the file
local function restart(cfg) return new_cfg(cfg.fname, ltx_read(cfg.fname)) end
local function disk(cfg, s, k)
	local d = ltx_read(cfg.fname)
	if k == nil then return d[s] end
	return d[s] and d[s][k]
end
local function mark(path) -- the own file on the disk
	local d = ltx_read(H.GAME_CONFIG .. OWN)
	return d.paths and d.paths[path]
end
local function own_exists() return io.open(H.GAME_CONFIG .. OWN, "rb") ~= nil end
local function drop_section(cfg, s) -- the section is gone from axr_options.ltx (edited by hand)
	local d = ltx_read(cfg.fname)
	d[s] = nil
	ltx_write(cfg.fname, d)
end
local function memory(cfg, s, k) return cfg.data[s] and cfg.data[s][k] end

-- The functions `headers` of the build's script `name`, compiled into the module table `name` (mod_source.lua)
local function mod_functions(name, headers, tail)
	local got_, why = mod_chunk((build_script("gamma", name)), headers, name, tail)
	assert(why == nil, why)
	return got_
end

-- The build's real ui_mcm.get / set (the read and the write of the store) over the menu's tree `entries`; `built` false:
-- the tree is built at the first read, as init_opt_base does
local function real_mcm(entries, built)
	local env
	env = {
		options = built and { true } or {}, opt_section = "mcm", gathering = false, opt_val = {},
		printe = function(fmt, ...) LOG[#LOG + 1] = string.format(fmt, ...) end,
		init_opt_base = function() env.options[1] = true end,
		get_opt_table = function(id)
			if #env.options == 0 then error("attempt to index a nil value (the tree is not built)") end
			return entries[id]
		end,
		check_opt_table = function(id) return id ~= "" end,
		get_console_cmd = function() return "1" end,
	}
	for path, e in pairs(entries) do env.opt_val[path] = e.val end
	rawset(_G, "ui_mcm", env)
	mod_functions("ui_mcm", { "function get(id)", "function set(id, value)" })
	return env
end

-- the menu's accept: the values into axr_options.ltx, a save, then mcm_option_change (ui_mcm UI_MCM:On_Accept)
H.CHANGE = {}
local function accept(cfg, changes)
	for id, v in pairs(changes) do cfg:w_value("mcm", id, v) end
	cfg:save()
	local set = {}
	for id in pairs(changes) do set[id] = true end
	for _, f in ipairs(H.CHANGE) do f(set) end
end

local ENTRIES = {
	["tdef/look/shine"] = { id = "shine", type = "check", val = 1, def = true },
	["tdef/look/glow"] = { id = "glow", type = "track", val = 2, min = 1, max = 10, step = 1, def = 5 },
	["tdef/look/level"] = { id = "level", type = "list", val = 2, content = { { 1, "low" }, { 2, "high" } }, def = 1 },
	["tdef/look/opacity"] = { id = "opacity", type = "track", val = 2, min = 1, max = 10, step = 1, def = 5 },
	["tdef/look/mode"] = { id = "mode", type = "list", val = 0, content = { { "2" }, { "1" } }, def = "2" },
	["tdef/look/cmd"] = { id = "cmd", type = "check", val = 1, def = true, cmd = "r__test_switch" },
	["tdef/look/fn"] = { id = "fn", type = "check", val = 1, def = true, functor = { function() end } },
	["tdef/look/curr"] = { id = "curr", type = "check", val = 1, def = true, curr = { function() return true end } },
	["tdef/look/made"] = { id = "made", type = "list", val = 0, def = "ok",
		content = { function() return { { "ok" } } end } },
	["tdef/look/name"] = { id = "name", type = "input", val = 0, def = "x" },
	["tdef/rule/loot"] = { id = "loot", type = "track", val = 2, min = 0, max = 100, def = 1 },
}

-- One Lua state of the game, in the order of axr_main: the scripts load, then each on_game_start in the order of the file
-- list. `before`: a script whose on_game_start comes before coop_settings' (it may read the menu); coop_option_defaults'
-- own on_game_start comes before coop_settings' unless `defaults_last`; coop_settings' on_game_start finds the menu and
-- puts the build's values. entries nil: no MCM on the machine. built false: nobody read the menu yet.
local function session(set_name, cfg, entries, overrides, before, built, defaults_last)
	modes.install(coop_mode, set_name, overrides)
	stock_class()
	H.OWN_SAVES, H.OWN_CACHE = 0, nil
	H.CHANGE = {}
	axr_main.config = cfg
	if entries then real_mcm(entries, built ~= false) else rawset(_G, "ui_mcm", nil) end
	local register = RegisterScriptCallback
	RegisterScriptCallback = function(n, f)
		if n == "mcm_option_change" then H.CHANGE[#H.CHANGE + 1] = f end
	end
	local od = load_script_file("coop_option_defaults")
	local cs = load_script_file("coop_settings")
	if before then before() end
	if not defaults_last then od.on_game_start() end
	cs.on_game_start()
	if defaults_last then od.on_game_start() end
	RegisterScriptCallback = register
	od.print_status()
	return od
end

-- Two games on one machine at once (a host and its client on one PC): one settings folder on the disk, two Lua states.
-- keep_game: the state of the game in play (its scripts, its menu, its axr_options.ltx in memory, its listeners);
-- to_game: that game in play again.
local function keep_game()
	local class = {}
	for k, v in pairs(ini_file_ex) do class[k] = v end
	return { class = class, config = axr_main.config, menu = rawget(_G, "ui_mcm"), settings = coop_settings,
		defaults = coop_option_defaults, change = H.CHANGE, mode = MODE, cache = H.OWN_CACHE }
end
local function to_game(g)
	for k in pairs(ini_file_ex) do ini_file_ex[k] = nil end
	for k, v in pairs(g.class) do ini_file_ex[k] = v end
	axr_main.config = g.config
	rawset(_G, "ui_mcm", g.menu)
	coop_settings, coop_option_defaults = g.settings, g.defaults
	H.CHANGE, MODE, H.OWN_CACHE = g.change, g.mode, g.cache
end

local function status(applied, kept, present, unsaved, failed)
	return logged(string.format("applied %d, kept %d, a value there already %d, not saved %d, not applied %d", applied,
		kept, present, unsaved, failed))
end

local APPLIED_VALUES = { ["tdef/look/shine"] = "false", ["tdef/look/glow"] = "3", ["tdef/look/level"] = "2",
	["tdef/look/mode"] = "1" }
-- every declared value on the disk and marked; `held`: in the store in memory too
local function applied_on_disk(cfg, held)
	for path, v in pairs(APPLIED_VALUES) do
		if disk(cfg, "mcm", path) ~= v or mark(path) ~= "applied" then return false end
		if held and tostring(memory(cfg, "mcm", path)) ~= v then return false end
	end
	return true
end
local function no_marks()
	for path in pairs(APPLIED_VALUES) do
		if mark(path) ~= nil then return false end
	end
	return true
end
-- nothing of a path is anywhere
local function untouched(cfg, path)
	return memory(cfg, "mcm", path) == nil and disk(cfg, "mcm", path) == nil and mark(path) == nil
end

local SRV_PLAYER = { actor_is_player = function() return true end }

-- the machines that apply: the answer set's overrides, the name in the rows, MODE of the coop.* stubs (a client loads
-- coop_settings with the decider's overlay and its menu locks: a player's own option still goes through)
local PLAYS = {
	hostplay = { { nil, "co-op host", "host" }, { nil, "co-op client", "client" } },
	none = { { nil, "single player", "host" } },
	srv_world = { { SRV_PLAYER, "a player's machine of a server world", "client" } },
	srv_map = { { SRV_PLAYER, "a player's machine of a server world", "client" } },
}
local N_APPLIED = 4
local SHINE = "tdef/look/shine"


-- the G.A.M.M.A. declaration's option: 3DSS "Transparent sights"
local SWITCH = "3d_scopes/scope_settings/shader_switcher"
local OPACITY = "3d_scopes/scope_settings/shader_switcher_opacity"

-- the menu's entries of the page as the mod writes them, and the mod's own defaults
local function source(name)
	local fh = assert(io.open((build_script("gamma", name)), "r"))
	local text = fh:read("*a")
	fh:close()
	return text
end
local menu = source("z_3d_scopes_mcm")
local function entry(id)
	local line = menu:match('\n%s*(%{%s*id%s*=%s*"' .. id .. '"%s*,[^\n]-%})')
	return line and assert(loadstring("return " .. line))()
end
local GAMMA_ENTRIES = { [SWITCH] = entry("shader_switcher"), [OPACITY] = entry("shader_switcher_opacity") }
-- the mod's defaults table names key codes (key_bindings.*, DIK_keys.*, bind_to_dik()): any of them reads as 0
local defaults_chunk = assert(loadstring("return " .. menu:match("\nlocal defaults = (%b{})")))
local any_key = setmetatable({}, { __index = function() return 0 end, __call = function() return 0 end })
setfenv(defaults_chunk, setmetatable({}, { __index = function() return any_key end }))
z_3d_scopes_mcm = { defaults = defaults_chunk() }

-- the switcher's own reading of the option at a use: option_enabled -> get_config -> mcm_value -> ui_mcm.get
mod_functions("z_3dss_shared", { "function mcm_value(" })
mod_functions("z_3d_scopes_mcm", { "function get_config(" })
local enabled = mod_functions("z_3dss_shader_switcher", { "local function option_enabled(" },
	"return function() return option_enabled(\"shader_switcher\") end")


for k, v in pairs({
	modes = modes, decls = decls, oc = oc, ov = ov, declaration = declaration, logged = logged, A = A, B = B,
	A2 = A2, S = S, T = T, REFUSED = REFUSED, ltx_read = ltx_read, ltx_write = ltx_write, OWN = OWN, OPENED = OPENED,
	machine = machine, restart = restart, disk = disk, mark = mark, own_exists = own_exists,
	drop_section = drop_section, memory = memory, accept = accept, ENTRIES = ENTRIES, APPLIED_VALUES = APPLIED_VALUES,
	session = session, keep_game = keep_game, to_game = to_game, status = status, applied_on_disk = applied_on_disk,
	no_marks = no_marks, untouched = untouched, PLAYS = PLAYS, N_APPLIED = N_APPLIED,
	SHINE = SHINE, SWITCH = SWITCH, OPACITY = OPACITY, menu = menu, GAMMA_ENTRIES = GAMMA_ENTRIES, enabled = enabled,
}) do H[k] = v end
return H
