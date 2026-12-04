-- Anomaly Coop: gamedata\scripts\coop_route.script counts the runs of every routed handler in Lua and hands them to the engine in
-- one coop.route.note_batch call, once a second and before the shim's status line. A host, level or none handler still asks
-- coop.route.runs on every call (that answer is the decision), and a skip or an error is still told at once with coop.route.note:
-- only the "ran" count moves to the batch, and the engine's totals after a hand-over equal what one note per call gave.
-- GAMMA's drx_da_main registers one level actor_on_update per online anomaly, so the level domain is the busiest on a host.
-- coop_route is Core: the cases run under every answer set of the facade coop_mode. Run: tools\test_lua.cmd route_ran_batch

local modes = dofile("tests/lua/support/modes.lua")

local BATCHES -- every row coop_route handed to coop.route.note_batch: { domain, outcome, count }
local NOTES -- every coop.route.note call: { domain, outcome, script }

local function boot(mode, set)
	MODE = mode
	local passes, fails = PASSES or 0, FAILS or 0
	dofile("tests/lua/support/stubs.lua")
	PASSES, FAILS = passes, fails
	RAN = {}
	coop_native.reset_counts()
	AddScriptCallback("actor_on_item_use")
	load_script_file("coop_mode")
	modes.install(coop_mode, set)
	BATCHES, NOTES = {}, {}
	local note, note_batch = coop.route.note, coop.route.note_batch
	coop.route.note = function(d, outcome, script, callback)
		NOTES[#NOTES + 1] = { d, outcome, script }
		return note(d, outcome, script, callback)
	end
	coop.route.note_batch = function(rows)
		for _, r in ipairs(rows) do BATCHES[#BATCHES + 1] = { r[1], r[2], r[3] } end
		return note_batch(rows)
	end
	load_script_file("coop_route")
	assert(coop_route.install() == true, "the shim installs")
end

local function engine_counts(d)
	local ran, skipped, errors = coop_native.counts(d)
	return ran or 0, skipped or 0, errors or 0
end

-- note calls of one outcome
local function notes_of(outcome)
	local n = 0
	for _, r in ipairs(NOTES) do if r[2] == outcome then n = n + 1 end end
	return n
end

-- the sum of the batched "ran" rows of a domain, and the number of such rows
local function batched(d)
	local sum, rows = 0, 0
	for _, r in ipairs(BATCHES) do
		if r[1] == d and r[2] == "ran" then
			sum = sum + r[3]
			rows = rows + 1
		end
	end
	return sum, rows
end

local CALLS = 1000

for _, mode in ipairs({ "client", "host" }) do
	for _, set in ipairs(modes.names()) do
		local tag = mode .. "/" .. set

		print("== route_ran_batch_level_and_host " .. tag)
		boot(mode, set)
		-- actor_on_update@drx_da_main is a level pair; treasure_manager is a host script
		RegisterScriptCallback("actor_on_update", from_script("drx_da_main", "return function() RAN.da = (RAN.da or 0) + 1 end"))
		RegisterScriptCallback("actor_on_update", from_script("treasure_manager", "return function() RAN.tm = (RAN.tm or 0) + 1 end"))
		check(coop_route.handler_domain(coop_route.handlers_of("actor_on_update", "drx_da_main")[1]) == "level"
			and coop_route.handler_domain(coop_route.handlers_of("actor_on_update", "treasure_manager")[1]) == "host",
			tag .. ": the two handlers are of the level and the host domain")
		local runs_before = ROUTE_CALLS.runs
		for _ = 1, CALLS do SendScriptCallback("actor_on_update") end
		check(ROUTE_CALLS.runs - runs_before == 2 * CALLS,
			tag .. ": each wrapper still asks coop.route.runs on every call (asked " .. (ROUTE_CALLS.runs - runs_before) .. "x)")
		check(notes_of("ran") == 0, tag .. ": no call tells the engine it ran (note 'ran' " .. notes_of("ran") .. "x)")
		local lv_ran = engine_counts("level")
		local h_ran = engine_counts("host")
		check(lv_ran == 0 and h_ran == 0, tag .. ": the runs are counted here until they are handed over (level "
			.. lv_ran .. ", host " .. h_ran .. ")")
		if mode == "client" then
			local _, lv_skipped = engine_counts("level")
			local _, h_skipped = engine_counts("host")
			check(RAN.da == nil and RAN.tm == nil, tag .. ": both are skipped on a client")
			check(notes_of("skipped") == 2 * CALLS and lv_skipped == CALLS and h_skipped == CALLS,
				tag .. ": every skip is told at once (" .. notes_of("skipped") .. " notes, level " .. lv_skipped .. ", host "
				.. h_skipped .. ")")
		else
			check(RAN.da == CALLS and RAN.tm == CALLS, tag .. ": both ran " .. CALLS .. " times")
			check(notes_of("skipped") == 0, tag .. ": nothing skipped on the host")
		end
		local batches_before = ROUTE_CALLS.note_batch
		coop_route.print_status()
		local want = mode == "client" and 0 or CALLS
		local calls = want > 0 and 1 or 0
		check(ROUTE_CALLS.note_batch == batches_before + calls,
			tag .. ": the status line hands them over in " .. calls .. " call(s) (none when nothing ran)")
		local lv_sum, lv_rows = batched("level")
		local h_sum, h_rows = batched("host")
		check(lv_sum == want and h_sum == want and lv_rows == (want > 0 and 1 or 0) and h_rows == (want > 0 and 1 or 0),
			tag .. ": one row per domain, { level, ran, " .. want .. " } and { host, ran, " .. want .. " } (got level " .. lv_sum
			.. " in " .. lv_rows .. " row(s), host " .. h_sum .. " in " .. h_rows .. ")")
		check(engine_counts("level") == want and engine_counts("host") == want,
			tag .. ": the engine's totals equal one note per run (level " .. engine_counts("level") .. ", host "
			.. engine_counts("host") .. ")")
		coop_route.print_status()
		check(ROUTE_CALLS.note_batch == batches_before + calls and engine_counts("level") == want,
			tag .. ": nothing counted since: no call, nothing added")

		print("== route_ran_batch_flush_tick " .. tag)
		coop_route.on_game_start()
		SendScriptCallback("actor_on_update") -- the tick service's first frame hands over what was counted before it
		local base_level = engine_counts("level")
		for _ = 1, 10 do SendScriptCallback("actor_on_update") end
		check(engine_counts("level") == base_level, tag .. ": within the second nothing reaches the engine")
		NOW = NOW + 1000
		SendScriptCallback("actor_on_update")
		local reached = engine_counts("level") - base_level
		if mode == "client" then
			check(reached == 0, tag .. ": a client hands over no level run (got " .. reached .. ")")
		else
			check(reached == 11, tag .. ": the level runs reach the engine within a second without a status line (got "
				.. reached .. ", want 11)")
		end
	end
end

-- Outside a session every domain runs, the none domain too: its runs are counted here as well.
print("== route_ran_batch_none_outside_a_session")
boot("host", modes.names()[1])
coop.is_active = function() return false end
coop.route.rule_of("actor_on_item_use", function() end) -- reads the route table (ROUTE_SCRIPT_RULES)
local none_script
for script, d in pairs(ROUTE_SCRIPT_RULES) do
	if d == "none" and not script:find("*", 1, true) then
		none_script = script
		break
	end
end
check(none_script ~= nil, "a script the route table puts in the none domain (" .. tostring(none_script) .. ")")
local none_fn = from_script(none_script, "return function() RAN.none = (RAN.none or 0) + 1 end")
RegisterScriptCallback("actor_on_item_use", none_fn)
check(coop_route.handler_domain(none_fn) == "none", "its handler is of the none domain")
for _ = 1, 7 do SendScriptCallback("actor_on_item_use", "medkit") end
check(RAN.none == 7, "outside a session the none handler runs (ran " .. tostring(RAN.none) .. "x)")
check(notes_of("ran") == 0 and engine_counts("none") == 0, "and its runs wait here")
coop_route.print_status()
check(engine_counts("none") == 7 and batched("none") == 7, "the status line hands them over: 7")

-- An error is told at once, as before; its run reaches the engine with the next hand-over.
print("== route_ran_batch_error_on_client")
boot("client", modes.names()[1])
RegisterScriptCallback("actor_on_item_use", from_script("some_broken_mod", "return function() error('broke') end"))
check(pcall(SendScriptCallback, "actor_on_item_use", "medkit"), "client: the error is caught")
local _, _, owner_errors = engine_counts("owner")
check(owner_errors == 1 and notes_of("error") == 1, "client: the error is told at once (" .. owner_errors .. ")")
check(engine_counts("owner") == 0, "client: its run is not told yet")
coop_route.print_status()
check(engine_counts("owner") == 1, "client: the status line hands the run over")

print(string.format("%d passed, %d failed", PASSES, FAILS))
