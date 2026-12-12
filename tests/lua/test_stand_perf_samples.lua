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

-- timer_us: what the engine's profile_timer reads after a dump (nil: an exe without profile_timer)
local function fixture(line, timer_us)
	local f = { log = {}, now = 0, executed = {}, timers = 0 }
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
	if timer_us then
		env.profile_timer = function()
			f.timers = f.timers + 1
			local on, spent = false, 0
			return {
				start = function() on = true end,
				stop = function()
					if on then spent = timer_us end
					on = false
				end,
				time = function() return spent end,
			}
		end
	end
	env._G = env
	f.env = env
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

run("paired_frame_capture_exports_only_after_drain", function()
	check(not fixture("game.exe -coop_perf_frames").update, "paired mode also requires the stand key")
	local ordinary = fixture("game.exe -coop_perf -coop_perf_frames_extra")
	run_frames(ordinary, 21000)
	check(not index_of(ordinary.executed, "r4_frame_probe"), "paired mode requires the exact token")
	local f = fixture("game.exe -coop_perf -coop_perf_frames")
	local dev = { frame = 90 }
	f.env.device = function() return dev end
	local dumps, active = 0, false
	f.env.coop_route = {
		timing = function(on) if on ~= nil then active = on end; return active end,
		timing_frames = function(n) active = n > 0; return n == 3600 end,
		print_timing_frames = function() dumps = dumps + 1; return true end,
	}
	run_frames(f, 21000)
	check(index_of(f.executed, "r4_frame_probe") ~= nil and active, "paired capture requested")
	dev.frame = 90 + 3600 + 8
	run_frames(f, 31000)
	check(dumps == 0 and not index_of(f.executed, "coop_status"), "no dump in capture or drain")
	dev.frame = dev.frame + 1
	run_frames(f, 1000)
	check(dumps == 1 and not active, "one export, aggregate timing restored")
end)

run("paired_capture_selects_one_registration_script", function()
	local prefix = "game.exe -coop_perf -coop_perf_frames -coop_perf_registrations="
	local script
	local f = fixture(prefix .. "drx_da_main")
	f.env.device = function() return { frame = 90 } end
	f.env.coop_route = {
		timing = function() return false end,
		timing_frames = function(n, selected) script = selected; return n == 3600 end,
	}
	run_frames(f, 21000)
	check(script == "drx_da_main" and index_of(f.executed, "r4_frame_probe"), "passes the selected script to the frame collector")
	check(not fixture(prefix .. "a -coop_perf_registrations=b").update, "duplicate selection refused")
	check(not fixture(prefix .. "invalid.name").update, "unsafe selection refused")
end)

run("guest_loss_invalidates_the_paired_window", function()
	for _, prior in ipairs({ false, true }) do
		local f = fixture("game.exe -coop_perf -coop_perf_frames -coop_perf_wait_peer")
		local dev = { frame = 10 }
		local serial, active, available, dumps = 1, prior, false, 0
		f.env.device = function() return dev end
		f.env.coop = {
			players = function() return { { id = 1, nick = "perf_guest" } } end,
			join_generation = function() return serial end,
		}
		f.env.coop_route = {
			timing = function(on) if on ~= nil then active = on end; return active end,
			timing_frames = function(n)
				if n == false then available = false; return false end
				active, available = true, true
				return true
			end,
			print_timing_frames = function() dumps = dumps + 1; return true end,
		}
		run_frames(f, 21000)
		check(available and active, "guest was present when armed")
		serial = prior and 2 or 0
		dev.frame = prior and 3614 or 120
		f.update()
		check(active == prior and not available, "disconnect or changed generation discards report and restores timing")
		serial, dev.frame = 1, 4000
		run_frames(f, 22000)
		check(dumps == 0 and count_matching(f.executed, "r4_frame_probe") == 1, "no export or restart after return")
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

-- The probe's own dumps (coop_ini_stats, coop_memory_map, coop_status: hundreds of log lines on the main thread) stall the
-- frame they run in, which falls in the window after the sample whose statistics came just before. Each dump is timed and
-- marked with that window, so tools\stand\perf_single.ps1 leaves the window out of its worst frame.
local function dump_marks(f)
	local marks = {}
	for i, line in ipairs(f.log) do
		local w, cmd, ms = line:match("^%[coop%-perf%] probe dump in window (%d+): (%S+) took (%S+) ms$")
		if w then marks[#marks + 1] = { at = i, window = tonumber(w), cmd = cmd, ms = ms } end
	end
	return marks
end

run("probe_dumps_are_marked_with_the_window_they_stall", function()
	local f = fixture("game.exe -coop_perf", 123456)
	run_frames(f, 20000 + 7 * 10000 + 100)
	local marks = dump_marks(f)
	local want = { { 2, "coop_ini_stats" }, { 3, "coop_memory_map" }, { 4, "coop_status" }, { 7, "coop_status" } }
	check(#marks == #want, "four_dumps_in_seven_samples: " .. #marks)
	for i, w in ipairs(want) do
		local m = marks[i]
		check(m and m.window == w[1] and m.cmd == w[2], "dump_" .. i .. "_is_" .. w[2] .. "_in_window_" .. w[1])
		check(m and m.ms == "123.5", "dump_" .. i .. "_took_its_timer_ms: " .. tostring(m and m.ms))
		-- the mark follows its own command and comes before the next sample's line
		check(m and f.log[m.at - 1] == "<exec> " .. w[2], "dump_" .. i .. "_marked_right_after_it")
		local next_sample = index_of(f.log, "[coop-perf] sample " .. w[1])
		check(m and next_sample and m.at < next_sample, "dump_" .. i .. "_marked_before_window_" .. w[1] .. "_closes")
	end
	check(f.timers == #want, "one_timer_per_dump: " .. f.timers)
	for _, line in ipairs(f.log) do
		check(not line:find("%", 1, true), "no_unformatted_placeholder: " .. line)
	end
end)

run("probe_dumps_are_marked_without_a_timer", function()
	local f = fixture("game.exe -coop_perf")
	run_frames(f, 20000 + 3 * 10000 + 100)
	local marks = dump_marks(f)
	check(#marks == 3, "three_dumps_in_three_samples: " .. #marks)
	check(marks[3] and marks[3].window == 4 and marks[3].cmd == "coop_status" and marks[3].ms == "?",
		"an_exe_without_profile_timer_marks_the_window_with_an_unknown_time")
end)

run("bench_switch_follows_the_status_mark", function()
	local f = fixture("game.exe -coop_perf -coop_bench_toggle", 2000)
	run_frames(f, 20000 + 3 * 10000 + 100)
	local status = index_of(f.log, "<exec> coop_status")
	local switch = index_of(f.log, "<exec> coop_host 27995")
	check(status and switch and status < switch, "status_before_switch")
	local marks = dump_marks(f)
	check(marks[3] and marks[3].at == status + 1 and marks[3].ms == "2.0", "the_status_mark_comes_right_after_coop_status")
end)

print(string.format("%d passed, %d failed", passed, failed))
