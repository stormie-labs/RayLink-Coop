-- Fresh encyclopedia unlocks survive a dropped pre-rejoin event and a rebuilt Lua state.
dofile("tests/lua/support/harness_quests.lua")
local modes = dofile("tests/lua/support/modes.lua")
local ARTICLE = "encyclopedia_devices_pda"
local NOTE = "encyclopedia__notes_stash"
local STASH = "coop_quests_pda_ency"
local PLAYER = {
	decides_world = function() return false end,
	leads_here = function() return false end,
	actor_is_player = function() return true end,
	is_player_mirror = function() return true end,
}

local function prepare(M, mode, stash, epoch, character)
	M.stash = stash or {}
	M.epoch = epoch or 1
	M.character = character or (500 + M.self_peer)
	M.live = true
	M.unlocked, M.news, M.signals = {}, {}, 0
	M.players = {
		{ id = 0, nick = "Host", is_self = M.self_peer == 0 },
		{ id = 1, nick = "Reader", is_self = M.self_peer == 1, avatar_id = 501 },
		{ id = 2, nick = "Observer", is_self = M.self_peer == 2, avatar_id = 502 },
	}
	if mode == "srv_world" then table.remove(M.players, 1) end
	local e = M.env
	local register = e.coop.sync.handler
	e.coop.sync.handler = function(...)
		M.handler_calls = (M.handler_calls or 0) + 1
		return register(...)
	end
	e.coop.world_epoch = function() return M.epoch end
	e.coop.server_link = function() return { nick = "Host" } end
	e.coop.to_host_id = function(id) return id == 0 and M.character or id end
	e.coop.is_live = function() return M.live end
	e.coop.stash_get = function(key)
		M.stash_reads = (M.stash_reads or 0) + 1
		return M.active and M.stash[key] or nil
	end
	e.coop.stash_set = function(key, value)
		if not M.active then return false end
		M.stash[key] = value
		return true
	end
	modes.install(load_script(M, "coop_mode"), mode, M.role == "client" and PLAYER or nil)
	local function open(s)
		if type(s) ~= "string" or #s == 0 or s == "unknown" or M.reject then return false end
		if M.unlocked[s] then return false end
		M.unlocked[s] = true
		e.actor_menu.set_notification()
		return true
	end
	e.actor_menu = { set_notification = function() M.signals = M.signals + 1 end }
	e.ui_pda_encyclopedia_tab = {
		is_unlocked_article = function(s) return M.unlocked[s] == true end,
		is_unlocked_note = function(s) return M.unlocked[s] == true end,
		unlock_article = open,
		unlock_note = open,
	}
	e.coop_quests_news = { show_article = function(s, nick)
		M.news[#M.news + 1] = { s = s, nick = nick }
	end }
	load_script(M, "coop_quests_core")
	load_script(M, "coop_trust")
	load_script(M, "coop_quests_pda").on_game_start()
	fire(M, "actor_on_first_update")
	return M
end

local function setup(mode)
	QUEUE, MACHINES = {}, {}
	local W = prepare(machine("host", 0), mode)
	local A = prepare(machine("client", 1), mode)
	local B = prepare(machine("client", 2), mode)
	return W, A, B
end

local function advance(M, ms)
	local elapsed = ms or 5100
	NOW = NOW + elapsed
	fake_sync.advance(elapsed)
	fake_sync.pump() -- native requests time out after the engine's 30 s, not the Lua retry gap
	fire(M, "actor_on_update")
end

local function reload(A, mode, epoch, character)
	for i, m in ipairs(MACHINES) do
		if m == A then table.remove(MACHINES, i) break end
	end
	A.sync_native.requests, A.sync_native.calls = {}, {}
	local M = prepare(machine("client", A.self_peer), mode, A.stash, epoch or A.epoch, character or A.character)
	M.sync_native.stats.requests = 0
	return M
end

local function sent(M) return count_sent(M, "quests.ency") + M.sync_native.stats.requests end
local function receive(M, t, from) M.handlers["quests.ency"](H.encode(t), from) end
local function dropped()
	local n = #QUEUE
	QUEUE = {}
	for _, m in ipairs(MACHINES) do
		n = n + #m.sync_native.outbox
		m.sync_native.outbox = {}
	end
	return n
end

for _, mode in ipairs(modes.names()) do
	if mode == "hostplay" or mode == "srv_world" then
		local label = mode .. ": "
		do
			local W, A, B = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			A.env.ui_pda_encyclopedia_tab.unlock_note(NOTE)
			check(A.sync_native.stats.requests == 2 and dropped() == 2 and not W.unlocked[ARTICLE],
				label .. "the world drops both native requests before the mover knows")
			check(type(A.stash[STASH]) == "string", label .. "fresh unconfirmed unlocks already live in the session stash")
			fire(A, "coop_on_world_leaving", mode == "hostplay" and 2 or 1)
			local A2 = reload(A, mode, mode == "hostplay" and 2 or 1)
			A2.live = false
			advance(A2)
			check(sent(A2) == 0 and not W.unlocked[ARTICLE], label .. "loading does not send around world readiness")
			A2.live = true
			advance(A2)
			pump()
			check(A2.unlocked[ARTICLE] and A2.unlocked[NOTE] and W.unlocked[ARTICLE] and W.unlocked[NOTE]
				and B.unlocked[ARTICLE] and B.unlocked[NOTE], label .. "rejoin restores both locally and delivers to authority and observer")
			check(#W.news == 1 and #B.news == 1 and #A2.news == 0 and A2.signals == 0,
				label .. "one observer article news, no sender news or repeated note signal")
			check(A2.stash[STASH] == nil, label .. "world confirmation releases the pending stash")
			local n = sent(A2)
			advance(A2)
			pump()
			check(sent(A2) == n, label .. "confirmation stops retries")
		end
		do
			local W, A, B = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			pump()
			-- A confirmation can be lost independently of the already committed world unlock.
			A.env.ui_pda_encyclopedia_tab.unlock_note(NOTE)
			-- Run the real handler, but lose the native request answer and its publications.
			local handler = W.sync_native.handlers["quests.ency"]
			check(type(handler) == "function", label .. "world registers the native encyclopedia handler")
			if handler then handler(1, { s = NOTE }) end
			dropped()
			fire(A, "coop_on_world_leaving", 1)
			local A2 = reload(A, mode)
			advance(A2)
			pump()
			check(W.unlocked[NOTE] and A2.unlocked[NOTE] and A2.stash[STASH] == nil,
				label .. "already committed world unlock confirms again after the original answer was lost")
			local news, signals = #B.news, B.signals
			receive(W, { s = ARTICLE }, 1)
			pump()
			check(#W.news == 1 and #B.news == news and B.signals == signals,
				label .. "duplicate event does not notify or fan out to observers again")
		end
		do
			local W, A, B = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			dropped()
			advance(A, 100)
			check(sent(A) == 1, label .. "no frame-by-frame retries")
			W.reject = true
			advance(A, 31000)
			pump()
			check(not W.unlocked[ARTICLE] and A.stash[STASH] ~= nil,
				label .. "authority that cannot apply gives no false confirmation")
			W.reject = false
			advance(A)
			pump()
			check(W.unlocked[ARTICLE] and B.unlocked[ARTICLE] and A.stash[STASH] == nil,
				label .. "retry completes when the world can apply")
		end
		do
			local W, A = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			dropped()
			receive(A, { s = ARTICLE }, 2)
			check(A.stash[STASH] ~= nil, label .. "another player cannot acknowledge the world's decision")
			receive(W, { s = "" }, 1)
			receive(W, { s = string.rep("a", 201) }, 1)
			receive(W, { s = ARTICLE }, 0x999)
			check(sent(W) == 0 and not W.unlocked[ARTICLE], label .. "malformed or untrusted requests neither apply nor confirm")
			fire(A, "coop_on_world_leaving", 1)
			local A2 = reload(A, mode, 1, 900)
			advance(A2)
			pump()
			check(not A2.unlocked[ARTICLE] and not W.unlocked[ARTICLE] and sent(A2) == 0 and A2.stash[STASH] == nil,
				label .. "another character cannot inherit pending unlocks")
		end
		do
			local W, A = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			dropped()
			fire(A, "coop_on_world_leaving", 2)
			local A2 = reload(A, mode, 3)
			advance(A2)
			check(not A2.unlocked[ARTICLE] and sent(A2) == 0 and A2.stash[STASH] == nil,
				label .. "a replaced world drops stale carry")
		end
		do
			local W, A = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			dropped()
			for _ = 1, 30 do
				advance(A, 31000)
				dropped()
			end
			check(sent(A) <= 10 and A.stash[STASH] == nil and has_log(A, "encyclopedia"),
				label .. "unanswered attempts are bounded and diagnosed")
			A.active = false
			advance(A)
			A.stash = {} -- the engine clears its stash at session end
			A.active = true
			advance(A)
			check(sent(A) <= 10, label .. "session teardown does not restart abandoned work")
		end
		do
			local W, A = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			local old
			for _, request in pairs(A.sync_native.requests) do old = request.fn end
			dropped()
			fire(A, "coop_on_world_leaving", 2)
			local A2 = reload(A, mode, 2)
			advance(A2)
			dropped()
			if old then old(true) end
			check(A2.stash[STASH] ~= nil, label .. "an old-load answer cannot clear the new world's pending unlock")
			advance(A2, 31000)
			pump()
			check(W.unlocked[ARTICLE] and A2.stash[STASH] == nil, label .. "a current-load world decision completes it")
		end
		do
			local W, A = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			local answer
			for _, request in pairs(A.sync_native.requests) do answer = request.fn end
			dropped()
			A.unlocked = {}
			A.character = 900
			if answer then answer(true) end
			check(not A.unlocked[ARTICLE] and A.stash[STASH] == nil,
				label .. "an answer for a prior character cannot apply before the next retry tick")
		end
		do
			local W, A = setup(mode)
			fire(A, "coop_on_world_leaving", 2)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			check(sent(A) == 0, label .. "last-frame unlock is kept without sending from the departing world")
			local A2 = reload(A, mode, 2)
			advance(A2)
			pump()
			check(W.unlocked[ARTICLE] and A2.unlocked[ARTICLE], label .. "a first unlock after the leaving callback survives")
		end
		do
			local W, A = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			dropped()
			for _ = 1, 14 do
				fire(A, "coop_on_world_leaving", 1)
				A = reload(A, mode)
				advance(A)
				dropped()
			end
			check(A.stash[STASH] == nil and sent(A) == 0,
				label .. "repeated Lua resets do not restart the attempt budget")
		end
		do
			local W, A = setup(mode)
			for i = 1, 140 do
				A.env.ui_pda_encyclopedia_tab.unlock_article("encyclopedia_test_" .. i)
			end
			dropped()
			local kept = A.env.coop_quests_core.des(A.stash[STASH])
			local newest, oldest = false, false
			for _, entry in ipairs(kept and kept.d or {}) do
				newest = newest or entry.s == "encyclopedia_test_140"
				oldest = oldest or entry.s == "encyclopedia_test_1"
			end
			check(kept and #kept.d <= 128 and newest and not oldest and has_log(A, "limit"),
				label .. "bounded queue retains new work and diagnoses eviction")
			local before = sent(A)
			advance(A)
			check(sent(A) - before <= 4, label .. "retry delivery has a per-tick traffic budget")
		end
		do
			local W, A = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			dropped()
			fire(A, "coop_on_world_leaving", 1)
			local A2 = reload(A, mode, 1, 0) -- Lua loads before the join maps its own actor to the host character
			check(A2.stash[STASH] ~= nil and not A2.unlocked[ARTICLE], label .. "early initialization keeps unresolved character carry")
			A2.character = 501
			advance(A2)
			pump()
			check(A2.unlocked[ARTICLE] and W.unlocked[ARTICLE] and has_log(A2, "restored 1 unconfirmed"),
				label .. "restoration waits for the real character identity and diagnoses once")
		end
		do
			local W, A = setup(mode)
			local handler = W.sync_native.handlers["quests.ency"]
			modes.install(W.env.coop_mode, "none")
			check(handler(1, { s = ARTICLE }) == false and not W.unlocked[ARTICLE],
				label .. "native registration before the world role does not authorize an early request")
			modes.install(W.env.coop_mode, mode)
			check(handler(1, { s = ARTICLE }) == true and W.unlocked[ARTICLE],
				label .. "the installed handler reads the current world role")
			check(handler(0x101, { s = NOTE }) == false and handler(1, false) == false
				and handler(1, { s = "" }) == false and handler(1, { s = string.rep("a", 201) }) == false,
				label .. "native requests retain sender and input validation")
			A.sync_native.host = true -- a former mirror now hosts in the same Lua state
			modes.install(A.env.coop_mode, mode)
			advance(A)
			check(type(A.sync_native.handlers["quests.ency"]) == "function", label .. "a former mirror registers when it becomes the world")
		end
		do
			local W, A = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_note(NOTE)
			dropped()
			-- The final allowed request must still be able to complete before its native callback.
			local kept = A.env.coop_quests_core.des(A.stash[STASH])
			kept.d[1].tries = 9
			A.stash[STASH] = A.env.coop_quests_core.ser(kept)
			local A2 = reload(A, mode)
			advance(A2)
			pump()
			check(W.unlocked[NOTE] and A2.unlocked[NOTE] and A2.stash[STASH] == nil and A2.signals == 0,
				label .. "the tenth attempt applies and confirms without repeating a note notification")
		end
		do
			local W, A = setup(mode)
			local registrations, reads = A.handler_calls, A.stash_reads
			for _ = 1, 20 do advance(A, 16) end
			check(A.handler_calls == registrations and A.stash_reads == reads,
				label .. "an idle mirror neither registers a handler nor reads the stash each frame")
		end
		do
			local W, A = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_note(NOTE)
			dropped()
			local kept = A.env.coop_quests_core.des(A.stash[STASH])
			kept.d[1].tries = 10
			A.stash[STASH] = A.env.coop_quests_core.ser(kept)
			local A2 = reload(A, mode)
			advance(A2)
			check(A2.unlocked[NOTE] and A2.signals == 0 and sent(A2) == 0 and A2.stash[STASH] == nil,
				label .. "expiry still restores the earned local note silently before ending delivery")
		end
		do
			local W, A = setup(mode)
			A.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			local answer
			for _, request in pairs(A.sync_native.requests) do answer = request.fn end
			dropped()
			A.stash, A.unlocked = {}, {} -- a new session at the same host, peer and character id
			answer(true)
			check(not A.unlocked[ARTICLE] and A.stash[STASH] == nil,
				label .. "the cleared engine stash fences a new session even when transport identity repeats")
		end
		do
			local W, A, B = setup(mode)
			W.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
			pump()
			check(A.unlocked[ARTICLE] and B.unlocked[ARTICLE] and W.stash[STASH] == nil,
				label .. "playing host or dedicated world keeps the existing publication path")
		end
	elseif mode == "srv_map" then
		QUEUE, MACHINES = {}, {}
		local map = prepare(machine("host", 0), mode)
		map.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
		local publication = last_sent(map, "quests.ency")
		check(publication and publication.s == ARTICLE and publication.n == "Reader"
			and map.sync_native.stats.requests == 0 and map.stash[STASH] == nil,
			"srv_map: map unlock keeps its existing event channel without local player carry")
	elseif mode == "none" then
		QUEUE, MACHINES = {}, {}
		local single = prepare(machine("host", 0), mode)
		single.env.ui_pda_encyclopedia_tab.unlock_article(ARTICLE)
		check(single.unlocked[ARTICLE] and sent(single) == 0 and single.stash[STASH] == nil,
			"none: single-player unlock is local and has no delivery state")
	end
end
print(string.format("== %d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then error("failures") end
