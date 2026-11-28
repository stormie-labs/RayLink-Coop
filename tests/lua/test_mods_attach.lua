-- The adapters' attachment points over the real scripts: startup summarizes inactive points, and a changed mod is reported
-- once however often its adapter tries. The ledger keeps one entry per point. Not shipped.
-- Run: tools\test_lua.cmd mods_attach
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
print("== adapters: attachment points")
make_actor(vec3(0, 0, 0))
local modes = dofile("tests/lua/support/modes.lua")

-- The stock game's own tables, which mods add their functions to.
task_status_functor = {}
xr_effects = {}
xr_conditions = {}
dialogs = { actor_true_isg = function() return false end }

-- Of the NTA tasks whose status functor the adapter evaluates for the group, two are installed: one as the adapter knows
-- it, and one whose script no longer puts its functor into task_status_functor. The other five are not installed.
local hoh_calls = 0
tasks_house_of_horrors = {}
task_status_functor.house_of_horrors_task_status_functor = function() hoh_calls = hoh_calls + 1 end
tasks_no_step_back = {}

-- Two mods whose adapters install from a timer, each without the function its adapter attaches to.
ui_hud_dotmarks = { try_init_heal_anim = function() end }
agdd_voiced_actor = {}

-- A mod that no longer adds its condition to xr_conditions.
local function nothing() end
lc_extra_transitions = { teleport_actor = nothing, handle_nearby_actor = nothing, actor_on_first_update = nothing,
	delete_level_transitions = nothing }

LOG = {} -- kept from the adapters' start on: some of them look for their mod there already
start_all()
local C = coop_mods_core

local function lines(text)
	local n = 0
	for _, line in ipairs(LOG) do
		if line:find(text, 1, true) then n = n + 1 end
	end
	return n
end
local function entries(label)
	local n = 0
	for _, e in ipairs(C.unattached) do
		if e.label == label then n = n + 1 end
	end
	return n
end

local LOUD = "[coop-mods] [core] ! "
local NEUTRAL = " optional in this build:"
local SUMMARY = " adapter point(s) inactive:"
local summary = "[coop-mods] [core] %d adapter point(s) inactive: their mods or stock scripts are not in this build (coop_status lists them)"
local startup_log = LOG
local startup_summary = lines(SUMMARY)
local startup_neutral = lines(NEUTRAL)
LOG = {}
C.print_status()
local inactive = lines(NEUTRAL)
local expected_summary = summary:format(inactive)
local status_summary = lines(SUMMARY)
LOG = startup_log
C.finish_startup()
check(inactive > 0 and startup_summary == 1 and lines(SUMMARY) == 1 and lines(expected_summary) == 1,
	"startup summarizes its inactive points once, with the count from coop_status")
check(startup_neutral == 0 and status_summary == 0,
	"startup omits individual inactive lines and coop_status omits the startup summary")

for _, name in ipairs({ "coop_mods_voiced_actor_refined", "coop_mods_dotmarks", "coop_mods_extra_level_transitions" }) do
	local m = rawget(_G, name) or load_script(name)
	m.on_game_start()
end

local dot_label = "ui_hud_dotmarks.help_wounded_stalker"
local voice_label = "actor_voice.share"
local nsb_label = "task_status_functor.no_step_back_task_status_functor"
local lc_label = "lc_extra_transitions.is_actor_inside_lc"
local fixture_labels = { [dot_label] = true, [voice_label] = true, [nsb_label] = true, [lc_label] = true }

local function fixture_misses()
	local n = 0
	for _, entry in ipairs(C.unattached) do
		if fixture_labels[entry.label] and entry.message and entry.message:sub(1, 2) == "! " then n = n + 1 end
	end
	return n
end

