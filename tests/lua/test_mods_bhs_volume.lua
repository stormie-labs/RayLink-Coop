-- Body Health System (zzz_player_injuries, the build's own file) and a co-op fall: after a revive or a respawn the effects
-- volume is the one the player played with before he fell. The mod keeps head_tbl.volume, the master volume option as it
-- was when the table was filled, in its save state (a session keeps it per player: coop_mods_pdata, a client's record on
-- the host or on the world server); its first update sets the effects volume to the option itself and leaves head_tbl.volume
-- as the save brought it. Its concussion fades the effects to 0.01 and its own timer gives head_tbl.volume back a second
-- later. A revive or a fresh body must not write a volume of its own: a head_tbl from an earlier session (the volume set in
-- the main menu since) would put an old volume over the player's. The real mod functions run here (script_sets.lua
-- build_script), the console is a recording stub with the engine's CCC_Float rules.
-- Runs as a co-op client (coopc, default), a co-op host (cooph) and a server player (srvc).
local ROLE = MODE_ARG or "coopc"
MODE = ROLE == "cooph" and "host" or "client"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

local OPTION = 0.8 -- the master volume option the player plays with now
local OLD = 0.3 -- the option of an earlier session, in the head_tbl his save or record brought
local HOST_OLD = 1.0 -- the host's own head_tbl in the save a client loads (never the client's)

