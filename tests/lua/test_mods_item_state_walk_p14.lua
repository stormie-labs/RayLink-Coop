-- coop_mods_item_state: the walk of the player's inventory every frame. It reads the names of the inventory once, in one
-- native snapshot; after a rider's code ran, a name is read from the engine again only when coop.name_generation, read
-- where the name is used, moved since the snapshot (a rename, an entity gone from an id or one that appeared there, with or without a release). What a
-- move carries, a save keeps, a drop leaves and a clone gets is the same as when every name after a rider's code was read
-- from the engine. Only a player's own machine walks: the co-op host that plays and a client; the world server and a map
-- server never read an inventory. A Core script: runs under every answer set.
dofile("tests/lua/support/harness_economy.lua")
local modes = dofile("tests/lua/support/modes.lua")
local KEY = "coop_test_walk_rider"
local N = 1000

-- A player's machine of the co-op client and of the server mode's client: its actor is a player, it neither leads the
-- map nor decides the world.
local CLIENT = {
	leads_here = function() return false end, decides_world = function() return false end,
	actor_is_player = function() return true end, is_player_mirror = function() return true end,
}

-- The answer sets a test of `mode` runs: the process of that set as it is, and a player's client in that mode.
local function answer_sets(mode)
	return { { label = mode .. " as it is", overrides = nil }, { label = mode .. " player client", overrides = CLIENT } }
end

