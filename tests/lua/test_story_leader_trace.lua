-- A map unload calls on_unregister too. Only a release since this instance was seen is evidence of removal.
dofile("tests/lua/support/harness_quests.lua")
dofile("tests/lua/support/script_sets.lua")
local modes = dofile("tests/lua/support/modes.lua")
local section = "mil_smart_terrain_7_7_freedom_leader_stalker"

for _, name in ipairs(modes.names()) do
	local m = machine("host", 0)
	local e = m.env
	modes.install(load_script(m, "coop_mode"), name)
	m.active = name ~= "none"
	local enabled, now, released, reads, epoch = false, 10, 9, 0, 1
	e.coop.world_epoch = function() return epoch end
	e.coop_debug_server = { debug_on = function() return enabled end }
	e.coop.event_tick = function() return 2, now end
	local checked, at_unregister
	e.coop.released_after = function(id, tick)
		if id == 42 then checked = tick end
		return id == 42 and released > tick
	end
	e.coop.to_host_id = function(id) return id end
	local leader = { id = 42, group_id = 51, m_game_vertex_id = 201, online = false,
		section_name = function() reads = reads + 1 return section end, alive = function() return true end }
	local bound, present = true, true
	e.get_story_object_id = function(key) if bound and key == section then return leader.id end end
	e.alife_object = function(id) if present and id == leader.id then return leader end end
	load_script(m, "coop_npc_players")
	local path = game_script("safe_release_manager")
	local queue = setmetatable({}, { __index = e })
	e.safe_release_manager = queue
	e.is_empty = function(t) return not next(t) end
	e.alife_record = function() end
	local kills, refused, calls = 0, false, 0
	e.alife = function()
		return { object = function(_, id) return e.alife_object(id) end,
			release = function(_, se)
				calls = calls + 1
				if refused then return end
				kills, now, released = kills + 1, now + 1, now + 1
				fire(m, "server_entity_on_unregister", se, "se_stalker")
				at_unregister = checked
			end }
	end
	setfenv(assert(loadfile(path)), queue)()
	queue.on_game_start()
	local class = {}
	e.sim_squad_scripted = { sim_squad_scripted = class }
	local fh = assert(io.open(game_script("sim_squad_scripted"), "rb"))
	local src = fh:read("*a")
	fh:close()
	local methods = setmetatable({ sim_squad_scripted = class }, { __index = e })
	for _, key in ipairs({ "remove_squad", "remove_npc" }) do
		local code = assert(src:match("function sim_squad_scripted:" .. key .. "%(.-\nend"))
		setfenv(assert(loadstring(code, "@sim_squad_scripted.script")), methods)()
	end
	local squad = setmetatable({ id = 51, npc_count = function() return 1 end,
		refresh = function() end, hide = function() end, unregister_member = function() leader.group_id = 65535 end,
		squad_members = function()
			local first = true
			return function() if first then first = false return leader end end
		end }, { __index = class })
	e.SIMBOARD = { squads = {}, assign_squad_to_smart = function() end }
	leader.smart_terrain_id = function() return 65535 end
	e.coop_mods_core = { wrap = function(tbl, key, _, make) tbl[key] = make(tbl[key]) return true end }
	local trace = load_script(m, "coop_debug_story")
	trace.on_game_start()
	if name == "hostplay" or name == "srv_world" then
		local client = machine("client", 1)
		local ce = client.env
		local function no() return false end
		modes.install(load_script(client, "coop_mode"), name, {
			decides_world = no, leads_here = no, is_player_mirror = function() return true end,
		})
		ce.coop_debug_server = { debug_on = function() return true end }
		ce.get_story_object_id = e.get_story_object_id
		load_script(client, "coop_npc_players")
		load_script(client, "coop_debug_story").on_game_start()
		fire(client, "server_entity_on_unregister", leader, "se_stalker")
		check(not has_log(client, "[coop-npc:leader]") and reads == 0, name .. " client never decides NPC removal")
	end
	local function event(what) fire(m, "server_entity_on_" .. what, leader, "se_stalker") end
	event("register")
	fire(m, "save_state", {})
	check(not has_log(m, "[coop-npc:leader]"), name .. " debug off")
	check(reads == 0, name .. " zero section reads with debug off")
	enabled = true
	fire(m, "coop_debug_changed", true, "console")
	local save = {}
	fire(m, "actor_on_first_update")
	fire(m, "save_state", save)
	fire(m, "on_level_changing")
	event("unregister")
	if m.active then
		local ids = "local=42 world=42"
		for _, stage in ipairs({ "enabled", "ready", "save", "leaving" }) do
			check(has_log(m, "[coop-npc:leader] " .. stage .. " " .. ids), name .. " " .. stage .. " links both ids")
		end
		check(has_log(m, "release=false"), name .. " teardown and a release of the old instance are not a Destroy")
		fire(m, "load_state", save)
		check(has_log(m, "load " .. ids), name .. " load checks the current binding")
		event("register")
		check(has_log(m, "register " .. ids), name .. " restored stalker registered")
		fire(m, "actor_on_first_update")
		released, now, bound = 11, 11, false
		event("unregister")
		check(has_log(m, "unregister " .. ids) and has_log(m, "release=true") and has_log(m, "stack traceback"),
			name .. " removal keeps its identity and Lua caller even after the story binding went")
		present = false
		fire(m, "actor_on_first_update")
		check(has_log(m, "ready missing"), name .. " missing binding after restore")
		bound = true
		fire(m, "save_state", save)
		check(has_log(m, "save local=42") and has_log(m, "object=missing"), name .. " dangling binding")
		check(next(save) == nil, name .. " observation does not enter the save")
		m.log = {}
		present, bound = true, true
		event("register")
		local function identity(stage, id)
			for i = #m.log, 1, -1 do
				local line = m.log[i]
				if line:find("] " .. stage .. " local=" .. id .. " ", 1, true) then
					return line:match("generation=(%d+)"), line:match("instance=(%d+)")
				end
			end
		end
		local registered, original = identity("register", 42)
		local born = now
		now = now + 5
		local other = setmetatable({ id = 43 }, { __index = leader })
		fire(m, "server_entity_on_register", other, "se_stalker")
		local _, second = identity("register", 43)
		check(original and second and original ~= second, name .. " different live instances have distinct serials")
		now = now + 3
		e.coop_mods_core.active = function() return true end
		e.coop_mods_core.hid = function(id) return id end
		e.coop_mods_core.publish = function() end
		load_script(m, "coop_npc_relations").on_game_start()
		local function initiate(code)
			local f = assert(loadstring("return function(s) " .. code .. " end", "@origin_remove.lua"))()
			f(squad)
		end
		initiate("s:remove_npc(42, true)")
		local source
		for _, line in ipairs(m.log) do
			if line:find("remove " .. ids, 1, true) then source = line end
		end
		check(source and source:find("origin_remove.lua", 1, true) and source:find("group=51", 1, true) and has_log(m, "queue " .. ids),
			name .. " initiator and group captured before stock queue")
		for _ = 1, 100 do fire(m, "save_state", {}) end
		check(#m.log < 20, name .. " repeating saves suppressed")
		for i = 1, 100 do leader.m_game_vertex_id = i fire(m, "save_state", {}) end
		check(#m.log <= 48, name .. " hard limit leaves reserve")
		queue.execute_destroy_callback()
		check(kills == 1 and has_log(m, "unregister " .. ids) and has_log(m, "release=true") and has_log(m, "skipped="),
			name .. " 42 survives registration of 43 and reports final release despite limit")
		local retired, final = identity("unregister", 42)
		local _, queued = identity("queue", 42)
		check(original and final == original and queued == original and retired == registered and at_unregister == born,
			name .. " registering 43 preserves serial and birth tick of 42 through unregister")
		fire(m, "load_state", {})
		local loaded = identity("load", 42)
		check(loaded and registered and tonumber(loaded) > tonumber(registered), name .. " load advances generation even at same epoch")
		m.log = {}
		leader.group_id = 51
		event("register")
		initiate("s:remove_squad()")
		check(has_log(m, "origin_remove.lua") and has_log(m, "group=51") and has_log(m, "epoch=1"), name .. " group removal source")
		present = false
		queue.execute_destroy_callback()
		present = true
		local function replace()
			local copy = {}
			for key, value in pairs(leader) do copy[key] = value end
			leader = copy
			event("register")
		end
		replace()
		queue.execute_destroy_callback()
		check(kills == 1, name .. " absent then reused same section never receives stale deletion")
		queue.release(leader)
		epoch = 2
		fire(m, "load_state", {})
		replace()
		queue.execute_destroy_callback()
		check(kills == 1 and has_log(m, "epoch=2") and has_log(m, "instance="), name .. " load separates generations")
		queue.release(leader)
		released, now = now + 1, now + 1
		event("unregister")
		replace()
		queue.execute_destroy_callback()
		check(kills == 1, name .. " release clock separates same-section reuse with no missing frame")
		queue.release(leader)
		replace()
		leader.section_name = function() return "other" end
		queue.execute_destroy_callback()
		check(kills == 1, name .. " another section never inherits a request")
		local ok = pcall(fire, m, "server_entity_on_register", { section_name = function() error("gone") end }, "se_stalker")
		check(ok, name .. " stale object cannot abort callbacks")
		leader.section_name = function() reads = reads + 1 return section end
		m.log = {}
		fire(m, "load_state", {})
		for id = 43, 58 do
			fire(m, "server_entity_on_register", setmetatable({ id = id }, { __index = leader }), "se_stalker")
		end
		local _, newest = identity("register", 58)
		local _, kept = identity("register", 43)
		event("unregister")
		fire(m, "server_entity_on_unregister", other, "se_stalker")
		local _, evicted = identity("unregister", 42)
		local _, retained = identity("unregister", 43)
		check(newest and kept and has_log(m, "registry full") and not evicted and retained == kept,
			name .. " seventeenth registration evicts only oldest of sixteen")
		m.log = {}
		fire(m, "load_state", {})
		trace.message(true, "%s", string.rep("x\n", 900))
		check(#m.log[2] <= 1800 and not m.log[2]:find("\n"), name .. " entire escaped line limited to 1800 bytes")
		for i = 1, 100 do trace.message(true, "critical %d", i) end
		check(#m.log == 59, name .. " reserve initiator, queue, operation and both LL outcomes")
		leader.group_id = 51
		initiate("s:remove_npc(42, true)")
		trace.record("order", leader, nil, 771, "fffe000000000042")
		local _, removed = identity("remove", 42)
		local _, pending = identity("queue", 42)
		local _, ordered = identity("order", 42)
		check(removed and pending == removed and ordered == removed and has_log(m, "origin_remove.lua")
			and has_log(m, "group=51") and has_log(m, "order=771") and has_log(m, "birth=fffe000000000042"), name .. " first caller, group and order after saturation")
		pcall(trace.completion, nil, "ll", nil, nil, function() error("critical") end)
		trace.outcome("error")
		check(#m.log == 64 and has_log(m, "scorcher error ll") and has_log(m, "scorcher result=error"),
			name .. " hard cap includes emergency reserve")
		local stacks = 0
		e.debug = { traceback = function() stacks = stacks + 1 return "stack" end }
		reads = 0
		for i = 1, 100 do trace.record("queue", leader, nil, i) end
		check(reads == 0 and stacks == 0 and #m.log == 64, name .. " spent budget skips section and traceback")
		checked = nil
		event("unregister")
		check(checked == now and #m.log == 64, name .. " full budget still retires the tracked instance")
		e.debug = debug
		m.log = {}
		present, enabled, reads = true, false, 0
		fire(m, "coop_debug_changed", false)
		leader.section_name = function() reads = reads + 1 return section end
		event("register")
		event("unregister")
		check(reads == 0 and not has_log(m, "[coop-npc:leader]"), name .. " quiet after disabling debug")
		queue.release(leader)
		queue.execute_destroy_callback()
		check(kills == 2 and #m.log == 0, name .. " normal release with debug off")
		refused = true
		queue.release(leader)
		for _ = 1, 50 do queue.release({ id = 42 }) queue.execute_destroy_callback() end
		check(calls == 3 and kills == 2, name .. " no frame retry of native refusal")
		refused = false
		NOW = NOW + 4000
		queue.execute_destroy_callback()
		queue.execute_destroy_callback()
		check(calls == 4 and kills == 3, name .. " ordinary release survives native refusal once")
		refused = true
		queue.release(leader)
		queue.execute_destroy_callback()
		released, now = now + 1, now + 1
		replace()
		refused = false
		queue.release(leader)
		queue.execute_destroy_callback()
		check(kills == 4, name .. " a new instance never inherits an old retry timer")
	else
		check(not has_log(m, "[coop-npc:leader]"), "outside the session")
	end
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
