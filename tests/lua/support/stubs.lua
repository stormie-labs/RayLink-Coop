-- Anomaly Coop temp test harness: minimal stand-ins for the engine/Anomaly globals coop_main uses.
-- Not shipped. MODE must be set ("client" / "host") before dofile.
--
-- The shared part (every harness loads only it: setfenv(assert(loadfile("tests/lua/support/stubs.lua")),
-- getfenv(1))("shared")) finds our files by their script sets, so a file keeps being found when a package moves it from
-- the common set to a build's set (tools\sets.txt):
--   set_folders([variant])     the set folders of a run: gamedata, and the build's folder ("anomaly": gamedata only).
--                              The run is COOP_LUA_VARIANT (tests\lua\run_all.lua sets it for a test that runs once per
--                              variant); a test that runs once cannot tell, so it gets every declared folder
--   our_file(kind, name[, folders])   path of configs\ or scripts\ <name> (with its extension) or nil; the common folder
--                              first. An adapter or a declaration (coop_mods_*.script, coop_compat_*.ltx) in two folders
--                              raises, as rule S5 of tools\check_sets.py does; another name a build's set has too is that
--                              build's layer over the common file, and the common one is found (a test of the build's
--                              file names its folder)
--   our_scripts(prefix[, variant[, folders]])   sorted module names of <prefix>*.script in the run's folders
--   set_builds()               every build row of tools\sets.txt ({ name, folder, map }), whatever the run
--   listed_present(list[, folders])   a hand list without its adapters (and coop_npc_idiots) that are not on disk
--   ROLE_ANSWERS, role_api     the coop.* answers of the five processes of the two modes (the roles of the harnesses)
local PART = ...
do
	local BS = string.char(92)
	local function readable(path)
		local fh = io.open(path, "rb")
		if fh then fh:close() return true end
		return false
	end
	local function unique_name(kind, name)
		local n = name:lower()
		if kind == "scripts" then return n:match("^coop_mods_.+%.script$") ~= nil end
		return n:match("^coop_compat_.+%.ltx$") ~= nil
	end
	function set_builds()
		local fh = assert(io.open("tools" .. BS .. "sets.txt", "rb"), "cannot read tools\\sets.txt")
		local builds = {}
		for line in fh:read("*a"):gmatch("[^\r\n]+") do
			local name, kind, folder, map = line:gsub("#.*$", ""):match("^%s*(%S+)%s+(%S+)%s+(%S+)%s*(%S*)")
			if kind == "build" then builds[#builds + 1] = { name = name, folder = folder, map = map ~= "" and map or nil } end
		end
		fh:close()
		return builds
	end
	function set_folders(variant)
		if variant == nil then variant = os.getenv("COOP_LUA_VARIANT") end
		if variant == "" then variant = nil end
		local folders = { "gamedata" }
		if variant == "anomaly" then return folders end
		local found = false
		for _, b in ipairs(set_builds()) do
			if variant == nil or b.name == variant then
				folders[#folders + 1] = b.folder
				found = true
			end
		end
		if variant ~= nil and not found then error("set_folders: no build '" .. variant .. "' in tools\\sets.txt", 2) end
		return folders
	end
	-- Packages rename and delete adapters (and coop_npc_idiots), so a hand list keeps its names on disk only; any other
	-- listed name that is missing stays, and its load fails loudly.
	function listed_present(list, folders)
		local kept = {}
		for _, n in ipairs(list) do
			if (n:sub(1, 10) ~= "coop_mods_" and n ~= "coop_npc_idiots") or our_file("scripts", n .. ".script", folders) then
				kept[#kept + 1] = n
			end
		end
		return kept
	end
	function our_file(kind, name, folders)
		assert(kind == "scripts" or kind == "configs", "our_file: kind is scripts or configs, not " .. tostring(kind))
		local found = {}
		for _, folder in ipairs(folders or set_folders()) do
			local path = folder .. "/" .. kind .. "/" .. name
			if readable(path) then found[#found + 1] = path end
		end
		if #found > 1 and unique_name(kind, name) then
			error("our_file: " .. name .. " is in several set folders: " .. table.concat(found, ", "), 2)
		end
		return found[1]
	end
	function our_scripts(prefix, variant, folders)
		local where, names = {}, {}
		for _, folder in ipairs(folders or set_folders(variant)) do
			local dir = (folder .. "/scripts"):gsub("/", BS)
			local pipe = assert(io.popen('dir /b /a-d "' .. dir .. BS .. prefix .. '*.script" 2>nul'))
			for line in pipe:lines() do
				local n = line:gsub("%s+$", ""):match("^(.-)%.script$")
				if n and n:sub(1, #prefix):lower() == prefix:lower() then
					if where[n] and unique_name("scripts", n .. ".script") then
						pipe:close()
						error("our_scripts: " .. n .. ".script is in several set folders: " .. where[n] .. ", " .. folder, 2)
					end
					if not where[n] then names[#names + 1] = n end
					where[n] = folder
				end
			end
			pipe:close()
		end
		table.sort(names)
		return names
	end
end
-- The answers of the engine's coop.* API in each process kind, as tests\lua\test_mode_s6_facade.lua states them; the
-- mode layers read them and the facade answers from them, as in the game.
ROLE_ANSWERS = {
	cooph = { host = true, self = 0, rows = { { id = 0, is_self = true, avatar_id = 0 }, { id = 1, avatar_id = 500 } } },
	coopc = { client = true, self = 1, rows = { { id = 1, is_self = true, avatar_id = 0 }, { id = 0, avatar_id = 500 } } },
	srvw = { host = true, dedicated = true, split = true, self = 0, rows = { { id = 1, level = 2, elsewhere = true } } },
	srvm = { client = true, map_server = true, split = true, self = 5,
		rows = { { id = 5, is_self = true, level = 2 }, { id = 1, level = 2, elsewhere = false, avatar_id = 700 } } },
	srvc = { client = true, split = true, self = 1, rows = { { id = 1, is_self = true, level = 2, avatar_id = 0 } } },
}
-- role_api(answers) -> the coop.* fields a role's engine has beyond a co-op session's API: is_dedicated, is_map_server and
-- coop.levels (split, the players' levels; no bridge, no map server list, nobody in a dialog)
function role_api(a)
	local function row_of(peer)
		for _, r in ipairs(a.rows) do if r.id == peer then return r end end
	end
	return {
		is_dedicated = function() return a.dedicated == true end,
		is_map_server = function() return a.map_server == true end,
		levels = {
			split = function() return a.split == true end,
			bridge_of_player = function() return nil end,
			map_servers = function() return {} end,
			level_of_player = function(peer) local r = row_of(peer) return r and r.level end,
			far_place = function(peer) local r = row_of(peer) return r ~= nil and r.elsewhere == true end,
			talking = function() return false end,
			talk_partner = function() return nil end,
		},
	}
end
if PART == "shared" then return end

ROOT = "gamedata/"
LOG = {}
function printf(fmt, ...)
	local line = string.format(fmt, ...)
	LOG[#LOG + 1] = line
	print(line)
end

-- clock
NOW = 100000
function time_global() return NOW end

-- coop engine API
SENT = {}
HOOKS = {} -- coop.bind_hook: point -> "module.fn"
PERSONAL = {} -- coop.personal_section
LOOP_RULES = {} -- coop.loop_path_rule: section -> rule
coop = {
	is_active = function() return true end,
	is_host = function() return MODE == "host" end,
	is_client = function() return MODE == "client" end,
	is_live = function() return true end,
	is_player_peer = function(from) return (coop_native.arg("whole_u32", from, 0, 16)) end,
	is_map_link = function(from) return (coop_native.arg("whole", from, 17, 0xfffffffe)) end,
	self_id = function() return MODE == "host" and 0 or 1 end,
	players = function()
		return {
			{ id = 0, nick = "host", is_self = MODE == "host", avatar_id = MODE == "host" and 0 or 500, rtt = 0 },
			{ id = 1, nick = "client", is_self = MODE == "client", avatar_id = MODE == "client" and 0 or 500, rtt = 12 },
		}
	end,
	send_event = function(name, payload, target)
		SENT[#SENT + 1] = { name = name, payload = payload, target = target }
		return true
	end,
	send_chat = function() return true end,
	bind_hook = function(point, path) HOOKS[point] = path; return true end,
	personal_section = function(section) PERSONAL[section] = true; return true end,
	loop_path_rule = function(section, rule) LOOP_RULES[section] = rule; return true end,
}

-- axr_main core, same structure as the shipped one (local intercepts + next_index, priority order)
axr_main = {}
do
	local intercepts = {
		actor_on_update = {}, on_before_save_input = {}, on_before_load_input = {}, load_state = {},
		squad_on_update = {}, on_key_press = {}, actor_on_interaction = {},
	}
	local next_index = {}
	for k in pairs(intercepts) do next_index[k] = 1 end
	function axr_main.callback_add(name)
		if not intercepts[name] then
			intercepts[name] = {}
			next_index[name] = 1
		else
			print("callback_add: exists " .. name)
		end
	end
	function axr_main.callback_set(name, f)
		if f == nil then return end
		if intercepts[name] then
			intercepts[name][f] = next_index[name]
			next_index[name] = next_index[name] + 1
		else
			print("callback_set: no callback " .. name)
		end
	end
	function axr_main.callback_unset(name, f)
		if intercepts[name] then intercepts[name][f] = nil end
	end
	function axr_main.make_callback(name, ...)
		local t = intercepts[name]
		if not t then return end
		local keys = {}
		for k in pairs(t) do keys[#keys + 1] = k end
		table.sort(keys, function(a, b) return t[a] < t[b] end)
		for _, fu in ipairs(keys) do
			if t[fu] then
				if type(fu) == "function" then
					fu(...)
				elseif fu[name] then
					fu[name](fu, ...)
				end
			end
		end
	end
	function axr_main.count(name)
		local n = 0
		for _ in pairs(intercepts[name] or {}) do n = n + 1 end
		return n
	end
end
function RegisterScriptCallback(n, f) axr_main.callback_set(n, f) end
function UnregisterScriptCallback(n, f) axr_main.callback_unset(n, f) end
function SendScriptCallback(n, ...) axr_main.make_callback(n, ...) end
function AddScriptCallback(n) axr_main.callback_add(n) end

-- unique calls / time events
UNIQUE = {}
function AddUniqueCall(f) UNIQUE[#UNIQUE + 1] = f end
function RemoveUniqueCall(f)
	for i = #UNIQUE, 1, -1 do if UNIQUE[i] == f then table.remove(UNIQUE, i) end end
end
TIMEEV = {}
function CreateTimeEvent(ev, act, timer, f, ...) TIMEEV[#TIMEEV + 1] = { f = f, p = { ... } } end

-- ini_file over the real LTX
function ini_file(name)
	local data = {}
	local path = our_file("configs", name)
	local fh = path and io.open(path, "r")
	if fh then
		local cur
		for line in fh:lines() do
			line = line:gsub(";.*$", "")
			local sec = line:match("^%s*%[([^%]]+)%]")
			if sec then
				cur = { keys = {}, vals = {} }
				data[sec] = cur
			elseif cur then
				local k, v = line:match("^%s*([^=]-)%s*=%s*(.-)%s*$")
				if not k then
					k = line:match("^%s*(.-)%s*$")
					v = ""
				end
				if k and k ~= "" then
					cur.keys[#cur.keys + 1] = k
					cur.vals[k] = v
				end
			end
		end
		fh:close()
	end
	local o = {}
	function o:section_exist(s) return data[s] ~= nil end
	function o:line_count(s) return data[s] and #data[s].keys or 0 end
	function o:r_line(s, i) local d = data[s]; local k = d.keys[i + 1]; return true, k, d.vals[k] end
	function o:line_exist(s, k) return data[s] ~= nil and data[s].vals[k] ~= nil end
	function o:r_string(s, k) return data[s].vals[k] end
	return o
end

-- world
_EVENT = {}
-- _g.script L2738-2771: GetEvent(k[, field]), SetEvent(k, v) / SetEvent(k, field, v) (a field goes into a table under k)
function GetEvent(k, v)
	if v then
		local t = _EVENT[k]
		if type(t) ~= "table" then return nil end
		return t[v]
	end
	return _EVENT[k]
end
function SetEvent(k, v1, v2)
	if v2 ~= nil then
		if type(_EVENT[k]) ~= "table" then _EVENT[k] = {} end
		_EVENT[k][v1] = v2
	else
		_EVENT[k] = v1
	end
end
VARS = {}
function load_var(obj, k, def) local v = VARS[k]; if v == nil then return def end return v end
AC_ID = 0
actor_menu = { set_msg = function(t, text) MSG = text end }
KILLED = 0
NEWS = {}
db = {
	actor = {
		alive = function() return KILLED == 0 end,
		kill = function() KILLED = KILLED + 1 end,
		give_game_news = function(self, cap, text) NEWS[#NEWS + 1] = cap .. ": " .. text end,
	},
}
TF = 6
GAME_MS = 1000000
local CTimeMT = {}
CTimeMT.__index = CTimeMT
function CTimeMT:setHMSms(h, m, s, ms) self.ms = ((h * 60 + m) * 60 + s) * 1000 + ms end
function CTimeMT:sub(o) self.ms = self.ms - o.ms end
function CTimeMT:diffSec(o) return (self.ms - o.ms) / 1000 end
game = {
	CTime = function() return setmetatable({ ms = 0 }, CTimeMT) end,
	get_game_time = function() return setmetatable({ ms = GAME_MS }, CTimeMT) end,
}
PROXY_POS = { x = 1 }
level = {
	get_time_factor = function() return TF end,
	set_time_factor = function(v) TF = v end,
	object_by_id = function(id)
		if id == 500 then return { position = function() return PROXY_POS end, alive = function() return true end } end
	end,
}

-- surge / psi managers: plain "classes" (method lookup through the class table, like luabind)
local function class(name)
	local c = {}
	c.__index = c
	return c
end
CSurge = class()
SURGE_LOG = {}
function CSurge:update() SURGE_LOG[#SURGE_LOG + 1] = { cover = GetEvent("current_safe_cover"), inited = self.inited_time.ms } ; self:kill_objects_at_pos(); self:kill_all_unhided() end
function CSurge:initialize() self.surge_time = 222 end
function CSurge:finalize() end
function CSurge:end_surge() self.started = false; SURGE_ENDED = (SURGE_ENDED or 0) + 1; self:kill_all_unhided() end
function CSurge:kill_objects_at_pos() NPC_KILLS = (NPC_KILLS or 0) + 1 end
function CSurge:kill_all_unhided() ORIG_KILL_ALL = (ORIG_KILL_ALL or 0) + 1 end
function CSurge:kill_actor_at_pos() end
function CSurge:kill_crows_at_pos() end
function CSurge:launch_rockets() ROCKETS_LAUNCHED = (ROCKETS_LAUNCHED or 0) + 1 end
function CSurge:pos_in_cover(pos) return pos.cover == true end
function CSurge:init_surge_covers() end
local surge_instance = setmetatable({ _state_loaded = true, started = false }, CSurge)
surge_manager = { CSurgeManager = CSurge, get_surge_manager = function() return surge_instance end }
CPsi = class()
function CPsi:update() end
function CPsi:initialize() end
function CPsi:finish() self.started = false end
function CPsi:launch_rockets() ROCKETS_LAUNCHED = (ROCKETS_LAUNCHED or 0) + 1 end
local psi_instance = setmetatable({ _state_loaded = true, started = false }, CPsi)
psi_storm_manager = { CPsiStormManager = CPsi, get_psi_storm_manager = function() return psi_instance end }
ui_main_menu = { main_menu = { OnButton_save_clicked = function() SAVED_DIALOG = true end } }
ui_debug_launcher = { start_debug_main = function() DEBUG_OPENED = true end }
DEV_DEBUG = true

-- a function defined in a given script file (debug.getinfo source)
function from_script(script, body)
	local f = assert(loadstring(body, "@D:\\Games\\Anomaly\\gamedata\\scripts\\" .. script .. ".script"))
	return f()
end

-- loads our scripts\<name>.script (our_file) the way CScriptStorage does (file_header_old); returns the module
function load_script_file(name)
	-- The game resolves these on first access through _G. A settings world
	-- may read its scope immediately, before the first callback is installed.
	if name == "coop_settings" then
		if not rawget(_G, "coop_mods_core") then load_script_file("coop_mods_core") end
		if not rawget(_G, "coop_settings_snapshot") then load_script_file("coop_settings_snapshot") end
	end
	local fh = assert(io.open(assert(our_file("scripts", name .. ".script"), name), "r"))
	local src = fh:read("*a")
	fh:close()
	local header = 'local function script_name() return "' .. name .. '" end local this = {} ' .. name ..
		' = this setmetatable(this, {__index = _G}) setfenv(1, this) '
	local f = assert(loadstring(header .. src, "@D:\\Games\\Anomaly\\gamedata\\scripts\\" .. name .. ".script"))
	f()
	return rawget(_G, name)
end

-- loads coop_main; first the router shim it installs (coop_route: the engine loads a script on its first use, this
-- harness has no such lookup)
function load_coop_main()
	load_script_file("coop_route")
	load_script_file("coop_main")
end

FAILS, PASSES = 0, 0
function check(cond, what)
	if cond then
		PASSES = PASSES + 1
		print("  ok   " .. what)
	else
		print("  FAIL " .. what)
		FAILS = FAILS + 1
	end
end

-- Optional stand-ins live in stubs.d/*.lua, one topic per file, loaded in alphabetical order (the working directory
-- is the repository root, as for every test).
do
	local BS = string.char(92)
	local pipe = assert(io.popen("dir /b /on tests" .. BS .. "lua" .. BS .. "support" .. BS .. "stubs.d" .. BS .. "*.lua 2>nul"))
	for line in pipe:lines() do
		line = line:gsub("\r", "")
		if line:match("%.lua$") then dofile("tests/lua/support/stubs.d/" .. line) end
	end
	pipe:close()
end
