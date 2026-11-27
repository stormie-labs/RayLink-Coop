-- Anomaly Coop test: a player's own bolts are made again after his join only under leased ids
-- (gamedata\scripts\coop_economy_mdata.script, bolts_make). A create into his actor without a leased id goes out as a plain
-- request; the process that decides for him drops a player's requests with no answer while it counts him joining
-- (coop_requests.cpp host_begin -> host_drops_requests_of) and hands him ids only after that (host_pump_leases), and
-- nothing on his machine sends a plain create again. A create under a leased id is his item at once and confirmed later.
-- Each mode has its own decider and its own window between "live" and the first lease:
--   Co-op client   the host decides for him. A host whose level still precaches (its window out of focus: the precache
--                  counts down only in focus, and the joins go on after a while) drops every request and hands no ids
--                  until the precache is over (host_world_ready).
--   Server player  the map server of his level decides for him. He is live from the world server's JoinComplete; the map
--                  server ends his join one LevelMap later, seconds on a freshly started map server.
-- The co-op host's own bolts are the stock's, made on his machine as before. Not shipped.
-- Run: tools\test_lua.cmd economy_bolts_lease
dofile("tests/lua/support/harness_economy.lua")
local modes = dofile("tests/lua/support/modes.lua")

local LEASE = 48 -- lease::kLeaseSize (xrCoop/coop_id_lease.h): the ids a player holds
local WAIT_MS = 20000 -- coop_economy_mdata BOLT_WAIT_MS: then the wait is told once and goes on for the next lease

-- the stock's first update (GAMMA itms_manager.script 222-242), word for word in what it reads and calls
local function stock_first_update(W)
	local m = W.alife_storage_manager.get_state()
	if m.bolt_first then W.alife_create_item(m.bolt_first, W.db.actor) m.bolt_first = nil end
	if m.bolt_slot then W.alife_create_item(m.bolt_slot, W.db.actor) end
	if m.bolts then
		for sec, cnt in pairs(m.bolts) do
			for _ = 1, cnt do W.alife_create_item(sec, W.db.actor) end
		end
	end
end

-- The engines of the player's machine W and of the process that decides for him (the returned D), as coop_requests*.cpp
-- treat a create into his actor: under a leased id the item is his at once (lua_create -> create_leased); without one a
-- plain request goes to the decider (client_forward_spawn), which drops it while it counts him joining and makes it
-- otherwise; before live his machine drops it itself. D.join_end(n) ends his join there and hands n ids, D.top_up(n) gives
-- back n ids for creates it confirmed (a spent id is replaced 1:1), up to a whole lease.
local function engines(W)
	local D = { joining = true, dropped = 0 }
	W.LIVE, W.POOL, W.LEASED, W.PLAIN, W.NOT_LIVE = false, 0, {}, {}, 0
	W.coop.is_live = function() return W.ACTIVE and W.LIVE == true end
	W.coop.lease_ids = function() return W.LIVE and W.POOL or 0 end
	W.alife_create_item = function(sec, to)
		if to ~= W.db.actor then return nil end
		if not W.LIVE then
			W.NOT_LIVE = W.NOT_LIVE + 1
			return nil
		end
		if W.POOL > 0 then
			W.POOL = W.POOL - 1
			W.LEASED[sec] = (W.LEASED[sec] or 0) + 1
			return { id = 3000 + W.POOL }
		end
		if D.joining then
			D.dropped = D.dropped + 1
		else
			W.PLAIN[sec] = (W.PLAIN[sec] or 0) + 1
		end
		return nil
	end
	function D.join_end(n)
		D.joining = false
		W.POOL = n or LEASE
	end
	function D.top_up(n) W.POOL = math.min(LEASE, W.POOL + n) end
	-- a new world on his machine: the ids of the old one are void, the decider counts him joining again
	function D.new_world()
		D.joining = true
		W.POOL = 0
	end
	return D
end

local function total(t)
	local n = 0
	for _, c in pairs(t) do n = n + c end
	return n
end
-- the bolts of `sec` that reach his inventory: made under a leased id, or made by the decider from a plain request
local function arrived(W, sec) return (W.LEASED[sec] or 0) + (W.PLAIN[sec] or 0) end

local function lines(W, pattern)
	local n = 0
	for _, s in ipairs(W.LOG) do
		if s:find(pattern) then n = n + 1 end
	end
	return n
