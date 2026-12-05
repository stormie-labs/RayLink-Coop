-- Release ticks belong to an item instance. Only a staged clone keeps its source across unregister.
dofile("tests/lua/support/harness_economy.lua")
local modes = dofile("tests/lua/support/modes.lua")

for _, name in ipairs(modes.names()) do
	section("release ticks / " .. name)
	local w = make_world(0)
	w.ACTIVE = name ~= "none"
	local tick, cloning = 21, false
	w.coop.event_tick = function() return tick, tick end
	w.coop.released_after = function() return false end
	load_script(w, "coop_mode")
	modes.install(w.coop_mode, name)
	load_script(w, "coop_economy_core")
	load_script(w, "coop_economy_mdata").on_game_start()
	local em = w.coop_economy_mdata
	local clone_pending = em.clone_pending
	em.clone_pending = function(id) return cloning or clone_pending(id) end
	load_script(w, "coop_trust")
	local mods = load_script(w, "coop_mods_core")
	local state = load_script(w, "coop_mods_item_state")
	state.on_game_start()
	local since = assert(mods.find_local(w.CB.server_entity_on_unregister, "since"))
	local function unregister(id)
		fire(w, "server_entity_on_unregister", { id = id, name = function() return "item" end })
	end

	for id = 100, 2099 do unregister(id) end
	local kept = 0
	for _ in pairs(since) do kept = kept + 1 end
	check(kept == 0, "ticks retained after 2000 ordinary unregisters: " .. kept)

	local item = add_item(w, 70, "wpn_test", 0)
	fire(w, "game_object_on_net_spawn", item)
	if w.ACTIVE then
		check(since[70] == tick, "a live item has its release guard")
		w.OBJ[70] = nil
		check(since[70] == tick, "going offline keeps the guard of the live server entity")
		cloning, tick = true, tick + 1
		unregister(70)
		check(since[70] == tick, "a staged clone keeps its source across release")
		cloning = false
		local function stage(id, target)
			local obj = add_item(w, id, "wpn_test", 0)
			fire(w, "game_object_on_net_spawn", obj)
			local packed = assert(em.clone_export(id))
			assert(em.clone_stage(id, target, "wpn_test" .. target, packed, 0, "test/" .. target))
		end
		stage(71, 72)
		unregister(71)
		w.SE[71], w.OBJ[71] = nil, nil
		check(since[71] == tick, "a released source remains guarded until clone commit")
		assert(em.clone_finish(72, true))
		check(since[71] == nil, "clone commit retires the released source without another unregister")
		stage(73, 74)
		unregister(73)
		add_item(w, 74, "wpn_test", 0)
		unregister(74)
		w.SE[74], w.OBJ[74] = nil, nil
		assert(em.clone_finish(74, false))
		check(since[73] == tick and since[74] == nil, "rollback preserves its source and drops the discarded target's guard")
		stage(75, 76)
		stage(77, 78)
		unregister(75)
		unregister(77)
		w.SE[75], w.OBJ[75], w.SE[77], w.OBJ[77] = nil, nil, nil, nil
		assert(em.clone_finish(76, true))
		check(since[75] == nil and since[77] == tick, "a second transaction still owns its released source")
		assert(em.clone_finish(78, true))
		check(since[77] == nil, "the second transaction frees its own source")

		local key = "test_release_rider"
		w.release_test_adapter = { values = {} }
		assert(state.add_rider({ key = key, module = "release_test_adapter", field = "values",
			copy = function(v) return type(v) == "number" and v or nil end }))
		local previous = add_item(w, 80, "wpn_test", 0)
		w.MDATA.se_object[80] = { name = previous:name() }
		w.MDATA[key] = { [80] = { instance = previous:name(), state = 9 } }
		w.release_test_adapter.values[80] = 9
		stage(79, 80)
		unregister(80)
		w.SE[80], w.OBJ[80] = nil, nil
		assert(em.clone_finish(80, false))
		local restored = w.MDATA[key] and w.MDATA[key][80]
		check(since[80] == tick and restored and restored.state == 9, "a rolled-back target keeps its saved rider and guard")
		w.alife_storage_manager.get_state = function() return nil end
		unregister(70)
		check(since[70] == nil, "ordinary release also forgets the tick without storage")
	else
		check(since[70] == nil, "single player keeps no rider tick")
	end
end

print(string.format("%d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then os.exit(1) end
