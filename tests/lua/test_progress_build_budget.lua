-- The record keeper budgets a player's rank with the rewards of the game_statistics that runs (the stock script in a plain
-- install, a build's own in a build), and with the divisors the build declares in its set ([coop_progress_rewards]; none in a
-- plain install). The rank the real script pays for a task and for monster kills must fit the budget, so an honest player
-- gets no "progress_rank would refuse" line. The keeper is the host in Co-op and the world server in Server: both run this
-- same ledger, so every mode's answer set gets the same expectations.
dofile("tests/lua/support/script_sets.lua")
dofile("tests/lua/support/set_ini.lua")
local modes = dofile("tests/lua/support/modes.lua")
local passed, failed = 0, 0
local variant = script_variant()
local function test(name, fn)
	local ok, why = pcall(fn)
	if ok then passed = passed + 1 else failed = failed + 1; print("FAIL " .. variant .. "/" .. name .. ": " .. tostring(why)) end
end
local function read(path)
	local f = assert(io.open(path, "rb"), "cannot read " .. path)
	local s = f:read("*a"):gsub("\r", ""); f:close(); return s
end
local function load_module(name)
	local env = setmetatable({}, { __index = _G })
	setfenv(assert(loadstring(read("gamedata/scripts/" .. name .. ".script"), "@" .. name)), env)()
	return env
end
local function clone(v)
	if type(v) ~= "table" then return v end
	local out = {}; for k, x in pairs(v) do out[k] = clone(x) end; return out
end

local stats_source = read(game_script("game_statistics"))
local stat_defs = assert(loadstring("return " .. assert(stats_source:match("\nactor_statistics = (%b{})"),
	"actor_statistics of game_statistics")))()

-- The script's own increment_rank / increment_statistic over a counter of the rank they pay.
local function paying_script(defs)
	local h = { paid = 0, actor_statistics = defs }
	h.db = { actor = { change_character_rank = function(_, n) h.paid = h.paid + n end,
		character_rank = function() return h.paid end, set_character_rank = function() end } }
	h.check_for_rank_change = function() end
	h.increment_reputation = function() end
	setmetatable(h, { __index = _G })
	for _, name in ipairs({ "increment_rank", "increment_statistic" }) do
		local body = assert(stats_source:match("\n(function " .. name .. "%b().-\nend)"), name)
		setfenv(assert(loadstring(body)), h)()
	end
	return h
end

local P, now
function time_global() return now end
function printf() end
local function fresh(mode)
	now = 0
	-- the live table the keeper reads; the paying script gets its own copy, as the client's own game has
	game_statistics = { actor_statistics = clone(stat_defs) }
	ini_sys = set_ini(variant)
	coop_mode = load_module("coop_mode"); modes.install(coop_mode, mode)
	coop_trust = load_module("coop_trust"); coop_trust._test.reset({ default = "refuse" })
	P = load_module("coop_progress_check")
end
local function rank_part(budget) return (budget - P.constants.rank_allowance) / (1 + P.constants.slack) end
local function near(a, b) return math.abs(a - b) < 1e-9 end

for _, mode in ipairs(modes.names()) do
	local function case(name, fn) test(mode .. "/" .. name, function() fresh(mode); fn() end) end
	case("a completed task: the budget is what the script pays", function()
		local h = paying_script(clone(stat_defs))
		h.increment_statistic("tasks_completed")
		P.note("alice", "statistic", 1, { name = "tasks_completed" })
		local part = rank_part(P.rank_budget("alice"))
		assert(near(part, h.paid), "budget " .. part .. ", the script paid " .. h.paid)
	end)
	case("two monster kills: the budget covers what the script pays", function()
		local h = paying_script(clone(stat_defs))
		h.increment_statistic("killed_monsters"); h.increment_statistic("killed_monsters")
		P.note("alice", "kill", 2, { kind = "monster", rank = "novice" })
		local part = rank_part(P.rank_budget("alice"))
		assert(part >= h.paid - 1e-9, "budget " .. part .. ", the script paid " .. h.paid)
	end)
	case("a task and two kills right after it stay inside the budget", function()
		local h = paying_script(clone(stat_defs))
		h.increment_statistic("tasks_completed")
		h.increment_statistic("killed_monsters"); h.increment_statistic("killed_monsters")
		P.note("alice", "statistic", 1, { name = "tasks_completed" })
		P.note("alice", "kill", 2, { kind = "monster", rank = "novice" })
		local budget = P.rank_budget("alice")
		assert(P.clamp(0, h.paid, budget) == h.paid, "paid " .. h.paid .. " is clamped by the budget " .. budget)
	end)
	case("a task reward through increment_rank: the budget is what the script pays", function()
		local h = paying_script(clone(stat_defs))
		h.increment_rank(500)
		assert(near(P._test.task_rank_points(500), h.paid), "budget " .. tostring(P._test.task_rank_points(500)) ..
			", the script paid " .. h.paid)
	end)
	case("the rewards come from the table read before the first increment", function()
		local h = paying_script(game_statistics.actor_statistics) -- the keeper's own game pays from the same live table
		P.note("alice", "statistic", 0, { name = "tasks_completed" }) -- the keeper reads its table first
		h.increment_statistic("tasks_completed")
		local paid = h.paid
		P.note("alice", "statistic", 1, { name = "tasks_completed" })
		local part = rank_part(P.rank_budget("alice"))
		assert(part >= paid - 1e-9, "budget " .. part .. ", the first task paid " .. paid)
	end)
	case("a statistic the running table does not have is unknown", function()
		assert(P.note("alice", "statistic", 1, { name = "no_such_statistic" }) == false, "an unknown statistic is no credit")
	end)
end
print(string.format("progress_build_budget: %d passed, %d failed", passed, failed))
if failed > 0 then error("progress build budget failed") end
