-- Stand probe coop_zz_bolts.script (bolts_group, bolts_server): F7 bolts into one's own inventory are asked the way the
-- window's button asks them, only once the machine is live and the server's debug state is here (an earlier ask is refused
-- "debug_off"), 30 s after that (the bolts a join makes again come first, and coop_debug_client's count of an ask would read
-- them as more than asked), then once more; the scenario reads coop_debug_client's own "3 s later" lines against these asks.
local probe = dofile("tests/lua/support/stand_probe.lua")
local check, case = probe.check, probe.case

local function fixture(role)
	local w = { live = false, debug = false, bolts = 1, asks = {} }
	local actor = { iterate_inventory = function(_, fn)
		for i = 1, w.bolts do fn(nil, { section = function() return "bolt" end }) end
		fn(nil, { section = function() return "medkit" end })
	end }
	local f = probe.load("tools/stand/coop_zz_bolts.script", "-fsltx fsgame_t.ltx -coop_probe " .. role .. " -coop_connect 127.0.0.1:1", {
		db = { actor = actor },
		level = { name = function() return "l01_escape" end },
		coop = {
			is_live = function() return w.live end,
			debug = { state = function() return { on = w.debug, source = w.debug and "key" or "off" } end },
		},
		coop_debug_client = { run = function(id, ctx, cb)
			w.asks[#w.asks + 1] = { id = id, sec = ctx.sec, n = ctx.n, at = ctx.at, cb = cb }
			return true
		end },
	})
	f.w = w
	return f
end

case("the roles", function()
	check(fixture("boltsp").callbacks.actor_on_update ~= nil, "the player's role is armed")
	check(fixture("boltsh").callbacks.actor_on_update ~= nil, "the playing host's role is armed")
	check(fixture("tb").callbacks.actor_on_update == nil and not fixture("tb").has("armed"), "another probe's role is not")
end)

case("no ask before the debug is here", function()
	local f = fixture("boltsp")
	f.run(60000)
	check(#f.w.asks == 0 and not f.has("ready"), "not live: nothing asked in a minute")
	f.w.live = true
	f.run(60000)
	check(#f.w.asks == 0 and not f.has("ready"), "live, the server's debug state not here: nothing asked")
end)

case("two asks, then done", function()
	local f = fixture("boltsp")
	f.w.live, f.w.debug = true, true
	f.run(300)
	check(f.has("[bolts-stand] boltsp ready map=l01_escape, the debug on, 1 bolt(s) here"), "ready names the map and the bolts here")
	f.run(29000)
	check(#f.w.asks == 0, "no ask in the first 29 s after ready")
	f.run(1500)
	local first = f.w.asks[1]
	check(#f.w.asks == 1 and first.id == "spawn_item" and first.sec == "bolt" and first.n == 3 and first.at == "inv",
		"30 s after ready: spawn_item bolt x3 into the inventory, as the window asks it")
	check(f.has("[bolts-stand] boltsp asked bolt x3: true true nil"), "the ask is logged the way the judge reads it")
	first.cb(true, { msg = "bolt x3 (inv)" })
	check(f.has("[bolts-stand] boltsp answer for bolt x3: true bolt x3 (inv)"), "the answer is logged")
	f.run(14000)
	check(#f.w.asks == 1, "no second ask before 45 s")
	f.run(1500)
	check(#f.w.asks == 2 and f.w.asks[2].n == 1 and f.has("[bolts-stand] boltsp asked bolt x1:"), "45 s: one more bolt")
	f.w.bolts = 5
	f.run(14000)
	check(f.has("[bolts-stand] boltsp done: 5 bolt(s) here") and #f.w.asks == 2, "60 s: done with the count here, no third ask")
	f.run(60000)
	check(f.count("done:") == 1 and #f.w.asks == 2, "done once, nothing after")
end)

case("shared player signals completion only after the last count", function()
	local f = fixture("boltssidor")
	f.w.live, f.w.debug = true, true
	f.run(59000)
	check(not f.env.completed(), "board still blocked")
	f.run(2000)
	check(f.env.completed() and f.has("[bolts-stand] boltsp done:"), "normal player evidence before handoff")
end)

probe.summary()
