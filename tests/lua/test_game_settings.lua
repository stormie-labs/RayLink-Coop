-- Anomaly Coop test (settings of a game, T4): the host's side of docs\GAME_SETTINGS.md (3.2-3.5, 4.3, 5) - the active record
-- of gamedata\scripts\coop_game_settings.script, its values over the machine's (the ini_file_ex overlay of coop_settings),
-- the read-only lock of the host in the game (Ruling GS-1: only the explicit host lists), the record in the save and in the
-- card, the migration of an old save. The real scripts run over stand-ins for the engine: coop.game.*, marshal, io (a
-- virtual saves folder), getFS, alife_storage_manager, game_difficulties, level.present, axr_main.config. Not shipped.
-- Run: tools\test_lua.cmd game_settings
MODE = "host"
dofile("tests/lua/support/stubs.lua")
load_coop_main() -- the real encode / decode and event router

local function section(name) print("== " .. name) end

-------------------------------------------------------------------------------
-- Stand-ins
-------------------------------------------------------------------------------
-- the saves folder: a virtual disk behind io.open / os.remove / os.rename (the other paths are the real ones)
local SAVES = "SAVES/"
VFS, MTIME, READS = {}, {}, 0
local clock = 1000
local real_open, real_remove, real_rename = io.open, os.remove, os.rename
local function virtual(path) return type(path) == "string" and path:sub(1, #SAVES) == SAVES end
WRITE_FAIL = false
io.open = function(path, mode)
	if not virtual(path) then return real_open(path, mode) end
	mode = mode or "r"
	if mode:find("r", 1, true) then
		local data = VFS[path]
		if data == nil then return nil, "no such file" end
		READS = READS + 1
		return { read = function() return data end, close = function() end }
	end
	if WRITE_FAIL then return nil, "disk full" end
	local buf = {}
	local f = {}
	function f.write(self, s) buf[#buf + 1] = s; return self end
	function f.close()
		clock = clock + 1
		VFS[path], MTIME[path] = table.concat(buf), clock
		return true
	end
	return f
end
os.remove = function(path)
	if not virtual(path) then return real_remove(path) end
	if VFS[path] == nil then return nil, "no such file" end
	VFS[path] = nil
	return true
end
os.rename = function(from, to)
	if not virtual(from) then return real_rename(from, to) end
	if VFS[from] == nil or VFS[to] ~= nil then return nil, "cannot rename" end -- Windows: not over a file
	VFS[to], MTIME[to] = VFS[from], MTIME[from]
	VFS[from] = nil
	return true
end

FS = { FS_ListFiles = 1, FS_RootOnly = 2, FS_sort_by_modif_down = 5 }
function bit_or(a, b) return a + b end
function getFS()
	return {
		update_path = function(_, alias) return alias == "$game_saves$" and SAVES or "" end,
		file_list_open_ex = function(_, alias, flags, mask)
			local pat = "^" .. mask:gsub("[%.%-%+%[%]%(%)%%%^%$]", "%%%0"):gsub("%*", ".*") .. "$"
			local names = {}
			for path in pairs(VFS) do
				local name = path:sub(#SAVES + 1)
				if name:find(pat) then names[#names + 1] = name end
			end
			table.sort(names)
			return {
				-- the engine's FS_sort_by_modif_down: the newest file first
				Sort = function(_, how)
					if how ~= FS.FS_sort_by_modif_down then return end
					table.sort(names, function(a, b)
						local ta, tb = MTIME[SAVES .. a] or 0, MTIME[SAVES .. b] or 0
						if ta ~= tb then return ta > tb end
						return a < b
					end)
				end,
				Size = function() return #names end,
				GetAt = function(_, i)
					local name = names[i + 1]
					return {
						NameFull = function() return name end,
						ModifDigitOnly = function() return MTIME[SAVES .. name] or 0 end,
						Size = function() return #VFS[SAVES .. name] end,
					}
				end,
			}
		end,
	}
end

-- marshal: a plain serializer (the game's is the C library of the same name)
local function ser(v)
	local t = type(v)
	if t == "table" then
		local parts = {}
		for k, x in pairs(v) do parts[#parts + 1] = "[" .. ser(k) .. "]=" .. ser(x) end
		table.sort(parts)
		return "{" .. table.concat(parts, ",") .. "}"
	elseif t == "string" then
		return string.format("%q", v)
	end
	return tostring(v)
end
marshal = {
	encode = function(t) return "M1" .. ser(t) end,
	decode = function(s)
		assert(type(s) == "string" and s:sub(1, 2) == "M1", "not marshal data")
		return assert(loadstring("return " .. s:sub(3)))()
	end,
}

-- the engine's coop.game
GAME = { staged = nil, cvars = nil, cvar_calls = 0, faction = "", machine = {}, refused = {}, fail_take = false }
coop.game = {
	stage_new = function(payload, faction)
		if type(payload) ~= "string" or #payload == 0 or type(faction) ~= "string" or faction == "" then return false end
		GAME.staged = { payload = payload, faction = faction }
		return true
	end,
	take_new = function()
		if GAME.fail_take then error("take_new failed") end
		local s = GAME.staged
		GAME.staged = nil
		if s then return s.payload, s.faction end
		return nil, nil
	end,
	set_cvars = function(t)
		GAME.cvars, GAME.cvar_calls = t, GAME.cvar_calls + 1
		local n, refused = 0, {}
		for name in pairs(t) do
			if GAME.refused[name] then refused[name] = GAME.refused[name] else n = n + 1 end
		end
		return n, refused
	end,
	machine_cvar = function(name) return GAME.machine[name] end,
	set_world_faction = function(f) GAME.faction = f; return true end,
	world_faction = function() return GAME.faction end,
}
SESSION = {}
coop.session_info = function() return SESSION end

-- the machine's console (get_console_cmd(0, name) is the Status string)
CONSOLE = {
	coop_friendly_fire = "1", coop_max_new_characters = "8", coop_share_rewards = "0", coop_death_mode = "checkpoint",
	coop_death_drop = "drop", coop_bleedout = "60.00000", coop_revive_health = "0.30000", coop_respawn_delay = "30.00000",
	coop_contusion = "10.00000", coop_death_money = "10.00000", coop_death_wear = "10.00000", coop_death_rank = "0.00000",
	coop_hardcore_new_kit = "0", coop_checkpoints_group = "1", coop_autosave_interval = "10", coop_autosave_count = "10",
	coop_death_share = "100.00000", coop_npc_finish_downed = "0",
}
function get_console_cmd(typ, name) return CONSOLE[name] or "" end

-- level.present
IN_LEVEL = true
level.present = function() return IN_LEVEL end

-- the actor
COMMUNITY, INFOS, GIVEN = "actor_dolg", {}, 0
function has_alife_info(id) return INFOS[id] == true end
function give_info() GIVEN = GIVEN + 1 end
db.actor = {
	character_community = function() return COMMUNITY end,
	character_name = function() return "Strelok" end,
	give_game_news = function(_, cap, text) NEWS[#NEWS + 1] = tostring(text) end,
	alive = function() return true end,
}
game.translate_string = function(id) return "<" .. id .. ">" end

-- axr_options.ltx: an ini_file_ex that looks its methods up on the class at call time (luabind), like test_settings
local function new_ini_class()
	local cls = {}
	local mt = { __index = function(_, k) return cls[k] end }
	function cls.new(data) return setmetatable({ data = data, cache = {}, saves = 0 }, mt) end
	function cls.r_value(self, s, k, typ, def)
		local c = self.cache[s .. "&" .. k]
		if c then return c end
		local sec = self.data[s]
		if not (sec and sec[k] ~= nil) then return def end
		local v = sec[k]
		if typ == 1 then
			v = v == "true"
		elseif typ == 2 then
			v = tonumber(v) or def
		end
		self.cache[s .. "&" .. k] = v
		return v
	end
	function cls.w_value(self, s, k, val)
		self.cache[s .. "&" .. k] = val
		self.data[s] = self.data[s] or {}
		self.data[s][k] = val ~= nil and tostring(val) or ""
	end
	function cls.save(self) self.saves = self.saves + 1 end
	function cls.line_exist(self, s, k) return self.data[s] ~= nil and self.data[s][k] ~= nil end
	function cls.r_string_ex(self, s, k) return self.data[s] and self.data[s][k] or nil end
	return cls
end
ini_file_ex = new_ini_class()
local MACHINE = {
	options = {
		["alife/event/emission_state"] = "true", ["alife/event/emission_frequency"] = "24",
		["gameplay/general/max_tasks"] = "5", ["coop/coop_session/gather_radius"] = "20", ["video/basic/fov"] = "65",
		["coop/coop_player/nick"] = "Strelok", ["alife/dynamic_news/message_duration"] = "7",
	},
	mcm = {
		["drx_da/anomaly_amount_modifier"] = "1.5", ["drx_da/debug_mode"] = "true", ["unknown_mod/opt"] = "7",
		["ssfx_wetness/size"] = "3",
	},
}
local CFG = ini_file_ex.new(MACHINE)
axr_main.config = CFG
dofile("tests/lua/support/settings_ini.lua")(CFG, MACHINE)

-- difficulty
local FACTORS = { g = { type = 2, hit_power = 1.5, thirst = false }, e = { type = 2, buy = 1.2 } }
M_DATA = { diff_game = FACTORS.g, diff_eco = FACTORS.e, trader_buy_condition_override = 40 }
SETTER_CALLS = {}
game_difficulties = {
	get_game_factor = function(k) return FACTORS.g[k] end,
	get_eco_factor = function(k) return FACTORS.e[k] end,
	set_game_factor = function(k, v)
		if FACTORS.g[k] ~= v then give_info("diff_gameplay_flag_change") end
		FACTORS.g[k] = v
		SETTER_CALLS[#SETTER_CALLS + 1] = "g:" .. k
	end,
	set_eco_factor = function(k, v)
		if FACTORS.e[k] ~= v then give_info("diff_economy_flag_change") end
		FACTORS.e[k] = v
		SETTER_CALLS[#SETTER_CALLS + 1] = "e:" .. k
	end,
}

-- the save manager: what the engine calls (the wrapper of the real script is found at call time)
alife_storage_manager = {
	get_state = function() return M_DATA end,
	CALifeStorageManager_before_save = function(fname)
		SAVED_AS = fname
		SendScriptCallback("save_state", M_DATA)
		return "saved"
	end,
}
function save_game(fname) return alife_storage_manager.CALifeStorageManager_before_save(fname) end

-- a control of the stock window
function window()
	return { enabled = true, Enable = function(self, on) self.enabled = on and true or false end }
end

-- the stock windows (UIOptions, and the MCM window UI_MCM of the same shape): Reset_opt draws every control through
-- self:Register, the tracks are kept in _Track
DRAWN = nil
local function make_window_class()
	local cls = {}
	function cls.Register(self, ctrl, id) self.reg = self.reg or {}; self.reg[id] = ctrl end
	function cls.CacheValue(self, path, opt, value) self.cached = { path .. "/" .. opt, value } end
	function cls.Update() end
	function cls.Reset_opt(self, tree, path)
		DRAWN = { presets = tree.presets, items = {} }
		self._Track = {}
		for _, v in ipairs(tree.gr) do
			DRAWN.items[#DRAWN.items + 1] = v.type == "desc" and ("desc:" .. v.text) or v.id
			if v.type == "check" or v.type == "list" or v.type == "input" or v.type == "track" then
				local ctrl = window(path .. "/" .. v.id)
				self:Register(ctrl, path .. "/" .. v.id .. "/" .. 1)
				if v.type == "track" then self._Track[path .. "/" .. v.id] = { ctrl = window("t"), path = path } end
			end
		end
	end
	return cls
end
local UIO, MCMC = make_window_class(), make_window_class()
ui_options = { UIOptions = UIO }
MCM_SET = {}
ui_mcm = {
	UI_MCM = MCMC,
	get = function(id)
		local val_type = id:find("^SMR/smr_amain/") and 2 or 0
		return CFG:r_value("mcm", id, val_type)
	end,
	set = function(id, v) MCM_SET[#MCM_SET + 1] = id; CFG:w_value("mcm", id, v); CFG:save() end,
}
local function new_dlg(cls)
	cls = cls or UIO
	return setmetatable({}, { __index = function(_, k) return cls[k] end })
end

-- callbacks the stock axr_main has and the router stub of stubs.lua lacks
for _, name in ipairs({ "save_state", "actor_on_first_update", "on_option_change" }) do AddScriptCallback(name) end
OPTION_CHANGES = 0
RegisterScriptCallback("on_option_change", function() OPTION_CHANGES = OPTION_CHANGES + 1 end)

install_sync_stubs(coop, { session = true }) -- coop.sync of the host: the settings' scope "session"
-- the decider's values the host shares at its next poll: { ["<src>|<path>"] = value }
local function shared_scope()
	NOW = NOW + 4000
	SendScriptCallback("actor_on_update")
	local out = {}
	for key, t in pairs(coop.sync.keys("session", "settings.")) do
		local src = key:match("^settings%.(%a)%.")
		for path, v in pairs(t) do out[src .. "|" .. path] = v end
	end
	return out
end

-- the scripts under test (the engine's _G.__index loads the catalog and the record when the first one asks)
local sc = load_script_file("coop_game_schema")
local rc = load_script_file("coop_game_record")
local modes = dofile("tests/lua/support/modes.lua")
modes.live(load_script_file("coop_mode"), load_script_file)
local cs = dofile("tests/lua/support/option_decls.lua").settings(load_script_file) -- with the build's declarations (drx_da, SMR)
local gs = load_script_file("coop_game_settings")
load_script_file("coop_economy_core")
load_script_file("coop_json_card")
load_script_file("coop_saves_journal")
check(gs ~= nil and cs ~= nil and sc ~= nil and rc ~= nil, "the scripts load")
if not gs then
	print(string.format("%d passed, %d failed", PASSES, FAILS))
	os.exit(1)
end

cs.on_game_start()
gs.on_game_start()

-------------------------------------------------------------------------------
-- helpers
-------------------------------------------------------------------------------
local function count(t)
	local n = 0
	for _ in pairs(t) do n = n + 1 end
	return n
end

local function count_c(values)
	local n = 0
	for k in pairs(values) do if k:find("^c|") then n = n + 1 end end
	return n
end

-- a record the way the new game screen makes it
local function make_record(extra, meta)
	local values = gs.defaults()
	for k, v in pairs(extra or {}) do values[k] = v end
	return rc.new(values, meta or { name = "Strelok", faction = "dolg",
		world = { story = true, routes = false, difficulty = 2, economy = 2 } })
end

-- a save of the game: <stem>.scoc holding the record as the save's block
local function put_save(stem, record, rest)
	local m = rest or {}
	if record then m.coop_game = rc.clone(record) end
	VFS[SAVES .. stem .. ".scoc"] = marshal.encode(m)
	MTIME[SAVES .. stem .. ".scoc"] = clock
end

local function put_card(record)
	VFS[SAVES .. record.id .. ".cgame"] = assert(rc.encode(record, marshal))
	MTIME[SAVES .. record.id .. ".cgame"] = clock
end

local function card_of(id)
	local data = VFS[SAVES .. id .. ".cgame"]
	return data and rc.decode(data, marshal)
end

local function reset_disk()
	VFS, MTIME = {}, {}
end

local function first_update()
	SendScriptCallback("actor_on_first_update", {}, 0)
end

local function fresh_machine()
	CFG.cache = {}
	MACHINE.options["alife/event/emission_frequency"] = "24"
	MACHINE.options["alife/event/emission_state"] = "true"
	MACHINE.mcm["drx_da/anomaly_amount_modifier"] = "1.5"
	MACHINE.mcm["unknown_mod/opt"] = "7"
	CFG.saves = 0
end

-------------------------------------------------------------------------------
section("classification: what the game owns (Ruling GS-1)")
check(cs.owner_of("mcm", "unknown_mod/opt") == "host" and cs.owner_of("mcm", "drx_da/anomaly_amount_modifier") == "host",
	"for a client both an unknown and a listed MCM option are the host's")
check(cs.is_game_owned("mcm", "drx_da/anomaly_amount_modifier") == true, "a listed [mcm_host] option belongs to the game")
check(cs.is_game_owned("mcm", "unknown_mod/opt") == false, "an MCM option that is the host's only by default does not (GS-1)")
check(cs.is_game_owned("mcm", "drx_da/debug_mode") == false, "[mcm_player] keys never")
check(cs.is_game_owned("options", "alife/event/emission_state") == true and cs.is_game_owned("options", "gameplay/general/max_tasks") == true,
	"the stock option groups of [options_host] belong to the game")
check(cs.is_game_owned("options", "coop/coop_session/gather_radius") == true, "the co-op rules belong to the game")
check(cs.is_game_owned("options", "video/basic/fov") == false and cs.is_game_owned("options", "coop/coop_player/nick") == false,
	"player options never")
check(cs.is_game_owned("o", "alife/event/emission_state") == true and cs.is_game_owned("m", "drx_da/anomaly_amount_modifier") == true,
	"the short sources o / m are accepted too")

-------------------------------------------------------------------------------
section("defaults: the machine's values plus the catalog's")
fresh_machine()
local D = gs.defaults()
check(count_c(D) == 18 and D["c|coop_bleedout"] == "60" and D["c|coop_revive_health"] == "0.3" and D["c|coop_death_share"] == "100",
	"the 18 console rules, canonical (the console prints 60.00000 / 0.30000)")
check(D["o|alife/event/emission_frequency"] == "24" and D["o|coop/coop_session/gather_radius"] == "20",
	"host options come from the machine")
check(D["o|coop/coop_session/travel_takes_time"] == "false" and D["o|coop/coop_session/join_spawn"] == "faction_start",
	"a catalog option the machine lacks gets the catalog's default (join_spawn: at the faction's base since F3a)")
check(D["m|drx_da/anomaly_amount_modifier"] == "1.5", "a listed MCM option of the machine")
check(D["o|video/basic/fov"] == nil and D["o|coop/coop_player/nick"] == nil and D["m|drx_da/debug_mode"] == nil,
	"player options are not the game's")
check(D["m|unknown_mod/opt"] == nil, "an MCM option that is the host's only by default is not taken (GS-1)")
check(D["m|drx_da/artefacts_spawn_chance"] == nil, "an MCM catalog option the machine lacks is not invented")
GAME.machine.coop_bleedout = "90"
check(gs.defaults()["c|coop_bleedout"] == "90", "while a game value is set the machine's is the engine's remembered one")
GAME.machine.coop_bleedout = nil

-------------------------------------------------------------------------------
section("new_world_takes_pending")
reset_disk()
local REC1 = make_record({ ["o|alife/event/emission_frequency"] = "48" })
check(gs.stage_new(REC1) == true and GAME.staged and GAME.staged.faction == "dolg" and #GAME.staged.payload > 20,
	"stage_new hands the engine the encoded record and the world's faction")
check(gs.stage_new({ id = "x" }) == false, "a thing that is no record is not staged")
check(gs.active() == nil and gs.locked() == false, "nothing is active before the world starts")
gs.before_world_start("new", "")
local A = gs.active()
check(A and A.id == REC1.id and A.faction == "dolg" and A.world.difficulty == 2 and A.rev == 0, "the staged record is active")
check(GAME.staged == nil, "the engine's pending game was taken")
check(GAME.cvar_calls == 1 and count(GAME.cvars) == 18 and GAME.cvars.coop_death_mode == "checkpoint"
	and GAME.cvars.coop_bleedout == "60" and GAME.cvars.coop_friendly_fire == "1", "18 console values go to the engine (set_cvars)")
check(GAME.faction == "dolg" and gs.world_faction() == "dolg", "the world's faction is set")
check(gs.origin() == "new" and gs.running_id() == REC1.id and gs.locked() == true, "origin new, the running game, locked in a level")
check(gs.value("o", "alife/event/emission_frequency") == "48" and gs.value("o", "gameplay/none") == nil
	and gs.value("m", "drx_da/anomaly_amount_modifier") == "1.5", "value(): the record's raw value, nil when it is not there")
gs.put("o", "alife/event/emission_state", false)
check(gs.value("options", "alife/event/emission_state") == "false", "put(): the record takes a host-side write (a string, long names too)")
gs.put("o", "alife/event/emission_state", nil)
check(gs.value("o", "alife/event/emission_state") == nil, "put(nil) drops the key")

-- no staged game: a single-player new game
gs.before_world_start("new", "")
check(gs.active() == nil and gs.locked() == false and GAME.cvar_calls == 1, "a new game with nothing staged: nothing is active")
-- the engine's call must not throw
GAME.fail_take = true
check(pcall(gs.before_world_start, "new", ""), "a failing engine call does not throw")
GAME.fail_take = false
check(pcall(gs.before_world_start, "weird", nil), "an unknown mode does not throw")
-- a staged payload that is not a record
GAME.staged = { payload = "garbage", faction = "dolg" }
gs.before_world_start("new", "")
check(gs.active() == nil, "an unreadable staged game: the world starts with the machine's values")

-------------------------------------------------------------------------------
section("load_reads_block_and_card")
reset_disk()
local B1 = make_record({ ["c|coop_bleedout"] = "120" })
local B1c = rc.clone(B1)
B1.rev, B1c.rev = 1, 2
B1c.values["c|coop_bleedout"] = "90"
put_save("s1", B1)
put_card(B1c)
gs.before_world_start("load", "s1")
check(gs.active() and gs.active().rev == 2 and gs.active().values["c|coop_bleedout"] == "90" and gs.origin() == "card",
	"save rev 1, card rev 2: the card is active")
check(GAME.cvars.coop_bleedout == "90" and GAME.faction == "dolg", "its values and the world's faction go to the engine")
B1.rev = 2
put_save("s1", B1)
gs.before_world_start("load", "s1")
check(gs.active().values["c|coop_bleedout"] == "120" and gs.origin() == "save", "save rev 2, card rev 2: the save")
VFS[SAVES .. B1.id .. ".cgame"] = nil
gs.before_world_start("load", "S1")
check(gs.active() and gs.active().id == B1.id and gs.origin() == "save", "no card: the save (the name in any case)")
put_save("old", nil, { whatever = 1 })
gs.before_world_start("load", "old")
check(gs.active() == nil, "a save without a block: nothing is active")
gs.before_world_start("load", "missing")
check(gs.active() == nil, "no such save: nothing is active, no error")
VFS[SAVES .. "bad.scoc"] = "not marshal"
check(pcall(gs.before_world_start, "load", "bad") and gs.active() == nil, "an unreadable .scoc is not an error")
check(pcall(gs.before_world_start, "load", "..\\evil"), "a name with a path is passed over")

-------------------------------------------------------------------------------
section("overlay_record_then_machine")
reset_disk()
fresh_machine()
local REC2 = make_record({ ["o|alife/event/emission_frequency"] = "48" })
REC2.values["m|drx_da/anomaly_amount_modifier"] = nil
GAME.staged = { payload = assert(rc.encode(REC2, marshal)), faction = "dolg" }
gs.before_world_start("new", "")
check(CFG:r_value("options", "alife/event/emission_frequency", 2) == 48, "a key of the record reads the record's value (as a number)")
check(MACHINE.options["alife/event/emission_frequency"] == "24", "the machine's file is not touched")
check(CFG:r_value("options", "alife/event/emission_state", 1) == true, "a boolean of the record")
check(gs.active().values["m|drx_da/anomaly_amount_modifier"] == nil, "the MCM key is not in the record yet")
check(CFG:r_value("mcm", "drx_da/anomaly_amount_modifier", 2) == 1.5, "a key the record lacks reads the machine's value")
check(gs.active().values["m|drx_da/anomaly_amount_modifier"] == "1.5", "and joins the record")
MACHINE.mcm["drx_da/anomaly_amount_modifier"] = "9"
CFG.cache = {}
check(CFG:r_value("mcm", "drx_da/anomaly_amount_modifier", 2) == 1.5, "afterwards the record's value holds, not the machine's new one")
check(CFG:r_value("options", "video/basic/fov", 2) == 65 and gs.active().values["o|video/basic/fov"] == nil,
	"a player option reads the machine and stays out of the record")
check(CFG:r_value("mcm", "unknown_mod/opt", 2) == 7 and gs.active().values["m|unknown_mod/opt"] == nil,
	"an MCM option that is the host's only by default reads the machine and stays out of the record (GS-1)")
check(CFG:r_value("options", "alife/event/none", 2, 3) == 3 and gs.active().values["o|alife/event/none"] == nil,
	"a key neither the record nor the machine has: the caller's default, nothing recorded")
-- a key the machine has none of and a stock default is written for (ui_options.get)
CFG:w_value("options", "gameplay/general/npc_loot_distance", 15)
check(gs.active().values["o|gameplay/general/npc_loot_distance"] == "15" and MACHINE.options["gameplay/general/npc_loot_distance"] == nil,
	"the stock default write lands in the record")
MACHINE.mcm["drx_da/anomaly_amount_modifier"] = "1.5"

-------------------------------------------------------------------------------
section("host_write_goes_to_record")
CFG.saves = 0
CFG:w_value("options", "alife/event/emission_state", false)
CFG:save()
check(gs.active().values["o|alife/event/emission_state"] == "false", "a write of a game option goes to the record (a string)")
check(MACHINE.options["alife/event/emission_state"] == "true", "the file is not touched")
check(CFG.saves == 0, "save() after nothing but such writes is skipped")
check(CFG:r_value("options", "alife/event/emission_state", 1) == false, "and it reads back")
CFG:w_value("options", "video/basic/fov", 90)
CFG:save()
check(MACHINE.options["video/basic/fov"] == "90" and CFG.saves == 1, "a player option is written and saved as ever")
CFG:w_value("options", "alife/event/emission_state", true)
CFG:w_value("options", "video/basic/fov", 80)
CFG:save()
check(CFG.saves == 2, "a save after both kinds of write happens")
CFG:w_value("mcm", "unknown_mod/opt", "11")
CFG:save()
check(MACHINE.mcm["unknown_mod/opt"] == "11" and CFG.saves == 3, "an MCM option that is the host's only by default is written to the machine (GS-1)")
CFG:w_value("mcm", "drx_da/anomaly_amount_modifier", 2)
check(gs.active().values["m|drx_da/anomaly_amount_modifier"] == "2" and MACHINE.mcm["drx_da/anomaly_amount_modifier"] == "1.5",
	"a listed MCM option goes to the record")

-------------------------------------------------------------------------------
section("locked_only_in_level")
IN_LEVEL = false
check(gs.active() ~= nil and gs.locked() == false, "outside a level the record is not locked")
check(CFG:r_value("options", "alife/event/emission_frequency", 2) == 24, "and a read gives the machine's value")
CFG.saves = 0
CFG:w_value("options", "alife/event/emission_frequency", 6)
CFG:save()
check(MACHINE.options["alife/event/emission_frequency"] == "6" and CFG.saves == 1, "a write goes to the file")
MACHINE.options["alife/event/emission_frequency"] = "24"
CFG.cache = {}
IN_LEVEL = true
check(gs.locked() == true and CFG:r_value("options", "alife/event/emission_frequency", 2) == 48, "back in a level: the record again")

-------------------------------------------------------------------------------
section("client_noop")
MODE = "client"
gs.before_world_start("new", "")
check(gs.active() == nil and gs.locked() == false, "a client: before_world_start enables nothing")
GAME.staged = { payload = assert(rc.encode(REC2, marshal)), faction = "dolg" }
gs.before_world_start("new", "")
check(gs.active() == nil and GAME.staged ~= nil, "a client does not take the engine's pending game")
put_save("cl", REC2)
gs.before_world_start("load", "cl")
check(gs.active() == nil, "a client does not apply the record of the host's save")
M_DATA.coop_game = rc.clone(REC2)
SendScriptCallback("load_state", M_DATA)
check(gs.active() == nil, "load_state of a client does nothing")
SESSION = { pending_host = 27960 }
M_DATA.coop_game = nil
SendScriptCallback("load_state", M_DATA)
check(gs.active() == nil, "and does not migrate")
SESSION = {}
GAME.staged = nil
MODE = "host"

-------------------------------------------------------------------------------
section("save_state_writes_block_and_card")
reset_disk()
fresh_machine()
M_DATA = { diff_game = FACTORS.g, diff_eco = FACTORS.e, trader_buy_condition_override = 40 }
local REC3 = make_record({})
GAME.staged = { payload = assert(rc.encode(REC3, marshal)), faction = "dolg" }
gs.before_world_start("new", "")
check(card_of(REC3.id) == nil, "no card before the first save")
check(save_game("mysave.scop") == "saved" and SAVED_AS == "mysave.scop", "the wrapper of before_save passes the call on and returns")
local blk = M_DATA.coop_game
check(type(blk) == "table" and blk.id == REC3.id and blk.rev == 0 and blk.faction == "dolg" and blk.values["c|coop_death_mode"] == "checkpoint",
	"the block of the save holds the record")
check(blk.last_save == nil and blk.last_played == nil, "the block carries no card fields")
local C3 = card_of(REC3.id)
check(C3 and C3.id == REC3.id and C3.last_save == "mysave" and C3.last_played and C3.last_played ~= "" and C3.name == "Strelok",
	"the card holds it with the name of the save and the time")
check(blk.values["g|hit_power"] == nil, "the mirror of the difficulty comes at the first update, not before")
save_game("coop_auto_tmp.scop")
check(card_of(REC3.id).last_save == "mysave", "the temporary name of an autosave is not 'the last save'")
save_game("coop_auto_3.scop")
check(card_of(REC3.id).last_save == "coop_auto_3", "a slot of the autosaves is")
-- live 2026-11-13: the launcher's card named coop_join_1, the snapshot a joining player is sent (a .scoc without a .scop)
save_game("coop_join_1.scop")
check(card_of(REC3.id).last_save == "coop_auto_3", "the snapshot sent to a joining player is not 'the last save'")
save_game("COOP_JOIN_ms2.scop")
check(card_of(REC3.id).last_save == "coop_auto_3", "nor the one sent to a map server, in any letter case")
save_game("__raylink_probe.scop")
check(card_of(REC3.id).last_save == "coop_auto_3", "nor a service save of the launcher")
-- an edit from the menu made while the game runs survives the game's next save
local okE, whyE = gs.save_edits(REC3.id, { ["c|coop_bleedout"] = 120 })
check(okE == true, "save_edits writes the card of the running game" .. tostring(whyE))
save_game("mysave2.scop")
local C3b = card_of(REC3.id)
check(C3b.rev == 1 and C3b.values["c|coop_bleedout"] == "120" and C3b.last_save == "mysave2", "the next save keeps the menu's edit in the card")
check(M_DATA.coop_game.rev == 0 and M_DATA.coop_game.values["c|coop_bleedout"] == "60", "and the block shows what was in force")
-- single player without a record leaves the save alone
gs.before_world_start("new", "")
local M2 = { x = 1 }
SendScriptCallback("save_state", M2)
check(M2.coop_game == nil, "no record: m_data is not touched")
-- the disk is full: no error, the save goes on
gs.before_world_start("new", "")
GAME.staged = { payload = assert(rc.encode(make_record({}), marshal)), faction = "dolg" }
gs.before_world_start("new", "")
WRITE_FAIL = true
check(pcall(save_game, "full.scop") and M_DATA.coop_game ~= nil, "a card that cannot be written is not an error")
WRITE_FAIL = false

-------------------------------------------------------------------------------
section("factors_from_card_on_first_update")
reset_disk()
fresh_machine()
FACTORS.g.hit_power, FACTORS.g.thirst, FACTORS.e.buy = 1.5, false, 1.2
M_DATA = { diff_game = FACTORS.g, diff_eco = FACTORS.e, trader_buy_condition_override = 40 }
local F = make_record({})
F.rev = 1
F.values["g|hit_power"], F.values["g|thirst"] = 1.5, false
F.values["e|buy"], F.values["s|trader_buy_condition_override"] = 1.2, 40
local Fc = rc.clone(F)
Fc.rev = 2
Fc.values["g|hit_power"], Fc.values["e|buy"], Fc.values["s|trader_buy_condition_override"] = 2.5, 1.4, 55
put_save("f1", F)
put_card(Fc)
gs.before_world_start("load", "f1")
check(gs.origin() == "card", "the card of a menu edit is the active record")
SETTER_CALLS, GIVEN = {}, 0
SendScriptCallback("load_state", M_DATA)
check(#SETTER_CALLS == 0, "load_state sets nothing")
first_update()
check(FACTORS.g.hit_power == 2.5 and FACTORS.e.buy == 1.4 and M_DATA.trader_buy_condition_override == 55,
	"the edited factors are set at the first update (difficulty, economy, the save's other value)")
check(#SETTER_CALLS == 2 and not SETTER_CALLS[1]:find("thirst"), "only what differs, through the setters (" .. table.concat(SETTER_CALLS, ",") .. ")")
check(GIVEN == 0 and give_info ~= nil, "the info portion is muted while setting, and restored")
check(game_difficulties.set_game_factor("hit_power", 9) == nil and FACTORS.g.hit_power == 2.5, "in the game the host cannot set a factor by hand any more")
check(gs.active().values["g|hit_power"] == 2.5, "the record mirrors the live factor")

-- a save of the same game: the block is the truth, only the mirror is refreshed
reset_disk()
FACTORS.g.hit_power = 1.5
local G2 = make_record({})
G2.values["g|hit_power"] = 1.5
put_save("f2", G2)
gs.before_world_start("load", "f2")
SETTER_CALLS = {}
first_update()
check(#SETTER_CALLS == 0 and FACTORS.g.hit_power == 1.5, "a record from the save does not touch the factors")
check(gs.active().values["g|hit_power"] == 1.5 and gs.active().values["e|buy"] == 1.4 and gs.active().values["g|type"] == nil
	and gs.active().values["s|trader_buy_condition_override"] == 55, "the mirror takes the effective factors (not the preset type)")
-- the new game: the record has no factors until the stock code made them
reset_disk()
GAME.staged = { payload = assert(rc.encode(make_record({}), marshal)), faction = "dolg" }
gs.before_world_start("new", "")
FACTORS.g.hit_power = 1.7
first_update()
check(gs.active().values["g|hit_power"] == 1.7, "a new game: the preset's factors are mirrored at the first update")
check(gs.active().values["g|thirst"] == false and gs.active().values["e|buy"] ~= nil,
	"a new game: a factor that is false is mirrored (it is a value, not a missing one)")

-------------------------------------------------------------------------------
section("migration_coop_host_only")
reset_disk()
NEWS = {}
fresh_machine()
M_DATA = { diff_game = { type = 2, hit_power = 1.5 }, diff_eco = { type = 3, buy = 1.2 }, opened_routes = true }
INFOS = { story_mode_disabled = true }
COMMUNITY = "actor_freedom"
gs.before_world_start("load", "oldsave")
check(gs.active() == nil, "an old save has no record at the world start")
SESSION = {}
SendScriptCallback("load_state", M_DATA)
check(gs.active() == nil, "no sign of a co-op host (single player): nothing")
SESSION = { client = true }
MODE = "client"
SendScriptCallback("load_state", M_DATA)
MODE = "host"
check(gs.active() == nil, "a client session: nothing")
SESSION = { pending_host = 27960 }
local ACTOR = db.actor
db.actor = nil -- the world is loading: there is no actor yet
SendScriptCallback("load_state", M_DATA)
db.actor = ACTOR
local MG = gs.active()
check(MG and MG.migrated == true and MG.rev == 0 and gs.origin() == "migrated", "a co-op host's old save: a migrated record")
check(MG.world.story == false and MG.world.routes == true and MG.world.difficulty == 2 and MG.world.economy == 3,
	"the world's flags from the save (story_mode_disabled, opened_routes, diff_game.type, diff_eco.type)")
check(MG.values["o|alife/event/emission_frequency"] == "24" and MG.values["c|coop_death_mode"] == "checkpoint"
	and MG.values["m|drx_da/anomaly_amount_modifier"] == "1.5" and MG.values["g|hit_power"] == 1.5 and MG.values["e|buy"] == 1.2,
	"the machine's values and the save's factors")
check(MG.values["o|video/basic/fov"] == nil and MG.values["m|unknown_mod/opt"] == nil, "player options and default-host MCM are not taken")
check(MG.faction == nil and card_of(MG.id) == nil, "the faction and the card wait for the first update (the actor)")
NEWS = {}
first_update()
check(MG.faction == "freedom" and GAME.faction == "freedom", "the faction is the community of the host's actor, without 'actor_'")
check(card_of(MG.id) and card_of(MG.id).migrated == true and card_of(MG.id).faction == "freedom" and card_of(MG.id).name == "Strelok",
	"the card is written")
check(#NEWS == 1 and NEWS[1]:find("st_coop_game_migrated", 1, true), "the host gets one news item")
first_update()
check(#NEWS == 1, "only one")
save_game("m1.scop")
check(M_DATA.coop_game and M_DATA.coop_game.migrated == true and M_DATA.coop_game.id == MG.id, "the next save carries it")
-- the command line says host too; a pure single-player game on this exe is untouched
SESSION = {}
INFOS = {}
gs.before_world_start("load", "oldsave2")
M_DATA = { diff_game = {}, diff_eco = {} }
SendScriptCallback("load_state", M_DATA)
check(gs.active() == nil, "single player: nothing again")
command_line = function() return "xr_3da.exe -coop_host" end
SendScriptCallback("load_state", M_DATA)
check(gs.active() and gs.active().migrated == true, "-coop_host on the command line counts as a host")
command_line = nil
-- a block this version cannot read is not replaced by a migration
gs.before_world_start("load", "oldsave3")
SESSION = { host = true }
M_DATA = { coop_game = { v = 99, id = "x", values = {} }, diff_game = {}, diff_eco = {} }
SendScriptCallback("load_state", M_DATA)
check(gs.active() == nil and M_DATA.coop_game.v == 99, "a newer block is left alone")
SESSION = {}

-------------------------------------------------------------------------------
section("late enabling (the save was not read at the world start)")
reset_disk()
fresh_machine()
local L = make_record({ ["c|coop_bleedout"] = "150" })
M_DATA = { coop_game = rc.clone(L), diff_game = FACTORS.g, diff_eco = FACTORS.e }
gs.before_world_start("load", "latesave") -- no .scoc on the disk: the block comes with load_state
check(gs.active() == nil, "nothing active yet")
GAME.cvar_calls, OPTION_CHANGES = 0, 0
SendScriptCallback("load_state", M_DATA)
check(gs.active() and gs.active().id == L.id and gs.origin() == "save" and GAME.cvars and GAME.cvars.coop_bleedout == "150",
	"load_state switches the record on and sets the console values")
check(OPTION_CHANGES == 0, "on_option_change waits for the first update")
-- GAMMA's npe_director: its on_option_change indexes the runners that npe_logging's actor_on_first_update builds
-- (npe_on_log_init -> npe_execution_manager_started -> add_runners). axr_main calls on_game_start by file name, so
-- npe_logging's first-update handler and npe_director's option handler are registered after coop_game_settings' own.
local npe_ready, npe_errors, after_npe = false, 0, 0
local function npe_first_update() npe_ready = true end
local function npe_option_change()
	if npe_ready then return end
	npe_errors = npe_errors + 1
	error("npe_director.script:1052: attempt to index field 'contexts_execution_queue' (a nil value)")
end
local function later_option_change() after_npe = after_npe + 1 end
RegisterScriptCallback("actor_on_first_update", npe_first_update)
RegisterScriptCallback("on_option_change", npe_option_change)
RegisterScriptCallback("on_option_change", later_option_change)
LOG = {}
first_update()
check(OPTION_CHANGES == 0 and npe_errors == 0,
	"not from inside the first update: the scripts registered after this one have not started yet")
local real_active = coop.is_active
coop.is_active = function() return false end -- coop_settings' host tick (also on actor_on_update) stays out of this
SendScriptCallback("actor_on_update")
check(OPTION_CHANGES == 1 and npe_errors == 0 and after_npe == 1,
	"fired at the next actor update, after every first-update handler: no handler dies, none after it is skipped")
check(not table.concat(LOG, "\n"):find("late switch-on", 1, true), "no error line of the late switch-on")
SendScriptCallback("actor_on_update")
coop.is_active = real_active
first_update()
check(OPTION_CHANGES == 1 and after_npe == 1, "only once")
UnregisterScriptCallback("actor_on_first_update", npe_first_update)
UnregisterScriptCallback("on_option_change", npe_option_change)
UnregisterScriptCallback("on_option_change", later_option_change)
-- the same game already active from the world start: nothing to do
put_save("early", L)
gs.before_world_start("load", "early")
GAME.cvar_calls, OPTION_CHANGES = 0, 0
SendScriptCallback("load_state", { coop_game = rc.clone(L) })
first_update()
check(GAME.cvar_calls == 0 and OPTION_CHANGES == 0, "the record of the world start is not switched on twice")
-- a card newer than the block, found late
reset_disk()
local L2c = rc.clone(L)
L2c.rev = 4
L2c.values["c|coop_bleedout"] = "30"
put_card(L2c)
gs.before_world_start("load", "latesave")
SendScriptCallback("load_state", { coop_game = rc.clone(L) })
check(gs.active().rev == 4 and gs.origin() == "card", "late: the card with the higher rev wins too")

-------------------------------------------------------------------------------
section("a level change: the engine names the save the next world loads (report #5, builds 55-58)")
-- change_level writes the world to coop_auto_<id>_N (coop_auto_tmp when no slot took it; the stock "<user> - autosave"
-- outside a session) and the next world starts from "<save>/single/alife" without "load". The engine
-- (coop_game_settings.cpp before_world_start, xrCoop/coop_game_values.h world_start) calls the hook with ("load", <save>)
-- there, the name as the next world parses it (lower case). The save's record is in force before any on_game_start, and
-- the save's own load_state takes the early return: nothing is switched on twice, no late line, no on_option_change.
do
	reset_disk()
	fresh_machine()
	local LC = make_record({ ["c|coop_bleedout"] = "150" })
	local real_is_active = coop.is_active
	coop.is_active = function() return false end -- coop_settings' host tick (also on actor_on_update) stays out of this
	for _, stem in ipairs({ "coop_auto_6b00c4e3-f16d_1", "player - autosave", "coop_auto_tmp" }) do
		put_save(stem, LC)
		LOG = {}
		GAME.cvar_calls, OPTION_CHANGES = 0, 0
		gs.before_world_start("load", stem)
		check(gs.active() and gs.active().id == LC.id and gs.origin() == "save" and GAME.cvar_calls == 1
			and GAME.cvars.coop_bleedout == "150", stem .. ": the save's record is in force at the world start")
		SendScriptCallback("load_state", { coop_game = rc.clone(LC), diff_game = FACTORS.g, diff_eco = FACTORS.e })
		first_update()
		SendScriptCallback("actor_on_update")
		local text = table.concat(LOG, "\n")
		check(GAME.cvar_calls == 1 and OPTION_CHANGES == 0 and gs.origin() == "save",
			stem .. ": load_state takes the early return, nothing is set twice, no on_option_change")
		check(not text:find("not read at the world start", 1, true) and not text:find("[coop-game] !", 1, true),
			stem .. ": no late line, no error line")
	end
	coop.is_active = real_is_active
end

-------------------------------------------------------------------------------
section("the games of the menu")
reset_disk()
fresh_machine()
local ga = make_record({}, { name = "Alpha", faction = "dolg", world = {} })
local gb = make_record({}, { name = "Beta", faction = "monolith", world = {} })
ga.last_played, gb.last_played, ga.last_save, gb.last_save = "2026-10-20 10:00", "2026-10-22 18:30", "a_save", "coop_auto_2"
gb.rev = 3
put_card(ga)
put_card(gb)
VFS[SAVES .. "junk.cgame"] = "not marshal"
VFS[SAVES .. "other.scop"] = "x"
local list = gs.list_games()
check(#list == 2 and list[1].id == gb.id and list[2].id == ga.id, "list_games: the cards, the latest game first")
check(list[1].name == "Beta" and list[1].faction == "monolith" and list[1].last_save == "coop_auto_2" and list[1].last_played == "2026-10-22 18:30"
	and list[1].created and list[1].rev == 3, "with name, faction, created, last_save, last_played")
check(gs.load_card(ga.id).name == "Alpha" and gs.load_card("nope") == nil and gs.load_card("../x") == nil and gs.load_card(nil) == nil,
	"load_card: by id; unknown or malformed ids give nil")
-- game_of_save: decoded once per name | time | size
put_save("sv1", ga)
READS = 0
local id1, r1 = gs.game_of_save("sv1")
check(id1 == ga.id and r1 and r1.name == "Alpha", "game_of_save: the id and the record of the save's block")
local reads1 = READS
local id1b = gs.game_of_save("sv1")
check(id1b == ga.id and READS == reads1, "the second ask is answered from the cache (no read)")
put_save("sv1", gb)
clock = clock + 1
MTIME[SAVES .. "sv1.scoc"] = clock
check(gs.game_of_save("sv1") == gb.id and READS > reads1, "a changed save is read again")
put_save("plain", nil, { x = 1 })
check(gs.game_of_save("plain") == nil and gs.game_of_save("nothere") == nil and gs.game_of_save("a/b") == nil, "no game: nil")

section("save_edits and take_machine")
local E0 = card_of(ga.id)
local ok1, why1 = gs.save_edits(ga.id, { ["c|coop_bleedout"] = 120, ["o|coop/coop_session/travel_takes_time"] = false })
local E1 = card_of(ga.id)
check(ok1 == true and E1.rev == E0.rev + 1 and E1.values["c|coop_bleedout"] == "120" and E1.values["o|coop/coop_session/travel_takes_time"] == "false",
	"save_edits: rev + 1, the values")
check(E1.last_save == "a_save" and E1.last_played == "2026-10-20 10:00" and E1.name == "Alpha", "the rest of the card stays")
local ok2, why2 = gs.save_edits(ga.id, { ["c|coop_death_mode"] = "hardcore" })
check(ok2 == false and tostring(why2):find("c|coop_death_mode", 1, true) and card_of(ga.id).rev == E1.rev,
	"a type of the world is refused, nothing is written (" .. tostring(why2) .. ")")
local ok2b = gs.save_edits(ga.id, { ["c|coop_bleedout"] = 120 })
check(ok2b == true and card_of(ga.id).rev == E1.rev, "the same value: unchanged, no new revision")
check(gs.save_edits("nope", { ["c|coop_bleedout"] = 60 }) == false, "no such game")
local ok2c = gs.save_edits(ga.id, { ["c|coop_bleedout"] = 5 })
check(ok2c == false and card_of(ga.id).values["c|coop_bleedout"] == "120", "a value out of range is refused")
-- take_machine
local TA = card_of(ga.id)
TA.values["o|something/old"] = "1"
TA.values["o|alife/event/emission_frequency"] = "99"
put_card(TA)
MACHINE.options["alife/event/emission_frequency"] = "12"
MACHINE.options["alife/general/new_page_opt"] = "5"
local okT, nT = gs.take_machine(ga.id)
local T1 = card_of(ga.id)
check(okT == true and nT and nT >= 1 and T1.rev == TA.rev + 1 and T1.values["o|alife/general/new_page_opt"] == "5"
	and T1.values["o|something/old"] == nil, "take_machine: the options outside the catalog are the machine's now, rev + 1")
check(T1.values["o|alife/event/emission_frequency"] == "99" and T1.machine_snapshot_at, "the catalog's values stay; the time of the snapshot")
check(gs.take_machine("nope") == false, "take_machine of an unknown game")
MACHINE.options["alife/general/new_page_opt"] = nil
MACHINE.options["alife/event/emission_frequency"] = "24"

section("ensure_record: a world without a record opened to partners")
reset_disk()
fresh_machine()
INFOS, COMMUNITY = {}, "actor_stalker"
M_DATA = { diff_game = { type = 1 }, diff_eco = { type = 1 } }
gs.before_world_start("new", "")
check(gs.active() == nil, "none")
IN_LEVEL = false
check(gs.ensure_record() == nil, "no level: no record")
IN_LEVEL = true
local eid = gs.ensure_record()
check(eid and gs.active() and gs.active().id == eid and gs.active().faction == "stalker" and card_of(eid), "a record from the machine's values, with a card")
check(gs.ensure_record() == eid, "asked again, the same one")

-------------------------------------------------------------------------------
section("snapshot_uses_record")
reset_disk()
fresh_machine()
local S1 = make_record({ ["o|alife/event/emission_frequency"] = "48" })
S1.values["m|drx_da/anomaly_amount_modifier"] = "2.5"
S1.values["o|gameplay/general/npc_loot_distance"] = "15"
GAME.staged = { payload = assert(rc.encode(S1, marshal)), faction = "dolg" }
gs.before_world_start("new", "")
local snap = shared_scope() -- the host shares its settings in coop.sync
check(snap["o|alife/event/emission_frequency"] == "48" and MACHINE.options["alife/event/emission_frequency"] == "24",
	"the snapshot holds the record's value, not the file's")
check(snap["m|drx_da/anomaly_amount_modifier"] == "2.5" and snap["o|gameplay/general/npc_loot_distance"] == "15",
	"also a key the machine has another value of, or none")
check(snap["o|gameplay/general/max_tasks"] == "5" and snap["m|unknown_mod/opt"] == "7", "other host options (incl. the host-only-by-default MCM) from the machine")
check(snap["o|video/basic/fov"] == nil and snap["m|drx_da/debug_mode"] == nil, "no player options")
check(snap["g|hit_power"] ~= nil and snap["g|type"] == 2, "the difficulty factors, the preset type included, as before")

-------------------------------------------------------------------------------
section("lock_note_host_vs_client")
local PAGE = { presets = { "p1" }, gr = {
	{ id = "slide", type = "slide" },
	{ id = "max_tasks", type = "track", val = 2 },
	{ id = "player_name", type = "input", val = 0 },
	{ id = "npc_loot_distance", type = "check", val = 1 },
} }
local MCMPAGE = { presets = { "p2" }, gr = {
	{ id = "anomaly_amount_modifier", type = "track" },
	{ id = "debug_mode", type = "check" },
} }
-- the host in the game
local dlg = new_dlg()
dlg:Reset_opt(PAGE, "gameplay/general")
check(DRAWN.items[1] == "desc:st_coop_opt_game_note", "host in the game: the note says the game's settings set it")
check(DRAWN.presets == nil and PAGE.presets[1] == "p1" and #PAGE.gr == 4, "presets hidden for the render, the shared tree restored")
check(dlg.reg["gameplay/general/max_tasks/1"].enabled == false and dlg.reg["gameplay/general/npc_loot_distance/1"].enabled == false,
	"game options are disabled")
check(dlg.reg["gameplay/general/player_name/1"].enabled == true, "a player option stays editable")
local dm = new_dlg(MCMC)
dm:Reset_opt(MCMPAGE, "drx_da")
check(DRAWN.items[1] == "anomaly_amount_modifier" and dm.reg["drx_da/anomaly_amount_modifier/1"].enabled == true,
	"an editable MCM catalog option has no lock for the playing host")
check(dm.reg["drx_da/debug_mode/1"].enabled == true, "a [mcm_player] key of the same addon stays open")
local dm2 = new_dlg(MCMC)
dm2:Reset_opt({ gr = { { id = "opt", type = "check" }, { id = "other_thing", type = "check" } } }, "unknown_mod")
check(DRAWN.items[1] == "opt" and dm2.reg["unknown_mod/opt/1"].enabled == true,
	"a page with only default-host MCM options: no note, no lock (GS-1)")
local dp = new_dlg()
dp:Reset_opt({ gr = { { id = "player_name", type = "input" } } }, "gameplay/general")
check(DRAWN.items[1] == "desc:st_coop_opt_personal_note" and dp.reg["gameplay/general/player_name/1"].enabled == true,
	"host in the game: a page of only the player's options says they are the player's own")
-- edits are refused
local menu = setmetatable({ pending = { SetText = function(_, t) end } }, { __index = UIO })
UIO.CacheValue(menu, "gameplay/general", "max_tasks", 9)
check(menu.cached and menu.cached[2] == nil and menu.coop_redraw == true, "the host's edit of a game option is not cached")
menu.coop_redraw = nil
UIO.CacheValue(menu, "video/basic", "fov", 100)
check(menu.cached and menu.cached[2] == 100, "a player option is cached")
MCM_SET = {}
ui_mcm.set("drx_da/anomaly_amount_modifier", 5)
ui_mcm.set("unknown_mod/opt", 5)
check(#MCM_SET == 1 and MCM_SET[1] == "unknown_mod/opt", "ui_mcm.set: refuses an invalid catalog value and passes an unlisted key")
-- the same page for a client: everything the host owns (the mode flag is refreshed by the settings' update tick)
local function tick_settings()
	NOW = NOW + 1000
	SendScriptCallback("actor_on_update")
end

do
	section("playing_host_edits_the_running_record")
	local group = "SMR/smr_amain"
	local stalker, monster = group .. "/stalker_pop_factor", group .. "/monster_pop_factor"
	gs.put("m", stalker, 0.7)
	gs.put("m", monster, 0.7)
	local pop = { gr = { { id = "stalker_pop_factor", type = "track" }, { id = "monster_pop_factor", type = "track" } } }
	local m = new_dlg(MCMC)
	m:Reset_opt(pop, group)
	check(m._Track[stalker].ctrl.enabled and m.reg[stalker .. "/1"].enabled, "the host can use the ZCP slider")
	local rev = gs.active().rev
	local callbacks = OPTION_CHANGES
	local saves = CFG.saves
	m:CacheValue(group, "stalker_pop_factor", 1, pop.gr[1])
	check(gs.value("m", stalker) == "1" and ui_mcm.get(stalker) == 1 and m.cached and m.cached[2] == nil,
		"the host's MCM slider goes into the record and the read returns 1.0")
	check(gs.active().rev == rev + 1 and OPTION_CHANGES == callbacks + 1,
		"the host's MCM change increments rev and sends on_option_change")
	local card = card_of(gs.active().id)
	check(card and card.rev == rev + 1 and card.values["m|" .. stalker] == "1", "the card gets the new revision and value")
	local saved = {}
	gs.save_state(saved)
	check(saved.coop_game and saved.coop_game.values["m|" .. stalker] == "1", "the next save includes the change")
	ui_mcm.set(monster, 1.05)
	ui_mcm.set(monster, 1.05)
	ui_mcm.set(monster, 3.05)
	check(gs.value("m", monster) == "1.05" and gs.active().rev == rev + 2 and OPTION_CHANGES == callbacks + 2,
		"ui_mcm.set uses the record and accepts a valid MCM step, without revising for a duplicate or an invalid value")
	check(MACHINE.mcm[stalker] == nil and MACHINE.mcm[monster] == nil and CFG.saves == saves,
		"the running game's edits leave the machine's MCM file alone")

	local frequency = "alife/event/emission_frequency"
	local o = new_dlg()
	o:CacheValue("alife/event", "emission_frequency", 24)
	check(gs.value("o", frequency) == "24" and MACHINE.options[frequency] == "24" and gs.active().rev == rev + 3
		and OPTION_CHANGES == callbacks + 3 and o.cached and o.cached[2] == nil,
		"the host's stock Options edit uses the same record path")

	local shared = shared_scope()
	check(shared["m|" .. stalker] == "1" and shared["m|" .. monster] == "1.05",
		"the client gets both multipliers in the host's settings scope")

	dofile("tests/lua/support/world_mcm.lua")(gs, new_dlg, MCMC, MACHINE, true)
	modes.install(coop_mode, "none")
	ui_mcm.set(stalker, 2)
	check(gs.value("m", stalker) == "1", "a loaded record outside a session still refuses the MCM edit")
	modes.install(coop_mode, "srv_world")
	ui_mcm.set(stalker, 2)
	check(gs.value("m", stalker) == "1", "a deciding process without a playing actor still uses the operator path")
	modes.live(coop_mode, load_script_file)
end

MODE = "client"
tick_settings()
local dc = new_dlg()
dc:Reset_opt(PAGE, "gameplay/general")
check(DRAWN.items[1] == "desc:st_coop_opt_locked_note", "client: the old note, 'set by the host'")
local dcm = new_dlg(MCMC)
dofile("tests/lua/support/world_mcm.lua")(gs, new_dlg, MCMC, MACHINE, false)
dcm:Reset_opt({ presets = { "p3" }, gr = { { id = "opt", type = "check" } } }, "unknown_mod")
check(dcm.reg["unknown_mod/opt/1"].enabled == false, "client: an unknown MCM option is locked, as ever")
do
	local group = "SMR/smr_amain"
	local path = group .. "/stalker_pop_factor"
	local before, rev, callbacks = gs.value("m", path), gs.active().rev, OPTION_CHANGES
	local m = new_dlg(MCMC)
	m:Reset_opt({ gr = { { id = "stalker_pop_factor", type = "track" } } }, group)
	check(not m._Track[path].ctrl.enabled, "the client's ZCP slider is locked")
	m:CacheValue(group, "stalker_pop_factor", 2)
	ui_mcm.set(path, 2)
	check(gs.set_local_option("m", path, 2) == false and m.cached and m.cached[2] == nil
		and gs.value("m", path) == before and gs.active().rev == rev
		and OPTION_CHANGES == callbacks and MACHINE.mcm[path] == nil, "the client cannot edit the ZCP value")
end
MODE = "host"
tick_settings()
-- the main menu of a host: values of the machine, a note, nothing locked
IN_LEVEL = false
local dn = new_dlg()
dn:Reset_opt(PAGE, "gameplay/general")
check(DRAWN.items[1] == "desc:st_coop_opt_machine_note", "main menu: the note says these are the machine's defaults for new games")
check(DRAWN.presets ~= nil and dn.reg["gameplay/general/max_tasks/1"].enabled == true, "and nothing is locked, the presets stay")
local dn2 = new_dlg()
dn2:Reset_opt({ gr = { { id = "player_name", type = "input" } } }, "gameplay/general")
check(DRAWN.items[1] == "player_name", "a page without game options has no note")
menu.cached = nil
UIO.CacheValue(menu, "gameplay/general", "max_tasks", 9)
check(menu.cached and menu.cached[2] == 9, "main menu: edits go through")
IN_LEVEL = true

-------------------------------------------------------------------------------
section("rule_defaults_from_schema")
coop_menu_options = { build_page = function() error("the rules do not come from the options page any more") end }
local n = 0
for k, v in pairs(coop_economy_core.RULES) do
	n = n + 1
	check(cs.rule("economy/" .. k) == v, "rule economy/" .. k .. " = RULES default (" .. tostring(v) .. ")")
end
check(n == 14, "14 economy rules")
check(cs.rule("core/join_spawn") == "faction_start", "core rule join_spawn is at the faction's base (the catalog's default since F3a)")
check(cs.rule("economy/nope") == nil and cs.rule("core/client_quicksave") == nil and cs.rule("other/gather_radius") == nil and cs.rule(5) == nil,
	"unknown rules are nil")
gs.put("o", "coop/coop_session/gather_radius", "35")
cs.on_game_start()
SendScriptCallback("on_option_change")
NOW = NOW + 5000
check(cs.rule("economy/gather_radius") == 35, "a rule of the running game reads the record")
coop_menu_options = nil

-------------------------------------------------------------------------------
section("options_page_has_no_session_group")
ui_options.options = {}
function ui_options.init_opt_base() ui_options.options = { { id = "video" }, { id = "sound" } } end
local mo = load_script_file("coop_menu_options")
mo.install()
ui_options.init_opt_base()
local page
for _, t in ipairs(ui_options.options) do
	if t.id == "coop" then page = t end
end
check(page ~= nil, "the co-op page is there")
local groups = {}
for _, g in ipairs(page and page.gr or {}) do groups[#groups + 1] = g.id end
check(table.concat(groups, ",") == "coop_player", "only the player group is left (" .. table.concat(groups, ",") .. ")")
check(mo.share_entries == nil, "the helper of the removed share list is gone")

-------------------------------------------------------------------------------
section("strings")
local BS = string.char(92)
local function string_ids(lang)
	local ids = {}
	local pipe = io.popen("dir /b gamedata" .. BS .. "configs" .. BS .. "text" .. BS .. lang .. BS .. "*.xml 2>nul")
	for name in pipe:lines() do
		name = name:gsub("\r", "")
		local fh = io.open("gamedata/configs/text/" .. lang .. "/" .. name, "rb")
		if fh then
			local src = fh:read("*a")
			fh:close()
			for id in src:gmatch('<string%s+id="([^"]+)"') do ids[id] = (ids[id] or 0) + 1 end
		end
	end
	pipe:close()
	return ids
end
local catalog_ids = {}
local function require_catalog_id(id)
	if id and id:match("^st_coop_game_") then catalog_ids[id] = true end
end
for _, tab in ipairs(sc.TABS) do require_catalog_id("st_coop_game_tab_" .. tab) end
for _, key in ipairs(sc.keys()) do
	local item = sc.item(key)
	require_catalog_id(item.text)
	require_catalog_id(item.note)
	for _, choice in ipairs(item.values) do require_catalog_id(choice[2]) end
end
local need = {}
local valid_catalog_ids = true
for id in pairs(catalog_ids) do
	need[#need + 1] = id
	if not id:match("^st_coop_game_[%w_]+$") then valid_catalog_ids = false end
end
table.sort(need)
check(valid_catalog_ids and #need > 150, "the settings catalog uses plain string ids")
local current_catalog_ids = {
	"st_coop_game_join_spawn", "st_coop_game_loot_claim", "st_coop_game_npc_finish_downed", "st_coop_game_join_spawn_host",
	"st_coop_game_join_spawn_faction_start", "st_coop_game_tab_death", "st_coop_game_tab_other", "st_coop_game_on", "st_coop_game_off",
	"st_coop_game_death_mode", "st_coop_game_death_mode_hardcore", "st_coop_game_revive_health_0_75",
	"st_coop_game_applies_next_emission", "st_coop_game_applies_new_levels", "st_coop_game_emission_fate_turn_to_zombie",
	"st_coop_game_autosave_interval_0",
}
for _, id in ipairs(current_catalog_ids) do
	check(catalog_ids[id], "the settings catalog names " .. id)
end
for _, id in ipairs({ "split_levels", "story_together", "world_server", "world_server_hint" }) do
	check(not catalog_ids["st_coop_game_" .. id], "the settings catalog omits " .. id)
end
for _, id in ipairs({ "st_coop_opt_game_note", "st_coop_opt_machine_note", "st_coop_opt_locked_note", "st_coop_opt_personal_note", "st_coop_game_migrated",
	"st_coop_game_title", "st_coop_game_created_only", "st_coop_game_applies_on_load", "st_coop_game_applies_next_weather",
	"st_coop_game_saved", "st_coop_game_running", "st_coop_game_old_save", "st_coop_game_take_machine",
	"st_coop_game_take_machine_confirm" }) do
	need[#need + 1] = id
end
for _, lang in ipairs({ "eng", "rus" }) do
	local have = string_ids(lang)
	local missing, dup = {}, {}
	for _, id in ipairs(need) do
		if not have[id] then missing[#missing + 1] = id end
	end
	for id, n in pairs(have) do
		if n > 1 and id:find("^st_coop_game_") then dup[#dup + 1] = id end
	end
	check(#need > 200 and #missing == 0, lang .. ": every id of the catalog and of the notes has a string (" .. #need .. " ids; missing: "
		.. table.concat(missing, ",") .. ")")
	check(#dup == 0, lang .. ": no id twice (" .. table.concat(dup, ",") .. ")")
end
-- the ids the two scripts name exist
for _, name in ipairs({ "coop_game_settings", "coop_settings" }) do
	local fh = assert(io.open("gamedata/scripts/" .. name .. ".script", "rb"))
	local src = fh:read("*a")
	fh:close()
	local have, absent = string_ids("eng"), {}
	for id in src:gmatch('"(st_coop_[%w_]+)"') do
		if id:sub(-1) ~= "_" and not have[id] then absent[#absent + 1] = id end
	end
	check(#absent == 0, name .. ": the string ids it names exist (" .. table.concat(absent, ",") .. ")")
end

-------------------------------------------------------------------------------
section("status")
check(type(gs.status_line()) == "string" and gs.status_line():find(S1.id, 1, true) ~= nil, "status_line names the game")
check(pcall(cs.print_status) and pcall(gs.print_status), "the status lines print")

-------------------------------------------------------------------------------
section("the chronicle window: title, where a save was made, the autosave's game")
SET_GAME = {}
SET_GAME_RESULT = true
coop.autosave = { set_game = function(id) SET_GAME[#SET_GAME + 1] = id; return SET_GAME_RESULT end }
level.name = function() return "k00_marsh" end
game = game or {}
game.get_game_time = function()
	return { get = function() return 2012, 3, 15, 7, 5, 0, 0 end }
end
local keep_session = SESSION
SESSION = { players = { { nick = "stormie" }, { nick = "kent" } } }
local RT = rc.new({}, { name = "Stalker", title = "With Kent", faction = "stalker" })
GAME.staged = nil
assert(gs.stage_new(RT))
gs.before_world_start("new", "")
check(SET_GAME[#SET_GAME] == RT.id, "a game in force gives its id to the autosaves")
check(RT.id:find("^[0-9a-z%-]+$") ~= nil and #RT.id <= 32, "the id of a record is one the engine takes (" .. RT.id .. ")")
check(gs.autosave_game("g-1") == true and SET_GAME[#SET_GAME] == "g-1", "the window names the ring on every choice of a game")
check(gs.autosave_game(nil) == true and SET_GAME[#SET_GAME] == "", "no game: the old ring")
SET_GAME_RESULT = false
check(gs.autosave_game("Bad_Id") == false, "an id the engine refuses: no error, and the caller can tell")
SET_GAME_RESULT = true
gs.autosave_game(RT.id)
check(gs.active().title == "With Kent", "the new game's title is in the record")
local m = {}
gs.save_state(m)
check(m.coop_game and m.coop_game.at and m.coop_game.at.level == "k00_marsh", "every save says where it was made")
check(m.coop_game.at.game_time == "15/03/2012 07:05", "at what time of the game (the form of coop_saves.details)")
check(type(m.coop_game.at.real_time) == "number", "and of the real world")
check(m.coop_game.at.players[1] == "stormie" and m.coop_game.at.players[2] == "kent", "and who was there")
check(gs.active().at == nil, "the record itself carries no `at`")
check(card_of(RT.id).title == "With Kent" and card_of(RT.id).at == nil, "the card has the title and no `at`")
VFS[SAVES .. "atsave.scoc"] = marshal.encode(m)
MTIME[SAVES .. "atsave.scoc"] = 99
local gid, grec = gs.game_of_save("atsave")
check(gid == RT.id and grec.at and grec.at.level == "k00_marsh" and grec.title == "With Kent", "game_of_save gives it back without opening the save")
local found
for _, g in ipairs(gs.list_games()) do if g.id == RT.id then found = g end end
check(found and found.title == "With Kent", "list_games has the title")
-- the launcher's card (coop_json_card): the launcher cannot read the marshal of <id>.cgame
local jtext = VFS[SAVES .. RT.id .. ".cgame.json"]
check(type(jtext) == "string" and jtext:find("\"id\":\"" .. RT.id .. "\"", 1, true) ~= nil, "every card has a readable twin for the launcher")
check(type(jtext) == "string" and jtext:find("\"title\":\"With Kent\"", 1, true) ~= nil and jtext:find("\"faction\":\"stalker\"", 1, true) ~= nil,
	"with the title and the faction")
check(type(jtext) == "string" and jtext:find("\"players\":[\"stormie\",\"kent\"]", 1, true) ~= nil, "and who played at the last save")
check(type(jtext) == "string" and jtext:find("\"world_server\":false", 1, true) ~= nil and jtext:find("\"last_played\":\"", 1, true) ~= nil,
	"whether the world is a process of its own, and when it was played")
-- the journal of the world's saves (coop_saves_journal): the launcher's chronicle of a world
local JPATH = SAVES .. RT.id .. ".csaves.json"
check(VFS[JPATH] == nil, "a save that has no name of its own yet writes no line: the engine names an autosave later")
local stock_players, stock_alife = coop.players, rawget(_G, "alife")
coop.players = function() return { { nick = "stormie", level = 3 }, { nick = "kent" }, { nick = "" }, "junk" } end
function alife() return { level_name = function(_, id) return ({ [3] = "l05_bar" })[id] end } end
gs.save_state({})
gs.on_autosave("coop_auto_" .. RT.id .. "_2", 3)
local jr = VFS[JPATH] or ""
check(jr:find('{"format":1,"id":"' .. RT.id .. '","saves":[', 1, true) == 1, "the engine named the autosave: the journal is written, for this game")
check(jr:find('{"stem":"coop_auto_' .. RT.id .. '_2","when":"', 1, true) ~= nil
	and jr:find('_2","when":"%d%d%d%d%-%d%d%-%d%d %d%d:%d%d","why":"end","game_time":"15/03/2012 07:05"') ~= nil,
	"the slot, when it was written, why (the engine's reason 3) and the game's own time")
check(jr:find('"players":[{"nick":"stormie","level":"l05_bar"},{"nick":"kent","level":"k00_marsh"}]', 1, true) ~= nil,
	"who stood where: a player's own level where the engine says it, else the level of the save")
gs.on_autosave("coop_auto_" .. RT.id .. "_3", 0)
gs.on_autosave("coop_auto_" .. RT.id .. "_2", 0)
jr = VFS[JPATH] or ""
local _, lines_n = jr:gsub('{"stem":', "")
check(lines_n == 2 and jr:find('_3","when"', 1, true) < jr:find('_2","when"', 1, true) and jr:find('_2","when":"[^"]*","why":"timer"') ~= nil,
	"a slot written again has one line, the newest, and it is last")
save_game("byhand.scop")
jr = VFS[JPATH] or ""
check(jr:find('"stem":"byhand","when":"[^"]*","why":"save"') ~= nil, "a save under its own name is a line at once")
save_game("coop_auto_tmp.scop")
save_game("coop_join_1.scop")
jr = VFS[JPATH] or ""
check(jr:find("coop_auto_tmp", 1, true) == nil and jr:find("coop_join_1", 1, true) == nil, "the temporary pair and a snapshot for a joining player are no saves of the world")
gs.on_autosave("", 0)
gs.on_autosave(nil, 0)
check(select(2, (VFS[JPATH] or ""):gsub('{"stem":', "")) == 3, "a call without a name adds nothing")
coop.players, alife = stock_players, stock_alife
-- a world server alone: its own seat plays no character, nobody was there
coop.is_dedicated = function() return true end
SESSION = { nick = "server", players = {} }
local alone = {}
gs.save_state(alone)
check(alone.coop_game.at.players == nil, "a save of a world server with nobody in has no players (its own seat is none)")
local jalone = VFS[SAVES .. RT.id .. ".cgame.json"]
check(type(jalone) == "string" and jalone:find("players", 1, true) == nil and jalone:find("\"server\"", 1, true) == nil,
	"and the launcher's card names nobody")
coop.is_dedicated = nil
SESSION = { nick = "stormie", players = {} }
dofile("tests/lua/support/save_location.lua")(gs, check)
local solo = {}
gs.save_state(solo)
check(solo.coop_game.at.players and solo.coop_game.at.players[1] == "stormie", "an ordinary host alone is the one player, as before")
gs.before_world_start("load", "atsave")
check(gs.active() and gs.active().id == RT.id and gs.active().at == nil and SET_GAME[#SET_GAME] == RT.id, "a load: the same game, `at` stays in the save")
local n_set = #SET_GAME
gs.before_world_start("load", "nothing_here")
check(SET_GAME[n_set + 1] == "" and gs.active() == nil, "a world without a game: the old autosave names")
coop.autosave = {}
check(pcall(gs.before_world_start, "new", ""), "an exe without set_game works")
check(gs.autosave_game("g1") == false, "and says nothing was set")
coop.autosave = nil
check(pcall(gs.before_world_start, "new", ""), "and one without coop.autosave")
level.name = nil
gs.before_world_start("load", "atsave")
local m2 = {}
check(pcall(gs.save_state, m2) and m2.coop_game and m2.coop_game.at == nil or (m2.coop_game and m2.coop_game.at.level == nil), "no level name: the save is still written")
SESSION = keep_session

-------------------------------------------------------------------------------
section("a deleted save: the card names the newest save of its game that is left (the launcher reads last_save)")
-- coop_saves.delete has taken the files of one save of a game that is not loaded; the card of that game still names it as its last
-- save. The launcher's card (<id>.cgame.json) gives that stem to the launcher, which looks for the file. The card names the newest
-- save of the game that is left instead (the file's time, the block says the game, a name the card's writer takes), with the
-- players of that save, or none when none is left. Nothing else of the card changes; a card that names another save is not written.
do
	reset_disk()
	gs.before_world_start("new", "") -- no game in force: the deleted save's game is not the running one
	local GA = make_record({}, { name = "Alpha", faction = "dolg", world = {} })
	local GB = make_record({}, { name = "Beta", faction = "dolg", world = {} })
	-- a save of a game on the disk: its .scop written at time t, its block with who was there
	local function save_on_disk(stem, rec, t, players)
		local block = rec and rc.clone(rec) or nil
		if block then block.at = { level = "l01_escape", players = players } end
		put_save(stem, block)
		VFS[SAVES .. stem .. ".scop"] = "scop"
		MTIME[SAVES .. stem .. ".scop"], MTIME[SAVES .. stem .. ".scoc"] = t, t
	end
	local function gone(stem) -- what coop_saves.delete leaves of a save
		VFS[SAVES .. stem .. ".scop"], VFS[SAVES .. stem .. ".scoc"] = nil, nil
	end
	local SLOT = "coop_auto_" .. GA.id .. "_1"
	save_on_disk("a_old", GA, 10, { "stormie" })
	save_on_disk(SLOT, GA, 20, { "stormie", "kent" })
	save_on_disk("coop_join_1", GA, 25, { "kent" }) -- the snapshot a joining player was sent, with a .scop here: never the last save
	save_on_disk("plain", nil, 26) -- a save of no game
	save_on_disk("Mine", GA, 30, { "kent" })
	save_on_disk("b_new", GB, 40, { "bob" }) -- newer, of another game
	local CA = rc.clone(GA)
	CA.title, CA.last_save, CA.last_played, CA.rev = "Alpha's", "Mine", "2026-10-20 10:00", 2
	put_card(CA)
	local CB = rc.clone(GB)
	CB.last_save = "b_new"
	put_card(CB)
	local before_b = VFS[SAVES .. GB.id .. ".cgame"]

	gone("Mine")
	check(type(gs.save_deleted) == "function" and gs.save_deleted(GA.id, "mine") == true,
		"the card's last save is deleted (any letter case): the card is written")
	local A1 = card_of(GA.id)
	check(A1.last_save == SLOT, "it names the newest save of the game that is left, not the join snapshot, nor another game's ("
		.. tostring(A1.last_save) .. ")")
	check(A1.rev == 2 and A1.last_played == "2026-10-20 10:00" and A1.title == "Alpha's" and A1.name == "Alpha"
		and A1.values["c|coop_death_mode"] == CA.values["c|coop_death_mode"], "the rest of the card stays: revision, settings, when played")
	local jA = VFS[SAVES .. GA.id .. ".cgame.json"] or ""
	check(jA:find('"last_save":"' .. SLOT .. '"', 1, true) ~= nil and jA:find('"players":["stormie","kent"]', 1, true) ~= nil
		and jA:find('"rev":2', 1, true) ~= nil, "the launcher's card says the same, with the players of that save (" .. jA .. ")")
	check(VFS[SAVES .. GB.id .. ".cgame"] == before_b and VFS[SAVES .. GB.id .. ".cgame.json"] == nil, "another game's card is untouched")

	local before_a, before_ja = VFS[SAVES .. GA.id .. ".cgame"], VFS[SAVES .. GA.id .. ".cgame.json"]
	gone("a_old")
	check(type(gs.save_deleted) == "function" and gs.save_deleted(GA.id, "a_old") == false and VFS[SAVES .. GA.id .. ".cgame"] == before_a
		and VFS[SAVES .. GA.id .. ".cgame.json"] == before_ja, "a save the card does not name: nothing is written")
	check(type(gs.save_deleted) == "function" and gs.save_deleted("nope", SLOT) == false and gs.save_deleted(nil, SLOT) == false
		and gs.save_deleted(GA.id, nil) == false and gs.save_deleted("../x", SLOT) == false
		and gs.save_deleted(GA.id, "..\\" .. SLOT) == false, "no such game, a bad id or name: nothing")

	gone(SLOT)
	check(type(gs.save_deleted) == "function" and gs.save_deleted(GA.id, SLOT) == true, "its last save left is deleted too: the card is written")
	local A2 = card_of(GA.id)
	local jA2 = VFS[SAVES .. GA.id .. ".cgame.json"] or ""
	check(A2 and A2.last_save == nil and A2.title == "Alpha's" and A2.rev == 2, "no save of the game is left: the card names none and stays")
	check(jA2:find("last_save", 1, true) == nil and jA2:find("players", 1, true) == nil and jA2:find('"title":"Alpha\'s"', 1, true) ~= nil,
		"and the launcher's card has no last save and no players (" .. jA2 .. ")")

	-- a card that cannot be written: no error, and the caller can tell
	save_on_disk("again", GA, 50, { "stormie" })
	local CA3 = card_of(GA.id)
	CA3.last_save = "again"
	put_card(CA3)
	gone("again")
	WRITE_FAIL = true
	local okw, changed = pcall(function() return gs.save_deleted(GA.id, "again") end)
	WRITE_FAIL = false
	check(okw and changed == false and card_of(GA.id).last_save == "again", "the disk refuses the card: false, no error, the old card stays")
end

-------------------------------------------------------------------------------
section("first_save_directory_and_io_diagnostics")
local saved_open, saved_lfs = io.open, rawget(_G, "lfs")
local directory_exists, mkdir_calls, mkdir_path = false, 0, nil
lfs = { mkdir = function(path)
	mkdir_path = path
	mkdir_calls = mkdir_calls + 1
	directory_exists = true
	return true
end }
io.open = function(path, mode)
	if virtual(path) and mode == "wb" and not directory_exists then
		return nil, path .. ": No such file or directory"
	end
	return saved_open(path, mode)
end
local fresh_record = make_record({})
GAME.staged = { payload = assert(rc.encode(fresh_record, marshal)), faction = "dolg" }
gs.before_world_start("new", "")
gs.save_state({}) -- stock creates the directory only after this callback returns
check(mkdir_calls == 1 and mkdir_path == SAVES and card_of(fresh_record.id) ~= nil,
	"first save creates its card before stock mkdir")
io.open, lfs = saved_open, saved_lfs

-- The engine's Lua has no os.rename and no os.remove (xrServerEntities/script_storage.cpp disable_os_funcs): a card written through a
-- temporary file could not be moved, and "<id>.cgame.tmp" stayed next to every card for good (live 2026-11-13).
do
	local saved_rename, saved_remove = os.rename, os.remove
	os.rename, os.remove = nil, nil
	for path in pairs(VFS) do if path:sub(-4) == ".tmp" then VFS[path] = nil end end
	gs.save_state({})
	local left = 0
	for path in pairs(VFS) do if path:sub(-4) == ".tmp" then left = left + 1 end end
	os.rename, os.remove = saved_rename, saved_remove
	check(left == 0, "no os.rename (the engine's Lua): the card is written in place and leaves no .tmp twin (" .. left .. " left)")
	check(card_of(fresh_record.id) ~= nil, "and the card is there")
end

local function card_failure(mode)
	local saved_rename, saved_remove = os.rename, os.remove
	LOG = {}
	io.open = function(path, access)
		if virtual(path) and access == "wb" then
			if mode == "open" or path:sub(-4) ~= ".tmp" then return nil, path .. ": Permission denied" end
			if mode == "write" then
				return { write = function() return nil, "No space left on device" end, close = function() return true end }
			end
			if mode == "close" then
				return { write = function(self) return self end, close = function() return nil, "No space left on device" end }
			end
		end
		return saved_open(path, access)
	end
	os.rename = function() return nil, "Permission denied" end
	gs.save_state({})
	io.open, os.rename, os.remove = saved_open, saved_rename, saved_remove
	return table.concat(LOG, "\n")
end
local denied = card_failure("open")
check(denied:find("tmp open", 1, true) and denied:find("in-place open", 1, true)
	and denied:find("Permission denied", 1, true), "card failure retains both open stages and the OS reason")
check(not denied:find(SAVES, 1, true) and denied:find("<save-file>", 1, true), "card error redacts the filesystem path")
local full = card_failure("write")
check(full:find("tmp write", 1, true) and full:find("No space left on device", 1, true), "write failure retains the OS reason")
local close_failed = card_failure("close")
check(close_failed:find("tmp close", 1, true) and close_failed:find("No space left on device", 1, true),
	"buffered close failure retains the OS reason")
local rename_denied = card_failure("rename")
check(rename_denied:find("rename", 1, true) and rename_denied:find("in-place open", 1, true), "rename and fallback errors are both retained")

section("early_read_io_diagnostics")
local early_record = make_record({})
put_save("early_io", early_record)
LOG = {}
io.open = function(path, mode)
	if path == SAVES .. "early_io.scoc" and mode == "rb" then return nil, path .. ": Permission denied" end
	return saved_open(path, mode)
end
gs.before_world_start("load", "early_io")
io.open = saved_open
local early_error = table.concat(LOG, "\n")
check(early_error:find("read open", 1, true) and early_error:find("Permission denied", 1, true)
	and not early_error:find(SAVES, 1, true), "early read reports the failed operation without a filesystem path")
gs.before_world_start("load", "early_io")
OPTION_CHANGES = 0
gs.load_state({ coop_game = early_record })
gs.actor_on_first_update()
check(gs.active() and gs.active().id == early_record.id and OPTION_CHANGES == 0,
	"a readable sidecar activates early and never sends the late option-change callback")

-------------------------------------------------------------------------------
section("new_world_presets_in_force")
-- Live 2026-11-16 (owner, build 51): "economy Tourist gets set, as if no setting of the launcher works at creation". The stock
-- game_difficulties builds its factors in its own on_game_load from the save's tables and keeps them. The stock new game code
-- (ui_mm_faction_select's on_game_load) puts the chosen difficulty and economy into the save's tables AFTER that: the callbacks
-- run in the order the scripts registered them, by name. Single player loads everything again at once (a new game changes the
-- level); a world server stays on its level, so the whole first session of a new world ran on preset 1.
do
	-- The stand-in of game_difficulties above reads and writes FACTORS: here FACTORS are the factors in force (the stock module's
	-- own copies) and M_DATA the save's tables, two things as in the game.
	local keep_g, keep_e, keep_route, keep_m = FACTORS.g, FACTORS.e, rawget(_G, "coop_route"), M_DATA
	local PRESET = { e = { [1] = { buy = 1.25, arty_chance = 0.6 }, [3] = { buy = 0.75, arty_chance = 0.2 } },
		g = { [1] = { hit_power = 1 }, [3] = { hit_power = 1.6 } } }
	local loads
	-- a model of the stock module: the factors in force are copies made at on_game_load, by the preset of that moment
	local function build(src, stored)
		local t = { type = stored.type or 1 }
		for k, v in pairs(PRESET[src][t.type]) do
			if stored[k] ~= nil then t[k] = stored[k] else t[k] = v end
		end
		FACTORS[src] = t
	end
	local function gd_on_game_load()
		loads = loads + 1
		if type(M_DATA.diff_eco) ~= "table" then M_DATA.diff_eco = { type = 1 } end
		if type(M_DATA.diff_game) ~= "table" then M_DATA.diff_game = { type = 1 } end
		build("e", M_DATA.diff_eco)
		build("g", M_DATA.diff_game)
	end
	local asked = {}
	local ROUTE = { handlers_from = function(cb, script)
		asked[#asked + 1] = cb .. "/" .. script
		return (cb == "on_game_load" and script == "game_difficulties") and { gd_on_game_load } or {}
	end }
	-- a new world whose creator chose economy 3 and difficulty 3: the stock writes them after game_difficulties has loaded
	local function new_world(stock_writes_late)
		FACTORS.g, FACTORS.e, loads = {}, {}, 0
		M_DATA = {}
		reset_disk()
		check(gs.stage_new(make_record({})) == true, "a new world is staged")
		gs.before_world_start("new", "")
		if not stock_writes_late then
			M_DATA.diff_eco, M_DATA.diff_game = { type = 3, buy = 0.75 }, { type = 3, hit_power = 1.6 }
		end
		gd_on_game_load()
		if stock_writes_late then
			-- ui_mm_faction_select: NEW tables, holding what its own list of factors has
			M_DATA.diff_eco, M_DATA.diff_game = { type = 3, buy = 0.75 }, { type = 3, hit_power = 1.6 }
		end
	end
	local E, G = function(k) return game_difficulties.get_eco_factor(k) end, function(k) return game_difficulties.get_game_factor(k) end

	coop_route = ROUTE
	new_world(true)
	check(E("type") == 1 and E("buy") == 1.25 and G("hit_power") == 1, "the model: after the stock order of loading preset 1 is in force")
	gs.actor_on_first_update()
	check(E("type") == 3 and E("buy") == 0.75, "after the first update the chosen economy is in force")
	check(E("arty_chance") == 0.2, "a factor the choice does not list comes from the chosen preset too")
	check(G("type") == 3 and G("hit_power") == 1.6, "and the chosen difficulty")
	check(loads == 2 and asked[1] == "on_game_load/game_difficulties", "the stock handler ran once more, as a level change runs it")
	do
		local A = gs.active()
		check(A and A.values["e|buy"] == 0.75 and A.values["g|hit_power"] == 1.6, "the record mirrors the chosen factors, not preset 1's")
	end
	check(cs.read_factors(true).e.type == 3, "what the clients are sent names the chosen preset")

	-- the stock wrote first (another order of the callbacks, or a game that loads again): nothing is stale, nothing is run again
	new_world(false)
	gs.actor_on_first_update()
	check(loads == 1 and E("type") == 3 and E("buy") == 0.75, "factors that are the save's already are left alone")

	-- the handler cannot be found (no router, a replaced script): the setters bring what the save's tables hold
	coop_route = nil
	new_world(true)
	gs.actor_on_first_update()
	check(loads == 1 and E("type") == 3 and E("buy") == 0.75 and G("type") == 3 and G("hit_power") == 1.6,
		"without the handler the save's own values are set through the setters")
	coop_route = { handlers_from = function() error("broken") end }
	new_world(true)
	check(pcall(gs.actor_on_first_update) and E("type") == 3 and E("buy") == 0.75, "a failing lookup is not an error: the setters do it")
	coop_route = { handlers_from = function() return { function() error("stock died") end } end }
	new_world(true)
	check(pcall(gs.actor_on_first_update) and E("type") == 3, "a stock handler that dies is not an error either")

	FACTORS.g, FACTORS.e, coop_route, M_DATA = keep_g, keep_e, keep_route, keep_m
end

section("loads keep retired world flags without sending them to the engine")
do
	local unknown = "coop_unknown_test_rule"
	GAME.refused = {
		coop_split_levels = "NotAllowed", coop_story_together = "NotAllowed",
		coop_world_server = "NotAllowed", [unknown] = "NotAllowed",
	}
	local function check_load(label, values)
		local record = make_record(values)
		put_save("retired_flags", record)
		LOG = {}
		local calls = GAME.cvar_calls
		gs.before_world_start("load", "retired_flags")
		local active = gs.active()
		local refusals = {}
		for _, line in ipairs(LOG) do
			if line:find("! console rule ", 1, true) then refusals[#refusals + 1] = line end
		end
		check(active and active.id == record.id and gs.origin() == "save", label .. ": the old record loads")
		for key, value in pairs(values) do
			check(active and active.values[key] == value, label .. ": preserves " .. key)
		end
		check(GAME.cvar_calls == calls + 1 and GAME.cvars.coop_bleedout == "90",
			label .. ": still applies supported console rules")
		check(GAME.cvars.coop_split_levels == nil and GAME.cvars.coop_story_together == nil and GAME.cvars.coop_world_server == nil,
			label .. ": retired rules never reach the engine")
		check(#refusals == 1 and refusals[1]:find("! console rule " .. unknown .. " refused by the engine: NotAllowed", 1, true),
			label .. ": only the unknown rule is logged (" .. table.concat(refusals, "; ") .. ")")
	end
	reset_disk()
	check_load("Co-op / legacy hybrid", {
		["c|coop_split_levels"] = "1", ["c|coop_story_together"] = "1", ["c|coop_world_server"] = "0",
		["c|coop_bleedout"] = "90", ["c|" .. unknown] = "1",
	})
	check_load("Server", {
		["c|coop_split_levels"] = "1", ["c|coop_world_server"] = "1",
		["c|coop_bleedout"] = "90", ["c|" .. unknown] = "1",
	})
end

-------------------------------------------------------------------------------
section("the creator of a staged world (plan 2026-11-12 stage 5; from coop_dedicated, step S4 A-S4D)")
-- The record's creator, for the engine (coop_join.cpp host_make_creator / host_mark_creator_made) and coop_menu_char's exact
-- plan. Only a world a world server stages from coop_new_world.ltx has one; every other record (a co-op host's) has none.
do
	check(type(gs.creator) == "function" and type(gs.creator_facts) == "function" and type(gs.creator_made) == "function",
		"creator, creator_facts and creator_made are the Core's")
	reset_disk()
	local rec = make_record()
	rec.creator = { name = "Strelok", loadout = { "wpn_pm", "wpn_pm" }, money = 10, map = "", bare = false, used = false }
	check(gs.stage_new(rec) == true, "a record with a creator is staged")
	gs.before_world_start("new", "")
	local c = gs.active() and gs.active().creator
	local f = gs.creator_facts()
	check(c ~= nil and f.creator == true and f.used == false and f.loadout == "wpn_pm,wpn_pm" and f.count == 2 and f.bare == false,
		"the creator's facts for the engine")
	check(gs.creator() == c, "his record for the plan")
	check(gs.creator_made() == true and c.used == true and gs.creator_facts().used == true, "made once: marked")
	check(gs.stage_new(make_record()) == true, "a record without a creator (a co-op host's) is staged")
	gs.before_world_start("new", "")
	check(gs.active() ~= nil and gs.creator_facts().creator == false and gs.creator() == nil and gs.creator_made() == false,
		"no creator in the record")
	gs.before_world_start("new", "")
	check(gs.active() == nil and gs.creator_facts().creator == false and gs.creator() == nil and gs.creator_made() == false
		and gs.creator_facts().loadout == "" and gs.creator_facts().count == 0, "no record at all")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
