-- Anomaly Coop Lua test: joints with stock Anomaly scripts (coop_mods_core.replaces_stock and wrap's policy.stock).
-- A build of mods declares the stock scripts it replaces: section [coop_stock_replaced] of system.ltx, from the
-- mod_system_coop_stock_<build>.ltx of its set (tools/build_scan.py --declare); a plain install has no such section.
-- A joint attaches only where the stock version runs; where the build replaces the script the point is a neutral status
-- row, counted in the startup summary. The question and the policy are the same in every mode: each answer set runs the
-- same cases.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
make_actor(vec3(0, 0, 0))
MODS_FILES = { "coop_mods_core" }
start_all()
local modes = dofile("tests/lua/support/modes.lua")

local SECTION = "coop_stock_replaced"

-- system.ltx as an install sees it: a plain install has the common set only (no section); G.A.M.M.A.'s install has its
-- set's declaration merged in (DLTX)
local function declaration(path)
	local keys, inside = {}, false
	for line in io.lines(path) do
		line = line:gsub(";.*$", "")
		local sec = line:match("^%s*%[(.-)%]")
		if sec then
			inside = sec == SECTION
		elseif inside then
			local k, v = line:match("^%s*([%w_]+)%s*=%s*(.-)%s*$")
			if k then keys[k] = v end
		end
	end
	return keys
end
local GAMMA = declaration("gamedata_gamma/configs/mod_system_coop_stock_gamma.ltx")

local UNREADABLE = false
local section_exist = ini_sys.section_exist
function ini_sys:section_exist(s)
	if UNREADABLE then error("system.ltx not loaded") end
	return section_exist(self, s)
end
function ini_sys:line_exist(s, k)
	local t = INI[s]
	return t ~= nil and t[k] ~= nil
end

local LABEL = "travel_stock.clicked"
local function fresh(install)
	INI[SECTION] = install
	UNREADABLE = false
	coop_mods_core = nil
	LOG = {}
	return load_script("coop_mods_core")
end

local function lines(text)
	local n = 0
	for _, line in ipairs(LOG) do
		if line:find(text, 1, true) then n = n + 1 end
	end
	return n
end

local function stock_module()
	return { clicked = function() return "stock" end }
end

local function joint(orig)
	return function() return "joint(" .. orig() .. ")" end
end

check(GAMMA.game_fast_travel ~= nil, "the G.A.M.M.A. set declares game_fast_travel replaced (Fair Fast Travel)")

for _, name in ipairs(modes.names()) do
	modes.install(coop_mode, name)
	print("== " .. name)

	-- a plain Anomaly install: nothing is replaced, the joint attaches
	do
		local C = fresh(nil)
		check(C.replaces_stock("game_fast_travel") == false and C.replaces_stock("smart_terrain") == false,
			name .. ", plain: no stock script is replaced")
		local m = stock_module()
		local ok = C.wrap(m, "clicked", LABEL, joint, nil, { stock = "game_fast_travel" })
		check(ok == true and m.clicked() == "joint(stock)" and #C.unattached == 0,
			name .. ", plain: the stock joint attaches over the stock function")
		check(lines("! ") == 0, name .. ", plain: no loud line")
	end

	-- G.A.M.M.A.: its set declares the stock scripts its mods replace; game_fast_travel is Fair Fast Travel's file there
	do
		local C = fresh(GAMMA)
		check(C.replaces_stock("game_fast_travel") == true and C.replaces_stock("Game_Fast_Travel") == true,
			name .. ", G.A.M.M.A.: game_fast_travel is replaced (names compare without case)")
		check(C.replaces_stock("coop_main") == false and C.replaces_stock(nil) == false,
			name .. ", G.A.M.M.A.: a script the build does not replace is not")
		local m = stock_module()
		local mods_own = m.clicked
		local ok = C.wrap(m, "clicked", LABEL, joint, nil, { stock = "game_fast_travel" })
		check(ok == false and m.clicked == mods_own and #C.wrapped == 0,
			name .. ", G.A.M.M.A.: the joint does not attach over the mod's version")
		local row = "stock game_fast_travel replaced in this build: joint not attached (" .. LABEL .. "/clicked)"
		local e = C.unattached[1]
		check(#C.unattached == 1 and e.message == row and e.waits == nil,
			name .. ", G.A.M.M.A.: the point is a neutral status row")
		check(lines("! ") == 0 and lines(row) == 0, name .. ", G.A.M.M.A.: nothing is logged at the miss")
		for _ = 1, 5 do C.wrap(m, "clicked", LABEL, joint, nil, { stock = "game_fast_travel" }) end
		check(#C.unattached == 1, name .. ", G.A.M.M.A.: tried again, still one row")
		C.finish_startup()
		check(lines("[coop-mods] [core] 1 adapter point(s) inactive: their mods or stock scripts are not in this build (coop_status lists them)") == 1,
			name .. ", G.A.M.M.A.: the row is counted in the startup summary")
		LOG = {}
		C.print_status()
		check(lines("[coop-mods] [core] " .. row) == 1 and lines("[coop-mods] [core] ! ") == 0,
			name .. ", G.A.M.M.A.: coop_status lists the row once, never as \"! \"")
	end

	-- a joint whose stock function is not there where the build runs the stock script: the adapter rule, loud
	do
		local C = fresh(nil)
		local m = {}
		check(C.wrap(m, "clicked", LABEL, joint, nil, { stock = "game_fast_travel" }) == false,
			name .. ", plain without the function: no attach")
		check(lines("[coop-mods] [core] ! ") == 1 and C.unattached[1] and C.unattached[1].message:sub(1, 2) == "! ",
			name .. ", plain without the function: one loud line and a loud status row")
	end

	-- the declaration cannot be read: no joint attaches, and that is said loudly once
	do
		local C = fresh(nil)
		UNREADABLE = true
		check(C.replaces_stock("game_fast_travel") == true and C.replaces_stock("anything") == true,
			name .. ", unreadable: every stock script counts as replaced")
		check(lines("! the declaration of replaced stock scripts cannot be read") == 1, name .. ", unreadable: one loud line")
		C.replaces_stock("game_fast_travel")
		C.replaces_stock("another")
		check(lines("! the declaration") == 1, name .. ", unreadable: said once")
	end
end

INI[SECTION] = nil
print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
