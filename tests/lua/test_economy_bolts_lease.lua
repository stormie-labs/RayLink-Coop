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

local WAIT_MS = 20000 -- coop_economy_mdata BOLT_WAIT_MS: then the wait is told once and goes on for the next lease

-- his machine loads a world whose save carries his record of bolts, the host's own on top level; the stock's first update
-- runs while it loads, then he is live
local function load_world(W, bolts, slot)
	W.LIVE = false
	W.MDATA = { se_object = {}, bolts = { bolt = 40 }, bolt_slot = "bolt",
		coop_peer_mdata = { [501] = { name = "coop_player_avatar501", keys = { bolts = bolts, bolt_slot = slot } } } }
	W.alife_storage_manager.on_before_load_state()
	stock_bolts_first_update(W)
	W.LIVE = true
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
		local H, A = bolts_session(mode.server)
		check(A.coop_mode.follows_world() == true and A.coop_mode.decides_world() == false,
			tag .. ": his machine follows the world, somebody else decides for him")
		local D = lease_engines(A)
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
		run_frames(A, mode.window)
		check(D.dropped == 0, tag .. ": no bolt goes out as a plain create while the decider drops his requests (" ..
			D.dropped .. " dropped)")
		check(bolts_arrived(A, "bolt") == 0, tag .. ": nothing is made before his first leased id")
		-- the decider ends his join and hands his lease a few seconds after live
		D.join_end()
		run_frames(A, 1000)
		check(bolts_arrived(A, "bolt") == 19 and D.dropped == 0,
			tag .. ": his 18 bolts and the slot's one arrive once his ids come (" .. bolts_arrived(A, "bolt") .. ")")
		check(count_sum(A.PLAIN) == 0 and A.LEASED.bolt == 19, tag .. ": every one of them under a leased id")
		check(log_count(A, "own bolts made again after the join: 19") == 1, tag .. ": the re-make is told once, with its count")
		run_frames(A, 30000)
		check(bolts_arrived(A, "bolt") == 19, tag .. ": nothing is made again later")
		check(A.coop_economy_mdata._stats().bolts_late == 0 and log_count(A, "! own bolts") == 0,
			tag .. ": a wait of a few seconds is no news")
		check(log_count(H, "own bolts") == 0, tag .. ": the decider of the world makes nothing of his")
	end

	section(tag .. ": a lease smaller than his bolts")
	do
		local _, A = bolts_session(mode.server)
		local D = lease_engines(A)
		load_world(A, { bolt = 120, bolt_bullet = 2 }, "bolt")
		run_frames(A, mode.window)
		D.join_end(8) -- a short lease: the decider's generator had few ids left
		run_frames(A, 6000, function() D.top_up(4) end)
		check(bolts_arrived(A, "bolt") == 100 and bolts_arrived(A, "bolt_bullet") == 2,
			tag .. ": the slot's bolt and a section at most at the stock's limit arrive (" .. bolts_arrived(A, "bolt") .. " bolts, " ..
			bolts_arrived(A, "bolt_bullet") .. " bolt_bullet)")
		check(count_sum(A.PLAIN) == 0 and D.dropped == 0,
			tag .. ": never more creates than leased ids: the rest waits for the ids the decider gives back")
	end

	section(tag .. ": the wait runs out")
	do
		local _, A = bolts_session(mode.server)
		local D = lease_engines(A)
		load_world(A, { bolt = 18 }, "bolt")
		run_frames(A, WAIT_MS + 5000)
		local st = A.coop_economy_mdata._stats()
		check(st.bolts_late == 1 and log_count(A, "! own bolts: no leased id") == 1,
			tag .. ": a wait over " .. (WAIT_MS / 1000) .. " s is told with one line and counted (" .. tostring(st.bolts_late) .. ")")
		check(D.dropped == 0 and bolts_arrived(A, "bolt") == 0, tag .. ": and still nothing goes out without an id")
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
		run_frames(A, 1000)
		check(bolts_arrived(A, "bolt") == 19 and count_sum(A.PLAIN) == 0, tag .. ": the bolts arrive with the late lease (" ..
			bolts_arrived(A, "bolt") .. ")")
		check(log_count(A, "own bolts made again after the join: 19") == 1, tag .. ": the late re-make is told")
		run_frames(A, 30000, function() D.top_up(BOLT_LEASE) end)
		check(bolts_arrived(A, "bolt") == 19 and log_count(A, "! own bolts: no leased id") == 1 and A.coop_economy_mdata._stats().bolts_late == 1,
			tag .. ": made exactly once, the late wait told once")
	end

	section(tag .. ": another world while he still waits")
	do
		local _, A = bolts_session(mode.server)
		local D = lease_engines(A)
		load_world(A, { bolt = 18 }, "bolt")
		run_frames(A, 2000)
		D.new_world() -- the next load comes before his first lease: the hold of this world is void
		load_world(A, { bolt = 18 }, "bolt")
		run_frames(A, mode.window)
		D.join_end()
		run_frames(A, 3000)
		check(bolts_arrived(A, "bolt") == 19 and D.dropped == 0 and count_sum(A.PLAIN) == 0,
			tag .. ": the next world makes them once under its own ids, not twice (" .. bolts_arrived(A, "bolt") .. ")")
	end
end

section("co-op host: his own bolts are the stock's")
do
	local H = bolts_session(false)
	H.MADE = 0
	H.alife_create_item = function(sec, to)
		if to ~= H.db.actor then return nil end
		H.MADE = H.MADE + 1
		return { id = 900 + H.MADE }
	end
	H.coop.lease_ids = function() error("the host asked for leased ids") end
	H.MDATA = { se_object = {}, bolts = { bolt = 4 }, bolt_slot = "bolt" }
	H.alife_storage_manager.on_before_load_state()
	stock_bolts_first_update(H)
	run_frames(H, 5000)
	check(H.MADE == 5 and H.MDATA.bolts.bolt == 4, "the host's first update makes his four and the slot's one, once (" .. H.MADE .. ")")
	check(log_count(H, "own bolts") == 0, "nothing of the player's re-make runs on the host")
end

print(string.format("%d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then os.exit(1) end
