-- Split levels: a task's release of what a map server holds, by the ways coop_srv_quests_far did not see: alife():release in the far view
-- (tasks_recover_item_on_corpse, utils_slht), safe_release_manager.release({ id = N }) (tasks_intercept_artifact, tasks_nta_stash,
-- tasks_veh_destroy), an item in a body the map server holds. Step S4: coop_srv_quests_far starts from coop_mode.when_srv only;
-- in the co-op it patches nothing, swaps nothing and gives the Core no far view. Run: tools\test_lua.cmd srv_far_release
dofile("tests/lua/support/harness_quests.lua")
dofile("tests/lua/support/script_sets.lua")

local SCRIPTS = { "coop_quests_core", "coop_srv_levels_share", "coop_srv_quests_far" }
local BRIDGE = 0x101
local LEVEL_NAMES = { "l01_escape", "jupiter" }

local records = {}

local function world(M)
	local e = M.env
	e.game_graph = function()
		return { vertex = function(_, v) return { level_id = function() return v end } end }
	end
	local sim = {}
	M.sim = sim
	M.clock, M.released = 10, {}
	e.coop.event_tick = function() return M.arrival or M.clock, M.clock end
	e.coop.released_after = function(id, tick) return (M.released[id] or 0) > tick end
	M.sim_released = {}
	function sim:level_name(l) return LEVEL_NAMES[l] end
	function sim:switch_distance() return 150 end
	function sim:actor() return { id = 0, m_game_vertex_id = 1, position = vec(0, 0, 0) } end
	function sim:has_info() return false end
	function sim:release(se, b) M.sim_released[#M.sim_released + 1] = se.id end
	e.alife = function() return sim end
	e.vector = function() return { set = function(_, x, y, z) return vec(x, y, z) end } end
	e.db.anomaly_by_name = {}
	e.db.zone_by_name = {}
	local stock_object = e.alife_object
	e.alife_object = function(id)
		local r = records[id]
		if r then return r end
		local se = stock_object(id)
		if se then se.m_game_vertex_id = 1 end
		return se
	end
	e.coop.levels = {
		split = function() return true end,
		release_instance = function(id) return M.rows and M.rows[id] and M.rows[id].birth or 1 end,
		release_result = function(id, order)
			if M.refusal == order then return 71, 3 end
		end,
		my_level = function() return M.my_level end,
		level_of_player = function(peer) return peer == 1 and 2 or 1 end,
		map_servers = function() return { { bridge = BRIDGE, level = 2 } } end,
		carried = function() return {} end,
	}
	M.srm_released = {}
	e.safe_release_manager = { release = function(se) M.srm_released[#M.srm_released + 1] = se.id end }
end

local Hm = machine("host", 0)
local Ms = machine("client", BRIDGE)
Hm.my_level, Ms.my_level = 1, 2
world(Hm); world(Ms)
Hm.env.coop.is_dedicated = function() return true end
Ms.env.coop.is_map_server = function() return true end

local function rec(id, gv, online, parent)
	records[id] = { id = id, parent_id = parent or 65535, m_game_vertex_id = gv, m_level_vertex_id = 5, position = vec(10, 0, 10),
		online = online, section_name = function() return "x" .. id end, clsid = function() return 44 end, alive = function() return true end }
	return records[id]
end
rec(500, 2, true)        -- the player on jupiter
rec(700, 2, true)        -- a corpse there, online on the map server
rec(720, 2, false, 500)  -- a quest item in the player's backpack: its own record is not online, its body is
rec(730, 2, true)        -- an artefact there, given as { id = 730 }
rec(900, 1, false)       -- something of the world server's own level
Hm.players = { { id = 0, is_self = true, avatar_id = 0 }, { id = 1, is_self = false, avatar_id = 500 } }
Ms.players = { { id = 1, is_self = false, avatar_id = 500 } }
for _, id in ipairs({ 500, 700, 720, 730 }) do Ms.new_obj(id, "x" .. id, vec(10, 0, 10)) end

local function boot(M)
	load_script(M, "coop_mode")
	load_script(M, "coop_hostplay_mode").on_game_start()
	load_script(M, "coop_srv_mode").on_game_start()
	for _, n in ipairs(SCRIPTS) do load_script(M, n) end
	for _, n in ipairs(SCRIPTS) do
		if M.env[n].on_game_start then M.env[n].on_game_start() end
	end
	fire(M, "actor_on_first_update")
end
boot(Hm); boot(Ms)
pump()

local qc = Hm.env.coop_quests_core
local function has(list, id)
	for _, x in ipairs(list) do if x == id then return true end end
	return false
end

print("== a live binder is not proof of an ALife release")
do
	local far = Hm.env.coop_srv_quests_far
	local target = rec(742, 2, true)
	Ms.new_obj(742, "x742", vec(10, 0, 10))
	local object = Ms.env.alife_object
	local missing = true
	Ms.env.alife_object = function(id)
		if id == 742 and missing then return nil end
		return object(id)
	end
	Ms.env.coop.writes = function() return true end
	Hm.env.coop.writes = function() return false end
	far.order(742, "release")
	local cmd = last_sent(Hm, "quests.far_do")
	local function repeat_order()
		Ms.handlers["quests.far_do"](Ms.env.coop_main.encode(cmd), 0)
		pump()
	end
	pump()
	check(last_sent(Ms, "quests.far_ack").r == 0 and far.orders_held() == 1, "missing record refuses and stays pending")
	missing = false
	repeat_order()
	repeat_order()
	check(#Ms.srm_released == 1 and Ms.srm_released[1] == 742, "repeated delivery queues the instance only once")
	check(last_sent(Ms, "quests.far_ack").r ~= 1 and far.orders_held() == 1, "queued is not completion")
	fire(Ms, "server_entity_on_unregister", target, "se_stalker")
	pump()
	check(far.orders_held() == 1, "local removal is not a world decision")
	fire(Hm, "server_entity_on_unregister", target, "se_stalker")
	pump()
	check(far.orders_held() == 0, "world removal retires the command")
	repeat_order()
	check(#Ms.srm_released == 1, "a duplicate cannot act on a reused id")

	local returning = rec(743, 2, true)
	local bridges = Hm.env.coop.levels.map_servers
	far.order(743, "release")
	pump()
	check(far.orders_held() == 1 and has(Ms.srm_released, 743), "a queued online record awaits the world's decision")
	Hm.env.coop.levels.map_servers = function() return {} end
	NOW = NOW + 4000
	fire(Hm, "actor_on_update")
	check(far.orders_held() == 1 and not has(Hm.srm_released, 743), "bridge loss does not transfer ownership")
	Hm.env.coop.writes = function(id) return id == 743 end
	for _ = 1, 2 do
		NOW = NOW + 4000
		fire(Hm, "actor_on_update")
	end
	check(far.orders_held() == 1 and #Hm.srm_released == 1 and has(Hm.srm_released, 743), "returned writer queues once")
	fire(Hm, "server_entity_on_unregister", returning, "se_stalker")
	check(far.orders_held() == 0, "returned writer's unregister is final")
	Hm.env.coop.levels.map_servers = bridges
	Hm.env.coop.writes = function() return false end
end

print("== alife():release in the far view")
qc.with_level_of(1, function() Hm.env.alife():release(records[700], true) end)
pump()
check(has(Ms.srm_released, 700), "a corpse the map server holds: it releases it")
check(not has(Hm.sim_released, 700), "the world server's own release, which the engine refuses, is not made")
qc.with_level_of(1, function() Hm.env.alife():release(records[900], true) end)
check(has(Hm.sim_released, 900), "what the world server holds: its own release, as the stock")
Hm.env.alife():release(records[700], true)
check(has(Hm.sim_released, 700), "out of a far view nothing changes")
Hm.sim_released = {}

print("== safe_release_manager.release({ id = N })")
Hm.env.safe_release_manager.release({ id = 730 })
pump()
check(has(Ms.srm_released, 730), "the record of the id says it is held: the map server releases it")
check(not has(Hm.srm_released, 730), "not the world server")
Hm.env.safe_release_manager.release({ id = 4000 })
check(has(Hm.srm_released, 4000), "an id with no record goes as in the stock")
Hm.env.safe_release_manager.release({ id = 900 })
check(has(Hm.srm_released, 900), "an id of the world server's level goes as in the stock")

print("== an item in a body the map server holds")
Hm.env.alife_release = function(se) Hm.sim_released[#Hm.sim_released + 1] = se.id end
fire(Hm, "actor_on_first_update")
Hm.env.alife_release(records[720])
pump()
check(has(Ms.srm_released, 720), "it is held with the body: the map server releases it")
check(not has(Hm.sim_released, 720), "not the world server")

print("== S4: the death relay calls the handlers the Core keeps (coop_quests_core.add_death_listener)")
do
	local heard = {}
	Hm.env.coop_quests_core.add_death_listener("npc_on_death_callback", function(victim, killer)
		heard[#heard + 1] = { victim = victim and victim:id(), far = victim and victim.far, killer = killer }
	end)
	Hm.env.IsMonster = function() return false end
	rec(760, 2, false)
	Hm.env.coop_srv_quests_far.on_death(760, 65535)
	check(#heard == 1 and heard[1].victim == 760 and heard[1].far == true and heard[1].killer == nil,
		"a death on the map server's level: the coop script's handler hears it, with a stand-in")
	Hm.env.coop_srv_quests_far.on_death(760, 65535)
	check(#heard == 1, "the same death twice is heard once")
end

print("== S4: the co-op host: the far view's script is there and does nothing")
do
	local C = machine("host", 0)
	C.my_level = 1
	world(C)
	C.env.coop.levels.split = function() return false end
	C.env.coop.is_map_server = function() return false end
	local stock_release = function(se) end
	C.env.alife_release = stock_release
	local stock_alife = C.env.alife
	load_script(C, "coop_mode")
	load_script(C, "coop_hostplay_mode").on_game_start()
	for _, n in ipairs(SCRIPTS) do load_script(C, n) end
	for _, n in ipairs(SCRIPTS) do
		local m = C.env[n]
		if m.on_game_start then m.on_game_start() end
	end
	fire(C, "actor_on_first_update")
	tick(C)
	local qc, far = C.env.coop_quests_core, C.env.coop_srv_quests_far
	check(qc.part("far") == nil and C.env.coop_mode.far().in_scope() == nil, "the co-op receives the far-view stub")
	check(C.env.alife_release == stock_release and C.env.alife == stock_alife and C.env.safe_release_manager.release ~= nil
		and C.callbacks.actor_on_update == nil and C.handlers["quests.far_do"] == nil,
		"nothing of the stock is wrapped, no callback, no event")
	local ran = 0
	check(qc.with_level_of(1, function(x) ran = ran + x return "same" end, 2) == "same" and ran == 2, "qc.with_level_of runs fn as it is")
	check(far.with_level_of(1, function() return "here" end) == "here" and far.in_scope() == nil,
		"and the far view itself opens no scope: it swaps no global without the server layer")
end

print("== real safe release queue, separate clocks and ALife records")
do
	MACHINES, QUEUE, records = {}, {}, {}
	local w, m = machine("host", 0), machine("client", BRIDGE)
	w.my_level, m.my_level = 1, 2
	world(w); world(m)
	w.env.coop.is_dedicated = function() return true end
	m.env.coop.is_map_server = function() return true end
	local function install(side)
		local e = side.env
		side.rows, side.calls = {}, {}
		e.alife_object = function(id) return side.rows[id] end
		e.alife_record = function() end
		e.coop.writes = function() return side.writer end
		e.safe_release_manager = setmetatable({}, { __index = e })
		setfenv(assert(loadfile((game_script("safe_release_manager")))), e.safe_release_manager)()
		e.safe_release_manager.on_game_start()
		function side.sim:set_switch_online() end
		function side.sim:set_switch_offline() end
		function side.sim:release(se)
			local id = se.id
			side.calls[id] = (side.calls[id] or 0) + 1
			if side.refuse then return end -- the native writer gate returns void
			side.clock = side.clock + 1
			side.released[id] = side.clock
			side.rows[id] = nil
			fire(side, "server_entity_on_unregister", se, "se_stalker")
		end
		boot(side)
	end
	install(w); install(m)
	local far = w.env.coop_srv_quests_far
	local function target(id)
		w.writer, m.writer = false, true
		for _, side in ipairs({ w, m }) do
			local r = rec(id, 2, false)
			function r:switch_offline() self.online = false end
			r.birth = id + 10000
			side.rows[id] = r
		end
		return w.rows[id]
	end
	local function retire(id)
		if w.rows[id] then w.sim:release(w.rows[id]) end
	end
	local function drive(n, step)
		for _ = 1, n do
			NOW = NOW + (step or 4000)
			fire(w, "actor_on_update")
			pump()
			for _, side in ipairs({ w, m }) do side.env.safe_release_manager.execute_destroy_callback() end
			pump()
		end
	end
	local function replay(cmd)
		m.handlers["quests.far_do"](m.env.coop_main.encode(cmd), 0)
		pump()
	end
	for _, arrived in ipairs({ false, true }) do
		local id = arrived and 821 or 820
		local original = target(id)
		far.order(id, "release")
		local arrival = m.clock
		m.sim:release(m.rows[id])
		local replacement = rec(id, 2, false)
		replacement.birth = arrived and original.birth or original.birth + 1
		m.rows[id] = replacement
		-- An initial delivery queued before a release must fail even if a repair carries the old birth.
		if arrived then m.arrival = arrival end
		pump()
		m.arrival = nil
		drive(1)
		check(w.rows[id] == original and m.rows[id] == replacement and m.calls[id] == 1
			and last_sent(m, "quests.far_ack").r == 5, "world live, replacement " .. (arrived and "after" or "before") .. " arrival")
		if arrived then
			drive(5)
			check(m.calls[id] == 2 and not m.rows[id], "a fresh world probe rechecks a repaired original after STALE without a journal row")
		else
			drive(5)
			check(m.calls[id] == 1 and m.rows[id] == replacement, "slow probes cannot rebind the order to a new birth")
		end
		retire(id)
	end
	for _, stale in ipairs({ false, true }) do
		local id = stale and 823 or 822
		local original = target(id)
		far.order(id, "release")
		local order = last_sent(w, "quests.far_do").q
		if stale then m.rows[id].birth = original.birth + 1 end
		pump()
		drive(1)
		if stale then check(not m.calls[id], "unrelated instance never executed") end
		if not stale then w.refusal = order end
		-- the engine's restore is modelled here (the row comes back under its old birth); the native NPC slice drives the real one
		local restored = rec(id, 2, false)
		restored.birth = original.birth
		m.rows[id] = restored
		drive(8)
		check(m.calls[id] == (stale and 1 or 2) and not m.rows[id] and w.rows[id] == original,
			"same bridge restored original after " .. (stale and "stale" or "execution"))
		if not stale then
			check(last_sent(w, "quests.far_do").repair == 71, "world journal refusal tracks the release order and batch")
		end
		retire(id)
		w.refusal = nil
		check(far.orders_held() == 0, "world final after recovery")
	end
	target(824)
	m.refuse = true
	local sent = count_sent(w, "quests.far_do")
	far.order(824, "release")
	drive(120, 1000)
	local attempts = m.calls[824] or 0
	local packets = count_sent(w, "quests.far_do") - sent
	print("120s step=1000ms native refusals", attempts, packets)
	check(attempts >= 5 and attempts <= 12 and packets <= 24, "PREPARED cannot reset execution backoff")
	m.refuse = false
	drive(5)
	check(m.calls[824] == attempts + 1 and not m.rows[824], "execution recovers at slow cadence")
	retire(824)
	for _, online in ipairs({ false, true }) do
		local id = online and 826 or 825
		target(id).online = online
		far.order(id, "release")
		pump()
		w.writer, m.writer, w.refuse = true, false, true
		drive(120, 1000)
		local n = w.calls[id] or 0
		print("120s step=1000ms world, initially online", online, n)
		check(n >= 5 and n <= 12 and not m.calls[id], "backoff follows writer, online=" .. tostring(online))
		w.refuse = false
		drive(16, 1000)
		check(not w.rows[id] and w.calls[id] == n + 1 and far.orders_held() == 0, "writer recovers after refusal")
	end
	target(828)
	m.refuse, w.refuse = true, true
	far.order(828, "release")
	pump()
	for i = 1, 120 do
		w.writer, m.writer = i % 2 == 0, i % 2 == 1
		drive(1, 1000)
	end
	local total = (w.calls[828] or 0) + (m.calls[828] or 0)
	print("120s step=1000ms alternating writer", total)
	check(total >= 5 and total <= 12, "one backoff budget across writer changes")
	m.refuse, w.refuse = false, false
	drive(16, 1000)
	check(not w.rows[828] and far.orders_held() == 0, "alternating writer recovers")
	local a = target(827)
	local b = m.rows[827]
	b.birth, b.state = a.birth + 1, 123
	far.order(827, "release")
	pump()
	drive(60, 1000)
	local at = count_sent(w, "quests.far_do")
	drive(600, 1000)
	check(far.orders_held() == 0 and count_sent(w, "quests.far_do") == at and m.rows[827] == b
		and b.state == 123 and not m.calls[827] and w.rows[827] == a and not w.calls[827],
		"writer confirms another birth, world rejects the conflicting operation definitively")
	retire(827)
	for _, delayed in ipairs({ true, false }) do
		local id = delayed and 801 or 802
		target(id)
		far.order(id, "release")
		retire(id)
		local arrival = m.clock
		m.sim:release(m.rows[id])
		target(id)
		if delayed then m.arrival = arrival end
		pump()
		m.arrival = nil
		drive(1)
		check(m.calls[id] == 1 and m.rows[id] ~= nil, delayed and "reuse after arrival" or "first delivery after replacement")
		retire(id)
	end
	target(803)
	far.order(803, "release")
	pump()
	local cmd = last_sent(w, "quests.far_do")
	drive(1)
	check(m.calls[803] == 1 and far.orders_held() == 1, "map execution still waits for world unregister")
	retire(803)
	target(803)
	local obj = m.new_obj(899, "x899", vec(10, 0, 10))
	function obj:set_health_ex() end
	for i = 1, 257 do replay({ q = 1000 + i, i = 899, v = "health", a = 1 }) end
	replay(cmd)
	drive(1)
	check(m.calls[803] == 1 and m.rows[803] ~= nil, "eviction of 256 ordinary replies never reopens a release")
	target(804)
	m.writer = false
	far.order(804, "release")
	drive(6)
	check(not m.calls[804] and far.orders_held() == 1, "writer denied beyond five sends")
	m.writer = true
	drive(10)
	check(m.calls[804] == 1, "same bridge resumes without manual replay")
	retire(804)
	target(805)
	m.refuse = true
	far.order(805, "release")
	pump()
	drive(1)
	check(m.calls[805] == 1 and m.rows[805] ~= nil, "native refusal leaves original alive")
	m.refuse = false
	drive(6)
	check(m.calls[805] == 2 and not m.rows[805], "native refusal after enqueue is recoverable")
	retire(805)
	target(806).online = true
	far.order(806, "release")
	pump()
	m.writer, w.writer = false, true
	drive(6)
	check(not m.calls[806] and w.calls[806] == 1 and far.orders_held() == 0,
		"writer changes before execution with bridge alive, world queue runs once")
	retire(806)
	target(807)
	far.order(807, "release")
	pump()
	m.sim:release(m.rows[807])
	target(807)
	m.rows[807].birth = 99999
	drive(8)
	check(m.calls[807] == 1 and m.rows[807] ~= nil, "retries do not rebind after local unregister")
	retire(807)
	target(809)
	m.writer = false
	for i = 1, 1000 do far.order(809, "release", i) end
	drive(5)
	check(far.orders_held() == 1, "at most one pending release per ALife id regardless of caller arguments")
	local sends = count_sent(w, "quests.far_do")
	drive(1)
	check(count_sent(w, "quests.far_do") == sends, "writer wait backs off after five refusals")
	retire(809)
	m.writer = true
	drive(5)
	check(not m.calls[809] and far.orders_held() == 0, "world cancellation ends writer wait")
	target(810)
	local send = m.env.coop.send_event
	m.env.coop.send_event = function(ev, payload, to)
		if ev == "quests.far_ack" and m.env.coop_main.decode(payload).r ~= 3 then return false end
		return send(ev, payload, to)
	end
	far.order(810, "release")
	pump()
	drive(1)
	m.env.coop.send_event = send
	target(810)
	m.rows[810].birth = 99999
	for i = 1, 257 do replay({ q = 2000 + i, i = 899, v = "health", a = 1 }) end
	drive(5)
	check(m.calls[810] == 1 and m.rows[810] and last_sent(m, "quests.far_ack").r == 4,
		"lost queue and execution replies recover without re-execution after cache churn")
	drive(60, 1000)
	check(m.calls[810] == 1 and m.rows[810].birth == 99999 and far.orders_held() == 0,
		"writer can confirm a permanent replacement after lost EXECUTED")
	retire(810)
	target(811)
	m.writer = false
	far.order(811, "release")
	pump()
	fire(w, "load_state", {})
	fire(m, "load_state", {})
	target(811)
	drive(5)
	check(not m.calls[811] and far.orders_held() == 0, "load cancels held release even before epoch publication")
	retire(811)
	target(808)
	far.order(808, "release")
	pump()
	w.epoch, m.epoch = 2, 2
	drive(1)
	check(not m.calls[808] and far.orders_held() == 0, "epoch change clears queue and world intent")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
