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

local function fixture()
	local f = { log = {}, now = 0 }
	local env = setmetatable({
		command_line = function() return "-coop_perf" end,
		RegisterScriptCallback = function(event, callback)
			assert(event == "actor_on_update")
			f.update = callback
		end,
		time_global = function() return f.now end,
		-- the stand's printf: the format is printed as it is, further arguments are dropped
		printf = function(fmt) f.log[#f.log + 1] = fmt end,
		get_console = function() return { execute = function() end } end,
	}, { __index = _G })
	env._G = env
	local chunk, err = loadfile(path)
	assert(chunk, "probe missing or invalid: " .. tostring(err))
	setfenv(chunk, env)()
	env.on_game_start()
	return f
end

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

print(string.format("%d passed, %d failed", passed, failed))