local voice_tried = false -- the sets run one after another in this state: a point said under one set stays said
for _, name in ipairs(modes.names()) do
	modes.install(coop_mode, name)
	voice_tried = voice_tried or coop_mode.actor_is_player() -- that adapter attaches only where the actor is a player
	SendScriptCallback("actor_on_first_update")
	-- ten minutes of play: the heal adapter looks for its function once a second, the voice adapter at every update
	for _ = 1, 600 do
		NOW = NOW + 1000
		SendScriptCallback("actor_on_update")
	end
	check(C.stats.errors == 0, name .. ": no adapter fails on the way")

	local dot = "mod ui_hud_dotmarks changed: no function help_wounded_stalker, the adapter did not attach (ui_hud_dotmarks.help_wounded_stalker)"
	check(lines(LOUD .. dot) == 1 and entries(dot_label) == 1,
		name .. ": an adapter that looks once a second says its changed mod once (" .. lines(dot) .. ")")
	local voice = "mod agdd_voiced_actor changed: no function actor_speak_base, the adapter did not attach (actor_voice.share)"
	local want = voice_tried and 1 or 0
	check(lines(LOUD .. voice) == want and entries(voice_label) == want,
		name .. ": an adapter that looks at every update says it once (" .. lines(voice) .. ")")

	local nsb = "mod tasks_no_step_back changed: no function no_step_back_task_status_functor, the adapter did not attach "
		.. "(task_status_functor.no_step_back_task_status_functor)"
	check(lines(LOUD .. nsb) == 1 and entries(nsb_label) == 1,
		name .. ": a task script without its functor is named as the mod that changed")
	local lc = "mod lc_extra_transitions changed: no function is_actor_inside_lc, the adapter did not attach "
		.. "(lc_extra_transitions.is_actor_inside_lc)"
	check(lines(LOUD .. lc) == 1 and entries(lc_label) == 1,
		name .. ": a condition a mod no longer adds to xr_conditions is that mod's change")
	local fixture_lines = lines(LOUD .. dot) + lines(LOUD .. voice) + lines(LOUD .. nsb) + lines(LOUD .. lc)
	check(fixture_lines == fixture_misses(), name .. ": every fixture miss is said once")
	check(fixture_misses() == 3 + want, name .. ": the fixture has only its expected marked misses")
	local absent_tasks = { "hold_the_ground", "big_game", "baba_yaga", "mirage", "nta_stash" }
	for _, task in ipairs(absent_tasks) do
		check(lines(LOUD .. "mod tasks_" .. task .. " changed:") == 0,
			name .. ": an absent NTA task is never marked (" .. task .. ")")
	end
	check(lines(LOUD .. "mod operacia_monolith changed:") == 0, name .. ": the absent storyline is never marked")
	hoh_calls = 0
	task_status_functor.house_of_horrors_task_status_functor({ stage = 0 }, "t")
	check(hoh_calls >= 1 and entries("task_status_functor.house_of_horrors_task_status_functor") == 0,
		name .. ": the installed task's functor is attached and runs")

	local play_log = LOG
	LOG = {}
	C.print_status()
	check(lines(LOUD .. dot) == 1 and lines(LOUD .. voice) == want and lines(LOUD .. nsb) == 1 and lines(LOUD .. lc) == 1,
		name .. ": coop_status names each fixture miss once")
	LOG = play_log
end