-- The console: snd_volume_eff and snd_volume_music are CCC_Float in [0, 1]; Execute reads atof, so a word reads as 0.
CONSOLE = { snd_volume_eff = 1, snd_volume_music = 1 }
EXECS = {}
function exec_console_cmd(c)
	EXECS[#EXECS + 1] = c
	local name, arg = tostring(c):match("^(%S+)%s*(.*)$")
	if name and CONSOLE[name] ~= nil then
		local v = tonumber(arg) or 0
		if v >= 0 and v <= 1 then CONSOLE[name] = v end
	end
end
function get_console_cmd(typ, name)
	local v = CONSOLE[name]
	if typ == 2 then return v end
	return v ~= nil and tostring(v) or nil
end
local function eff_writes()
	local n = 0
	for _, c in ipairs(EXECS) do if c:find("^snd_volume_eff") then n = n + 1 end end
	return n
end

-- ui_options.get of a cmd option: the cached option value (axr_options), not the console.
OPTIONS = { ["sound/general/master_volume"] = OPTION }
ui_options = { get = function(id) return OPTIONS[id] end }
function round_idp(v, idp)
	local m = 10 ^ (idp or 0)
	return math.floor(v * m + 0.5) / m
end
local MCM = { TEXT_BASED_PATCH = false, NEW_LIMB_PENALTIES_FEATURE = true, head_penalty_minimum_hp = 2,
	head_animation_power = 1, chance_damage_on_footstep = 0, hud_toggle_key_bind = 0 }
zzz_player_injuries_mcm = { get_config = function(k) return MCM[k] end }
grok_progressive_rad_damages = { grok_rads = 0 }
VEC_ZERO = vector()
PPE = {}
level.add_pp_effector = function(f, id) PPE[id] = f end
level.remove_pp_effector = function(id) PPE[id] = nil end
level.set_pp_effector_factor = function() end
getmetatable(sound_object("x")).__index.play_no_feedback = function(self) self._playing = true end
utils_obj = {
	save_var = function(o, k, v)
		local st = db.storage[o:id()]
		st.pstor = st.pstor or {}
		st.pstor[k] = v
	end,
	load_var = function(o, k, d)
		local st = db.storage[o:id()]
		local v = st and st.pstor and st.pstor[k]
		if v == nil then return d end
		return v
	end,
}

-- The mod as the build ships it: its file locals and tables, the save state, the option and first-update callbacks, the
-- head hit, the concussion and its timer. The tail registers the four callbacks its on_game_start registers for them and
-- runs one update's call of the concussion the way its actor_on_update does (a global of the module: the adapter's
-- replacement is what runs).
do
	local path = build_script("gamma", "zzz_player_injuries")
	local fh = assert(io.open(path, "rb"), path)
	local src = fh:read("*a"):gsub("\r\n", "\n")
	fh:close()
	local function slice(first, last)
		local a = assert(src:find(first, 1, true), first)
		local b = assert(src:find(last, a + #first, true), last)
		return src:sub(a, b - 1)
	end
	local body = table.concat({
		slice("-- Mora's Edit", "local playername"),
		slice("local hitboxes={}", "local progress_stamina=nil"),
		slice("function r(val)", "function get_body_state()"),
		slice("local tg_effects_regen = 0", "\n--19 head"),
		[[
function on_game_start()
	RegisterScriptCallback("on_option_change", on_option_change)
	RegisterScriptCallback("actor_on_first_update", actor_on_first_update)
	RegisterScriptCallback("save_state", save_state)
	RegisterScriptCallback("load_state", load_state)
end
function _update() bhs_concussion() end
]],
	}, "\n")
	local m = setmetatable({}, { __index = _G })
	rawset(_G, "zzz_player_injuries", m)
	local f = assert(loadstring(body, "@zzz_player_injuries.script"))
	setfenv(f, m)
	f()
end
local ZPI = zzz_player_injuries

LIFE = "alive"
local actor = make_actor()
actor.get_actor_run_coef = function() return 1 end
actor.get_actor_runback_coef = function() return 1 end
actor.get_actor_sprint_koef = function() return 1 end
ZPI.on_game_start()
-- the drain diagnostic and the injury mod's adapter start with the others, each once, in file-name order
for _, n in ipairs(listed_present({ "coop_debug_drain", "coop_mods_voiced_actor_refined" })) do
	local listed = false
	for _, m in ipairs(MODS_FILES) do listed = listed or m == n end
	if not listed then MODS_FILES[#MODS_FILES + 1] = n end
end
table.sort(MODS_FILES)
start_all(ROLE_INSTALL[ROLE])
coop.life_of = function(id) return id == 0 and LIFE or nil end
db.storage[0] = db.storage[0] or {}
db.storage[0].pstor = db.storage[0].pstor or {}

local function head_tbl()
	return (coop_mods_core.find_local(ZPI, "head_tbl"))
end

-- One update of the game: the mod's concussion, the adapters' updates, the due time events.
local function updates(n)
	for _ = 1, n do
		ZPI._update()
		SendScriptCallback("actor_on_update")
		run_time_events(0)
	end
end

-- The world this player loads: the co-op host his own save, a player the save of the host or of the world server with
-- the host's own head_tbl and his record in it.
local function load_world()
	local m
	if ROLE == "cooph" then
		m = { head_tbl = { volume = OLD, stage = 0 } }
	else
		m = { head_tbl = { volume = HOST_OLD, stage = 0 },
			coop_mods_pdata = { ["500"] = { t = "T1", d = { head_tbl = { volume = OLD, stage = 0 } } } } }
	end
	alife_storage_manager.CALifeStorageManager_load(m)
	SendScriptCallback("actor_on_first_update")
	updates(2)
end

local function fall()
	LIFE = "wounded"
	updates(4)
end

local function die_and_respawn()
	LIFE = "dead"
	updates(4)
	NOW = NOW + 15000 -- the respawn delay
	LIFE = "respawning"
	updates(2)
	LIFE = "alive"
	SendScriptCallback("coop_respawned", "checkpoint", 60, 10, 0, 1)
	updates(4)
end

local function revive()
	LIFE = "alive"
	SendScriptCallback("coop_actor_revived", 1, nil)
	updates(4)
end

print("== the effects volume through a fall (" .. ROLE .. ")")
load_world()
local H = head_tbl()
check(type(H) == "table" and H.volume == OLD,
	"the load brought his own head_tbl of an earlier session (volume " .. tostring(H and H.volume) ..
	(ROLE == "cooph" and ", from his save)" or ", from his record, not the host's)"))
check(CONSOLE.snd_volume_eff == OPTION, "the mod's first update set the effects volume to the option (" ..
	tostring(CONSOLE.snd_volume_eff) .. ")")

-- 1. he falls, bleeds out, waits for his respawn: the fresh body leaves his volume alone
NOW = NOW + 60000
local before = CONSOLE.snd_volume_eff
local writes = eff_writes()
fall()
die_and_respawn()
check(coop_debug_drain._test.fresh_count() == 1, "one fresh body")
check(CONSOLE.snd_volume_eff == before, "respawn: the effects volume is the one before the fall, " .. tostring(before) ..
	" (now " .. tostring(CONSOLE.snd_volume_eff) .. ")")
check(eff_writes() == writes, "respawn: nothing wrote the effects volume (" .. (eff_writes() - writes) .. " writes)")
local line = log_has("fresh body: before")
check(line and line:find("volume effects 0.80 music 1.00 | after ", 1, true) and line:find("volume effects 0.80 music 1.00$"),
	"the respawn's log line names the volumes before and after (" .. tostring(line) .. ")")

-- 2. he falls, a teammate revives him: the same
NOW = NOW + 60000
CONSOLE.snd_volume_eff = OPTION
before = CONSOLE.snd_volume_eff
writes = eff_writes()
fall()
revive()
check(CONSOLE.snd_volume_eff == before, "revive: the effects volume is the one before the fall, " .. tostring(before) ..
	" (now " .. tostring(CONSOLE.snd_volume_eff) .. ")")
check(eff_writes() == writes, "revive: nothing wrote the effects volume (" .. (eff_writes() - writes) .. " writes)")

-- 3. a concussion that is still fading when he falls: the mod's own timer gives the volume back; the fresh body after it
-- leaves it so and he stands up without a concussion
NOW = NOW + 60000
CONSOLE.snd_volume_eff = OPTION
SendScriptCallback("on_option_change") -- the options accepted in this session: head_tbl.volume is the option again
H = head_tbl()
check(H.volume == OPTION, "the options accepted in the session: head_tbl.volume is the option (" .. tostring(H.volume) .. ")")
before = CONSOLE.snd_volume_eff
ZPI.recieved_damage(0.2, 15) -- a head hit of 4 HP: past the mod's concussion threshold
updates(1)
check(CONSOLE.snd_volume_eff == 0.01 and H.stage == 1, "the head hit: the mod's concussion faded the effects to 0.01 (" ..
	tostring(CONSOLE.snd_volume_eff) .. ")")
fall()
NOW = NOW + 1000
updates(2)
check(CONSOLE.snd_volume_eff == before, "down: the mod's own timer gave the volume back (" .. tostring(CONSOLE.snd_volume_eff) .. ")")
die_and_respawn()
check(CONSOLE.snd_volume_eff == before, "respawn after a concussion: the volume before the fall (" ..
	tostring(CONSOLE.snd_volume_eff) .. ")")
updates(20)
check(CONSOLE.snd_volume_eff == before and (H.stage or 0) == 0, "standing again: no concussion comes back (stage " ..
	tostring(H.stage) .. ", volume " .. tostring(CONSOLE.snd_volume_eff) .. ")")

-- 4. hits on his body while he is down: no fade while he lies, none when a teammate lifts him
NOW = NOW + 60000
before = CONSOLE.snd_volume_eff
fall()
writes = eff_writes()
for _ = 1, 3 do
	ZPI.recieved_damage(0.2, 15)
	updates(3)
end
check(eff_writes() == writes and CONSOLE.snd_volume_eff == before, "down and hit on the head: the volume stays (" ..
	tostring(CONSOLE.snd_volume_eff) .. ")")
revive()
updates(20)
check(CONSOLE.snd_volume_eff == before and (H.stage or 0) == 0, "revived after hits on the head: the volume before the fall (" ..
	tostring(CONSOLE.snd_volume_eff) .. "), no concussion (stage " .. tostring(H.stage) .. ")")

check(coop_mods_core.stats.errors == 0, "no Lua errors (" .. coop_mods_core.stats.errors .. ")")
done("BHS VOLUME " .. ROLE:upper())