-- The engine part as coop_script.cpp runs it: coop.released_after answers from the releases noted, coop.release_serial
-- counts them; coop.name_generation is the harness's (t.generation, replaceable). counts.names:
-- coop.current_entity_name; counts.snapshots: coop.inventory_item_names; counts.counters: coop.release_serial and
-- coop.name_generation; t.reports: the errors coop_mods_core.report took (an error inside a guarded handler never reaches
-- HANDLER_ERRORS).
local function setup(mode, overrides)
	PLAYERS = { [0] = { nick = "host", proxy = 0 }, [1] = { nick = "owner", proxy = 501 } }
	POS, QUEUE, WORLDS, BRIDGES = { [0] = vec(0, 0, 0), [1] = vec(0, 0, 0) }, {}, {}, {}
	local w = make_world(1)
	local counts = { snapshots = 0, names = 0, counters = 0 }
	local clock, released, serial = 0, {}, 0
	local t = { w = w, counts = counts, generation = w.coop.name_generation, reports = {} }
	w.coop.event_tick = function() return clock, clock end
	w.coop.released_after = function(id, t) return released[id] ~= nil and released[id] > t end
	w.coop.release_serial = function()
		counts.counters = counts.counters + 1
		return serial
	end
	w.coop.name_generation = function()
		counts.counters = counts.counters + 1
		return t.generation()
	end
	local snapshot, live_name = w.coop.inventory_item_names, w.coop.current_entity_name
	w.coop.inventory_item_names = function(...)
		counts.snapshots = counts.snapshots + 1
		return snapshot(...)
	end
	w.coop.current_entity_name = function(id)
		counts.names = counts.names + 1
		return live_name(id)
	end
	load_script(w, "coop_economy_core")
	load_script(w, "coop_economy_mdata").on_game_start()
	load_script(w, "coop_mods_core")
	load_script(w, "coop_trust")
	load_script(w, "coop_mode")
	modes.install(w.coop_mode, mode, overrides)
	w.walk_rider = { values = {} }
	local state = load_script(w, "coop_mods_item_state")
	assert(state.add_rider({ key = KEY, module = "walk_rider", field = "values", copy = rider_copy }))
	state.on_game_start()
	if mode == "none" then w.ACTIVE = false end
	t.state, t.values = state, w.walk_rider.values
	local report = w.coop_mods_core.report
	w.coop_mods_core.report = function(tag, what, e)
		t.reports[#t.reports + 1] = tostring(what) .. ": " .. tostring(e)
		return report(tag, what, e)
	end
	function t.add(id, name)
		add_item(w, id, "wpn_walk", 0)
		if name then t.rename(id, name) end
		w.INV[#w.INV + 1] = id
	end
	function t.fill(first, n) for id = first, first + n - 1 do t.add(id) end end
	-- A rider's code changes the name at the id: renames the entity with no release, reissues it, or makes one appear
	-- where none was (the test removed it before).
	function t.change(how, id, name)
		if how == "rename" then t.rename(id, name)
		elseif how == "reissue" then t.reissue(id, name)
		else add_item(w, id, name, 0) end
	end
	-- The item leaves the actor (a drop): out of his inventory and of his character's entity.
	function t.leave(id)
		for i = #w.INV, 1, -1 do if w.INV[i] == id then table.remove(w.INV, i) end end
		w.SE[id].parent_id = 65535
	end
	function t.rename(id, name) w.SE[id].name = function() return name end end
	function t.release(id)
		clock = clock + 1
		released[id], serial = clock, serial + 1
	end
	-- The entity at the id is released and a new one, under a new name, takes the id.
	function t.reissue(id, name)
		t.release(id)
		t.rename(id, name)
	end
	function t.frame()
		clock = clock + 1
		counts.snapshots, counts.names, counts.counters = 0, 0, 0
		tick(w, 250)
	end
	function t.record(id) return w.MDATA[KEY] and w.MDATA[KEY][id] end
	function t.state_of(id) return t.record(id) and t.record(id).state end
	function t.clean() return not w.HANDLER_ERRORS and #t.reports == 0 end
	return t
end

-- What a client's move of the item carries of the test rider: its state, nil when nothing.
local function carried_state(t, id)
	local text = t.state.carry(id)
	local d = text and t.w.coop_main.decode(text)
	for i = 1, d and d.n or 0 do
		if d["k" .. i] == KEY then return t.w.coop_economy_core.unpack(d["d" .. i]).state end
	end
	return nil
end

-- The item leaves the player: the co-op host that plays keeps its rider at the drop; a client's move carries it first.
-- -> the state the process that applies the move ends with.
local function drop(t, id, mode, overrides)
	if modes.set(mode, overrides).leads_here() then
		t.leave(id)
		fire(t.w, "actor_on_item_drop", t.w.OBJ[id])
		return t.state_of(id)
	end
	local got = carried_state(t, id)
	t.leave(id)
	fire(t.w, "actor_on_item_drop", t.w.OBJ[id])
	return got
end

local tail = 10000 + N - 1

for _, mode in ipairs(modes.names()) do
	for _, run in ipairs(answer_sets(mode)) do
		section("inventory walk / " .. run.label)
		local set = run.overrides
		local plays = mode ~= "none" and modes.set(mode, set).actor_is_player()
		if not plays then
			-- The world server and a map server (and no session): no inventory read and no rider work, however full.
			local t = setup(mode, set)
			t.fill(10000, N)
			for id = 10000, tail, 7 do t.values[id] = id end
			local snapshots = 0
			for _ = 1, 30 do
				t.frame()
				snapshots = snapshots + t.counts.snapshots
			end
			-- No session: the actor is a player (the native snapshot would answer), and still the walk does not run.
			local why = mode == "none" and "no session, though its actor is a player," or "a process whose actor is no player"
			check(mode ~= "none" or modes.set(mode, set).actor_is_player(), "no session: the actor is a player")
			check(snapshots == 0 and (t.w.MDATA[KEY] == nil or next(t.w.MDATA[KEY]) == nil),
				why .. " never reads an inventory and keeps no rider of it")
			check(t.clean(), "no handler errors")
		else
			-- The names: one snapshot a frame, and no name read from the engine while the name generation stands. Its
			-- count is read twice a frame; after a rider's code, once more for each later item whose name comes from the
			-- snapshot, whatever the tables are (plain, with an empty metatable, with an __index). The counts of calls are
			-- taken with a generation that stands, read at the engine's constant cost.
			for _, kind in ipairs({ "plain", "empty", "__index" }) do
				for _, front in ipairs({ false, true }) do
					local c = setup(mode, set)
					c.generation = function() return 0 end
					c.fill(10000, N)
					if front then c.values[10000] = 1 end
					for _ = 1, 3 do c.frame() end
					if kind ~= "plain" then
						local meta = kind == "empty" and {} or { __index = function() return nil end }
						setmetatable(c.values, meta)
						setmetatable(c.w.MDATA.se_object, meta)
					end
					c.frame()
					local counts = front and N + 1 or 2
					check(c.counts.snapshots == 1 and c.counts.names == 0 and c.counts.counters == counts,
						string.format("%s tables, %s rider at the front: one snapshot, no name read per item (%d), the "
						.. "counts read %d times (%d)", kind, front and "a" or "no", c.counts.names, c.counts.counters, counts))
					check(c.clean(), "no handler errors")
				end
			end

			for _, how in ipairs({ "rename", "appear", "reissue", "moved alone" }) do
				local g = setup(mode, set)
				g.fill(10000, N)
				local at = 10000 + N - 3
				if how == "appear" then g.w.SE[at] = nil end
				g.values[10000] = 1
				for _ = 1, 3 do g.frame() end
				-- the generation as the engine keeps it, moved here by the change itself, at a constant cost a read
				local armed, moved = true, 0
				g.generation = function() return moved end
				g.w.walk_rider.other = { [10000] = 1 }
				assert(g.state.add_rider({ key = KEY .. "_other", module = "walk_rider", field = "other", copy = function(v)
					if armed and v == 1 then
						armed = false
						-- the engine moves the generation at every registry add and remove and every set_name_replace,
						-- also when no name in the inventory changed
						if how ~= "moved alone" then g.change(how, at, "changed") end
						moved = 1
					end
					return v == nil and 0 or v
				end }))
				g.frame()
				check(g.counts.names >= N - 1 and g.counts.names <= N and g.counts.counters <= 4, string.format("a rider's "
					.. "code: %s: every later name is read from the engine (%d), the counts read %d times", how,
					g.counts.names, g.counts.counters))
				check(g.clean(), "no handler errors")
			end

			-- A rider's code changes the name at the next item's id while the frame walks: renames it with no release,
			-- reissues it, or makes an entity appear where none was. The walk drops the old item's state in that frame, and
			-- a move, a save or a drop right after keeps nothing of it.
			for _, how in ipairs({ "rename", "reissue", "appear" }) do
				for _, after in ipairs({ "carry", "save_state", "drop" }) do
					local q = setup(mode, set)
					q.add(801)
					q.values[801] = 2
					for _ = 1, 3 do q.frame() end
					q.add(999)
					q.w.INV = { 999, 801 }
					if how == "appear" then q.w.SE[801] = nil end
					local armed = true
					q.w.walk_rider.other = { [999] = 1 }
					assert(q.state.add_rider({ key = KEY .. "_other", module = "walk_rider", field = "other", copy = function(v)
						if armed and v == 1 then
							armed = false
							q.change(how, 801, "renamed")
						end
						return v == nil and 0 or v
					end }))
					local now
					if after == "save_state" then
						fire(q.w, "save_state")
						now = q.state_of(801)
					elseif after == "carry" then
						q.frame()
						now = carried_state(q, 801)
					else
						q.frame()
						now = drop(q, 801, mode, set)
					end
					local r = q.record(801)
					local new = q.w.SE[801] and q.w.SE[801]:name()
					check(q.values[801] == nil and now == nil and not (r and r.instance == new), string.format("%s by a "
						.. "rider's code is seen in the same frame, then %s keeps nothing of the old item (%s, %s)", how,
						after, tostring(q.values[801]), tostring(now)))
					check(q.clean(), "no handler errors")
				end
			end

			-- Code runs from an __index of what the walk reads for item 998: the rider's table, the storage's SE copies,
			-- 998's SE copy (a table, or a userdata), the rider's records (the look's read of 998, or the second one); or
			-- for 801 itself: its own SE copy, read for its instance before its name. It renames item 801 (no release) or
			-- makes its missing entity appear, and returns nil; directly, or through pcall, a
			-- coroutine and a __call. The storage is there from the start, or the walk's first read of it finds none and a
			-- later one does, or none until a mod table's __index serves the rider's table. What a move, a drop or a save
			-- then keeps of 801's old state is what the walk that read every name live after the first rider's code kept:
			-- nothing when an earlier item's rider had run code in that pass (with an item between them, and with an engine
			-- without the name generation too), the old state when none had. The metatable is there from the start, or a
			-- protected one is set by an earlier rider's code.
			-- a userdata standing for an SE copy: its reads run `index`, then answer from `back`; its writes go to `back`
			local function proxy(index, back)
				local u = newproxy(true)
				local meta = getmetatable(u)
				meta.__index = function(self, k)
					index(self, k)
					return back and back[k]
				end
				meta.__newindex = function(_, k, v)
					back = back or {}
					back[k] = v
				end
				return u
			end
			local sources = {
				{ label = "the rider's table", at = 998, table = function(q) return q.values end },
				{ label = "the SE copies", at = 998, table = function(q) return q.w.MDATA.se_object end },
				{ label = "998's SE copy", at = "_coop_instance", table = function(q)
					q.w.MDATA.se_object[998] = q.w.MDATA.se_object[998] or {}
					return q.w.MDATA.se_object[998]
				end },
				{ label = "998's SE copy, a userdata", at = "_coop_instance", userdata = 998 },
				{ label = "801's own SE copy", at = "_coop_instance", table = function(q)
					q.w.MDATA.se_object[801] = q.w.MDATA.se_object[801] or {}
					return q.w.MDATA.se_object[801]
				end },
				{ label = "801's own SE copy, a userdata", at = "_coop_instance", userdata = 801 },
				{ label = "the rider's records", at = 998, table = function(q) return q.w.MDATA[KEY] end },
				{ label = "the rider's records, second read", at = 998, read = 2, table = function(q) return q.w.MDATA[KEY] end },
			}
			local groups = {
				{ label = "an earlier item's rider ran code", first = true, kept = nil },
				{ label = "an earlier item's rider ran code, a chain", first = true, chain = true, kept = nil },
				{ label = "an earlier item's rider ran code, an item between", first = true, between = true, kept = nil },
				{ label = "an earlier item's rider ran code, no name generation", first = true, uncounted = true, kept = nil },
				{ label = "no earlier rider ran code", first = false, kept = 2 },
				{ label = "a protected metatable set during the pass", first = true, late = true, kept = nil },
			}
			local function case(source, group, storage, how, after)
				local q = setup(mode, set)
				if group.first then q.add(999) end
				if group.between then q.add(997) end
				q.add(998)
				q.add(801)
				if group.first then q.values[999] = 1 end
				q.values[801] = 2
				for _ = 1, 3 do q.frame() end
				if how == "appear" then q.w.SE[801] = nil end
				if group.uncounted then q.w.coop.name_generation = nil end
				local armed, reads = true, 0
				local function change()
					armed = false
					q.change(how, 801, "renamed")
				end
				local call = setmetatable({}, { __call = change })
				local function index(_, k)
					if not armed or k ~= source.at then return nil end
					reads = reads + 1
					if reads < (source.read or 1) then return nil end
					if group.chain then pcall(coroutine.wrap(function() call() end)) else change() end
					return nil
				end
				if source.userdata then
					local se_object = q.w.MDATA.se_object
					se_object[source.userdata] = proxy(index, se_object[source.userdata])
				else
					local tbl, meta = source.table(q), { __index = index }
					if group.late then
						meta.__metatable = false
						q.w.walk_rider.other = { [999] = 1 }
						assert(q.state.add_rider({ key = KEY .. "_other", module = "walk_rider", field = "other",
							copy = function(v)
								if v == 1 and getmetatable(tbl) == nil then setmetatable(tbl, meta) end
								return v == nil and 0 or v
							end }))
					else
						setmetatable(tbl, meta)
					end
				end
				if storage ~= "there" then
					-- this script finds no storage until its walk read the release count (late), or a mod table's
					-- __index served the rider's table (by live())
					local manager, hidden = q.w.alife_storage_manager, true
					local get_state = manager.get_state
					manager.get_state = function()
						if hidden and debug.getinfo(2, "S").source == "@coop_mods_item_state.script" then return nil end
						return get_state()
					end
					if storage == "late" then
						local serial = q.w.coop.release_serial
						q.w.coop.release_serial = function()
							hidden = false
							return serial()
						end
					else
						local rider = q.w.walk_rider
						q.w.walk_rider = setmetatable({ other = rider.other }, { __index = function(_, k)
							if k == "values" then hidden = false end
							return rider[k]
						end })
					end
				end
				local got
				if after == "save_state" then
					fire(q.w, "save_state")
					got = q.state_of(801)
				elseif after == "carry" then
					q.frame()
					got = carried_state(q, 801)
				else
					q.frame()
					got = drop(q, 801, mode, set)
				end
				-- A storage this script finds only during the frame is new to it: the walk restores 998 from it first, a
				-- rider's restore that ran before 801, so a move or a drop keeps nothing even with no earlier rider.
				local kept = group.kept
				if storage ~= "there" and after ~= "save_state" then kept = nil end
				check(not armed and got == kept and q.clean(), string.format("%s, %s, the storage %s: %s from an "
					.. "__index, then %s: 801 keeps %s, as the walk that read names live (%s)", source.label, group.label,
					storage, how, after, tostring(kept), tostring(got)))
			end
			for _, source in ipairs(sources) do
				for _, group in ipairs(groups) do
					if not (source.userdata and group.late) then
						for _, how in ipairs({ "rename", "appear" }) do
							for _, after in ipairs({ "carry", "drop", "save_state" }) do
								case(source, group, "there", how, after)
							end
						end
					end
				end
			end
			-- the storage the walk did not find at its start
			for _, label in ipairs({ "the SE copies", "998's SE copy", "998's SE copy, a userdata", "the rider's records" }) do
				local source
				for _, s in ipairs(sources) do if s.label == label then source = s end end
				for _, g in ipairs({ 1, 3, 5 }) do
					for _, storage in ipairs({ "late", "by live()" }) do
						for _, how in ipairs({ "rename", "appear" }) do
							for _, after in ipairs({ "carry", "drop", "save_state" }) do
								case(source, groups[g], storage, how, after)
							end
						end
					end
				end
			end

			-- Two watched items, the earlier one's rider code renames the later one; the next write of the later item is
			-- what its move carries: one watched late by an adapter's capture, one dropped and taken again.
			for _, case in ipairs({ "late watch", "taken again", "late watch, no release", "taken again, no release" }) do
				local how = case:find("no release", 1, true) and "rename" or "reissue"
				local q = setup(mode, set)
				q.fill(10000, N)
				local a, b = 10000 + N / 2, 10000 + N - 100
				local taken = case:find("taken again", 1, true) ~= nil
				if taken then a, b = b, a end
				q.values[b] = 2
				if taken then q.values[a] = 1 end
				for _ = 1, 9 do q.frame() end
				local armed = false
				q.w.walk_rider.other = {}
				assert(q.state.add_rider({ key = KEY .. "_other", module = "walk_rider", field = "other", copy = function(v)
					if armed and v == 1 then
						armed = false
						q.change(how, b, "new_b")
					end
					return v == nil and 0 or v
				end }))
				q.w.walk_rider.other[a] = 1
				if not taken then
					q.state.observe(a)
					q.state.capture_rider(KEY .. "_other", a)
				else
					q.leave(b)
					fire(q.w, "actor_on_item_drop", q.w.OBJ[b])
					q.w.SE[b].parent_id = 0
					q.w.INV[#q.w.INV + 1] = b
					fire(q.w, "actor_on_item_take", q.w.OBJ[b])
				end
				armed = true
				q.frame()
				local live = q.values[b]
				q.values[b] = 4
				local got = carried_state(q, b)
				check(live == nil and got == 4, string.format("%s: the renamed item's old state goes in the rename's frame "
					.. "and its next write is carried (%s, %s)", case, tostring(live), tostring(got)))
				check(q.clean(), "no handler errors")
			end

			-- A rider's code unregisters another item while the frame walks: the walk goes on, the last item's change is
			-- kept, by the frame and by a save.
			for _, by in ipairs({ "a frame", "a save" }) do
				local u = setup(mode, set)
				u.fill(10000, N)
				local armed = false
				u.w.walk_rider.other = { [10000] = 1 }
				assert(u.state.add_rider({ key = KEY .. "_other", module = "walk_rider", field = "other", copy = function(v)
					if armed and v == 1 then
						armed = false
						fire(u.w, "server_entity_on_unregister", u.w.SE[10050])
						u.leave(10050)
					end
					return v == nil and 0 or v
				end }))
				u.values[10050], u.values[tail] = 2, 1
				u.frame()
				armed = true
				u.values[tail] = 4
				if by == "a frame" then u.frame() else fire(u.w, "save_state") end
				check(u.state_of(tail) == 4 and u.clean(), "an unregister inside a rider's code: the last item's change is "
					.. "kept by " .. by .. " (" .. tostring(u.state_of(tail)) .. "; " .. table.concat(u.reports, "; ") .. ")")
			end

			-- An item unregistered after the load's frame and later: the walk never holds it again, and another item that
			-- takes its id gets nothing of it.
			for _, frames in ipairs({ 1, 10 }) do
				local u = setup(mode, set)
				u.fill(10000, N)
				u.values[tail] = 3
				for _ = 1, frames do u.frame() end
				fire(u.w, "server_entity_on_unregister", u.w.SE[tail])
				u.release(tail)
				u.leave(tail)
				u.w.SE[tail], u.w.OBJ[tail] = nil, nil
				u.values[tail] = nil
				for _ = 1, 30 do u.frame() end
				local held = u.values[tail] == nil and u.record(tail) == nil
				add_item(u.w, tail, "wpn_other", 0)
				u.w.INV[#u.w.INV + 1] = tail
				u.frame()
				check(held and u.values[tail] == nil and carried_state(u, tail) == nil and u.clean(), "an item "
					.. "unregistered after " .. frames .. " frames is never held again; another item under its id gets nothing")
			end

			-- A dropped item, renamed, then written: the walk no longer touches it, the write stays.
			for _, held in ipairs({ true, false }) do
				local d = setup(mode, set)
				d.fill(10000, N)
				if held then d.values[tail] = 2 end
				for _ = 1, 3 do d.frame() end
				d.leave(tail)
				fire(d.w, "actor_on_item_drop", d.w.OBJ[tail])
				d.rename(tail, "out")
				d.values[tail] = 4
				for _ = 1, 3 do d.frame() end
				check(d.values[tail] == 4 and d.clean(), string.format("a dropped item %s a rider, renamed and written: the "
					.. "walk leaves the write (%s)", held and "with" or "without", tostring(d.values[tail])))
			end

			-- The rider is only in the item's SE copy: a move carries it; when the id was released and reused by a
			-- same-name item whose unregister never ran here, a frame later or at its net spawn nothing of the old one goes.
			local se_only = setup(mode, set)
			se_only.fill(10000, N)
			se_only.w.MDATA.se_object[tail] = { name = "wpn_walk" .. tail, [KEY] = { instance = "wpn_walk" .. tail, state = 3 } }
			fire(se_only.w, "load_state")
			se_only.frame()
			check(carried_state(se_only, tail) == 3, "a move carries the rider saved only in the item's SE copy")
			for _, way in ipairs({ "a frame", "net spawn" }) do
				local z = setup(mode, set)
				z.fill(10000, N)
				z.w.MDATA.se_object[tail] = { name = "wpn_walk" .. tail, [KEY] = { instance = "wpn_walk" .. tail, state = 3 } }
				fire(z.w, "load_state")
				z.frame()
				z.release(tail)
				add_item(z.w, tail, "wpn_walk", 0)
				if way == "net spawn" then fire(z.w, "game_object_on_net_spawn", z.w.OBJ[tail]) else z.frame() end
				local got = carried_state(z, tail)
				check(got == nil and z.values[tail] == nil and z.clean(), "a reused id of an item saved only in its SE copy "
					.. "carries nothing of the released item after " .. way .. " (" .. tostring(got) .. ")")
			end

			-- A direct write over the rider restored from the SE copy, a frame, then a move, a save or a drop: the write is
			-- what is kept.
			for _, route in ipairs({ "carry", "save_state", "drop" }) do
				local d = setup(mode, set)
				d.fill(10000, N)
				d.w.MDATA.se_object[tail] = { name = "wpn_walk" .. tail, [KEY] = { instance = "wpn_walk" .. tail, state = 3 } }
				fire(d.w, "load_state")
				d.frame()
				d.values[tail] = 2
				d.frame()
				local got
				if route == "carry" then
					got = carried_state(d, tail)
				elseif route == "save_state" then
					fire(d.w, "save_state")
					got = d.state_of(tail)
				else
					got = drop(d, tail, mode, set)
				end
				check(got == 2 and d.clean(), "a direct write over the saved rider is what " .. route .. " keeps ("
					.. tostring(got) .. ")")
			end

			-- A first write of an item that had no rider, moved right after it: after its id was reused, after a rename,
			-- before the load's first frame (its SE copy has an older state), after an early save.
			for _, case in ipairs({ "reused id", "renamed", "before the load's frame", "after an early save" }) do
				local f = setup(mode, set)
				f.fill(10000, N)
				if case == "before the load's frame" then
					f.w.MDATA.se_object[tail] = { name = "wpn_walk" .. tail, [KEY] = { instance = "wpn_walk" .. tail, state = 3 } }
				end
				fire(f.w, "load_state")
				if case == "after an early save" then fire(f.w, "save_state") end
				if case ~= "before the load's frame" then f.frame() end
				if case == "reused id" then
					f.release(tail)
					add_item(f.w, tail, "wpn_walk", 0)
					f.frame()
				elseif case == "renamed" then
					f.rename(tail, "wpn_walk_renamed" .. tail)
					f.frame()
				end
				f.values[tail] = 4
				local got = carried_state(f, tail)
				check(got == 4 and f.clean(), "a first write " .. case .. " is what a move carries (" .. tostring(got) .. ")")
			end
		end
	end
end

-- HOT-1, the Lua part: what update() costs a frame in this harness, the snapshot apart (it is Lua here, native in the
-- game), with the name generation at the engine's constant cost (the harness's own walks every entity; it checks what
-- the walk does, not what it costs). COOP_WALK_TIMING=1 prints it.
local timed_here = false
for _, mode in ipairs(modes.names()) do if mode == "hostplay" then timed_here = true end end
if os.getenv("COOP_WALK_TIMING") == "1" and timed_here then
	local ffi = require("ffi")
	pcall(ffi.cdef, "int __stdcall QueryPerformanceCounter(int64_t*); int __stdcall QueryPerformanceFrequency(int64_t*);")
	local counter = ffi.new("int64_t[1]")
	ffi.C.QueryPerformanceFrequency(counter)
	local scale = 1e6 / tonumber(counter[0])
	local function now()
		ffi.C.QueryPerformanceCounter(counter)
		return tonumber(counter[0]) * scale
	end
	for _, n in ipairs({ 1000, 3000 }) do
		for _, riders in ipairs({ 0, 30 }) do
			local t = setup("hostplay", CLIENT)
			t.generation = function() return 0 end
			t.fill(10000, n)
			for id = 10000, 10000 + riders - 1 do t.values[id] = { nested = { x = id } } end
			local snapshot, snap = t.w.coop.inventory_item_names, 0
			t.w.coop.inventory_item_names = function(...)
				local a = now()
				local ok = snapshot(...)
				snap = snap + now() - a
				return ok
			end
			for _ = 1, 100 do t.frame() end
			collectgarbage("collect")
			local walk, frames = {}, 600
			for i = 1, frames do
				snap = 0
				local a = now()
				tick(t.w, 16)
				walk[i] = now() - a - snap
			end
			local sorted, sum = {}, 0
			for i, x in ipairs(walk) do sorted[i], sum = x, sum + x end
			table.sort(sorted)
			print(string.format("walk timing N=%d riders=%d: update without the snapshot %.1f us avg, %.1f p95, %.1f worst",
				n, riders, sum / frames, sorted[math.ceil(frames * 0.95)], sorted[frames]))
		end
	end
end

print(string.format("mods item state walk p14: %d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then error("mods item state walk p14 FAILED") end
