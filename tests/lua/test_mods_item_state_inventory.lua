-- The real item-state walk uses one bulk inventory read, in inventory order, without caching an item's changing name.
-- The native boundary is modelled here; the engine glue is checked by tests/tools/test_inventory_item_names.py and
-- tests/tools/test_entity_name_generation.py.
dofile("tests/lua/support/harness_economy.lua")
local modes = dofile("tests/lua/support/modes.lua")
local KEY = "coop_test_inventory_rider"

-- counted: an engine with coop.name_generation, the engine's counts counted as calls across the boundary; else an engine
-- without the name generation, as the older contracts below were written for. The generation here is a number the test
-- moves where the engine would (counts.generation), read at the engine's constant cost.
local function setup(mode, counted)
	PLAYERS = { [0] = { nick = "host", proxy = 0 }, [1] = { nick = "owner", proxy = 501 } }
	POS, QUEUE, WORLDS, BRIDGES = { [0] = vec(0, 0, 0), [1] = vec(0, 0, 0) }, {}, {}, {}
	local w = make_world(1)
	local counts = { boundary = 0, visits = 0, bulk = 0, writes = 0, counters = 0, generation = 0 }
	local clock, released, serial = 0, {}, 0
	local in_snapshot = false
	w.coop.event_tick = function() return clock, clock end
	w.coop.released_after = function(id, t) return released[id] ~= nil and released[id] > t end
	w.coop.release_serial = function() return serial end
	w.coop.name_generation = nil
	if counted then
		-- The engine's counts are calls across the boundary too: counted per frame like every other one.
		w.coop.release_serial = function()
			counts.counters, counts.boundary = counts.counters + 1, counts.boundary + 1
			return serial
		end
		w.coop.name_generation = function()
			counts.counters, counts.boundary = counts.counters + 1, counts.boundary + 1
			return counts.generation
		end
	end
	load_script(w, "coop_economy_core")
	load_script(w, "coop_economy_mdata").on_game_start()
	load_script(w, "coop_mods_core")
	load_script(w, "coop_trust")
	load_script(w, "coop_mode")
	modes.install(w.coop_mode, mode, {
		leads_here = function() return false end, decides_world = function() return false end,
		actor_is_player = function() return true end, is_player_mirror = function() return true end,
	})
	w.inventory_rider = { values = {} }
	local state = load_script(w, "coop_mods_item_state")
	assert(state.add_rider({ key = KEY, module = "inventory_rider", field = "values", copy = rider_copy }))
	state.on_game_start()
	local iterate = w.db.actor.iterate_inventory
	w.db.actor.iterate_inventory = function(self, fn, x)
		counts.boundary = counts.boundary + 1
		return iterate(self, function(...)
			counts.visits = counts.visits + 1
			counts.boundary = counts.boundary + 1
			return fn(...)
		end, x)
	end
	do
		counts.live_names = 0
		w.coop.current_entity_name = function(id)
			counts.live_names = counts.live_names + 1
			counts.boundary = counts.boundary + 1
			in_snapshot = true
			local se = w.SE[id]
			local name = se and se:name()
			in_snapshot = false
			return name
		end
		w.coop.inventory_item_names = function(actor_id, ids, names)
			counts.bulk = counts.bulk + 1
			counts.boundary = counts.boundary + 1
			local n = 0
			in_snapshot = true
			for _, id in ipairs(w.INV) do
				n = n + 1
				ids[n] = id
				local se = w.SE[id]
				names[n] = se and se:name() or false
			end
			in_snapshot = false
			for i = #ids, n + 1, -1 do ids[i], names[i] = nil, nil end
			return true
		end
	end
	local alife = w.alife
	w.alife = function()
		counts.boundary = counts.boundary + 1
		local sim = alife()
		local object = sim.object
		sim.object = function(self, id)
			counts.boundary = counts.boundary + 1
			return object(self, id)
		end
		return sim
	end
	w.alife_object = function(id) return w.alife():object(id) end
	local save = w.se_save_var
	w.se_save_var = function(id, name, key, value)
		if key == KEY then counts.writes = counts.writes + 1 end
		return save(id, name, key, value)
	end
	local function add(id)
		local obj = add_item(w, id, "item_distinct_" .. id, 0)
		local id_of, se = obj.id, w.SE[id]
		local name_of = se.name
		obj.id = function(self)
			counts.boundary = counts.boundary + 1
			return id_of(self)
		end
		se.name = function(self)
			-- A bulk snapshot reads name_replace directly, with no script boundary per item.
			if not in_snapshot then counts.boundary = counts.boundary + 1 end
			return name_of(self)
		end
		w.INV[#w.INV + 1] = id
		return obj
	end
	local function release(id)
		clock = clock + 1
		released[id], serial = clock, serial + 1
	end
	local function frame()
		clock = clock + 1
		counts.boundary, counts.visits, counts.bulk, counts.live_names, counts.counters = 0, 0, 0, 0, 0
		tick(w, 250)
		return counts.boundary, counts.visits, counts.bulk, counts.counters
	end
	return w, state, counts, add, frame, release
end

local function record(w, id) return w.MDATA[KEY] and w.MDATA[KEY][id] end

local function profile_walk(w)
	local ffi = require("ffi")
	ffi.cdef("int __stdcall QueryPerformanceCounter(int64_t*); int __stdcall QueryPerformanceFrequency(int64_t*);")
	local counter = ffi.new("int64_t[1]")
	assert(ffi.C.QueryPerformanceFrequency(counter) ~= 0)
	local scale = 1e6 / tonumber(counter[0])
	local function now()
		ffi.C.QueryPerformanceCounter(counter)
		return tonumber(counter[0]) * scale
	end
	local rows, wrapped, visited = {}, {}, {}
	local targets = { update = true, capture_inventory = true, walk_item = true, walk_fresh = true,
		look = true, capture = true, instance = true, owns = true }
	local function timed(fn, name)
		if wrapped[fn] then return wrapped[fn] end
		local row = { n = 0, us = 0 }
		rows[name] = row
		local function result(...)
			local start = now()
			local value = fn(...)
			row.us, row.n = row.us + now() - start, row.n + 1
			return value
		end
		wrapped[fn] = result
		return result
	end
	local function walk(fn)
		if visited[fn] then return end
		visited[fn] = true
		for i = 1, 255 do
			local name, value = debug.getupvalue(fn, i)
			if not name then break end
			if type(value) == "function" and debug.getinfo(value, "S").source:find("coop_mods_item_state", 1, true) then
				walk(value)
				if targets[name] then debug.setupvalue(fn, i, timed(value, name)) end
			end
		end
	end
	for _, fn in ipairs(w.CB.actor_on_update) do walk(fn) end
	w.coop.inventory_item_names = timed(w.coop.inventory_item_names, "native_snapshot")
	jit.flush()
	return rows
end

for _, mode in ipairs(modes.names()) do
	if mode ~= "none" then
		section("inventory snapshot / " .. mode)
		for _, n in ipairs({ 30, 100, 300, 1000 }) do
			local w, state, counts, add, frame = setup(mode)
			for id = 1000, 999 + n do add(id) end
			for _ = 1, 3 do frame() end
			local boundary, visits, reads = frame()
			local t0 = os.clock()
			for _ = 1, 1000 do frame() end
			local us = (os.clock() - t0) * 1e6 / 1000
			print(string.format("inventory bench %s N=%d: %d boundaries, %d callbacks, %d snapshots; %.2f harness us/frame",
				mode, n, boundary, visits, reads, us))
			check(reads == 1 and visits == 0 and boundary == 1,
				"one native inventory snapshot, no per-item script calls for " .. n .. " distinct items")
			check(not w.HANDLER_ERRORS, "inventory frame has no handler errors")
		end
		-- An engine with the name generation: the same frame reads the engine's two counts besides its snapshot.
		for _, n in ipairs({ 30, 1000 }) do
			local w, _, _, add, frame = setup(mode, true)
			for id = 1000, 999 + n do add(id) end
			for _ = 1, 3 do frame() end
			local boundary, visits, reads, counters = frame()
			check(reads == 1 and visits == 0 and boundary - counters == 1 and counters <= 2, "one native inventory "
				.. "snapshot and at most two engine counts, no per-item script calls for " .. n .. " distinct items ("
				.. boundary .. " boundaries, " .. counters .. " counts)")
			check(not w.HANDLER_ERRORS, "inventory frame has no handler errors")
		end

		-- One active rider at the front used to send every following item back through two luabind calls.
		do
			local w, _, counts, add, frame = setup(mode)
			for id = 1000, 1399 do add(id) end
			w.inventory_rider.values[1000] = 1
			for _ = 1, 3 do frame() end
			local boundary = frame()
			check(boundary < 420 and counts.live_names >= 399, "one raw current-name read per item after a rider")
		end
		-- With the name generation, after the rider's code the names stay the snapshot's while no name by id changed: no
		-- name read per item, only the generation's count, an atomic read, once for each later item.
		do
			local w, _, counts, add, frame = setup(mode, true)
			for id = 1000, 1399 do add(id) end
			w.inventory_rider.values[1000] = 1
			for _ = 1, 3 do frame() end
			local boundary, _, _, counters = frame()
			-- the counts: two with the snapshot, one for each of the 399 items after the rider's
			check(boundary - counters < 20 and counts.live_names == 0 and counters == 401, "with the name generation, "
				.. "no name read per item after a rider while no name changed, one count each (" .. boundary
				.. " boundaries, " .. counters .. " counts)")
		end
		-- The rider's code renames a later item, or makes an entity appear at a later id, with no release: from then on
		-- the walk reads each name from the engine, one raw read per item.
		for _, how in ipairs({ "rename", "appear" }) do
			local w, state, counts, add, frame = setup(mode, true)
			for id = 1000, 1399 do add(id) end
			if how == "appear" then w.SE[1399] = nil end
			w.inventory_rider.values[1000] = 1
			for _ = 1, 3 do frame() end
			w.inventory_rider.other = { [1000] = 1 }
			local once = true
			assert(state.add_rider({ key = KEY .. "_other", module = "inventory_rider", field = "other", copy = function(v)
				if v == 1 and once then
					once = false
					if how == "rename" then w.SE[1300].name = function() return "renamed1300" end
					else add_entity(w, 1399, "item_appeared_", 0) end
					counts.generation = counts.generation + 1
				end
				return v == nil and 0 or v
			end }))
			local boundary, _, _, counters = frame()
			-- the counts: two with the snapshot, one at the next item's name, which finds the generation moved
			check(boundary < 420 and counts.live_names >= 399 and counts.live_names <= 400 and counters <= 4,
				"one raw current-name read per item after a rider's code: " .. how .. " (" .. counts.live_names
				.. " reads, " .. counters .. " counts)")
		end

		-- New, changed, cleared and newly acquired riders are captured in the action's frame.
		local w, state, counts, add, frame, release = setup(mode)
		local obj = add(800)
		local values = w.inventory_rider.values
		values[800] = { nested = { x = 1 } }
		frame()
		check(record(w, 800).state.nested.x == 1, "first sight captures a rider")
		values[800].nested.x = 2
		frame()
		check(record(w, 800).state.nested.x == 2, "in-place nested change is captured next frame")
		values[800] = nil
		frame()
		check(record(w, 800).state == 0, "a rider clear is captured")
		local obj2 = add(801)
		values[801] = 4
		fire(w, "actor_on_item_take", obj2)
		frame()
		check(record(w, 801).state == 4, "take callback and following frame preserve the new rider")

		-- A changed SE name and metadata stamp are read afresh, even with no release or inventory edit.
		w.SE[800].name = function() return "renamed800" end
		frame()
		check(values[800] == nil, "a changed native name retires the old live rider")
		values[800] = 5
		frame()
		check(record(w, 800).instance == "renamed800" and record(w, 800).state == 5,
			"the current entity name is used without a release")
		w.MDATA.se_object[800] = { _coop_instance = "newstamp800" }
		frame()
		values[800] = 6
		frame()
		check(record(w, 800).instance == "newstamp800" and record(w, 800).state == 6,
			"metadata stamp takes precedence over the native name")

		-- Same-frame remove/add and same-ID release/reuse do not rely on a frame-number revision.
		w.INV = { 801 }
		add(802)
		values[802] = 7
		frame()
		check(record(w, 802).state == 7, "same-frame inventory replacement is present immediately")
		release(802)
		w.INV = { 801 }
		add(802)
		frame()
		check(values[802] == nil and record(w, 802) == nil, "same-ID release/reuse drops its old rider")

		-- A burst keeps the inventory order and all records, then removal trims both output arrays.
		for id = 900, 999 do add(id) values[id] = id end
		local started = os.clock()
		local boundary, visits, reads = frame()
		print(string.format("inventory burst %s: 100 new riders, %.2f harness us, %d boundaries, %d callbacks, %d snapshots",
			mode, (os.clock() - started) * 1e6, boundary, visits, reads))
		local all = true
		for id = 900, 999 do if not record(w, id) or record(w, id).state ~= id then all = false end end
		check(all, "all 100 riders in a burst are captured in the same frame")
		w.INV = { 801 }
		frame()
		local writes = counts.writes
		values[999] = 3
		frame()
		check(counts.writes == writes, "a removed tail is not captured through a reused output array")
		values[801] = { changed_before_save = 1 }
		fire(w, "save_state")
		check(record(w, 801).state.changed_before_save == 1, "save captures changes before the next update")
		values[801] = nil
		fire(w, "load_state")
		check(values[801] and values[801].changed_before_save == 1, "load restores the saved rider")
		values[999] = 3
		w.INV = { 999, 801 }
		frame()
		check(record(w, 999).state == 3, "a returned task-transfer item is captured with its current rider")
		-- A rider's foreign code can change a later item while this same inventory pass is running.
		w.inventory_rider.other = {}
		assert(state.add_rider({ key = KEY .. "_other", module = "inventory_rider", field = "other", copy = function(v)
			if v == 1 then w.SE[801].name = function() return "renamed_during_walk801" end end
			return v == nil and 0 or v
		end }))
		w.INV = { 999, 801 }
		w.inventory_rider.other[999] = 1
		frame()
		check(values[801] == nil, "a rider's rename of the next item is visible within the same walk")
		modes.install(w.coop_mode, mode, { actor_is_player = function() return false end })
		local _, _, reads = frame()
		check(reads == 0, "server ghosts never read a player's inventory")
		check(not w.HANDLER_ERRORS, "all mutations have no handler errors")
	end
end
if os.getenv("COOP_INVENTORY_TIMING") == "1" then
	for _, mode in ipairs(modes.names()) do
		if mode ~= "none" then
			for _, riders in ipairs({ 0, 10, 1000 }) do
				local w, state, counts, add, frame = setup(mode)
				for id = 1000, 1999 do add(id) end
				for id = 1000, 999 + riders do w.inventory_rider.values[id] = { nested = { x = id } } end
				for _ = 1, 3 do frame() end
				local rows = profile_walk(w)
				for _ = 1, 30 do frame() end
				for _, row in pairs(rows) do row.us, row.n = 0, 0 end
				for _ = 1, 300 do frame() end
				for _, label in ipairs({ "update", "capture_inventory", "native_snapshot", "walk_item", "walk_fresh", "look", "capture", "instance", "owns" }) do
					local row = rows[label]
					if row and row.n > 0 then
						print(string.format("inventory profile %s N=1000 riders=%d %s: %.2f inclusive harness us/frame, %.1f calls/frame",
							mode, riders, label, row.us / 300, row.n / 300))
					end
				end
			end
		end
	end
end

print(string.format("mods item state inventory: %d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then error("mods item state inventory FAILED") end