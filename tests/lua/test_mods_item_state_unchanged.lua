-- coop_mods_item_state: a weapon rider that did not change is neither written nor sent again, and telling so costs no
-- serialization of the stored and the new record. Any change, nested ones included (a value, a removed or an added key,
-- a type), is written and sent once. A record the equality cannot prove plain (a function in it, a NaN, an extra field)
-- is compared by the codec as before. A Core script: runs under every answer set.
dofile("tests/lua/support/harness_economy.lua")
local modes = dofile("tests/lua/support/modes.lua")
local KEY = "coop_test_rider"

-- The rider's copy rule: a deep copy of a table state (functions kept as they are), a number or string as it is.
local function deep(v)
	if type(v) ~= "table" then return v end
	local out = {}
	for k, x in pairs(v) do out[k] = deep(x) end
	return out
end
local function copy(v)
	if v == nil then return 0 end
	return deep(v)
end

local function setup(set)
	PLAYERS = { [0] = { nick = "host", proxy = 0 }, [1] = { nick = "owner", proxy = 501 } }
	POS, QUEUE, WORLDS, BRIDGES = { [0] = { x = 0, y = 0, z = 0 }, [1] = { x = 0, y = 0, z = 0 } }, {}, {}, {}
	local w = make_world(1)
	w.coop.event_tick = function() return 0, 0 end
	w.coop.released_after = function() return false end
	load_script(w, "coop_economy_core")
	load_script(w, "coop_economy_mdata")
	w.coop_economy_mdata.on_game_start()
	load_script(w, "coop_mods_core")
	load_script(w, "coop_trust")
	load_script(w, "coop_mode")
	modes.install(w.coop_mode, set, set ~= "none" and {
		leads_here = function() return false end, decides_world = function() return false end,
		actor_is_player = function() return true end, is_player_mirror = function() return true end,
	} or nil)
	w.coop_test_mod = { values = {} }
	local state = load_script(w, "coop_mods_item_state")
	assert(state.add_rider({ key = KEY, module = "coop_test_mod", field = "values", copy = copy }))
	state.on_game_start()
	-- what the rider writes to the weapon's SE copy (the economy sends it) and how often the codec serializes
	local writes, sers = 0, 0
	local save = w.se_save_var
	w.se_save_var = function(id, name, var, value)
		if var == KEY then writes = writes + 1 end
		return save(id, name, var, value)
	end
	local ser = w.coop_mods_core.ser
	w.coop_mods_core.ser = function(...) sers = sers + 1 return ser(...) end
	local counts = {}
	function counts.take()
		local a, b = writes, sers
		writes, sers = 0, 0
		return a, b
	end
	return w, state, counts
end

local function record(w, id) return w.MDATA[KEY] and w.MDATA[KEY][id] end

