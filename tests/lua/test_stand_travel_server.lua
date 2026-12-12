-- Exercise the stand's loaded instruction function with a stub for its command file.
local line, callback
local env = setmetatable({
	command_line = function() return "-coop_probe s7move" end,
	coop_mode = { when_srv = function(fn) fn() end },
	RegisterScriptCallback = function(event, fn)
		assert(event == "actor_on_update")
		callback = fn
	end,
	getFS = function()
		return { update_path = function(_, root, file)
			assert(root == "$fs_root$" and file == "zz_s7_step.txt")
			return file
		end }
	end,
	io = { open = function(path, mode)
		assert(path == "zz_s7_step.txt" and mode == "r")
		return { read = function() return line end, close = function() end }
	end },
}, { __index = _G })
setfenv(assert(loadfile("tools/stand/coop_zz_s7.script")), env)()
env.on_game_start()

local function upvalue(fn, wanted)
	for index = 1, math.huge do
		local name, value = debug.getupvalue(fn, index)
		if name == wanted then return value end
		assert(name, "missing upvalue: " .. wanted)
	end
end

local instruction = upvalue(upvalue(callback, "tick"), "instruction")
local cases = {
	{"1 s7move timedtravel l02_garbage trial-A_1 1 l01_escape",
		1, "travel", "l02_garbage", "trial-A_1", 1, "l01_escape"},
	{"3 s7move timedtravel l01_escape trial-A_1 2 l02_garbage",
		3, "travel", "l01_escape", "trial-A_1", 2, "l02_garbage"},
	{"1 s7move travel l02_garbage", 1, "travel", "l02_garbage"},
	{"3 s7move timedtravel l01_escape trial.A 2 l02_garbage"},
	{"3 s7move timedtravel l01_escape trial-A 0 l02_garbage"},
	{"3 s7move timedtravel l01_escape trial-A 2 l01_escape"},
}
for _, case in ipairs(cases) do
	line = case[1]
	local actual = {instruction()}
	assert(#actual == #case - 1, "unexpected return count for: " .. line)
	for index, value in ipairs(actual) do
		assert(value == case[index + 1], "wrong field " .. index .. " for: " .. line)
	end
end
env.coop_mode.leads_here = function() return true end
env.coop_mode.actor_is_player = function() return false end
local profiles = {"zz_s7_0123456789ab", "zz_s7travel_0123456789ab", "zz_other_0123456789ab"}
for _, profile in ipairs(profiles) do
    callback = nil
    env.command_line = function() return "-fsltx " .. profile .. "/fsgame_ms1.ltx -silent_error_mode" end
    env.on_game_start()
    assert((callback ~= nil) == (profile:sub(1, 5) == "zz_s7"), "map-server probe profile mismatch: " .. profile)
end
print(string.format("%d passed, 0 failed", #cases + #profiles))