modes.each(coop_mode, function(name)
	local old_calls, new_calls = 0, 0
	local function original() old_calls = old_calls + 1 end
	local function replacement() new_calls = new_calls + 1 end
	local callback = "fixture_swap_" .. name
	local swap_label = "fixture.swap." .. name
	AddScriptCallback(callback)
	RegisterScriptCallback(callback, original)
	local unregister = UnregisterScriptCallback
	UnregisterScriptCallback = function() error("cannot unregister", 0) end
	local errors = C.stats.errors
	LOG = {}
	C.swap_callback(callback, original, replacement, swap_label)
	SendScriptCallback(callback)
	check(old_calls == 1 and new_calls == 0,
		name .. ": failed unregister leaves only the original callback live")
	check(C.stats.errors == errors + 1 and lines("! unregister " .. callback .. " failed") == 1 and entries(swap_label) == 1,
		name .. ": an unregister exception is reported and kept under the supplied label")
	LOG = {}
	C.print_status()
	check(lines("cannot unregister") == 1, name .. ": status includes the unregister failure")
	UnregisterScriptCallback = unregister
	C.swap_callback(callback, original, replacement, swap_label)
	SendScriptCallback(callback)
	check(old_calls == 1 and new_calls == 1 and entries(swap_label) == 0,
		name .. ": a later callback swap resolves its point")
	LOG = {}
	C.swap_callback(callback, original, function() end, swap_label)
	check(axr_main.count(callback) == 1 and #LOG == 0 and entries(swap_label) == 0,
		name .. ": an intentionally unregistered callback stays disabled")

	local module = { f = original }
	local label = "fixture.probe." .. name
	local script = "fixture_probe"
	local wrapped_count = #C.wrapped
	local previous_sites = C.timing_sites[module]
	LOG = {}
	local looked_up = 0
	local unavailable = setmetatable({}, { __index = function()
		looked_up = looked_up + 1
	end })
	local lookup_ok, reason = C.install("fixture", "protected lookup", function() error("lookup failed", 0) end)
	check(not lookup_ok, name .. ": the protected lookup fails")
	check(C.wrap(unavailable, "f", label, nil, script, { required = true, present = false, reason = reason, logged = true })
		== false and looked_up == 0 and #LOG == 1 and entries(label) == 1,
		name .. ": a preflight failure keeps one point without another lookup or log line")
	LOG = {}
	C.print_status()
	check(lines("lookup failed") == 1, name .. ": status retains the protected failure's reason")
	local ok, orig = C.wrap(module, "f", label, nil, script, { required = true })
	check(ok == true and orig == original and module.f == original and #C.wrapped == wrapped_count
		and C.timing_sites[module] == previous_sites and entries(label) == 0,
		name .. ": a successful probe clears the miss and leaves the function unwrapped")
	check(C.wrap(unavailable, "slot", label, nil, script, { required = true, present = true }) == true and looked_up == 0,
		name .. ": a resolved predicate skips a second lookup")
	check(C.wrap(module, "<script>", label, nil, script, { required = true }) == true,
		name .. ": a script-only probe resolves a module table")
	LOG = {}
	local inactive = "mod fixture_probe optional in this build: unsupported variant, adapter inactive (" .. label .. "/f)"
	local resolved = C.wrap(module, "f", label, nil, script, { required = true, inactive = true, reason = "unsupported variant" })
	local quiet = #LOG == 0
	LOG = {}
	C.print_status()
	check(resolved == false and quiet and entries(label) == 1 and lines(inactive) == 1,
		name .. ": an explicitly inactive variant appears once in coop_status only")

	local required_label = "fixture.required." .. name
	local optional_label = "fixture.optional." .. name
	local deferred_label = "fixture.deferred." .. name
	local absent_script = "fixture_absent"
	local required = LOUD .. "mod fixture_absent changed: script absent for f, the adapter did not attach (" .. required_label .. ")"
	local optional = "[coop-mods] [core] mod fixture_absent optional in this build: script absent, adapter inactive ("
		.. optional_label .. "/f)"
	LOG = {}
	check(C.wrap(nil, "f", required_label, nil, absent_script, { required = true }) == false,
		name .. ": a named required nil table cannot attach")
	check(C.wrap(nil, "f", optional_label, nil, absent_script, { required = false }) == false,
		name .. ": an absent optional script cannot attach")
	for _ = 1, 2 do
		C.wrap(nil, "f", required_label, nil, absent_script, { required = true })
		C.wrap(nil, "f", optional_label, nil, absent_script, { required = false })
	end
	check(lines(required) == 1 and entries(required_label) == 1, name .. ": a required nil table is marked once")
	check(lines(optional) == 0 and entries(optional_label) == 1 and #LOG == 1,
		name .. ": optional absence stays out of the log")
	LOG = {}
	C.print_status()
	check(lines(required) == 1 and lines(optional) == 1, name .. ": status preserves both absence policies")

	local waiting = "[coop-mods] [core] waiting for script fixture_deferred: function f (" .. deferred_label .. ")"
	local final = LOUD .. "mod fixture_deferred changed: no function f, the adapter did not attach (" .. deferred_label .. ")"
	LOG = {}
	check(C.wrap(nil, "f", deferred_label, nil, "fixture_deferred", { required = true, pending = true }) == false
		and #LOG == 0 and entries(deferred_label) == 1, name .. ": a deferred point only waits in the ledger")
	C.print_status()
	check(lines(waiting) == 1 and lines(final) == 0, name .. ": status names the waiting point")
	fixture_deferred = {}
	LOG = {}
	for _ = 1, 3 do C.wrap(fixture_deferred, "f", deferred_label, nil, "fixture_deferred", { required = true }) end
	check(lines(final) == 1 and entries(deferred_label) == 1, name .. ": the final miss replaces the wait once")
	LOG = {}
	C.print_status()
	check(lines(final) == 1 and lines(waiting) == 0, name .. ": status reports only the final miss")
	fixture_deferred.f = original
	LOG = {}
	check(C.wrap(fixture_deferred, "f", deferred_label, nil, "fixture_deferred", { required = true }) == true
		and entries(deferred_label) == 0 and lines("the adapter attached (" .. deferred_label .. ")") == 1,
		name .. ": recovery clears the miss and logs the attachment")
	LOG = {}
	C.print_status()
	check(lines(final) == 0 and lines(waiting) == 0, name .. ": status no longer lists the recovered point")
	fixture_deferred = nil
end)
done("ATTACH")
