-- coop_mods_item_state asks the engine only what can change, and every result stays the same.
-- The per-frame walk reads ids and current server names in one native inventory snapshot, and asks
-- coop.released_after about a walked item only when the engine's count of noted releases
-- (coop.release_serial) moved since a walk proved the item's instance tick not released: with the count still, the
-- engine's answer cannot have changed. An engine without the count is asked for every item, as before.
-- An object that comes online and is not an inventory item, of which this script holds nothing (no rider record, no
-- saved rider, nothing pending or seen), costs no ALife lookup, no rider restore and no adapter redraw, only the
-- bookkeeping of its id's tick: the riders are an item's state. Items, and anything this script holds a rider of, take the
-- whole path as before. A Core script: runs under every answer set. The "bench" lines print the engine calls of a frame
-- for N carried items, and what NPCs coming online cost under G.A.M.M.A.'s two riders (3DSS camo, which redraws, and the
-- Unjam Reload jam).
dofile("tests/lua/support/harness_economy.lua")
local modes = dofile("tests/lua/support/modes.lua")
dofile("tests/lua/support/script_sets.lua")
local KEY, DRAWN = "coop_test_rider", "coop_test_drawn"

-- a G.A.M.M.A. mod's script as that build runs it
local function corpus(w, name)
	local path = build_script("gamma", name)
	local f = assert(io.open(path, "r"), path)
	local src = f:read("*a") f:close()
	local module = setmetatable({}, { __index = w })
	w[name] = module
	local chunk = assert(loadstring(src, "@corpus/" .. name .. ".script"))
	setfenv(chunk, module) chunk()
	return module
end

-- The riders' copy rule: a shallow copy of a table state, a number or string as it is, nil a clear.
local function copy(v)
	if v == nil then return 0 end
	if type(v) ~= "table" then return v end
	local out = {}
	for k, x in pairs(v) do out[k] = x end
	return out
end

