-- How far a PDA taskboard request may reach, per mode: the deciding process (the co-op host, a map server, a world server over
-- its far view) refuses a board request for an NPC farther from the player's character than the range the board scans with,
-- as that process reads the board's settings (pda_taskboard config.scanning_range, its MCM track 50..300 m), plus a small
-- margin for the time the request travels. A request beyond it is refused (a client's board names only NPCs in its range);
-- a dialog request keeps its own bound. Where the board's range cannot be read, the fixed bound of before stands.
-- Run: tools\test_lua.cmd quests_offer_board_range
dofile("tests/lua/support/harness_quests.lua")
local modes = dofile("tests/lua/support/modes.lua")

local REQ, LIST = "quests.offer_req", "quests.offer"
local PLAYER, NPC, BRIDGE = 1, 700, 0x101
local MARGIN_IN, MARGIN_OUT = 5, 20 -- m past the board's range: within the movement margin, beyond it

local function boot(M, mode)
	M.players = { { id = PLAYER, avatar_id = 500 } }
	M.new_obj(500, "coop_player_avatar", vec(0, 0, 0), { _stalker = true })
	M.npc = M.new_obj(NPC, "esc_m_trader", vec(5, 0, 0), { _stalker = true })
	M.npc_tasks = { [NPC] = { "stock_task" } }
	local api = M.env.coop
	if mode == "srv_world" then
		api.is_dedicated = function() return true end
		-- no bridge for the player yet: the world server answers over its far view
		api.levels = { bridge_of_player = function() return nil end, map_servers = function() return { { bridge = BRIDGE } } end }
		M.env.coop_srv_quests_far = {
			in_scope = function() return {} end,
			with_level_of = function(_, fn, ...) return fn(...) end,
		}
	elseif mode == "srv_map" then
		api.is_map_server = function() return true end
	elseif mode == "none" then
		M.active = false
	end
	local main = M.env.coop_main
	load_script(M, "coop_route")
	local codec = load_script(M, "coop_main")
	main.encode, main.decode = codec.encode, codec.decode
	M.env.coop_main = main
	modes.live(load_script(M, "coop_mode"), function(name) return load_script(M, name) end)
	load_script(M, "coop_quests_core").on_game_start()
	load_script(M, "coop_quests_offer").on_game_start()
	fire(M, "actor_on_first_update")
	return M
end

-- The board's settings as this process read them (pda_taskboard load_settings: config from its MCM); nil: no board here.
local function board(M, range)
	if range == nil then
		M.env.pda_taskboard = nil
	else
		M.env.pda_taskboard = { config = { scanning_range = range } }
	end
end

-- A request of the player for the NPC standing `dist` m from his character, as it reaches the deciding process: the player's
-- own (co-op host, world server) or relayed by the world server with his peer (map server). -> the answer sent, nil: none.
local function ask(M, mode, dist, is_board)
	NOW = NOW + 2000 -- past the gap between two requests about one NPC
	M.npc._pos = vec(dist, 0, 0)
	local before = #M.sent
	local t = { n = NPC, k = "dyn", q = 7, b = is_board ~= false or nil }
	if mode == "srv_map" then
		t._peer = PLAYER
		M.handlers[REQ](M.env.coop_main.encode(t), 0)
	else
		M.handlers[REQ](M.env.coop_main.encode(t), PLAYER)
	end
	local reply = M.sent[#M.sent]
	if #M.sent == before or reply.name ~= LIST then return nil end
	return M.env.coop_main.decode(reply.payload)
end

local function offered(t) return t ~= nil and t.e == nil and t.l == "stock_task" end
local function refused_far(t) return t ~= nil and t.e == "far" end

local function deciding(mode, label)
	local map = mode == "srv_map"
	local M = boot(machine(map and "client" or "host", map and BRIDGE or 0), mode)
	local trust = load_script(M, "coop_trust")
	trust._test.reset({ default = "log" })
	-- the board's widest range
	board(M, 300)
	check(offered(ask(M, mode, 250)), label .. ": range 300, an NPC at 250 m is offered (beyond the old fixed 200 m)")
	check(offered(ask(M, mode, 300 + MARGIN_IN)), label .. ": range 300, an NPC just past it (" .. (300 + MARGIN_IN)
		.. " m) is offered: he moved while the request travelled")
	check(refused_far(ask(M, mode, 300 + MARGIN_OUT)), label .. ": range 300, an NPC at " .. (300 + MARGIN_OUT)
		.. " m is refused as far")
	local st = trust.status().offer_request
	check(st and st.failed >= 1, label .. ": the far refusal is the trust guard's")
	-- a narrow range never refuses inside the 200 m floor (the player runs on while the request travels), and still
	-- refuses beyond it
	board(M, 100)
	check(offered(ask(M, mode, 100 + MARGIN_IN)), label .. ": range 100, an NPC at " .. (100 + MARGIN_IN) .. " m is offered")
	check(offered(ask(M, mode, 150)), label .. ": range 100, an NPC at 150 m is offered: inside the 200 m floor")
	check(refused_far(ask(M, mode, 230)), label .. ": range 100, an NPC at 230 m is refused as far")
	-- the dialog's bound is its own
	board(M, 300)
	check(refused_far(ask(M, mode, 50, false)), label .. ": a dialog request for an NPC at 50 m is refused as far")
	check(offered(ask(M, mode, 20, false)), label .. ": a dialog request for an NPC at 20 m is offered")
	-- the board's range cannot be read here: the fixed bound of before
	for _, cfg in ipairs({ "nil", "text", "zero" }) do
		if cfg == "nil" then board(M, nil) elseif cfg == "text" then board(M, "far") else board(M, 0) end
		check(offered(ask(M, mode, 190)) and refused_far(ask(M, mode, 250)),
			label .. ": no readable range (" .. cfg .. "): 190 m offered, 250 m refused, the fixed 200 m")
	end
end

local function offline()
	local solo = boot(machine("host", 0), "none")
	board(solo, 300)
	check(ask(solo, "none", 50) == nil and solo.gen_calls == nil, "single player: a remote request generates nothing")
	check(not solo.env.coop_quests_offer.request_offer(solo.npc, nil, true), "single player: the board sends no request")
end

local tests = {
	hostplay = function() deciding("hostplay", "co-op host") end,
	srv_world = function() deciding("srv_world", "world server over its far view") end,
	srv_map = function() deciding("srv_map", "map server") end,
	none = offline,
}
for _, name in ipairs(modes.names()) do
	print("== " .. name)
	MACHINES, QUEUE = {}, {}
	tests[name]()
end
print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
