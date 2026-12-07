-- Stand probe coop_zz_sidor.script (sidor_board_group, sidor_board_server): Sidorovich's tasks on a player's PDA board. Every
-- process logs the task generations it runs for Sidorovich (and for nobody else), tagged with what the process is; the wrap
-- is under coop_quests_offer's client wrapper, so on the player's machine a line means his machine made the list itself (no
-- answer of the decider to use). The asking player finds Sidorovich, comes within the dialog's reach when he is far, asks the
-- way the board's Refresh does (the plain build without the board: the way the dialog does) and logs the list he gets.
local probe = dofile("tests/lua/support/stand_probe.lua")
local check, case, vec = probe.check, probe.case, probe.vec

local function npc(id, name, pos)
	local o = { pos = pos or vec(0, 0, 0) }
	o.id = function() return id end
	o.name = function() return name end
	o.profile_name = function() return name end
	o.position = function() return o.pos end
	return o
end

-- coop_quests_offer's client wrapper, installed after the probe's (at the first update): the decider's fresh list when there
-- is one, else the stock generation under it
local function client_wrapper(f)
	local a = f.env.axr_task_manager
	local inner = a.generate_available_tasks
	a.generate_available_tasks = function(o, is_sim)
		local fresh = f.w.fresh[o:id()]
		if fresh then
			a.available_tasks[o:id()] = fresh
			return
		end
		return inner(o, is_sim)
	end
end

