-- One closure may service different event IDs, so sharing its wrapper must not share its routing decision.
dofile("tests/lua/support/stubs.lua")
local modes = dofile("tests/lua/support/modes.lua")

for _, name in ipairs(modes.names()) do
	local function run(tag, mode, leader)
		MODE = mode
		TIMEEV = {}
		local base_lookup, base_runs = coop.route.of, coop.route.runs
		local timer = from_script("field_timers", "return function(out, key) out[key] = true; return true end")
		local selected = {}
		coop.route.of = function(callback, f, event_id)
			local domain, script = base_lookup(callback, f)
			if callback == "time_event" and f == timer then
				domain = event_id == "Recover" and "owner" or "level"
				if event_id then selected[event_id] = domain end
			end
			return domain, script
		end
		coop.route.runs = function(domain) return (leader and domain == "level") or base_runs(domain) end
		load_script_file("coop_route")
		check(coop_route.install(), tag .. ": router installed")
		local out = {}
		CreateTimeEvent("Clean", "Recover", 0, timer, out, "clean")
		CreateTimeEvent("Recover", "same_action", 0, timer, out, "recover")
		CreateTimeEvent("Recover_later", "same_action", 0, timer, out, "later")
		check(selected.Recover == "owner", tag .. ": exact event ID selects owner before the script pair")
		check(selected.Clean == "level" and selected.Recover_later == "level", tag .. ": unmatched IDs fall back to level")
		for _, e in ipairs(TIMEEV) do check(e.f(unpack(e.p)) == true, tag .. ": timer is removed") end
		check(out.recover == true, tag .. ": qualified timer runs locally")
		check((out.clean == true) == leader and (out.later == true) == leader,
			tag .. ": non-matching timers keep the level route, even with the same closure and action ID")
		TIMEEV = {}
		local called = 0
		local function handler(f, ...)
			called = called + 1
			return f(...)
		end
		local a, b, c = coop_route.with_timer("Clean", "target", handler, function()
			local ok = pcall(coop_route.with_timer, "Clean", "bad", handler, function() error("abort") end)
			check(not ok, tag .. ": nested timer registration failed")
			CreateTimeEvent("Clean", "bad", 0, timer, out, "bad")
			CreateTimeEvent("Recover", "target", 0, timer, out, "other")
			CreateTimeEvent("Clean", "target", 0, timer, out, "scoped")
			CreateTimeEvent("Clean", "target", 0, timer, out, "again")
			return 5, nil, 9
		end)
		check(a == 5 and b == nil and c == 9, tag .. ": registration preserves nil slots")
		CreateTimeEvent("Clean", "target", 0, timer, out, "later2")
		for i, e in ipairs(TIMEEV) do
			check(e.f(unpack(e.p)) == true, tag .. ": scoped timer is removed")
			check(called == (i >= 3 and 1 or 0), tag .. ": only the one matching registration is handled")
		end
		check(out.other and (out.scoped == true) == leader and (out.again == true) == leader,
			tag .. ": result hook preserves the shared callback's route")
	end
	if name == "hostplay" then
		run("Co-op guest", "client", false)
	elseif name == "srv_map" then
		run("Server player client", "client", false)
	elseif name == "srv_world" then
		run("Server world decider", "host", true)
	else
		run("Single player", "sp", true)
	end
end
print(string.format("Qualified time event routes: %d passed, %d failed", PASSES, FAILS))
