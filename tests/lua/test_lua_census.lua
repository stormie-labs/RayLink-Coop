-- coop_lua_census: past the first step of the Lua heap one count names the table that grows, with what it holds; below the
-- step nothing is counted; the next count is at the next step and shows the growth; the tick runs only while coop_debug is on.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")

local DBG = false
local tick, tick_eligible, tick_ms, status = nil, nil, nil, nil
coop_debug_server = { debug_on = function() return DBG end }
coop_util = { add_status = function(name, place) status = { name = name, place = place } end }
coop_route = { every = function(ms, fn, eligible) tick_ms, tick, tick_eligible = ms, fn, eligible return true end }

local C = load_script("coop_lua_census")
C.on_game_start()
local T = C._test

local function census_lines()
	local out = {}
	for _, line in ipairs(LOG) do
		if line:find("[coop] lua heap ", 1, true) or line:find("[coop]   ", 1, true) then out[#out + 1] = line end
	end
	return out
end

print("-- the tick and the status line")
check(status and status.name == "coop_lua_census", "the module registers its status line")
check(tick_ms == 60000 and type(tick) == "function", "a tick once a minute")
check(type(tick_eligible) == "function" and tick_eligible() == false, "coop_debug off: the tick does not run")
DBG = true
check(tick_eligible() == true, "coop_debug on: the tick runs")

print("-- below the first step nothing is counted")
local pending = {}
coop_fake_leak = {
	push = function(i) pending[i] = "a row of a session that is never removed #" .. i end,
	size = function() local n = 0 for _ in pairs(pending) do n = n + 1 end return n end,
}
for i = 1, 200000 do coop_fake_leak.push(i) end
LOG = {}
check(T.check((T.FIRST_MB - 1) * 1024) == nil, "a heap below " .. T.FIRST_MB .. " MB: no count")
check(#census_lines() == 0, "no census line written")

print("-- the first count names the growing local table of a module")
local t0 = os.clock()
local first = T.check((T.FIRST_MB + 7) * 1024)
local spent = os.clock() - t0
check(type(first) == "table" and #first >= 2, "a count past the step returns its lines")
check(first and first[1]:find("lua heap " .. (T.FIRST_MB + 7) .. " MB (count 1 at " .. T.FIRST_MB .. " MB", 1, true) ~= nil,
	"the head line: heap size, count number and step")
check(first and first[2]:find("coop_fake_leak:pending ", 1, true) ~= nil and first[2]:find("200000 entries", 1, true) ~= nil,
	"the biggest table is the module's local with its 200000 entries: " .. tostring(first and first[2]))
check(first and not first[2]:find("since the last count", 1, true), "the first count has no growth to show")
check(#census_lines() == #first, "every line of the count is in the log")
print(string.format("  (a count of the whole heap here took %.3f s)", spent))

print("-- the next count only at the next step, with the growth")
for i = 200001, 300000 do coop_fake_leak.push(i) end
LOG = {}
check(T.check((T.FIRST_MB + T.STEP_MB - 1) * 1024) == nil, "below the next step: no count")
local second = T.check((T.FIRST_MB + T.STEP_MB) * 1024)
check(second and second[1]:find("(count 2 at " .. (T.FIRST_MB + T.STEP_MB) .. " MB", 1, true) ~= nil, "the second count")
local kb = second and tonumber(second[2]:match("%(([%+%-]%d+) KB since the last count%)"))
check(second and second[2]:find("coop_fake_leak:pending ", 1, true) and second[2]:find("300000 entries", 1, true),
	"the growing table is named again with 300000 entries")
check(kb and kb > 0, "its growth since the last count is shown: " .. tostring(kb) .. " KB")
check(T.check((T.FIRST_MB + T.STEP_MB + 1) * 1024) == nil, "a step counts once")
check(T.check((T.FIRST_MB + 4 * T.STEP_MB + 5) * 1024) ~= nil, "a jump over several steps: one count")
check(T.check((T.FIRST_MB + 4 * T.STEP_MB + 6) * 1024) == nil, "and the next step after the jump is above it")

print("-- the count: a table is named once, a module is never counted inside another table")
local A = { big = {} }
for i = 1, 1000 do A.big[i] = "x" end
local G = { modA = A, modB = { ref = A.big }, modC = { list = { A } } }
local rows = T.count(G, nil, nil)
local with_big, list_row = 0, nil
for _, r in ipairs(rows) do
	if r.n == 1000 then with_big = with_big + 1 end
	if r.name == "modC.list" then list_row = r end
end
check(with_big == 1, "a table held by two modules has one row")
check(list_row and list_row.n == 1, "a module held in a data table is not counted inside it")
local ups = T.count({ modD = { f = (function() local hidden = { 1, 2, 3 } return function() return hidden end end)() } },
	debug.getupvalue, nil)
local hidden = nil
for _, r in ipairs(ups) do if r.name == "modD:hidden" then hidden = r end end
check(hidden and hidden.n == 3, "a local table of a module is named through the function that holds it")
local reg = T.count({}, nil, { [1] = { "a", "b" }, [2] = function() end })
local reg_row = nil
for _, r in ipairs(reg) do if r.name == "(registry)" then reg_row = r end end
check(reg_row and reg_row.n == 4, "the registry counts its references and one level below them")

done("lua_census")