local function fixture(line, opts)
	opts = opts or {}
	local w = { objects = {}, byid = {}, requests = {}, asks = {}, fresh = {}, me = vec(0, 0, 0) }
	local sid = npc(912, "esc_m_trader", opts.far and vec(0, 0, 40) or vec(0, 0, 10))
	local other = npc(913, "esc_smart_terrain_5_7_loner_mechanic_stalker", vec(3, 0, 3))
	for _, o in ipairs({ sid, other }) do
		w.objects[#w.objects + 1] = o
		w.byid[o:id()] = o
	end
	w.sid = sid
	local a = { available_tasks = {} }
	-- the stock generation: what this process would offer by itself
	a.generate_available_tasks = function(o) a.available_tasks[o:id()] = opts.stock or { "esc_m_trader_task_1" } end
	if not opts.no_board then
		w.board = {
			get_nearby_npcs = function() return opts.board_npcs or { other, sid } end,
			refresh_tasks = function() for _, o in ipairs(opts.board_npcs or { other, sid }) do a.generate_available_tasks(o, false) end end,
		}
	end
	local f = probe.load("tools/stand/coop_zz_sidor.script", line, {
		db = { actor = { position = function() return w.me end } },
		level = {
			name = function() return "l01_escape" end,
			iterate_nearest = function(pos, r, fn)
				for _, o in ipairs(w.objects) do
					if o.pos:distance_to(pos) <= r and fn(o) then break end
				end
			end,
			object_by_id = function(id) return w.byid[id] end,
		},
		axr_task_manager = a,
		coop_quests_core = { live_player_mirror = function() return true end },
		coop_util = { module = function(name) return name == "pda_taskboard" and w.board or nil end },
		coop_quests_offer = {
			request_offers = function(npcs, done, board)
				w.asks[#w.asks + 1] = { npcs = npcs, done = done, board = board }
				return true
			end,
			print_status = function() end,
		},
		coop = { sync = { request = function(name, args) w.requests[#w.requests + 1] = { name = name, args = args } return true end } },
		coop_debug_client = { SCHEMA = 1 },
	})
	f.w = w
	client_wrapper(f)
	return f
end

local PLAYER = "-fsltx fsgame_t.ltx -coop_nick sidor_tester -coop_probe sidorp -coop_connect 127.0.0.1:1"

case("the board lists the decider's tasks", function()
	local f = fixture(PLAYER)
	check(f.has("[sidor-stand] armed: player") and f.callbacks.actor_on_update ~= nil, "the asking player is armed")
	f.run(21000)
	check(f.has("[sidor-stand] sidorovich 912 at 10.0 m") and #f.w.requests == 0, "Sidorovich found within the dialog's reach: no tp")
	f.run(500)
	local ask = f.w.asks[1]
	check(ask and ask.board == true and #ask.npcs == 2 and ask.npcs[2] == f.w.sid, "asked over the board's NPCs, as the board")
	f.w.fresh[912] = { "esc_m_trader_task_1", "esc_m_trader_task_2" }
	f.w.fresh[913] = {}
	ask.done()
	f.run(500)
	check(f.has("[sidor-stand] sidorovich lists 2 task(s): esc_m_trader_task_1,esc_m_trader_task_2 (path board)"), "the decider's list on his board")
	check(not f.has("player generation"), "his machine made no list itself")
	f.run(3500)
	check(f.has("[sidor-stand] done") and not f.has("FAIL"), "done")
end)

case("no answer of the decider", function()
	local f = fixture(PLAYER)
	f.run(21500)
	f.w.asks[1].done()
	f.run(500)
	check(f.has("[sidor-stand] player generation for 912 esc_m_trader, sim false: ok, 1 task(s): esc_m_trader_task_1"),
		"the stock list made on his machine is logged (the judge fails the path on it)")
	check(not f.has("generation for 913"), "the generations of other NPCs are not")
end)

case("no board: the dialog's way", function()
	local f = fixture(PLAYER, { no_board = true })
	f.run(21500)
	local ask = f.w.asks[1]
	check(ask and ask.board == nil and #ask.npcs == 1 and ask.npcs[1] == f.w.sid, "only Sidorovich, as his dialog asks")
	f.w.fresh[912] = { "esc_m_trader_task_1" }
	ask.done()
	f.run(500)
	check(f.has("[sidor-stand] sidorovich lists 1 task(s): esc_m_trader_task_1 (path dialog)"), "the decider's list for his dialog")
end)

case("a far Sidorovich", function()
	local f = fixture(PLAYER, { far = true })
	f.run(21000)
	local r = f.w.requests[1]
	check(r and r.name == "coop.dbg.self" and r.args.cmd == "tp" and r.args.v == 1 and math.abs(r.args.z - 38) < 0.01,
		"40 m away: the debug's tp to 2 m from him, on the player's side")
	check(#f.w.asks == 0, "no ask from afar")
	f.w.me = vec(0, 0, 38)
	f.run(1000)
	check(#f.w.asks == 1 and #f.w.requests == 1, "within reach: the ask, and one tp only")
end)

case("the board does not see him", function()
	local f = fixture(PLAYER, { board_npcs = {} })
	f.run(21500)
	check(f.has("[sidor-stand] FAIL ask: the board does not see Sidorovich among its 0 NPC(s)") and #f.w.asks == 0, "fails by name")
end)

case("the deciders", function()
	for line, who in pairs({ ["-fsltx fsgame_h.ltx -coop_host 27985 -dbg"] = "host", ["-fsltx x.ltx -coop_mapserver 2 -dbg"] = "map",
		["-fsltx fsgame_server.ltx -coop_dedicated 28019 -coop_new"] = "world" }) do
		local f = fixture(line)
		check(f.has("[sidor-stand] armed: " .. who) and f.callbacks.actor_on_update == nil, who .. ": logs generations, asks nothing")
		f.env.axr_task_manager.generate_available_tasks(f.w.sid, nil)
		check(f.has("[sidor-stand] " .. who .. " generation for 912 esc_m_trader, sim nil: ok, 1 task(s): esc_m_trader_task_1"),
			who .. ": its generation for Sidorovich is logged with its result")
	end
	local plain = fixture("-fsltx fsgame_t.ltx -coop_probe tb -coop_connect 127.0.0.1:1")
	check(not plain.has("armed"), "another probe's player is not armed")
end)

case("shared player waits before starting the board clock", function()
	local f = fixture("-coop_probe boltssidor")
	local done = false
	f.env.coop_zz_bolts = { completed = function() return done end }
	f.run(180000)
	check(f.has("armed: player") and not f.has("ready") and #f.w.asks == 0, "armed but waiting")
	done = true
	f.run(21500)
	check(#f.w.asks == 1, "asks after bolts")
end)

probe.summary()