for _, name in ipairs(modes.names()) do
	section("item state unchanged / " .. name)
	local w, state, counts = setup(name)
	add_item(w, 800, "wpn_test", 0)
	w.INV = { 800 }
	local values = w.coop_test_mod.values
	if name == "none" then
		w.ACTIVE = false
		values[800] = { a = 1 }
		tick(w, 250)
		local writes = counts.take()
		check(record(w, 800) == nil and writes == 0, "single player: nothing is kept or sent")
	else
		values[800] = { a = 1, nested = { x = 2, list = { 1, 2, 3 }, deep = { deeper = { "s" } } } }
		tick(w, 250)
		local writes = counts.take()
		local r = record(w, 800)
		check(writes == 1 and type(r) == "table" and r.instance == "wpn_test800" and r.state.nested.x == 2,
			"a new rider is written and sent once (" .. writes .. ")")
		check(r.state ~= values[800] and r.state.nested ~= values[800].nested,
			"the stored record is the rider's copy, not the mod's live table")

		for _ = 1, 5 do tick(w, 250) end
		local sers
		writes, sers = counts.take()
		check(writes == 0 and sers == 0 and record(w, 800) == r,
			string.format("an unchanged rider is neither written nor serialized in five frames (%d writes, %d sers)", writes, sers))

		-- The same content in another table (the copy rule builds a new one each frame) and another insertion order.
		values[800] = { nested = { deep = { deeper = { "s" } }, list = { 1, 2, 3 }, x = 2 }, a = 1 }
		tick(w, 250)
		writes, sers = counts.take()
		check(writes == 0 and sers == 0, string.format("the same content rebuilt is no change (%d writes, %d sers)", writes, sers))

		-- Changes inside the mod's live table, in place: each is written and sent once, then is unchanged again.
		local function changed(what, f, test)
			f(values[800])
			tick(w, 250)
			local n = counts.take()
			local now = record(w, 800)
			check(n == 1 and test(now.state), what .. " is written and sent once (" .. n .. ")")
			tick(w, 250) tick(w, 250)
			local again, s = counts.take()
			check(again == 0 and s == 0 and record(w, 800) == now,
				what .. ": the next frames send nothing (" .. again .. " writes, " .. s .. " sers)")
		end
		changed("a nested value changed in place", function(v) v.nested.x = 3 end,
			function(st) return st.nested.x == 3 end)
		changed("a nested list entry removed", function(v) v.nested.list[3] = nil end,
			function(st) return #st.nested.list == 2 and st.nested.list[3] == nil end)
		changed("a nested key added", function(v) v.nested.y = "new" end,
			function(st) return st.nested.y == "new" end)
		changed("a deeply nested value changed", function(v) v.nested.deep.deeper[1] = "t" end,
			function(st) return st.nested.deep.deeper[1] == "t" end)
		changed("a deeply nested table removed", function(v) v.nested.deep = nil end,
			function(st) return st.nested.deep == nil end)
		changed("a number turned into the same digits as a string", function(v) v.a = "1" end,
			function(st) return st.a == "1" end)
		changed("a nested table replaced by a scalar", function(v) v.nested = 5 end,
			function(st) return st.nested == 5 end)
		changed("a top-level key removed", function(v) v.nested = nil end,
			function(st) return st.nested == nil and st.a == "1" end)
		changed("a cleared rider (stamped clear)", function() values[800] = nil end,
			function(st) return st == 0 end)
		changed("a scalar rider", function() values[800] = 2 end, function(st) return st == 2 end)
		changed("a scalar rider of another value", function() values[800] = 3 end, function(st) return st == 3 end)

		-- A value the codec carries the same is no change: -0 is written as 0.
		values[800] = { z = 0 }
		tick(w, 250) counts.take()
		values[800].z = -0
		tick(w, 250)
		writes = counts.take()
		check(writes == 0, "a value the codec carries the same (0, -0) is no change (" .. writes .. ")")

		-- What the equality cannot prove plain is compared by the codec, as before: a function the codec drops.
		values[800] = { v = 1, f = function() end }
		tick(w, 250)
		writes = counts.take()
		check(writes == 1, "a rider with a function in it is written once (" .. writes .. ")")
		values[800].f = function() return 1 end
		tick(w, 250)
		writes, sers = counts.take()
		check(writes == 0 and sers > 0,
			string.format("a function the codec drops is compared by the codec: no change (%d writes, %d sers)", writes, sers))
		values[800].v = 2
		tick(w, 250)
		writes = counts.take()
		check(writes == 1 and record(w, 800).state.v == 2, "a change beside a function is written (" .. writes .. ")")

		-- A stored record with a field capture never writes is replaced by the plain record.
		values[800] = { a = 1 }
		tick(w, 250) counts.take()
		local plain = record(w, 800)
		w.MDATA[KEY][800] = { instance = plain.instance, state = { a = 1 }, extra = true }
		state.capture_rider(KEY, 800)
		writes = counts.take()
		r = record(w, 800)
		check(writes == 1 and r.extra == nil and r.state.a == 1, "a stored record with an extra field is written again plainly")
		-- The same state under another instance stamp is another record.
		w.MDATA[KEY][800] = { instance = "wpn_test800_old", state = { a = 1 } }
		state.capture_rider(KEY, 800)
		writes = counts.take()
		check(writes == 1 and record(w, 800).instance == "wpn_test800", "the same state under another stamp is written")

		-- Same-frame capture: a direct write followed by capture_rider is written at once, the next frame sends nothing.
		values[800].a = 9
		state.capture_rider(KEY, 800)
		writes = counts.take()
		check(writes == 1 and record(w, 800).state.a == 9, "a change captured in its own frame is written at once")
		tick(w, 250)
		writes = counts.take()
		check(writes == 0, "the frame after a same-frame capture sends nothing (" .. writes .. ")")

		-- The equality agrees with the codec on plain records built in the same order.
		local same = state._test.same_records
		local ser = w.coop_mods_core.ser
		local pairs_of = {
			{ { instance = "a", state = 1 }, { instance = "a", state = 1 } },
			{ { instance = "a", state = 1 }, { instance = "a", state = 2 } },
			{ { instance = "a", state = 1 }, { instance = "b", state = 1 } },
			{ { instance = "a", state = 1 }, { instance = "a", state = "1" } },
			{ { instance = "a", state = true }, { instance = "a", state = false } },
			{ { instance = "a", state = { 1, 2 } }, { instance = "a", state = { 1, 2, 3 } } },
			{ { instance = "a", state = { 1, 2, 3 } }, { instance = "a", state = { 1, 2 } } },
			{ { instance = "a", state = { x = { y = 1 } } }, { instance = "a", state = { x = { y = 1 } } } },
			{ { instance = "a", state = { x = { y = 1 } } }, { instance = "a", state = { x = { y = 2 } } } },
			{ { instance = "a", state = { x = { y = 1 } } }, { instance = "a", state = { x = { z = 1 } } } },
			{ { instance = "a", state = { x = {} } }, { instance = "a", state = { x = 0 } } },
			{ { instance = "a", state = 0.1 }, { instance = "a", state = 0.1 + 1e-17 } },
			{ { instance = "a", state = 1 / 0 }, { instance = "a", state = 1 / 0 } },
			{ { instance = "a", state = 0 }, { instance = "a", state = -0 } },
			{ { instance = "a", state = 0 / 0 }, { instance = "a", state = 0 / 0 } },
			{ { instance = "a", state = 1 }, { instance = "a", state = 1, extra = 2 } },
			{ { instance = "a", state = { f = print } }, { instance = "a", state = {} } },
			{ 7, 7 }, { 7, 8 }, { "x", { instance = "x" } },
		}
		for i, p in ipairs(pairs_of) do
			local codec = ser(p[1]) == ser(p[2])
			check(same(p[1], p[2]) == codec and same(p[2], p[1]) == codec,
				string.format("record pair %d: the equality agrees with the codec (%s)", i, tostring(codec)))
		end
		check(not w.HANDLER_ERRORS, "no handler errors")
	end
end
print(string.format("mods item state unchanged: %d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then error("mods item state unchanged FAILED") end
