-- The perf probe's sample lines carry their number even where printf prints only its first argument, as the stand's does.
local path = "tools/stand/coop_zz_perf.script"
local passed, failed = 0, 0

local function check(ok, name)
	if ok then
		passed = passed + 1
	else
		failed = failed + 1
		print("FAIL " .. name)
	end
end

local function fixture(line)
	local f = { log = {}, now = 0, executed = {} }
	local env = setmetatable({
		command_line = function() return line or "-coop_perf" end,
		RegisterScriptCallback = function(event, callback)
			assert(event == "actor_on_update")
			f.update = callback
		end,
		time_global = function() return f.now end,
		-- the stand's printf: the format is printed as it is, further arguments are dropped
		printf = function(fmt) f.log[#f.log + 1] = fmt end,
		get_console = function()
			return {
				execute = function(_, cmd)
					f.executed[#f.executed + 1] = cmd
					f.log[#f.log + 1] = "<exec> " .. cmd
				end,
			}
		end,
	}, { __index = _G })
	env._G = env
	local chunk, err = loadfile(path)
	assert(chunk, "probe missing or invalid: " .. tostring(err))
	setfenv(chunk, env)()
	env.on_game_start()
	return f
end

local SESSION_COMMANDS = { ["coop_host 27995"] = true, ["coop_disconnect"] = true }

local function session_commands(f)
	local out = {}
	for _, cmd in ipairs(f.executed) do
		if SESSION_COMMANDS[cmd] or cmd:find("^coop_host") or cmd:find("^coop_connect") then out[#out + 1] = cmd end
	end
	return out
end

local function index_of(list, value, from)
	for i = from or 1, #list do
		if list[i] == value then return i end
	end
end

local function count_matching(list, pattern)
	local c = 0
	for _, line in ipairs(list) do
		if line:find(pattern, 1, true) then c = c + 1 end
	end
	return c
end

-- 20 s before arming, then 18 samples: well past the last switch
local SEVERAL_SAMPLES = 20000 + 18 * 10000 + 100

local function run_frames(f, ms, dt)
	local until_ms = f.now + ms
	while f.now < until_ms do
		f.now = f.now + (dt or 100)
		f.update()
	end
end

local function run(name, fn)
	local ok, err = pcall(fn)
	if not ok then check(false, name .. " (" .. tostring(err) .. ")") end
end

run("sample_lines_are_numbered_with_a_one_argument_printf", function()
	local f = fixture()
	run_frames(f, 20000 + 3 * 10000 + 100)
	local samples = {}
	for _, line in ipairs(f.log) do
		if line:find("[coop-perf] sample", 1, true) then samples[#samples + 1] = line end
	end
	check(#samples == 3, "three_samples_in_thirty_seconds_after_arming")
	check(samples[1] == "[coop-perf] sample 1", "first_sample_is_numbered")
	check(samples[3] == "[coop-perf] sample 3", "third_sample_is_numbered")
	for _, line in ipairs(f.log) do
		check(not line:find("%", 1, true), "no_unformatted_placeholder: " .. line)
	end
end)

run("default_run_never_switches_the_session", function()
	local f = fixture("game.exe -coop_perf -coop_perf_lua")
	run_frames(f, SEVERAL_SAMPLES)
	check(#session_commands(f) == 0, "default_no_session_commands")
	check(count_matching(f.log, "bench") == 0, "default_no_bench_lines")
end)

run("bench_toggle_switches_after_samples_3_6_9_12_once_each", function()
	local f = fixture("game.exe -coop_perf -coop_bench_toggle")
	run_frames(f, SEVERAL_SAMPLES)
	local cmds = session_commands(f)
	check(#cmds == 4, "four_switches: " .. #cmds)
	check(cmds[1] == "coop_host 27995", "first_is_host")
	check(cmds[2] == "coop_disconnect", "second_is_disconnect")
	check(cmds[3] == "coop_host 27995", "third_is_host")
	check(cmds[4] == "coop_disconnect", "fourth_is_disconnect")
	local expected = { [3] = "coop_host 27995", [6] = "coop_disconnect", [9] = "coop_host 27995", [12] = "coop_disconnect" }
	for n = 1, 15 do
		local at = index_of(f.log, "[coop-perf] sample " .. n)
		local next_at = index_of(f.log, "[coop-perf] sample " .. (n + 1)) or (#f.log + 1)
		check(at ~= nil, "sample_logged " .. n)
		if at then
			local stats = index_of(f.log, "<exec> coop_mapserver_stats", at)
			local switched
			for i = at, next_at - 1 do
				local cmd = f.log[i]:match("^<exec> (.+)$")
				if cmd and SESSION_COMMANDS[cmd] then switched = { i = i, cmd = cmd } end
			end
			if expected[n] then
				check(switched and switched.cmd == expected[n], "switch_after_sample " .. n)
				check(switched and stats and stats < switched.i, "stats_logged_before_switch " .. n)
				if n % 3 == 0 then
					local status = index_of(f.log, "<exec> coop_status", at)
					check(switched and status and status < switched.i, "status_logged_before_switch " .. n)
				end
				local logged = switched and f.log[switched.i - 1] or ""
				check(logged:find("[coop-perf] bench switch", 1, true) and logged:find(expected[n], 1, true),
					"switch_request_logged " .. n .. ": " .. logged)
			else
				check(switched == nil, "no_switch_after_sample " .. n)
			end
		end
	end
	check(count_matching(f.log, "[coop-perf] bench switch") == 4, "four_switch_lines")
	for _, line in ipairs(f.log) do
		check(not line:find("%", 1, true), "no_unformatted_placeholder: " .. line)
	end
end)

run("bench_toggle_needs_the_exact_tokens", function()
	for _, line in ipairs({
		"game.exe -coop_perf -coop_bench_toggle_x",
		"game.exe -coop_perf -coop_bench_togglex",
		"game.exe -coop_perf x-coop_bench_toggle",
		"game.exe -coop_perf_lua -coop_bench_toggle",
	}) do
		local f = fixture(line)
		if f.update then run_frames(f, SEVERAL_SAMPLES) end
		check(#session_commands(f) == 0, "no_switch_for: " .. line)
	end
end)

run("bench_toggle_refused_in_a_session_run", function()
	for _, line in ipairs({
		"game.exe -coop_perf -coop_bench_toggle -coop_host",
		"game.exe -coop_perf -coop_bench_toggle -coop_host 27995",
		"game.exe -coop_perf -coop_bench_toggle -coop_connect 127.0.0.1",
		"game.exe -coop_perf -coop_bench_toggle -coop_dedicated",
		"game.exe -coop_perf -coop_bench_toggle -coop_mapserver 1",
	}) do
		local f = fixture(line)
		run_frames(f, SEVERAL_SAMPLES)
		check(#session_commands(f) == 0, "no_switch_for: " .. line)
		check(count_matching(f.log, "[coop-perf] ! bench toggle refused") == 1, "refusal_logged_for: " .. line)
	end
end)

print(string.format("%d passed, %d failed", passed, failed))
