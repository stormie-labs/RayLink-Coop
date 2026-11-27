-- The stand probes of tools/stand under a fake game (not shipped): one probe file in an environment of its own, the engine and
-- co-op calls it makes given by the test, its printf lines kept, the real clock (device():time_continual) driven by the test.
--   local probe = dofile("tests/lua/support/stand_probe.lua")
--   local f = probe.load("tools/stand/coop_zz_x.script", "-coop_probe x", { coop = ..., level = ... })
--   f.run(ms, dt)          the clock goes on by ms in frames of dt ms (default 50), actor_on_update runs each frame
--   f.has(text), f.count(text), f.last(text)   the lines that hold text (plain text, not a pattern)
--   f.callbacks[name]      what the probe registered
--   probe.check(ok, name), probe.case(name, fn), probe.summary()   the counts and the line tests\lua\run_all.lua reads
--   probe.vec(x, y, z)     a vector stand-in: set (numbers or a vector), distance_to, x y z
local M = {}
local passed, failed = 0, 0

function M.check(ok, name)
	if ok then
		passed = passed + 1
	else
		failed = failed + 1
		print("FAIL " .. name)
	end
end

-- a case: an error inside it is a failed check that names it
function M.case(name, fn)
	local ok, err = pcall(fn)
	if not ok then M.check(false, name .. " (" .. tostring(err) .. ")") end
end

function M.summary()
	print(string.format("%d passed, %d failed", passed, failed))
end

function M.vec(x, y, z)
	return {
		x = x or 0, y = y or 0, z = z or 0,
		set = function(self, a, b, c)
			if type(a) == "table" then a, b, c = a.x, a.y, a.z end
			self.x, self.y, self.z = a, b, c
			return self
		end,
		distance_to = function(self, o)
			return math.sqrt((self.x - o.x) ^ 2 + (self.y - o.y) ^ 2 + (self.z - o.z) ^ 2)
		end,
	}
end

function M.load(path, line, globals)
	local f = { now = 0, log = {}, callbacks = {}, cam_dir = M.vec(0, 0, 1) }
	local env = setmetatable({}, { __index = _G })
	env.command_line = function() return line end
	env.printf = function(fmt, ...) f.log[#f.log + 1] = string.format(fmt, ...) end
	env.RegisterScriptCallback = function(name, fn) f.callbacks[name] = fn end
	env.UnregisterScriptCallback = function(name) f.callbacks[name] = nil end
	env.device = function() return { time_continual = function() return f.now end, cam_dir = f.cam_dir } end
	env.time_global = function() return f.now end
	env.get_console = function() return { execute = function() end } end
	env.vector = function() return M.vec() end
	for k, v in pairs(globals or {}) do env[k] = v end
	env._G = env
	local chunk, err = loadfile(path)
	assert(chunk, "probe missing or invalid: " .. tostring(err))
	setfenv(chunk, env)()
	env.on_game_start()
	f.env = env
	function f.run(ms, dt)
		dt = dt or 50
		local stop = f.now + ms
		while f.now < stop do
			f.now = f.now + dt
			local update = f.callbacks.actor_on_update
			if update then update() end
		end
	end
	local function matching(text)
		local out = {}
		for _, l in ipairs(f.log) do
			if l:find(text, 1, true) then out[#out + 1] = l end
		end
		return out
	end
	function f.has(text) return #matching(text) > 0 end
	function f.count(text) return #matching(text) end
	function f.last(text)
		local all = matching(text)
		return all[#all]
	end
	return f
end

return M
