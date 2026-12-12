-- Anomaly Coop: the opt-in timing of gamedata\scripts\coop_route.script (docs\MEASURE.md): routed handlers and the
-- timing_sites of the watched modules (coop_mods_core: what wrap replaced; coop_mode: what it lists). Off, everything
-- behaves and counts as without it; on, each is counted and timed by a stand-in for the engine's profile_timer (TICK,
-- microseconds); off again, every function is back.
-- coop_route is Core: the cases run under every answer set of the facade coop_mode. Run: tools\test_lua.cmd route_timing

local modes = dofile("tests/lua/support/modes.lua")

-- profile_timer as the engine has it (script_engine_script.cpp): start/stop with a recursion mark, time() in microseconds
TICK = 0
local function fake_profile_timer()
	local t = { acc = 0, mark = 0, at = 0 }
	function t:start()
		self.mark = self.mark + 1
		if self.mark == 1 then self.at = TICK end
	end
	function t:stop()
		if self.mark == 0 then return end
		self.mark = self.mark - 1
		if self.mark == 0 then self.acc = self.acc + (TICK - self.at) end
	end
	function t:time() return self.acc end
	return t
end

local function boot(mode, set)
	MODE = mode
	local passes, fails = PASSES or 0, FAILS or 0
	dofile("tests/lua/support/stubs.lua")
	PASSES, FAILS = passes, fails
	profile_timer = fake_profile_timer
	TICK = 0
	coop_native.reset_counts()
	AddScriptCallback("actor_on_item_use")
	load_script_file("coop_mode")
	modes.install(coop_mode, set)
	-- coop_mode lists two of its questions as a watched module does (the generic path of timing_sites)
	coop_mode.timing_sites = { [coop_mode] = { leads_here = "leads_here", where = "where" } }
	load_script_file("coop_mods_core")
	load_script_file("coop_route")
	assert(coop_route.install() == true, "the shim installs")
end

local function find(list, group, key)
	for _, e in ipairs(list) do
		if e.group == group and e.key == key then return e end
	end
	return nil
end

-- the scene of every case: a handler, a wrapped mod function, the questions of coop_mode
local function scene()
	local s = { runs = 0 }
	s.handler = function(x)
		s.runs = s.runs + 1
		TICK = TICK + 250
		return x
	end
	TIMING_HANDLER = s.handler
	RegisterScriptCallback("actor_on_item_use",
		from_script("some_unknown_mod", "return function(x) return TIMING_HANDLER(x) end"))
	fake_mod_timing = { f = function(a) TICK = TICK + 40; return a * 2 end }
	coop_mods_core.wrap(fake_mod_timing, "f", "fake_mod_timing.f", function(o) return function(a) return o(a) + 1 end end)
	s.mod_fn = fake_mod_timing.f
	s.leads_here = coop_mode.leads_here
	s.where = coop_mode.where
	return s
end

