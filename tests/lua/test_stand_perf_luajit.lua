-- The stand-only LuaJIT sampling probe tools\stand\coop_zz_perf_sample.script: armed by -coop_perf_sample only, it samples
-- once (20 s after the game is ready, for 35 s) through the bundled jit.profile, reports by VM state and by stack through
-- one-argument printf lines, stops, and never breaks the game when the sampler is missing, busy or failing.
local path = "tools/stand/coop_zz_perf_sample.script"
local passed, failed = 0, 0

local function check(ok, name)
	if ok then
		passed = passed + 1
	else
		failed = failed + 1
		print("FAIL " .. name)
	end
end

local function run(name, fn)
	local ok, err = pcall(fn)
	if not ok then check(false, name .. " (" .. tostring(err) .. ")") end
end

-- a jit.profile stand-in: records start/stop, hands the callback to the test, answers dumpstack from a table per thread
local function stub_profile()
	local p = { starts = {}, stops = 0, depths = {} }
	p.module = {
		start = function(mode, cb)
			if p.busy then error(p.busy, 0) end
			p.starts[#p.starts + 1] = mode
			p.cb = cb
		end,
		stop = function()
			p.stops = p.stops + 1
			p.cb = nil
		end,
		dumpstack = function(thread, fmt, depth)
			p.depths[#p.depths + 1] = depth
			if thread == "broken" then error("no stack", 0) end
			return thread
		end,
	}
	return p
end

local function fixture(opts)
	opts = opts or {}
	local f = { log = {}, now = 0, callbacks = {}, unregistered = {} }
	local loaded = {}
	if opts.profile then loaded["jit.profile"] = opts.profile end
	local env = setmetatable({
		command_line = function() return opts.keys or "-coop_perf_sample" end,
		RegisterScriptCallback = function(event, callback) f.callbacks[event] = callback end,
		UnregisterScriptCallback = function(event, callback)
			if f.callbacks[event] == callback then f.callbacks[event] = nil end
			f.unregistered[event] = true
		end,
		time_global = function() return f.now end,
		-- the stand's printf: the format is printed as it is, further arguments are dropped
		printf = function(fmt) f.log[#f.log + 1] = fmt end,
		get_console = function() return { execute = function() end } end,
		package = { loaded = loaded },
		require = function(name)
			if loaded[name] then return loaded[name] end
			error("module '" .. name .. "' not found", 0)
		end,
		debug = opts.debug or { gethook = function() return nil, "", 0 end },
	}, { __index = _G })
	env._G = env
	local chunk, err = loadfile(path)
	assert(chunk, "probe missing or invalid: " .. tostring(err))
	setfenv(chunk, env)()
	env.on_game_start()
	f.env = env
	return f
end

local function frames(f, ms, dt)
	local until_ms = f.now + ms
	while f.now < until_ms do
		f.now = f.now + (dt or 100)
		local update = f.callbacks.actor_on_update
		if update then update() end
	end
end

local function lines_with(f, text)
	local out = {}
	for _, line in ipairs(f.log) do
		if line:find(text, 1, true) then out[#out + 1] = line end
	end
	return out
end

local function no_placeholders(f, name)
	for _, line in ipairs(f.log) do
		check(not line:find("%", 1, true), name .. ": no percent sign or placeholder: " .. line)
	end
end

run("without_the_key_nothing_is_registered", function()
	local p = stub_profile()
	local f = fixture({ profile = p.module, keys = "-coop_perf -coop_perf_lua -coop_perf_samplex" })
	check(next(f.callbacks) == nil, "no callback without the exact key")
	check(#p.starts == 0, "no sampler without the key")
end)

run("missing_jit_profile_is_told_and_nothing_breaks", function()
	local f = fixture({})
	frames(f, 20000 + 500)
	check(#lines_with(f, "! jit.profile unavailable") == 1, "the missing sampler is told once")
	check(f.unregistered.actor_on_update == true and f.callbacks.actor_on_update == nil, "the probe leaves the update")
	frames(f, 60000)
	check(#f.log == 1, "nothing more after giving up (" .. #f.log .. " lines)")
end)

run("a_busy_sampler_is_told_and_left_alone", function()
	local p = stub_profile()
	p.busy = "jit.profile cannot start while jit.allocprof is running"
	local f = fixture({ profile = p.module })
	frames(f, 20000 + 500)
	check(#lines_with(f, "! jit.profile did not start: jit.profile cannot start while jit.allocprof is running") == 1,
		"the refusal is told with its reason")
	check(p.stops == 0, "a sampler it did not start is not stopped")
	check(f.callbacks.actor_on_update == nil, "the probe leaves the update")
end)

run("a_debug_hook_keeps_the_sampler_off", function()
	local p = stub_profile()
	local f = fixture({ profile = p.module, debug = { gethook = function() return function() end, "c", 0 end } })
	frames(f, 20000 + 500)
	check(#p.starts == 0, "no sampling over another hook")
	check(#lines_with(f, "! a debug hook is set") == 1, "the hook is told")
end)

run("one_window_sampled_reported_and_stopped", function()
	local p = stub_profile()
	local f = fixture({ profile = p.module })
	frames(f, 19000)
	check(#p.starts == 0, "no sampling during the first 20 s")
	frames(f, 1500)
	check(#p.starts == 1 and p.starts[1] == "i10", "started once with a 10 ms interval (" .. tostring(p.starts[1]) .. ")")
	check(type(p.cb) == "function", "a callback is given")
	local leaf_c = "update@coop_route.script:10;[C]:-1;run@axr_main.script:5;send@axr_main.script:1;top@_g.script:1"
	for _ = 1, 30 do p.cb("hot@coop_x.script:12;caller@coop_y.script:3", 1, "I") end
	for _ = 1, 10 do p.cb(leaf_c, 4, "C") end -- 4 samples per delivery: the VM ran no bytecode for a while
	for _ = 1, 5 do p.cb("hot@coop_x.script:12;other@coop_z.script:7", 1, "N") end
	p.cb("gc@coop_x.script:20", 2, "G")
	p.cb("broken", 1, "J")
	local c_depth, i_depth
	for i, d in ipairs(p.depths) do
		if i <= 30 then i_depth = d elseif i <= 40 then c_depth = d end
	end
	check(c_depth > i_depth, "C samples keep more caller frames (" .. tostring(c_depth) .. " > " .. tostring(i_depth) .. ")")
	frames(f, 34000)
	check(p.stops == 0, "still sampling before 35 s")
	frames(f, 1500)
	check(p.stops == 1, "stopped once after 35 s")
	check(f.unregistered.actor_on_update == true, "the probe leaves the update")
	local head = lines_with(f, "[coop-perf-sample] window")[1]
	check(head and head:find("78 samples", 1, true) and head:find("47 deliveries", 1, true),
		"totals in samples and deliveries: " .. tostring(head))
	local c = lines_with(f, "[coop-perf-sample] state C")[1]
	check(c and c:find("40 samples", 1, true) and c:find("51.3 pct", 1, true) and c:find("10 deliveries", 1, true),
		"state C: samples, share, deliveries: " .. tostring(c))
	local i = lines_with(f, "[coop-perf-sample] state I")[1]
	check(i and i:find("30 samples", 1, true), "state I: " .. tostring(i))
	local j = lines_with(f, "[coop-perf-sample] state J")[1]
	check(j and j:find("1 samples", 1, true), "a failed stack dump still counts: " .. tostring(j))
	local stacks = lines_with(f, "[coop-perf-sample] stack ")
	check(#stacks == 5, "five distinct state+stack keys (" .. #stacks .. ")")
	check(stacks[1] and stacks[1]:find("stack 1:", 1, true) and stacks[1]:find("C " .. leaf_c, 1, true),
		"the heaviest stack first, with its C callers: " .. tostring(stacks[1]))
	check(stacks[2] and stacks[2]:find("I hot@coop_x.script:12;caller@coop_y.script:3", 1, true),
		"second by samples: " .. tostring(stacks[2]))
	check(#lines_with(f, "J ?") == 1, "an unreadable stack is kept as ?")
	local leaves = lines_with(f, "[coop-perf-sample] leaf ")
	check(leaves[1] and leaves[1]:find("update@coop_route.script:10", 1, true) and leaves[1]:find("40 samples", 1, true),
		"leaves aggregate across states and callers: " .. tostring(leaves[1]))
	check(leaves[2] and leaves[2]:find("hot@coop_x.script:12", 1, true) and leaves[2]:find("35 samples", 1, true),
		"hot leaf merges I and N: " .. tostring(leaves[2]))
	check(#lines_with(f, "[coop-perf-sample] done") == 1, "the report ends")
	no_placeholders(f, "report")
	local n = #f.log
	frames(f, 60000)
	check(#p.starts == 1 and p.stops == 1 and #f.log == n, "runs once")
end)

run("the_callback_never_raises", function()
	local p = stub_profile()
	local f = fixture({ profile = p.module })
	frames(f, 20000 + 200)
	local ok = pcall(p.cb, "broken", 1, "I")
	check(ok, "a failing dumpstack does not raise into the VM")
	ok = pcall(p.cb, nil, nil, nil)
	check(ok, "odd arguments do not raise into the VM")
end)

run("the_stack_table_has_a_limit", function()
	local p = stub_profile()
	local f = fixture({ profile = p.module })
	frames(f, 20000 + 200)
	local limit = f.env._test.MAX_KEYS
	check(type(limit) == "number" and limit > 0 and limit <= 4096, "a stack limit is set")
	for k = 1, limit + 25 do p.cb("f" .. k .. "@x.script:1", 1, "I") end
	frames(f, 36000)
	local head = lines_with(f, "[coop-perf-sample] window")[1]
	check(head and head:find("25 samples over the stack limit", 1, true), "overflow is counted: " .. tostring(head))
	check(#lines_with(f, "[coop-perf-sample] stack ") == f.env._test.TOP_STACKS, "only the top stacks are printed")
end)

run("leaving_the_game_cuts_the_window", function()
	local p = stub_profile()
	local f = fixture({ profile = p.module })
	frames(f, 20000 + 200)
	p.cb("a@x.script:1", 3, "I")
	f.callbacks.actor_on_net_destroy()
	check(p.stops == 1, "the sampler stops when the actor goes")
	check(#lines_with(f, "[coop-perf-sample] window") == 1 and #lines_with(f, "cut short") == 1, "a cut window is reported")
	frames(f, 60000)
	check(p.stops == 1, "stops once")
end)

-- the real sampler of this LuaJIT (the engine's own build backports jit.profile); a plain LuaJIT 2.0 has none: skip
local real = package.loaded["jit.profile"]
if not real then
	local ok, m = pcall(require, "jit.profile")
	real = ok and m or nil
end
if real then
	run("the_real_sampler_finds_a_hot_function", function()
		local f = fixture({ profile = real, debug = debug })
		frames(f, 20000 + 100)
		local function burning_spot(n)
			local x = 0
			for k = 1, n do x = (x + k * 7) % 1000003 end
			return x
		end
		local t = os.clock()
		while os.clock() - t < 0.4 do burning_spot(20000) end
		frames(f, 36000)
		local head = lines_with(f, "[coop-perf-sample] window")[1]
		local total = tonumber(head and head:match("(%d+) samples in") or "0")
		check(total >= 10, "real samples were taken: " .. tostring(head))
		local found = false
		for _, line in ipairs(lines_with(f, "[coop-perf-sample] leaf ")) do
			if line:find("test_stand_perf_luajit.lua", 1, true) then found = true end
		end
		check(found, "the busy loop of this file shows among the leaves")
		no_placeholders(f, "real report")
	end)
else
	print("skip the_real_sampler_finds_a_hot_function: no jit.profile in this LuaJIT")
end

print(string.format("%d passed, %d failed", passed, failed))
