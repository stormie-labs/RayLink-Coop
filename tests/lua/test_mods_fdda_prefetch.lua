-- FDDA Redone's HUD animation prefetch (ea_prefetcher) is off on a player's machine of a session. The FDDA adapter patches
-- it when its own file loads: axr_main loads the scripts in file-name order and starts ea_prefetcher.on_game_start after
-- coop_mods_fdda, and the mode facade has no answer before its layers install, so the check is the engine's own client
-- answer. Each process of the two modes loads the adapter in a fresh state; the marker keeps a second load from patching
-- again. Not shipped. Run: tools\test_lua.cmd mods_fdda_prefetch
setfenv(assert(loadfile("tests/lua/support/stubs.lua")), getfenv(1))("shared")

FAILS, PASSES = 0, 0
local function check(cond, what)
	if cond then
		PASSES = PASSES + 1
		print("  ok   " .. what)
	else
		FAILS = FAILS + 1
		print("  FAIL " .. what)
	end
end

local path = our_file("scripts", "coop_mods_fdda.script")
check(path ~= nil, "the FDDA adapter is one of our scripts")
local fh = path and io.open(path, "r")
local SOURCE = fh and fh:read("*a")
if fh then fh:close() end

local LOGS
-- loads the adapter as CScriptStorage does, in a state whose engine gives `answers` (nil: an exe without co-op)
local function load_adapter(answers)
	LOGS = {}
	rawset(_G, "coop", answers and {
		is_active = function() return answers.active == true end,
		is_host = function() return answers.host == true end,
		is_client = function() return answers.client == true end,
		is_dedicated = function() return answers.dedicated == true end,
		is_map_server = function() return answers.map_server == true end,
	} or nil)
	rawset(_G, "coop_mods_core", { log = function(tag, fmt, ...) LOGS[#LOGS + 1] = tag .. ": " .. string.format(fmt, ...) end })
	rawset(_G, "coop_mods_fdda", nil)
	if not SOURCE then return end
	local header = "local this = {} coop_mods_fdda = this setmetatable(this, {__index = _G}) setfenv(1, this) "
	assert(loadstring(header .. SOURCE, "@coop_mods_fdda.script"))()
end

local RAN
local function fresh_prefetcher()
	RAN = 0
	local m = { on_game_start = function() RAN = RAN + 1 end }
	rawset(_G, "ea_prefetcher", m)
	return m
end

-- a player's machine: the start is replaced before axr_main reaches ea_prefetcher, and stays replaced after a second load
local function replaced(role, answers)
	local m = fresh_prefetcher()
	load_adapter(answers)
	check(m.__coop_core == true, role .. ": FDDA prefetch replaced at load")
	local patched = m.on_game_start
	ea_prefetcher.on_game_start()
	check(RAN == 0, role .. ": FDDA prefetch does not run")
	check(#LOGS == 1 and LOGS[1]:find("FDDA animation prefetch skipped on a co-op client", 1, true) ~= nil,
		role .. ": the skip is said once")
	load_adapter(answers)
	check(m.on_game_start == patched, role .. ": the marker keeps a second load from patching again")
end

local function untouched(role, answers)
	local m = fresh_prefetcher()
	local start = m.on_game_start
	load_adapter(answers)
	check(m.__coop_core == nil and m.on_game_start == start, role .. ": FDDA prefetch untouched")
	ea_prefetcher.on_game_start()
	check(RAN == 1, role .. ": FDDA prefetch runs")
end

print("== Co-op")
untouched("cooph", ROLE_ANSWERS.cooph)
replaced("coopc", ROLE_ANSWERS.coopc)
print("== Server")
untouched("srvw", ROLE_ANSWERS.srvw)
-- the map server is a client process of the world (the engine's client answer is true there): it has no player HUD, and
-- the prefetch stays off as the engine's check has always decided
replaced("srvm", ROLE_ANSWERS.srvm)
replaced("srvc", ROLE_ANSWERS.srvc)
print("== single player")
untouched("an exe without co-op", nil)
untouched("no session", { active = false, client = false })

print("== FDDA not installed")
rawset(_G, "ea_prefetcher", nil)
local ok, err = pcall(load_adapter, ROLE_ANSWERS.coopc)
check(ok, "a client without FDDA loads the adapter: " .. tostring(err))
check(rawget(_G, "ea_prefetcher") == nil and #(LOGS or {}) == 0, "nothing is made up for a missing mod")
local odd = { on_game_start = "not a function" }
rawset(_G, "ea_prefetcher", odd)
load_adapter(ROLE_ANSWERS.coopc)
check(odd.__coop_core == nil and odd.on_game_start == "not a function", "a prefetcher without a start function is left alone")

print(string.format("== %d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
