-- Stand probe coop_zz_throw.script (throw_group, throw_server): a bolt thrown the game's own way right after the join and a
-- minute later. A throw flew when a new free bolt goes FLY_M away from where the thrower stood; a refused throw (the decider
-- has no such bolt of his) leaves none, and the step fails by name after its time with the presses it made; a bolt lying
-- there before the press is no flight; a bolt the first throw used up is replaced from the debug for the second.
local probe = dofile("tests/lua/support/stand_probe.lua")
local check, case, vec = probe.check, probe.case, probe.vec

local FIRE = 337

local function bolt(id, parent)
	return { id = function() return id end, section = function() return "bolt" end, parent = function() return parent end,
		pos = vec(0, 0, 0), position = function(self) return self.pos end }
end

local function fixture(line)
	local w = { slot = 2, inventory = { bolt(77, 0) }, objects = {}, presses = 0, releases = 0, asks = {}, flies = true }
	local actor = {
		active_slot = function() return w.slot end,
		activate_slot = function(_, n) if not w.stuck then w.slot = n end end,
		active_item = function() return w.slot == 6 and w.inventory[1] or nil end,
		position = function() return vec(0, 0, 0) end,
		iterate_inventory = function(_, fn) for _, o in ipairs(w.inventory) do fn(nil, o) end end,
	}
	local f = probe.load("tools/stand/coop_zz_throw.script", line or "-fsltx fsgame_t.ltx -coop_probe throwp -silent_error_mode", {
		db = { actor = actor },
		key_bindings = { kWPN_FIRE = 5 },
		bind_to_dik = function(action, index) return action == 5 and index == -1 and FIRE or 0 end,
		level = {
			name = function() return "l01_escape" end,
			iterate_nearest = function(_, _, fn) for _, o in ipairs(w.objects) do if fn(o) then break end end end,
			press_action = function(key)
				if key ~= FIRE then return end
				w.presses = w.presses + 1
				if w.pending_at_press then w.pending_at_press() end
				if w.flies then
					-- the decider's projectile reaches the thrower's machine at his hand and flies off
					local o = bolt(900 + w.presses)
					o.pos = vec(0.4, 1.5, 0.3)
					w.objects[#w.objects + 1] = o
					w.flying = o
				end
			end,
			release_action = function(key) if key == FIRE then w.releases = w.releases + 1 end end,
		},
		coop = { is_live = function() return true end, lease_waiting = function(id)
			w.sampled = id
			return w.pending == true
		end },
		coop_debug_client = { run = function(id, ctx) w.asks[#w.asks + 1] = { id = id, sec = ctx.sec, n = ctx.n, at = ctx.at } return true end },
	})
	f.w = w
	-- the projectile goes 2 m further each frame of the test's clock until it lands
	local run = f.run
	function f.run(ms, dt)
		local stop = f.now + ms
		while f.now < stop do
			run(50, 50)
			local o = w.flying
			if o and o.pos.z < 8 then o.pos = vec(o.pos.x, o.pos.y, o.pos.z + 2) end
		end
	end
	return f
end

case("the role", function()
	check(fixture().callbacks.actor_on_update ~= nil, "throwp is armed")
	check(fixture("-coop_probe throwpx").callbacks.actor_on_update == nil, "another role whose name starts the same is not")
end)

case("both throws fly", function()
	local f = fixture()
	f.run(50)
	check(f.has("[throw-stand] live map=l01_escape") and f.w.slot == 6 and f.w.presses == 0, "live: the bolt slot first, no press yet")
	f.run(1000)
	check(f.w.presses == 1 and f.has("[throw-stand] early press 1 at "), "then one press of the fire key with the bolt in hand")
	check(f.last("early bolt 901 flew") ~= nil and f.last("early bolt 901 flew"):find("flew %d+%.%d m, ") ~= nil and f.w.releases == 1, "the bolt that left his hand flew; the key is let go")
	local s = tonumber(f.last("early bolt"):match(", (%d+%.%d) s after live"))
	check(s and s <= 10, "the early flight is within 10 s of live")
	f.run(58000)
	check(not f.has("late press"), "no late press before the minute")
	f.run(4000)
	check(f.has("[throw-stand] late bolt 902 flew ") and f.has("[throw-stand] done"), "a minute later the second bolt flies, done")
	check(f.w.presses == 2 and not f.has("FAIL"), "two presses in all, no failure")
end)

case("a refused throw", function()
	local f = fixture()
	f.w.flies = false
	f.run(12000)
	local line = f.last("FAIL early")
	check(line ~= nil and line:find("no thrown bolt flew within 10 s %(7 press%(es%); in hand: bolt 77%)") ~= nil,
		"no bolt left the hand: the early step fails after 10 s with its presses and the hand (" .. tostring(line) .. ")")
	check(not f.has("early bolt"), "and names no flight")
	f.w.flies = true
	f.run(62000)
	check(f.has("[throw-stand] late bolt ") and f.has("[throw-stand] done"), "the late step still runs a minute later")
end)

case("no bolt in the inventory", function()
	-- nothing to throw is not a throw that did not fly: the step says it made no press and why
	local f = fixture()
	f.w.inventory = {}
	f.run(11000)
	check(f.w.presses == 0 and f.has("[throw-stand] FAIL early: no bolt in the inventory within 10 s, no press made"),
		"no bolt at the join: the early step fails by that (" .. tostring(f.last("FAIL")) .. ")")
	check(not f.has("no thrown bolt flew"), "and names no throw that did not fly")
end)

case("a bolt that never comes to hand", function()
	local f = fixture()
	f.w.stuck = true -- the bolt slot never becomes the active one
	f.run(11000)
	check(f.w.presses == 0 and f.has("[throw-stand] FAIL early: a bolt in the inventory but none in hand within 10 s (active slot 2), no press made"),
		"a bolt he has but never holds: named apart (" .. tostring(f.last("FAIL")) .. ")")
end)

case("a bolt lying there before the press", function()
	local f = fixture()
	f.w.flies = false
	local old = bolt(500)
	old.pos = vec(0, 0, 6)
	f.w.objects[1] = old
	f.run(11000)
	check(not f.has("early bolt 500 flew") and f.has("FAIL early"), "a free bolt that was there before the press is no flight")
end)

case("the late bolt from the debug", function()
	local f = fixture()
	f.run(2000)
	check(f.has("early bolt"), "the early throw flew")
	f.w.inventory = {} -- the throw used the bolt up (limited bolts)
	f.run(61000)
	check(#f.w.asks == 1 and f.w.asks[1].sec == "bolt" and f.w.asks[1].n == 1 and f.w.asks[1].at == "inv",
		"no bolt left: one is asked from the debug into the inventory")
	f.run(20000)
	-- the debug's bolt never came here: the late step threw nothing, and says so after the debug's time too
	check(f.has("FAIL late: no bolt in the inventory within 20 s, no press made") and not f.has("FAIL late: no bolt in the inventory within 10 s"),
		"the late step gets the debug's time too, and says so (" .. tostring(f.last("FAIL")) .. ")")
end)

case("the Server player's early presses sample the hand bolt lease", function()
	local f = fixture("-coop_connect 127.0.0.1:28000 -coop_operator token -coop_probe throwp")
	f.w.flies, f.w.pending = false, true
	local sampled_before_press
	f.w.pending_at_press = function()
		sampled_before_press = f.w.sampled
		f.w.sampled, f.w.pending = nil, false
	end
	f.run(1000)
	check(sampled_before_press == 77 and f.last("early press 1"):find("hand bolt 77 lease_pending=true", 1, true),
		"Server: first early press samples the pending hand bolt before the action")
	f.w.flies = true
	f.run(1500)
	check(sampled_before_press == 77 and f.last("early press 2"):find("hand bolt 77 lease_pending=false", 1, true)
		and f.has("early bolt 902 flew"), "Server: retry samples the confirmed lease and observes a flight")
end)

probe.summary()
