-- A client's record of the host's personal effects it ran (coop_tasks_mirror cl.fx_done: the client's save and his player
-- record "coop_task_fx_done") stays bounded, and an effect the host sends again still runs once.
dofile("tests/lua/support/harness_quests.lua")
local modes = dofile("tests/lua/support/modes.lua")

local C = machine("client", 1)
local function load(name) return load_script(C, name) end
modes.live(load("coop_mode"), load)
load("coop_quests_core")
local tasks = load("coop_tasks")
tasks.on_game_start()
local mirror = C.env.coop_tasks_mirror
local T = mirror._test or {}
local KEEP, MAX, PRUNE = T.FX_KEEP_MS or 2 * 3600 * 1000, T.FX_DONE_MAX or 500, T.FX_PRUNE_MS or 60000
local MAX_VALUE = 12000 -- coop_economy_mdata: bytes of one packed player key

local calls = 0
C.env.xr_effects.test_fx_bound = function() calls = calls + 1 end
C.env.coop_tasks_rewards.forward_allow("test_fx_bound")

local function effect(q) C.handlers.coop_trw("k=sfx;f=stest_fx_bound;q=n" .. q, 0) end
local function count() local n = 0 for _ in pairs(mirror.answered()) do n = n + 1 end return n end
local function last_ack()
	for i = #C.sent, 1, -1 do if C.sent[i].name == "coop_trw_ok" then return C.sent[i].payload end end
end
local pack = load("coop_economy_core").pack
local function packed_size(t) return #pack(t) end

print("== a long session: the record keeps the newest effects, every effect runs once")
do
	mirror.load_answered({})
	calls = 0
	local N = 5000
	for q = 1, N do
		effect(1000000 + q)
		if q % 100 == 0 then NOW = NOW + PRUNE; C.sent = {} end
	end
	check(calls == N, "every effect ran once (" .. calls .. " of " .. N .. ")")
	check(count() <= MAX + 100, "the record keeps at most " .. MAX .. " numbers and what came in a minute (" .. count() .. ")")
	check(packed_size(mirror.answered()) <= MAX_VALUE,
		"the player record's value stays under " .. MAX_VALUE .. " bytes (" .. packed_size(mirror.answered()) .. ")")
	effect(1000000 + N)
	check(calls == N and last_ack() == tostring(1000000 + N),
		"the newest effect sent again is answered and not run again")
	effect(1000000 + N - 50)
	check(calls == N, "an effect of the last minute sent again is not run again")
end

print("== a burst between timer checks still fits the player record")
do
	tasks.load_effects({})
	calls = 0
	for q = 1, 2000 do effect(10000000 + q) end
	check(calls == 2000 and packed_size(mirror.answered()) <= MAX_VALUE,
		"a burst fits the player record (" .. packed_size(mirror.answered()) .. " bytes)")
	effect(10002000)
	check(calls == 2000, "a retry at the end of the burst is answered once")
end

print("== an old save: its numbers load, the oldest go beyond the bound, the values stay true")
do
	local old = {}
	for q = 1, 3000 do old[q] = true end
	old.junk, old[-123] = true, false
	local source = { coop_task_fx_done = old }
	tasks.load_effects(source)
	check(old[1] == nil and old.junk == nil and old[-123] == nil and source.coop_task_fx_done == mirror.answered(),
		"the loaded save itself releases discarded keys")
	calls = 0
	effect(2999)
	check(calls == 0, "a number from the old save is answered without running again")
	NOW = NOW + PRUNE
	effect(3001)
	check(calls == 1, "a new effect after the load runs")
	check(count() <= MAX + 1, "the loaded record is cut to " .. MAX .. " numbers (" .. count() .. ")")
	check(mirror.answered()[3000] and mirror.answered()[3001] and not mirror.answered()[1],
		"the newest numbers stay, the oldest go")
	local saved = {}
	tasks.save_effects(saved)
	local all_true = true
	for q, v in pairs(saved.coop_task_fx_done or {}) do
		if type(q) ~= "number" or v ~= true then all_true = false end
	end
	check(type(saved.coop_task_fx_done) == "table" and all_true, "the save keeps the same shape: effect number -> true")
	tasks.load_effects({ coop_task_fx_done = "broken" })
	check(count() == 0, "a damaged saved value loads as an empty record")
	tasks.load_effects({})
	check(count() == 0, "a save without the record loads as an empty record")
end

print("== loading an oversized save releases its Lua table capacity")
do
	tasks.load_effects({})
	collectgarbage("collect")
	local before = collectgarbage("count")
	local source = { coop_task_fx_done = {} }
	for q = 1, 200000 do source.coop_task_fx_done[q] = true end
	tasks.load_effects(source)
	collectgarbage("collect")
	local retained = collectgarbage("count") - before
	check(source.coop_task_fx_done == mirror.answered() and retained < 512,
		"the live save and its timestamps keep less than 512 KiB after pruning (" .. math.floor(retained) .. " KiB)")
end

print("== the age bound: numbers go after hours of play, one the host still sends stays")
do
	tasks.load_effects({})
	calls = 0
	effect(10); effect(11)
	NOW = NOW + KEEP - PRUNE
	effect(10) -- the host sent it again: its answer has not reached the host yet
	check(calls == 2, "the effect sent again runs once")
	NOW = NOW + 2 * PRUNE
	effect(12)
	check(mirror.answered()[10] and not mirror.answered()[11],
		"after " .. KEEP .. " ms the number the host stopped sending goes, the one it sent again stays")
	NOW = NOW + KEEP + PRUNE
	effect(13)
	check(count() == 1 and mirror.answered()[13], "hours later only the newest number stays (" .. count() .. ")")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