-- What the engine answers, every call counted: every coop.* function; the rider ticks as coop_script.cpp keeps them (one
-- counter numbers the inbox's arrivals and the releases, coop.release_serial counts the noted releases); the ALife
-- simulator as luabind gives it (alife() a new simulator object per call, :object(id) the entity, an entity's :name()
-- its name_replace); _g.script's alife_object as it is; level.object_by_id; the game objects' methods (item(), npc()).
local function engine(w, with_serial)
	local e = { now = 0, released = {}, serial = 0, calls = {} }
	w.ENGINE = e
	local function count(name) e.calls[name] = (e.calls[name] or 0) + 1 end
	e.count = count
	for name, f in pairs(w.coop) do
		if type(f) == "function" then w.coop[name] = function(...) count("coop." .. name) return f(...) end end
	end
	w.coop.event_tick = function() count("coop.event_tick") return e.now, e.now end
	w.coop.released_after = function(id, tick)
		count("coop.released_after")
		local last = type(id) == "number" and type(tick) == "number" and e.released[id]
		return last ~= nil and last ~= false and last > tick
	end
	w.coop.release_serial = with_serial and function() count("coop.release_serial") return e.serial end or nil
	-- The engine's name generation (counted above) reads no entity per call: the harness's model of it reads the names
	-- natively.
	local generation = w.coop.name_generation
	w.coop.name_generation = with_serial and function()
		e.in_snapshot = true
		local n = generation()
		e.in_snapshot = false
		return n
	end or nil
	w.coop.inventory_item_names = function(actor_id, ids, names)
		count("coop.inventory_item_names")
		e.in_snapshot = true
		for i, id in ipairs(w.INV) do
			ids[i] = id
			local se = w.SE[id]
			names[i] = se and se:name() or false
		end
		e.in_snapshot = false
		for i = #ids, #w.INV + 1, -1 do ids[i], names[i] = nil, nil end
		return true
	end
	local base = w.alife
	w.alife = function()
		count("alife")
		local sim = base()
		local object = sim.object
		sim.object = function(self, id) count("sim:object") return object(self, id) end
		return sim
	end
	w.alife_object = function(id)
		if id == nil or id >= 65535 then return end
		return w.alife():object(id)
	end
	local by_id = w.level.object_by_id
	w.level.object_by_id = function(id) count("level.object_by_id") return by_id(id) end
	return e
end

-- The engine releases the entity under `id` here (host_on_entity_released -> note_released): its tick, one more noted
-- release. frozen: an engine whose count would not move (a control, never the engine's behaviour).
local function release(w, id, frozen)
	local e = w.ENGINE
	e.now = e.now + 1
	e.released[id] = e.now
	if not frozen then e.serial = e.serial + 1 end
end

local function counted_entity(w, id)
	local e, se = w.ENGINE, w.SE[id]
	local name = se.name
	se.name = function(self) if not e.in_snapshot then e.count("se:name") end return name(self) end
end

-- A carried item: its entity, its game object (an inventory item) in the actor's inventory.
local function item(w, id, stamp)
	local o = add_item(w, id, "wpn_test", 0)
	counted_entity(w, id)
	local e = w.ENGINE
	local id_of, name_of = o.id, o.name
	o.id = function(self) e.count("obj:id") return id_of(self) end
	o.name = function(self) e.count("obj:name") return name_of(self) end
	o.is_inventory_item = function() e.count("obj:is_inventory_item") return true end
	if stamp then w.MDATA.se_object[id] = { name = "wpn_test" .. id, _coop_instance = stamp } end
	w.INV[#w.INV + 1] = id
	return o
end

-- An object that is no inventory item (an NPC): its entity and game object, online, held by nobody.
local function npc(w, id)
	add_entity(w, id, "stalker", 65535)
	counted_entity(w, id)
	local e = w.ENGINE
	local o = {}
	function o:id() e.count("obj:id") return id end
	function o:name() e.count("obj:name") return "stalker" .. id end
	function o:section() e.count("obj:section") return "stalker" end
	function o:is_inventory_item() e.count("obj:is_inventory_item") return false end
	w.OBJ[id] = o
	return o
end

local function setup(set, with_serial)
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
	-- a rider that shows on the item: its adapter draws the item again (refresh), each draw noted
	w.coop_test_draw = { values = {}, drawn = {} }
	local state = load_script(w, "coop_mods_item_state")
	assert(state.add_rider({ key = KEY, module = "coop_test_mod", field = "values", copy = copy }))
	assert(state.add_rider({ key = DRAWN, module = "coop_test_draw", field = "values", copy = copy,
		refresh = function(mod, obj) mod.drawn[#mod.drawn + 1] = obj:id() return true end }))
	state.on_game_start()
	return w, state, engine(w, with_serial)
end

-- A player's machine with G.A.M.M.A.'s riders: the mods as that build runs them, their adapters' riders.
local function setup_gamma(set)
	PLAYERS = { [0] = { nick = "host", proxy = 0 }, [1] = { nick = "owner", proxy = 501 } }
	POS, QUEUE, WORLDS, BRIDGES = { [0] = { x = 0, y = 0, z = 0 }, [1] = { x = 0, y = 0, z = 0 } }, {}, {}, {}
	local w = make_world(1)
	w.coop.event_tick = function() return 0, 0 end
	w.coop.released_after = function() return false end
	w.ini_sys = { r_string_ex = function() return nil end }
	w.sound_object = setmetatable({ s2d = 1 }, { __call = function() return { play = function() end } end })
	w.itms_manager = { ini_parts = {} }
	w.a_arti_jamming_mcm = { get_config = function() return false end }
	w.key_bindings = setmetatable({}, { __index = function() return 1 end })
	w.db.actor.active_item = function() return nil end
	load_script(w, "coop_economy_core")
	load_script(w, "coop_economy_mdata")
	w.coop_economy_mdata.on_game_start()
	load_script(w, "coop_mods_core")
	load_script(w, "coop_trust")
	load_script(w, "coop_mode")
	modes.install(w.coop_mode, set, {
		leads_here = function() return false end, decides_world = function() return false end,
		actor_is_player = function() return true end, is_player_mirror = function() return true end,
	})
	corpus(w, "z_3dss_gamma_camo_system")
	corpus(w, "arti_jamming")
	local state = load_script(w, "coop_mods_item_state")
	for _, adapter in ipairs({ "coop_mods_3dss", "coop_mods_gamma_unjam_reload" }) do load_script(w, adapter)._test.install_rider() end
	state.on_game_start()
	return w, engine(w, true)
end

-- The engine calls one frame (or `f`) made, by name, and their sum.
local function calls(w, f)
	local e = w.ENGINE
	e.calls = {}
	if f then f() else tick(w, 250) end
	local n, made = 0, {}
	for name, k in pairs(e.calls) do
		n = n + k
		made[name] = k
	end
	return made, n
end

local function c(t, name) return t[name] or 0 end

local function breakdown(t)
	local names = {}
	for name in pairs(t) do names[#names + 1] = name end
	table.sort(names)
	local out = {}
	for _, name in ipairs(names) do out[#out + 1] = name .. " " .. t[name] end
	return table.concat(out, ", ")
end

-- A stable text of a value (keys sorted), to compare two worlds.
local function dump(v)
	if type(v) ~= "table" then return type(v) == "string" and string.format("%q", v) or tostring(v) end
	local keys = {}
	for k in pairs(v) do keys[#keys + 1] = k end
	table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
	local out = {}
	for _, k in ipairs(keys) do out[#out + 1] = "[" .. dump(k) .. "]=" .. dump(v[k]) end
	return "{" .. table.concat(out, ",") .. "}"
end

-- What a player's machine shows and sends: the storage, the SE copies, the mods' tables, the draws, the sent events,
-- the log.
local function outcome(w)
	local sent = {}
	for i, s in ipairs(w.SENT) do sent[i] = dump(s) end
	return dump({ key = w.MDATA[KEY], drawn_key = w.MDATA[DRAWN], se = w.MDATA.se_object, values = w.coop_test_mod.values,
		drawn_values = w.coop_test_draw.values, drawn = w.coop_test_draw.drawn, sent = sent, log = w.LOG })
end

-- The same frames on a machine: 100 carried items (5 stamped, 3 with riders), a release of a carried weapon the
-- unregister callback never saw (a same-name replacement under its id), a new rider on the replacement.
local N = 100
local function scenario(w, frozen)
	for id = 1000, 1000 + N - 1 do item(w, id, id < 1005 and ("wpn_test" .. id .. "/" .. id .. "/7") or nil) end
	w.coop_test_mod.values[1010] = { a = 1 }
	w.coop_test_mod.values[1011] = 2
	w.coop_test_draw.values[1012] = { c = "x" }
	for _ = 1, 3 do tick(w, 250) end
	local before = w.MDATA[KEY] and w.MDATA[KEY][1010]
	release(w, 1010, frozen)
	tick(w, 250)
	local forgotten = w.coop_test_mod.values[1010] == nil and (w.MDATA[KEY] == nil or w.MDATA[KEY][1010] == nil)
	w.coop_test_mod.values[1010] = { a = 5 }
	tick(w, 250) tick(w, 250)
	return before, forgotten
end

for _, name in ipairs(modes.names()) do
	section("item state perf / " .. name)
	if name == "none" then
		local w = setup(name, true)
		w.ACTIVE = false
		item(w, 800)
		local npc_obj = npc(w, 900)
		local t, n = calls(w, function() tick(w, 250) fire(w, "game_object_on_net_spawn", npc_obj) end)
		check(c(t, "coop.released_after") == 0 and c(t, "alife") == 0 and c(t, "coop.release_serial") == 0,
			"single player: no walk and no rider work (" .. n .. " engine calls: " .. breakdown(t) .. ")")
	else
		-- PERF-1: the same results with and without the engine's release count.
		local with, _, e_with = setup(name, true)
		local before, forgotten = scenario(with)
		local plain = setup(name, false)
		local before_plain, forgotten_plain = scenario(plain)
		check(type(before) == "table" and before.instance == "wpn_test1010" and type(before_plain) == "table",
			"the walk captured the rider of a carried weapon")
		check(forgotten and forgotten_plain,
			"a carried weapon released here without its unregister: the next walk forgets its rider, with and without the count")
		local r = with.MDATA[KEY] and with.MDATA[KEY][1010]
		check(type(r) == "table" and type(r.state) == "table" and r.state.a == 5 and r.instance == "wpn_test1010",
			"a rider written on the replacement is captured as its own")
		check(outcome(with) == outcome(plain),
			"the storage, the mods' tables, the draws, the sent events and the log are the same with and without the count")
		check(e_with.calls["coop.release_serial"] ~= nil, "the walk read the engine's release count")
		-- Control: a count that would not move hides the release from the walk; the check above is the one that sees it.
		local frozen = setup(name, true)
		local _, forgotten_frozen = scenario(frozen, true)
		check(not forgotten_frozen, "control: a count that does not move would keep the released weapon's rider")

		check(not with.HANDLER_ERRORS and not plain.HANDLER_ERRORS and not frozen.HANDLER_ERRORS, "no handler errors")

		-- PERF-1: the engine calls of a steady frame, 100 carried items without riders (5 of them stamped).
		local quiet = setup(name, true)
		local still = setup(name, false)
		for _, m in ipairs({ quiet, still }) do
			for id = 1000, 1000 + N - 1 do item(m, id, id < 1005 and ("wpn_test" .. id .. "/" .. id .. "/7") or nil) end
			for _ = 1, 3 do tick(m, 250) end
		end
		local t = calls(quiet)
		check(c(t, "coop.released_after") == 0,
			"a steady walk asks coop.released_after about no item (" .. c(t, "coop.released_after") .. ")")
		check(c(t, "alife") == 0 and c(t, "sim:object") == 0 and c(t, "se:name") == 0,
			string.format("no per-item ALife or name calls through Lua (%d, %d, %d)",
				c(t, "alife"), c(t, "sim:object"), c(t, "se:name")))
		check(c(t, "coop.inventory_item_names") == 1 and c(t, "obj:name") == 0 and c(t, "obj:id") == 0,
			"one native inventory snapshot supplies every id and current server name")
		check(c(t, "coop.release_serial") <= 1 and c(t, "coop.name_generation") <= 1,
			string.format("the engine's counts are read once a frame, not per item (%d, %d)", c(t, "coop.release_serial"),
				c(t, "coop.name_generation")))
		local tp = calls(still)
		check(c(tp, "coop.released_after") == N and c(tp, "coop.inventory_item_names") == 1,
			string.format("an engine without the count: coop.released_after for every item, as before (%d)",
				c(tp, "coop.released_after")))
		release(quiet, 5000) -- an entity elsewhere
		local ta = calls(quiet)
		local tb = calls(quiet)
		check(c(ta, "coop.released_after") == N and c(tb, "coop.released_after") == 0,
			string.format("after a release every item is asked once, then none (%d, %d)", c(ta, "coop.released_after"),
				c(tb, "coop.released_after")))
		check(not quiet.HANDLER_ERRORS and not still.HANDLER_ERRORS, "no handler errors")

		-- The bench: engine calls of a steady frame for N carried items (no riders), with the count and without.
		for _, n_items in ipairs({ 10, 100, 300 }) do
			for _, serial in ipairs({ true, false }) do
				local b = setup(name, serial)
				for id = 2000, 2000 + n_items - 1 do item(b, id) end
				for _ = 1, 3 do tick(b, 250) end
				local bt, total = calls(b)
				local t0 = os.clock()
				for _ = 1, 500 do tick(b, 250) end
				print(string.format("bench %s N=%d %s: %d engine calls per frame (%s); harness %.1f us per frame", name, n_items,
					serial and "with release_serial" or "without release_serial", total, breakdown(bt), (os.clock() - t0) / 500 * 1e6))
			end
		end

		-- PERF-7: objects coming online.
		local w, state = setup(name, true)
		item(w, 800)
		w.coop_test_draw.values[800] = { c = "y" }
		local guy = npc(w, 900)
		for _ = 1, 3 do tick(w, 250) end
		local drawn = #w.coop_test_draw.drawn
		local s1 = calls(w, function() fire(w, "game_object_on_net_spawn", guy) end)
		check(c(s1, "alife") == 0 and c(s1, "sim:object") == 0 and c(s1, "se:name") == 0
			and c(s1, "level.object_by_id") == 0 and #w.coop_test_draw.drawn == drawn,
			"an NPC coming online: no ALife lookup, no name, no redraw (" .. breakdown(s1) .. ")")
		check(c(s1, "coop.event_tick") + c(s1, "coop.released_after") == 1,
			"the NPC's id tick is kept as before: one engine tick question (" .. breakdown(s1) .. ")")
		local s2 = calls(w, function() fire(w, "game_object_on_net_spawn", guy) end)
		check(c(s2, "alife") == 0 and #w.coop_test_draw.drawn == drawn, "the NPC online again: the same")
		state.capture_rider(KEY, 900)
		state.capture_rider(DRAWN, 900)
		check((w.MDATA[KEY] == nil or w.MDATA[KEY][900] == nil) and (w.MDATA[DRAWN] == nil or w.MDATA[DRAWN][900] == nil),
			"an adapter's capture of an NPC's rider writes nothing: the riders are an item's state")

		-- An item coming online takes the whole path: its saved rider restored, its adapter draws it.
		local gun = item(w, 810)
		w.MDATA.se_object[810] = { name = "wpn_test810", [DRAWN] = { instance = "wpn_test810", state = { c = "z" } } }
		local s3 = calls(w, function() fire(w, "game_object_on_net_spawn", gun) end)
		check(w.coop_test_draw.values[810] and w.coop_test_draw.values[810].c == "z" and c(s3, "level.object_by_id") >= 1
			and w.coop_test_draw.drawn[#w.coop_test_draw.drawn] == 810,
			"a weapon coming online gets its saved rider and is drawn (" .. breakdown(s3) .. ")")
		local plain_gun = item(w, 811)
		drawn = #w.coop_test_draw.drawn
		fire(w, "game_object_on_net_spawn", plain_gun)
		check(#w.coop_test_draw.drawn == drawn + 1 and w.coop_test_draw.drawn[drawn + 1] == 811,
			"a weapon without a rider coming online is still drawn (its default)")
		-- An object without the engine's class test takes the whole path.
		local bare = npc(w, 920)
		bare.is_inventory_item = nil
		drawn = #w.coop_test_draw.drawn
		fire(w, "game_object_on_net_spawn", bare)
		check(#w.coop_test_draw.drawn == drawn + 1, "an object that cannot say what it is takes the whole path")

		-- An NPC under an id this script holds a rider of (a weapon's record left from before a reuse of the id): the whole
		-- path, as before. The record names another item: refused and dropped.
		local reused = npc(w, 930)
		w.MDATA[KEY] = w.MDATA[KEY] or {}
		w.MDATA[KEY][930] = { instance = "wpn_test930", state = 4 }
		local refusals = 0
		for _, line in ipairs(w.LOG) do if tostring(line):find("weapon instance changed", 1, true) then refusals = refusals + 1 end end
		drawn = #w.coop_test_draw.drawn
		local s4 = calls(w, function() fire(w, "game_object_on_net_spawn", reused) end)
		local after = 0
		for _, line in ipairs(w.LOG) do if tostring(line):find("weapon instance changed", 1, true) then after = after + 1 end end
		check(c(s4, "sim:object") >= 1 and #w.coop_test_draw.drawn == drawn + 1,
			"an NPC under an id with a rider record takes the whole path (" .. breakdown(s4) .. ")")
		check(w.MDATA[KEY][930] == nil and w.coop_test_mod.values[930] == nil and after > refusals,
			"the record of another item under the NPC's id is refused and dropped, as before")

		-- The riders exist for items only: every id with a record, a saved rider or a live state is a carried item.
		local only_items = true
		for _, key in ipairs({ KEY, DRAWN }) do
			for id in pairs(w.MDATA[key] or {}) do if not (w.OBJ[id] and w.OBJ[id]:is_inventory_item()) then only_items = false end end
		end
		for id, se in pairs(w.MDATA.se_object) do
			if (se[KEY] ~= nil or se[DRAWN] ~= nil) and not (w.OBJ[id] and w.OBJ[id]:is_inventory_item()) then only_items = false end
		end
		for _, tbl in ipairs({ w.coop_test_mod.values, w.coop_test_draw.values }) do
			for id in pairs(tbl) do if not (w.OBJ[id] and w.OBJ[id]:is_inventory_item()) then only_items = false end end
		end
		check(only_items, "every rider record, saved rider and live state belongs to an inventory item")
		tick(w, 250)
		local line = type(state.walk_status_text) == "function" and state.walk_status_text() or ""
		check(line:find("3 items in the last walk", 1, true) ~= nil, "coop_status tells how many items the last walk took ("
			.. line .. ")")
		check(not w.HANDLER_ERRORS, "no handler errors")

		-- The bench under G.A.M.M.A.'s riders: NPCs coming online (each a first sight; an NPC's game object answers
		-- cast_Weapon with nil, as the engine's does), the mods' tables untouched.
		local g = setup_gamma(name)
		local NPCS = 2000
		local guys = {}
		for i = 1, NPCS do
			local o = npc(g, 3000 + i)
			o.cast_Weapon = function() return nil end
			guys[i] = o
		end
		local camo = {}
		g.z_3dss_gamma_camo_system.save_state(camo)
		local before_tables = dump({ camo, g.arti_jamming.jammed_guns, g.MDATA })
		local t0 = os.clock()
		local gt, gn = calls(g, function() for i = 1, NPCS do fire(g, "game_object_on_net_spawn", guys[i]) end end)
		local us = (os.clock() - t0) / NPCS * 1e6
		local camo_after = {}
		g.z_3dss_gamma_camo_system.save_state(camo_after)
		check(dump({ camo_after, g.arti_jamming.jammed_guns, g.MDATA }) == before_tables,
			"NPCs coming online leave the camo and jam tables and the storage as they were")
		print(string.format("bench %s: an NPC coming online under the G.A.M.M.A. riders: %.1f engine calls (%s per %d), harness "
			.. "%.1f us", name, gn / NPCS, breakdown(gt), NPCS, us))
		check(not g.HANDLER_ERRORS, "no handler errors")
	end
end
print(string.format("mods item state perf: %d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then error("mods item state perf FAILED") end