-- three item uses, three mod calls, two questions: what the scene answers
local function play(s)
	for _ = 1, 3 do SendScriptCallback("actor_on_item_use", "medkit") end
	local out = { fake_mod_timing.f(1), fake_mod_timing.f(2), fake_mod_timing.f(3) }
	out[#out + 1] = tostring(coop_mode.leads_here())
	out[#out + 1] = tostring(coop_mode.where(1))
	out[#out + 1] = s.runs
	return table.concat(out, ",")
end

for _, mode in ipairs({ "client", "host" }) do
	for _, set in ipairs(modes.names()) do
		local tag = mode .. "/" .. set

		print("== route_timing_off " .. tag)
		boot(mode, set)
		local s = scene()
		local answer_off = play(s)
		local ran_off = select(1, coop_native.counts("owner"))
		check(coop_route.timing() == false, tag .. ": timing is off by default")
		check(#coop_route.timing_top() == 0, tag .. ": off, no clock has a call")
		check(fake_mod_timing.f == s.mod_fn and coop_mode.leads_here == s.leads_here and coop_mode.where == s.where,
			tag .. ": off, the wrapped function and the questions are the ones the game has")
		check(s.runs == 3, tag .. ": off, the handler ran three times (got " .. s.runs .. ")")

		print("== route_timing_on " .. tag)
		boot(mode, set)
		s = scene()
		check(coop_route.timing(true) == true, tag .. ": timing switches on")
		check(fake_mod_timing.f ~= s.mod_fn and coop_mode.leads_here ~= s.leads_here,
			tag .. ": on, the wrapped function and the questions are timed copies")
		local answer_on = play(s)
		check(answer_on == answer_off, tag .. ": on, every answer is the same (" .. answer_on .. " vs " .. answer_off .. ")")
		local ran_on = select(1, coop_native.counts("owner"))
		check(ran_on == ran_off, tag .. ": on, the engine counts the same runs (" .. tostring(ran_on) .. ")")
		local top = coop_route.timing_top()
		local h = find(top, "route", "actor_on_item_use@some_unknown_mod")
		check(h and h.calls == 3 and math.abs(h.ms - 0.75) < 1e-9,
			tag .. ": the handler: 3 calls, 0.75 ms (got " .. (h and (h.calls .. ", " .. h.ms) or "none") .. ")")
		local m = find(top, "mods", "fake_mod_timing.f")
		check(m and m.calls == 3 and math.abs(m.ms - 0.12) < 1e-9,
			tag .. ": the wrapped mod function: 3 calls, 0.12 ms (got " .. (m and (m.calls .. ", " .. m.ms) or "none") .. ")")
		local q = find(top, "mode", "leads_here")
		check(q and q.calls == 1, tag .. ": the question leads_here: one call")
		check(find(top, "mode", "where") and find(top, "mode", "where").calls == 1, tag .. ": the question where: one call")
		check(top[1].group == "route", tag .. ": by time the handler comes first")
		local by_calls = coop_route.timing_top(2, "calls")
		check(#by_calls == 2 and by_calls[1].calls == 3, tag .. ": timing_top(2, \"calls\"): the two most called")

		print("== route_timing_error " .. tag)
		local fail_with = "timing test: broken handler"
		TIMING_BROKEN = function() TICK = TICK + 5; error(fail_with, 0) end
		RegisterScriptCallback("actor_on_item_use",
			from_script("broken_mod_timing", "return function() return TIMING_BROKEN() end"))
		local ok, err = pcall(SendScriptCallback, "actor_on_item_use", "bandage")
		if mode == "client" then
			check(ok, tag .. ": a client catches the handler's error as without timing")
		else
			check(not ok and err == fail_with, tag .. ": the host raises the same error as without timing (" .. tostring(err) .. ")")
		end
		pcall(SendScriptCallback, "actor_on_item_use", "bandage")
		local b = find(coop_route.timing_top(), "route", "actor_on_item_use@broken_mod_timing")
		check(b and b.calls == 2 and math.abs(b.ms - 0.01) < 1e-9,
			tag .. ": the clock of a failing handler does not stay running (got " .. (b and (b.calls .. ", " .. b.ms) or "none") .. ")")

		print("== route_timing_print " .. tag)
		NOW = NOW + 2000
		local before = #LOG
		check(pcall(coop_route.print_status), tag .. ": print_status runs with the timing lines")
		local longest, lines, rated = 0, 0, false
		for i = before + 1, #LOG do
			if LOG[i]:find("timing by", 1, true) then lines = lines + 1 end
			if LOG[i]:find("timing by ms #1 route actor_on_item_use@some_unknown_mod", 1, true) then
				local calls, rate = LOG[i]:match("(%d+) calls, [%d.]+ us/call, [%d.]+ ms/s, ([%d.]+) calls/s")
				rated = calls ~= nil and math.abs(tonumber(rate) - tonumber(calls) / 2) < 0.06
			end
			longest = math.max(longest, #LOG[i])
		end
		check(lines >= 2 and longest < 900, tag .. ": the timing lines are printed one per function, each short")
		check(rated, tag .. ": the first line by time is the handler, with its calls per second over the 2 s window")

		print("== route_timing_back_off " .. tag)
		check(coop_route.timing(false) == false, tag .. ": timing switches off")
		check(fake_mod_timing.f == s.mod_fn and coop_mode.leads_here == s.leads_here and coop_mode.where == s.where,
			tag .. ": off again, the wrapped function and the questions are the game's own again")
		local calls_before = find(coop_route.timing_top(), "route", "actor_on_item_use@some_unknown_mod").calls
		TIMING_BROKEN = function() end
		play(s)
		h = find(coop_route.timing_top(), "route", "actor_on_item_use@some_unknown_mod")
		check(h and h.calls == calls_before, tag .. ": off again, nothing is counted")
		coop_route.timing_reset()
		check(#coop_route.timing_top() == 0, tag .. ": timing_reset zeroes every clock")
		play(s)
		check(coop_route.timing(true) == true and #coop_route.timing_top() == 0, tag .. ": switching on again starts a new window")
		coop_route.timing(false)

		print("== route_timing_registrations " .. tag)
		boot(mode, set)
		local order = ""
		TIMING_HANDLER = function(n) order = order .. n; TICK = TICK + n * 100 end
		local a = from_script("some_unknown_mod", "return function() TIMING_HANDLER(1) end")
		local b = from_script("some_unknown_mod", "return function() TIMING_HANDLER(2) end")
		RegisterScriptCallback("actor_on_item_use", a)
		RegisterScriptCallback("actor_on_item_use", b)
		check(coop_route.timing(true, "some_unknown_mod"), tag .. ": enable registration timing")
		SendScriptCallback("actor_on_item_use")
		check(order == "12", tag .. ": registration order is preserved")
		local rows = coop_route.timing_top()
		check(#rows == 2 and rows[1].key ~= rows[2].key and rows[1].ms == 0.2 and rows[2].ms == 0.1,
			tag .. ": closures on the same line have separate clocks")
		UnregisterScriptCallback("actor_on_item_use", a)
		local weak = setmetatable({ a }, { __mode = "v" })
		a = nil
		-- The existing weak-key origin table can mark its value for one collection.
		collectgarbage("collect")
		collectgarbage("collect")
		check(weak[1] == nil, tag .. ": the running profiler does not retain unregistered handlers")
		coop_route.timing_reset()
		SendScriptCallback("actor_on_item_use")
		rows = coop_route.timing_top()
		check(#rows == 1 and rows[1].ms == 0.2 and order == "122", tag .. ": reset tracks live registrations")
		for _ = 1, 260 do
			local handler = from_script("some_unknown_mod", "return function() TIMING_HANDLER(1) end")
			RegisterScriptCallback("actor_on_item_use", handler)
			SendScriptCallback("actor_on_item_use")
			UnregisterScriptCallback("actor_on_item_use", handler)
		end
		rows = coop_route.timing_top()
		local overflow = find(rows, "route", "registrations_overflow@some_unknown_mod")
		check(#rows == 257 and overflow and overflow.calls == 5, tag .. ": churn stays bounded and overflow is counted")
		load_script_file("coop_route_frames")
		local dev = { frame = 100 }
		device = function() return dev end
		check(coop_route.timing_frames(1), tag .. ": capture detailed registrations in a frame")
		dev.frame = 101
		local handler = from_script("some_unknown_mod", "return function() TIMING_HANDLER(1) end")
		RegisterScriptCallback("actor_on_item_use", handler)
		SendScriptCallback("actor_on_item_use")
		dev.frame = 102
		local lines = {}
		check(coop_route.print_timing_frames(function(line) lines[#lines + 1] = line end)
			and lines[1] == "[coop-lua-frame] begin first=101 last=101 profiler=registrations_v2:some_unknown_mod:256:1:2",
			tag .. ": frame report identifies the script, limit and overflow")
		check(coop_route.timing_frames(1), tag .. ": arm a new frame")
		SendScriptCallback("actor_on_item_use") -- arming frame, excluded
		dev.frame = 104
		SendScriptCallback("actor_on_item_use") -- after the window, excluded
		lines = {}
		check(coop_route.print_timing_frames(function(line) lines[#lines + 1] = line end)
			and lines[1] == "[coop-lua-frame] begin first=103 last=103 profiler=registrations_v2:some_unknown_mod:256:0:0",
			tag .. ": calls outside the window do not establish attribution")
		coop_route.timing(false)
	end
end

for _, set in ipairs(modes.names()) do
	boot("host", set)
	load_script_file("coop_route_frames")
	local dev = { frame = 100 }
	device = function() return dev end
	local site = {}
	function site.child(n)
		TICK = TICK + 10
		if n > 0 then return site.child(n - 1) end
		return nil, 7, nil
	end
	function site.outer()
		TICK = TICK + 5
		return site.child(1)
	end
	function site.broken() TICK = TICK + 3; error("same error", 0) end
	function site.cross() TICK = TICK + 8; dev.frame = dev.frame + 1 end
	coop_mode.timing_sites[site] = { child = "child", outer = "outer", broken = "broken", cross = "cross" }
	local lines = {}
	local function write(line) lines[#lines + 1] = line end
	check(not coop_route.timing_frames(3601), set .. ": bounded frame count")
	check(coop_route.timing_frames(3), set .. ": arm next three device frames")
	site.child(0) -- arming frame, excluded
	dev.frame = 101
	local function inspect(...) return select("#", ...), select(2, ...) end
	local n, middle = inspect(site.outer())
	check(n == 3 and middle == 7, set .. ": nested return values including nil")
	local ok, err = pcall(site.broken)
	check(not ok and err == "same error", set .. ": failed call unwinds and preserves error")
	site.cross()
	dev.frame = 103
	site.child(0)
	check(not coop_route.print_timing_frames(write) and #lines == 0, set .. ": no dump during last frame")
	dev.frame = 104
	check(coop_route.print_timing_frames(write), set .. ": export after window")
	local text = table.concat(lines, "\n")
	local function has(s) return text:find("[coop-lua-frame] " .. s, 1, true) ~= nil end
	check(lines[1] == "[coop-lua-frame] begin first=101 last=103 profiler=cached_methods_v1" and has("end"),
		set .. ": complete window identifies both timer implementations")
	check(has("frame frame=101 calls=4 self_us=28.000 omitted=0 dropped=0 crossed=1"), set .. ": no double counting")
	check(has("row frame=101 group=mode key_hex=6368696c64 key_cut=0 calls=2 inclusive_us=20.000 self_us=20.000"),
		set .. ": recursion counts both calls and one inclusive interval")
	check(has("row frame=101 group=mode key_hex=6f75746572 key_cut=0 calls=1 inclusive_us=25.000 self_us=5.000"),
		set .. ": parent excludes measured children")
	check(has("frame frame=102 calls=0 self_us=0.000 omitted=0 dropped=0 crossed=1"),
		set .. ": the return frame is partial too")
	check(has("frame frame=103 calls=1 self_us=10.000"), set .. ": last frame included")
	coop_route.timing_reset()
	check(not coop_route.print_timing_frames(write), set .. ": reset discards previous window")
	check(coop_route.timing_frames(2), set .. ": another window")
	coop_route.timing_frames(0)
	dev.frame = 105
	check(not coop_route.print_timing_frames(write), set .. ": stopping before the first frame has no invalid range")
	check(coop_route.timing_frames(10), set .. ": arm a partial window")
	dev.frame = 106
	site.child(0)
	dev.frame = 107
	site.child(0)
	coop_route.timing_frames(0)
	check(not coop_route.print_timing_frames(write), set .. ": even a frozen window waits for the next frame")
	dev.frame = 108
	lines = {}
	check(coop_route.print_timing_frames(write) and lines[1] == "[coop-lua-frame] begin first=106 last=106 profiler=cached_methods_v1" and #lines == 4,
		set .. ": early stop excludes the unfinished last frame")
	coop_route.timing_frames(false)
	check(coop_route.timing() and not coop_route.print_timing_frames(write), set .. ": cancel preserves aggregate only")
	-- A newer collector can be loaded beside an older route wrapper.
	local mixed = coop_route_frames.new(1)
	dev.frame = 110
	lines = {}
	check(mixed:export(write) and lines[1] == "[coop-lua-frame] begin first=109 last=109",
		set .. ": an unversioned wrapper cannot claim the current profiler")
	device = nil
	check(not coop_route.timing_frames(2), set .. ": no substitute for missing engine frame")
	coop_route.timing(false)
end

-- Looking up a method on a native timer crosses luabind. Once warm, each
-- timer should keep its own methods, including after renewal or reset.
for _, set in ipairs(modes.names()) do
	boot("host", set)
	load_script_file("coop_route_frames")
	local dev, lookups = { frame = 10 }, 0
	device = function() return dev end
	profile_timer = function()
		local timer = fake_profile_timer()
		local methods = { start = timer.start, stop = timer.stop, time = timer.time }
		timer.start, timer.stop, timer.time = nil, nil, nil
		return setmetatable(timer, { __index = function(_, key)
			lookups = lookups + 1
			return function(self)
				assert(self == timer, "method from another timer")
				return methods[key](self)
			end
		end })
	end
	local site = { work = function(us) TICK = TICK + us end }
	coop_mode.timing_sites = { [site] = { work = "work" } }
	check(coop_route.timing_frames(1), set .. ": arm timer lookup check")
	dev.frame = 11
	site.work(1000000)
	site.work(2) -- fresh frame timer after the precision limit
	local warm = lookups
	site.work(3)
	check(lookups == warm, set .. ": no repeated native method lookup on a warm measured call")
	dev.frame = 12
	local lines = {}
	coop_route.print_timing_frames(function(line) lines[#lines + 1] = line end)
	check(lines[2]:find("calls=3 self_us=1000005.000", 1, true), set .. ": renewal preserves frame time")
	coop_route.timing_reset()
	site.work(4)
	warm = lookups
	site.work(5)
	check(lookups == warm, set .. ": no repeated native method lookup after aggregate reset")
	local row = find(coop_route.timing_top(), "mode", "work")
	check(row and row.calls == 2 and row.ms == 9 / 1000, set .. ": reset binds the replacement timer")
	coop_route.timing(false)
	device = nil
end

boot("client", modes.names()[1])
load_script_file("coop_route_frames")
local dev = { frame = 500 }
device = function() return dev end
local sites, names = {}, {}
for i = 1, 1025 do
	sites[i] = function() TICK = TICK + i end
	names[i] = i == 1024 and string.rep("a", 900) .. "\n%" or tostring(i)
end
coop_mode.timing_sites[sites] = names
check(coop_route.timing_frames(1), "client arms a bounded report")
dev.frame = 501
for i = 1, 1025 do sites[i]() end
dev.frame = 502
local lines = {}
coop_route.print_timing_frames(function(line) lines[#lines + 1] = line end)
check(#lines == 8 and lines[2]:find("calls=1024 self_us=524800.000 omitted=1019 dropped=1 crossed=0", 1, true),
	"top five, omitted buckets and hard cap losses are distinct")
check(#lines[3] < 900 and lines[3]:find("key_cut=1 calls=1 inclusive_us=1024.000", 1, true),
	"largest self time first and long source labels explicitly truncated")
coop_route.timing(false)

-- A coroutine suspended under pcall can return after another stack has run.
-- Its elapsed interval overlaps that stack and must be excluded.
local yielding = {
	wait = function() coroutine.yield(); TICK = TICK + 1 end,
	work = function() TICK = TICK + 4 end,
}
coop_mode.timing_sites = { [yielding] = { wait = "wait", work = "work" } }
check(coop_route.timing_frames(1), "arm coroutine case")
dev.frame = 503
local co = coroutine.create(yielding.wait)
check(coroutine.resume(co), "suspend measured coroutine")
yielding.work()
check(coroutine.resume(co), "resume measured coroutine")
dev.frame = 504
lines = {}
coop_route.print_timing_frames(function(line) lines[#lines + 1] = line end)
check(lines[2]:find("calls=1 self_us=4.000 omitted=0 dropped=1 crossed=0", 1, true),
	"overlapping coroutine interval is marked dropped")
check(coop_route.timing_frames(5), "arm a multi-frame gap")
dev.frame = 505
co = coroutine.create(yielding.wait)
check(coroutine.resume(co), "long call starts")
dev.frame = 507
yielding.work() -- detaches the suspended stack before its eventual return
dev.frame = 508
check(coroutine.resume(co), "long call ends")
dev.frame = 510
lines = {}
check(coop_route.print_timing_frames(function(line) lines[#lines + 1] = line end), "multi-frame export")
local marked = {}
for _, line in ipairs(lines) do
	local frame, crossed = line:match("frame frame=(%d+).* crossed=(%d+)")
	if frame then marked[tonumber(frame)] = tonumber(crossed) end
end
check(marked[505] == 1 and marked[506] == 1 and marked[507] == 1 and marked[508] == 1 and marked[509] == 0,
	"all and only touched frames are partial, including gaps and detached returns")
check(coop_route.timing_frames(3), "arm unfinished call case")
dev.frame = 511
co = coroutine.create(yielding.wait)
check(coroutine.resume(co), "call still outstanding at the end of the window")
dev.frame = 515
lines = {}
coop_route.print_timing_frames(function(line) lines[#lines + 1] = line end)
check(#lines == 5 and lines[2]:find("crossed=1") and lines[3]:find("crossed=1") and lines[4]:find("crossed=1"),
	"an outstanding call marks the remainder through the last sampled frame")
check(coroutine.resume(co), "late return after export is harmless")
coop_route.timing(false)

print("== route_timing_without_profile_timer")
boot("client", modes.names()[1])
profile_timer = nil
check(coop_route.timing(true) == false and coop_route.timing() == false, "an exe without profile_timer: timing stays off")

-- The engine's profile_timer is a luabind class (script_engine_script.cpp class_<profile_timer_script>): callable, but its
-- type is not "function". A callable stand-in that makes a timer is the engine's; one whose call fails is a broken one.
local function callable_timer() return setmetatable({}, { __call = function() return fake_profile_timer() end }) end
local function broken_timer() return setmetatable({}, { __call = function() error("no profile_timer here", 0) end }) end

local function logged(from, text)
	for i = from + 1, #LOG do
		if LOG[i]:find(text, 1, true) then return LOG[i] end
	end
	return nil
end

-- the stand probe tools\stand\coop_zz_perf_items.script, loaded as CScriptStorage loads a script (its own module)
local function load_probe()
	local fh = assert(io.open("tools/stand/coop_zz_perf_items.script", "r"))
	local src = fh:read("*a")
	fh:close()
	local header = 'local this = {} coop_zz_perf_items = this setmetatable(this, {__index = _G}) setfenv(1, this) '
	assert(loadstring(header .. src, "@D:\\Games\\Anomaly\\gamedata\\scripts\\coop_zz_perf_items.script"))()
	return coop_zz_perf_items
end

-- axr_main's callback table as stock Anomaly keeps it: handler -> true, walked by pairs (axr_main.make_callback)
local function stock_values(name)
	local list = coop_route.intercepts()[name]
	for k in pairs(list) do list[k] = true end
	return list
end

local function stock_send(name, ...)
	local list = coop_route.intercepts()[name]
	local keys = {}
	for k in pairs(list) do keys[#keys + 1] = k end
	for _, fu in ipairs(keys) do
		if list[fu] then fu(...) end
	end
end

for _, mode in ipairs({ "client", "host" }) do
	for _, set in ipairs(modes.names()) do
		local tag = mode .. "/" .. set

		print("== route_timing_callable_profile_timer " .. tag)
		boot(mode, set)
		local s = scene()
		local answer_off = play(s)
		boot(mode, set)
		s = scene()
		profile_timer = callable_timer()
		check(coop_route.timing(true) == true, tag .. ": the engine's profile_timer (a callable class, not a function): timing on")
		check(play(s) == answer_off, tag .. ": on with the callable timer, every answer is the same")
		local h = find(coop_route.timing_top(), "route", "actor_on_item_use@some_unknown_mod")
		check(h and h.calls == 3 and math.abs(h.ms - 0.75) < 1e-9,
			tag .. ": the callable timer times the handler (got " .. (h and (h.calls .. ", " .. h.ms) or "none") .. ")")
		check(coop_route.timing(false) == false, tag .. ": the callable timer: timing switches off")

		print("== route_timing_broken_profile_timer " .. tag)
		boot(mode, set)
		s = scene()
		profile_timer = broken_timer()
		local before = #LOG
		check(coop_route.timing(true) == false and coop_route.timing() == false,
			tag .. ": a profile_timer that cannot make a timer: timing stays off")
		check(logged(before, "no profile_timer") ~= nil, tag .. ": a broken profile_timer is told as a missing one")
		check(fake_mod_timing.f == s.mod_fn and coop_mode.leads_here == s.leads_here,
			tag .. ": a broken profile_timer swaps nothing")
		check(play(s) == answer_off and #coop_route.timing_top() == 0, tag .. ": a broken profile_timer counts nothing")

		for _, kind in ipairs({ "function", "callable", "broken", "missing" }) do
			print("== perf_items_probe_" .. kind .. " " .. tag)
			boot(mode, set)
			AddScriptCallback("actor_on_first_update")
			command_line = function() return "-coop_perf -coop_perf_items" end
			profile_timer = ({ ["function"] = fake_profile_timer, callable = callable_timer(), broken = broken_timer() })[kind]
			local runs, other_runs = 0, 0
			ITEM_STATE_STEP = function() runs = runs + 1; TICK = TICK + 100 end
			-- written as coop_mods_item_state writes its handlers: a closure over its local update, run through step
			local handler = from_script("coop_mods_item_state", "local function update() return ITEM_STATE_STEP() end "
				.. "local function step(name, f) f() end return function() step(\"update\", update) end")
			RegisterScriptCallback("actor_on_update", handler)
			local other = function() other_runs = other_runs + 1 end
			RegisterScriptCallback("actor_on_update", other)
			local probe = load_probe()
			-- the stand's printf: the format is printed as it is, further arguments are dropped
			local probe_lines = {}
			probe.printf = function(fmt)
				LOG[#LOG + 1] = fmt
				probe_lines[#probe_lines + 1] = fmt
			end
			probe.on_game_start()
			local list = stock_values("actor_on_update")
			stock_values("actor_on_first_update")
			local keys_before = {}
			for k in pairs(list) do keys_before[k] = true end
			before = #LOG
			stock_send("actor_on_first_update")
			local swapped = 0
			for k, v in pairs(list) do
				if not keys_before[k] then
					swapped = swapped + 1
					check(v == true, tag .. ": the timed copy keeps the stock value of its entry")
				end
			end
			local works = kind == "function" or kind == "callable"
			if works then
				check(swapped == 1 and logged(before, "timing 1 actor_on_update handler(s) of coop_mods_item_state") ~= nil,
					tag .. ": " .. kind .. " timer: the probe finds the one item_state handler and swaps it")
			else
				check(swapped == 0 and logged(before, "no profile_timer in this exe") ~= nil,
					tag .. ": " .. kind .. " timer: the probe says so and swaps nothing")
			end
			stock_send("actor_on_update") -- the warm-up starts
			NOW = NOW + 20000
			stock_send("actor_on_update") -- the window starts
			for _ = 1, 4 do stock_send("actor_on_update") end
			NOW = NOW + 10000
			before = #LOG
			stock_send("actor_on_update")
			check(runs == 7 and other_runs == 7, tag .. ": " .. kind .. " timer: every handler still runs once per update ("
				.. runs .. ", " .. other_runs .. ")")
			local line = logged(before, "item_state actor_on_update update:")
			if works then
				-- the probe's own handler and the timed one share a tick in pairs order: the edges count 4 to 6 calls
				local ms, calls = (line or ""):match("update: ([%d.]+) ms, (%d+) calls")
				calls = tonumber(calls)
				check(calls and calls >= 4 and calls <= 6 and math.abs(tonumber(ms) - calls * 0.1) < 1e-9,
					tag .. ": " .. kind .. " timer: the handler is labelled update and timed over the window (" .. tostring(line) .. ")")
			else
				check(line == nil, tag .. ": " .. kind .. " timer: no timing line")
			end
			check(#probe_lines > 0, tag .. ": " .. kind .. " timer: the probe logs through a one-argument printf")
			for _, l in ipairs(probe_lines) do
				check(not l:find("%", 1, true), tag .. ": " .. kind .. " timer: no unformatted placeholder: " .. l)
			end
			command_line = nil
		end
	end
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
