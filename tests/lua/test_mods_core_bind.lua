-- coop_mods_core.bind_hook and engine_refused: a registration the engine refuses, or a function that is not there, is a log line
-- and a coop_status row (MOD-8). Run: tools\test_lua.cmd mods_core_bind
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
local core = load_script("coop_mods_core")
local function status_has(text)
	local n = #LOG
	core.print_status()
	for i = n + 1, #LOG do if LOG[i]:find(text, 1, true) then return true end end
	return false
end
print("== bind_hook / engine_refused")
check(core.bind_hook("move_rules", "coop_no_such_mod.admit", "t.missing") == false and log_has("t.missing") ~= nil
	and status_has("t.missing"), "a missing function: false, a log line and a coop_status row")
coop_bind_probe = { f = function() return 1 end }
local engine = coop.bind_hook
coop.bind_hook = function() return false, "another function answers this point" end
check(core.bind_hook("trade_grant", "coop_bind_probe.f", "t.refused") == false and log_has("t.refused") ~= nil
	and status_has("t.refused"), "a refused binding: false, a log line and a coop_status row")
coop.bind_hook = nil
check(core.bind_hook("trade_window", "coop_bind_probe.f", "t.noengine") == false and status_has("t.noengine"),
	"no coop.bind_hook: false and a coop_status row")
coop.bind_hook = engine
check(core.bind_hook("rider_carry", "coop_bind_probe.f", "t.ok") == true and HOOKS.rider_carry == "coop_bind_probe.f"
	and not status_has("t.ok"), "a bound point: true, no row")
core.engine_refused("personal_section", "t.refused_once", "why")
local lines = #LOG
core.engine_refused("personal_section", "t.refused_once", "why")
check(log_has("t.refused_once") ~= nil and #LOG == lines and status_has("t.refused_once"), "engine_refused: one log line, a row")
print(string.format("%d passed, %d failed", PASSES or 0, FAILS or 0))