end

-- his machine loads a world whose save carries his record of bolts, the host's own on top level; the stock's first update
-- runs while it loads, then he is live
local function load_world(W, bolts, slot)
	W.LIVE = false
	W.MDATA = { se_object = {}, bolts = { bolt = 40 }, bolt_slot = "bolt",
		coop_peer_mdata = { [501] = { name = "coop_player_avatar501", keys = { bolts = bolts, bolt_slot = slot } } } }
	W.alife_storage_manager.on_before_load_state()
	stock_first_update(W)
	W.LIVE = true
end

local function run(W, ms, each)
	for _ = 1, math.floor(ms / 100) do
		tick(W, 100)
		if each then each() end
	end
end

local function session(server)
	BRIDGES = {}
	PLAYERS = { [0] = { nick = server and "world" or "host", proxy = 0 }, [1] = { nick = "anna", proxy = 501 } }
	POS = { [0] = { x = 0, y = 0, z = 0 }, [1] = { x = 2, y = 0, z = 0 } }
	QUEUE, WORLDS = {}, {}
	for p in pairs(PLAYERS) do
		local W = make_world(p)
		for q, info in pairs(PLAYERS) do
			local lid = (p == 0) and info.proxy or (info.proxy == 0 and PLAYERS[p].proxy or (info.proxy == PLAYERS[p].proxy and 0 or info.proxy))
			add_entity(W, lid, "coop_player_avatar", nil, POS[q])
		end
		if server then
			-- the server mode: the world server (no player's map) and the player's machine on his split level
			W.coop.is_dedicated = function() return p == 0 end
			W.coop.levels = { split = function() return true end, level_of_player = function() return 2 end }
		end
	end
	for _, W in pairs(WORLDS) do
		modes.live(load_script(W, "coop_mode"), function(name) return load_script(W, name) end)
		start_world(W)
	end
	return WORLDS[0], WORLDS[1]
end

local MODES = {
	{ tag = "co-op client", server = false, window = 3000,
		decider = "the host, its level still precaching when he is live" },
	{ tag = "server player", server = true, window = 4000,
		decider = "the map server of his level, his join ended one LevelMap after the world's JoinComplete" },
}

for _, mode in ipairs(MODES) do
	local tag = mode.tag

	section(tag .. ": " .. mode.decider)
	do
		local H, A = session(mode.server)
		check(A.coop_mode.follows_world() == true and A.coop_mode.decides_world() == false,
			tag .. ": his machine follows the world, somebody else decides for him")
		local D = engines(A)
		local asked = {}
		local every = A.coop_route.every
		A.coop_route.every = function(ms, fn)
			asked[#asked + 1] = { ms = ms, fn = fn }
			return every(ms, fn)
		end
		local handlers = #(A.CB.actor_on_update or {})
		load_world(A, { bolt = 18 }, "bolt")
		A.coop_route.every = every
		check(A.NOT_LIVE == 0, tag .. ": the stock's first update while he loads makes none of his bolts (" .. A.NOT_LIVE .. ")")
		check(#asked == 1 and asked[1].ms > 0 and #(A.CB.actor_on_update or {}) == handlers,
			tag .. ": the re-make waits on the router's tick service, no actor_on_update of its own")
		-- right after live, no leased id yet: the decider still counts him joining
		run(A, mode.window)
		check(D.dropped == 0, tag .. ": no bolt goes out as a plain create while the decider drops his requests (" ..
			D.dropped .. " dropped)")
		check(arrived(A, "bolt") == 0, tag .. ": nothing is made before his first leased id")
		-- the decider ends his join and hands his lease a few seconds after live
		D.join_end()
		run(A, 1000)
		check(arrived(A, "bolt") == 19 and D.dropped == 0,
			tag .. ": his 18 bolts and the slot's one arrive once his ids come (" .. arrived(A, "bolt") .. ")")
		check(total(A.PLAIN) == 0 and A.LEASED.bolt == 19, tag .. ": every one of them under a leased id")
		check(lines(A, "own bolts made again after the join: 19") == 1, tag .. ": the re-make is told once, with its count")
		run(A, 30000)
		check(arrived(A, "bolt") == 19, tag .. ": nothing is made again later")
		check(A.coop_economy_mdata._stats().bolts_late == 0 and lines(A, "! own bolts") == 0,
			tag .. ": a wait of a few seconds is no news")
		check(lines(H, "own bolts") == 0, tag .. ": the decider of the world makes nothing of his")
	end

	section(tag .. ": a lease smaller than his bolts")
	do
		local _, A = session(mode.server)
		local D = engines(A)
		load_world(A, { bolt = 120, bolt_bullet = 2 }, "bolt")
		run(A, mode.window)
		D.join_end(8) -- a short lease: the decider's generator had few ids left
		run(A, 6000, function() D.top_up(4) end)
		check(arrived(A, "bolt") == 100 and arrived(A, "bolt_bullet") == 2,
			tag .. ": the slot's bolt and a section at most at the stock's limit arrive (" .. arrived(A, "bolt") .. " bolts, " ..
			arrived(A, "bolt_bullet") .. " bolt_bullet)")
		check(total(A.PLAIN) == 0 and D.dropped == 0,
			tag .. ": never more creates than leased ids: the rest waits for the ids the decider gives back")
	end

	section(tag .. ": the wait runs out")
	do
		local _, A = session(mode.server)
		local D = engines(A)
		load_world(A, { bolt = 18 }, "bolt")
		run(A, WAIT_MS + 5000)
		local st = A.coop_economy_mdata._stats()
		check(st.bolts_late == 1 and lines(A, "! own bolts: no leased id") == 1,
			tag .. ": a wait over " .. (WAIT_MS / 1000) .. " s is told with one line and counted (" .. tostring(st.bolts_late) .. ")")
		check(D.dropped == 0 and arrived(A, "bolt") == 0, tag .. ": and still nothing goes out without an id")
		local status = {}
		local log = A.coop_economy_core.log
		A.coop_economy_core.log = function(fmt, ...) status[#status + 1] = string.format(fmt, ...) end
		A.coop_economy_mdata.print_status()
		A.coop_economy_core.log = log
		local shown = false
		for _, s in ipairs(status) do shown = shown or s:find("own bolts waited", 1, true) ~= nil end
		check(shown, tag .. ": the status says so")
		-- the next lease is the next chance: they are made then, once
		D.join_end()
		run(A, 1000)
		check(arrived(A, "bolt") == 19 and total(A.PLAIN) == 0, tag .. ": the bolts arrive with the late lease (" ..
			arrived(A, "bolt") .. ")")
		check(lines(A, "own bolts made again after the join: 19") == 1, tag .. ": the late re-make is told")
		run(A, 30000, function() D.top_up(LEASE) end)
		check(arrived(A, "bolt") == 19 and lines(A, "! own bolts: no leased id") == 1 and A.coop_economy_mdata._stats().bolts_late == 1,
			tag .. ": made exactly once, the late wait told once")
	end

	section(tag .. ": another world while he still waits")
	do
		local _, A = session(mode.server)
		local D = engines(A)
		load_world(A, { bolt = 18 }, "bolt")
		run(A, 2000)
		D.new_world() -- the next load comes before his first lease: the hold of this world is void
		load_world(A, { bolt = 18 }, "bolt")
		run(A, mode.window)
		D.join_end()
		run(A, 3000)
		check(arrived(A, "bolt") == 19 and D.dropped == 0 and total(A.PLAIN) == 0,
			tag .. ": the next world makes them once under its own ids, not twice (" .. arrived(A, "bolt") .. ")")
	end
end

section("co-op host: his own bolts are the stock's")
do
	local H = session(false)
	H.MADE = 0
	H.alife_create_item = function(sec, to)
		if to ~= H.db.actor then return nil end
		H.MADE = H.MADE + 1
		return { id = 900 + H.MADE }
	end
	H.coop.lease_ids = function() error("the host asked for leased ids") end
	H.MDATA = { se_object = {}, bolts = { bolt = 4 }, bolt_slot = "bolt" }
	H.alife_storage_manager.on_before_load_state()
	stock_first_update(H)
	run(H, 5000)
	check(H.MADE == 5 and H.MDATA.bolts.bolt == 4, "the host's first update makes his four and the slot's one, once (" .. H.MADE .. ")")
	check(lines(H, "own bolts") == 0, "nothing of the player's re-make runs on the host")
end

print(string.format("%d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then os.exit(1) end
