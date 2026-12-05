-- Stand probe coop_zz_skin.script (skinning_group, skinning_server; G.A.M.M.A.): the skinning of a killed mutant the game's
-- own way, step by step: a knife from the debug when none is there, the mutant from the debug at a vertex point near the
-- player and killed by the debug, the stock use of its body, the loot window's "loot all", and FDDA's "mutant_skin" animation
-- seen when lam2 queues it and when it starts. Each step that does not happen in its time fails by name.
local probe = dofile("tests/lua/support/stand_probe.lua")
local check, case, vec = probe.check, probe.case, probe.vec

local function object(id, section, pos)
	local o = { alive_now = true, pos = pos or vec(0, 0, 0) }
	o.id = function() return id end
	o.section = function() return section end
	o.alive = function() return o.alive_now end
	o.position = function() return o.pos end
	return o
end

local function fixture(opts)
	opts = opts or {}
	local w = { objects = {}, byid = {}, runs = {}, requests = {}, sent = {}, queued = {}, shown = false, looted = 0 }
	w.lam2 = not opts.no_lam2 and { add_action = function(a) w.queued[#w.queued + 1] = a end } or nil
	local knife = opts.knife and object(60, "wpn_knife") or nil
	local actor = { position = function() return vec(0, 0, 0) end,
		object = function(_, sec) return sec == "wpn_knife" and knife or nil end }
	local gui = { id = 700, IsShown = function() return w.shown end, OnButton_LootAll = function()
		w.looted = w.looted + 1
		if opts.fdda ~= false then
			-- FDDA's first part: its skinning action into lam2's queue
			w.lam2.add_action({ name = "mutant_skin", target = w.byid[700], on_enter = function() w.entered = true end })
		end
	end }
	local last
	local f = probe.load("tools/stand/coop_zz_skin.script", opts.line or "-fsltx fsgame_t.ltx -coop_probe skinp", {
		db = { actor = actor },
		level = {
			name = function() return "l01_escape" end,
			vertex_id = function(pos) last = pos return 42 end,
			vertex_position = function(lv) return lv == 42 and vec(last.x, last.y, last.z) or nil end,
			iterate_nearest = function(pos, r, fn)
				for _, o in ipairs(w.objects) do
					if o.pos:distance_to(pos) <= r and fn(o) then break end
				end
			end,
			object_by_id = function(id) return w.byid[id] end,
		},
		coop = {
			is_live = function() return true end,
			debug = { state = function() return { on = true } end },
			sync = { request = function(name, args, cb) w.requests[#w.requests + 1] = { name = name, args = args, cb = cb } return true end },
		},
		coop_debug_client = { SCHEMA = 1, run = function(id, ctx) w.runs[#w.runs + 1] = { id = id, ctx = ctx } return true end },
		coop_mods_core = {
			mod = function(name) return name == "lam2" and w.lam2 or nil end,
			wrap = function(tbl, key, _, make)
				if not tbl or type(tbl[key]) ~= "function" then return false end
				tbl[key] = make(tbl[key])
				return true
			end,
		},
		SendScriptCallback = function(name, a, b)
			w.sent[#w.sent + 1] = { name = name, a = a, b = b }
			if w.on_use then w.on_use(a, b) end
		end,
		ui_mutant_loot = { GUI = gui, loot_mutant = function(_, _, loot)
			w.rolls = (w.rolls or 0) + 1
			local count = w.roll_override or opts.roll
			if count then loot.mutant_part_flesh_eye = { count = count } end
		end },
	})
	f.w = w
	function f.add(o)
		w.objects[#w.objects + 1] = o
		w.byid[o:id()] = o
		return o
	end
	return f
end

case("the whole skinning", function()
	local f = fixture()
	f.run(500)
	check(f.has("[skin-stand] ready map=l01_escape"), "ready once live with the debug on")
	f.run(10000)
	check(#f.w.runs == 1 and f.w.runs[1].id == "spawn_item" and f.w.runs[1].ctx.sec == "wpn_knife" and f.w.runs[1].ctx.at == "inv",
		"no knife: one from the debug into the inventory")
	f.w.byid[60] = object(60, "wpn_knife")
	f.env.db.actor.object = function(_, sec) return sec == "wpn_knife" and f.w.byid[60] or nil end
	f.run(500)
	local spawn = f.w.requests[1]
	check(f.has("[skin-stand] knife wpn_knife here") and spawn and spawn.name == "coop.dbg.spawn", "then the mutant is asked")
	local a = spawn and spawn.args or {}
	check(a.v == 1 and a.cmd == "spawn_object" and a.sec == "flesh_normal" and a.at == "point" and a.lv == 42
		and math.abs(math.sqrt(a.x * a.x + a.z * a.z) - 3) < 0.01, "spawn_object at the vertex point 3 m from the player")
	f.add(object(700, "flesh_normal", vec(a.x, a.y, a.z)))
	f.run(500)
	check(#f.w.runs == 2 and f.w.runs[2].id == "kill" and f.w.runs[2].ctx.target_id == 700, "the mutant there is killed by the debug")
	f.w.byid[700].alive_now = false
	f.run(500)
	check(f.has("[skin-stand] flesh_normal 700 is dead") and #f.w.sent == 0, "dead: the body rests before its use")
	f.run(3500)
	local use = f.w.sent[1]
	check(use and use.name == "monster_on_actor_use_callback" and use.a == f.w.byid[700] and use.b == f.env.db.actor,
		"the stock use of the body by the actor")
	f.w.shown = true
	f.run(500)
	check(f.w.looted == 1 and f.has("[skin-stand] loot all pressed"), "the window opens: loot all")
	check(f.has("[skin-stand] animation mutant_skin queued for body 700") and #f.w.queued == 1, "FDDA's animation is queued")
	f.w.queued[1]:on_enter()
	check(f.w.entered and f.has("[skin-stand] animation mutant_skin plays for body 700"), "it starts, and FDDA's own start runs")
	f.run(500)
	check(f.has("[skin-stand] done: the skinning animation played") and not f.has("FAIL"), "done")
end)

case("no FDDA", function()
	local f = fixture({ no_lam2 = true })
	f.run(500)
	check(f.has("[skin-stand] FAIL ready: FDDA's lam2.add_action is not here") and not f.has("ready map="),
		"no lam2: the probe fails at once")
end)

case("the window does not open", function()
	local f = fixture({ knife = true })
	f.run(11000)
	check(#f.w.runs == 0 and f.has("knife wpn_knife here"), "a knife there: none asked")
	local a = f.w.requests[1].args
	f.add(object(700, "flesh_normal", vec(a.x, a.y, a.z)))
	f.run(500)
	f.w.byid[700].alive_now = false
	f.run(4000)
	check(#f.w.sent == 1, "the body is used")
	f.run(6000)
	check(f.has("[skin-stand] FAIL open: not done in 5 s") and f.w.looted == 0, "no window in 5 s: the open step fails by name")
	local late = {}
	f.env.ui_mutant_loot.loot_mutant("flesh_normal", 1, late, nil, true, f.w.byid[700])
	check(not next(late), "a pending roll loses authorization at the window timeout")
end)

case("no animation", function()
	local f = fixture({ knife = true, fdda = false })
	f.run(11000)
	local a = f.w.requests[1].args
	f.add(object(700, "flesh_normal", vec(a.x, a.y, a.z)))
	f.run(500)
	f.w.byid[700].alive_now = false
	f.run(4000)
	f.w.shown = true
	f.run(21000)
	check(f.has("[skin-stand] FAIL animation: not done in 20 s") and not f.has("plays for body"), "no animation in 20 s: fails by name")
end)

case("a mutant there before the ask", function()
	local f = fixture({ knife = true })
	f.add(object(650, "flesh_normal", vec(0, 0, 3))) -- where the player looks, 3 m away
	f.run(11000)
	check(#f.w.requests == 1, "the mutant is asked")
	f.run(1000)
	check(#f.w.runs == 0, "the one that was there before the ask is not taken")
	local a = f.w.requests[1].args
	f.add(object(700, "flesh_normal", vec(a.x, a.y, a.z)))
	f.run(500)
	check(#f.w.runs == 1 and f.w.runs[1].ctx.target_id == 700, "the one that came after the ask is")
end)

local function use_probe_body(f)
	f.run(11000)
	local a = f.w.requests[1].args
	local body = f.add(object(700, "flesh_normal", vec(a.x, a.y, a.z)))
	f.run(500)
	body.alive_now = false
	f.run(4000)
	return body
end

case("only the fresh UI roll for the probe corpse can seed loot", function()
	local f = fixture({ knife = true })
	local ui = f.env.ui_mutant_loot
	local body = use_probe_body(f)
	local outside = object(701, "flesh_normal")
	local other, creating, npc_roll, missing, loot, repeated = {}, {}, {}, {}, {}, {}
	ui.loot_mutant("flesh_normal", 1, other, nil, true, outside)
	ui.loot_mutant("flesh_normal", 1, creating, f.env.db.actor, false, body)
	ui.loot_mutant("flesh_normal", 1, npc_roll, f.env.db.actor, true, body)
	ui.loot_mutant("flesh_normal", 1, missing, nil, true, nil)
	ui.loot_mutant("flesh_normal", 1, loot, nil, true, body)
	ui.loot_mutant("flesh_normal", 1, repeated, nil, true, body)
	check(f.w.rolls == 6 and not next(other) and not next(creating) and not next(npc_roll) and not next(missing),
		"original rolls run and unrelated rolls stay empty")
	check(loot.mutant_part_flesh_meat and loot.mutant_part_flesh_meat.count == 1, "the fresh UI roll yields one meat part")
	check(not next(repeated), "the probe corpse can only receive one filler roll")
end)

local function grant_after_use(mode, line)
	local f = fixture({ knife = true, line = line })
	local ui = f.env.ui_mutant_loot
	local use_handle, reply, loot
	local handles = {}
	local game_object = newproxy(true)
	local mt = getmetatable(game_object)
	mt.__index = function(handle, key) return handles[handle][key] end
	mt.__eq = function()
		error("No such operator [__eq] defined in class [game_object]", 0)
	end
	local lookup = f.env.level.object_by_id
	f.env.level.object_by_id = function(id)
		local o = lookup(id)
		if not o then return nil end
		local handle = newproxy(game_object)
		handles[handle] = o
		return handle
	end
	f.w.on_use = function(body) use_handle = body end

	-- Exercise the real grant receiver with the UI's fresh-roll call.
	local core = setmetatable({
		coop = { to_local_id = function(id) return id == 4700 and 700 or nil end },
		coop_main = {
			decode = function(payload) return payload end,
			add_level_handler = function() end,
			add_event_handler = function(name, fn)
				if name == "core.mloot_state" then reply = fn end
			end,
		},
		coop_util = {
			logger = function() return function() end end,
			add_status = function() end,
			live_mirror = function() return true end,
			decides_in_session = function() return false end,
		},
		RegisterScriptCallback = function() end,
		level = f.env.level,
		ui_mutant_loot = ui,
		save_var = function() end,
		se_save_var = function() end,
		time_global = f.env.time_global,
		clsid = { crow = -1 },
	}, { __index = _G })
	ui.UIMutantLoot = {}
	ui.start = function(body, id, section, clsid)
		assert(id == 700 and body:id() == use_handle:id() and not rawequal(use_handle, body))
		loot = { mutant_part_flesh_eye = { count = 0 } }
		ui.loot_mutant(section, clsid, loot, nil, true, body)
		ui.GUI.id = id
		f.w.shown = (loot.mutant_part_flesh_meat or {}).count == 1
	end
	core._G = core
	setfenv(assert(loadfile("gamedata/scripts/coop_core_world_mloot.script")), core)()
	core.on_game_start()

	local body = use_probe_body(f)
	body.name = function() return "flesh_normal_700" end
	body.clsid = function() return 1 end
	check(use_handle and use_handle:id() == 700 and not f.w.shown and not f.w.rolls,
		mode .. ": the use precedes the grant and roll")
	f.w.shown, ui.GUI.id = true, 701
	f.run(500)
	check(f.w.looted == 0, mode .. ": Loot All waits for the probe corpse's window")
	f.w.shown = false

	local ok, err = pcall(reply, { id = 4700, v = 4 }, 0)
	check(ok, mode .. ": delayed grant runs the fresh roll" .. (ok and "" or " (" .. tostring(err) .. ")"))
	local part = loot and loot.mutant_part_flesh_meat
	check(f.w.rolls == 1 and part and part.count == 1,
		mode .. ": the granted empty roll yields one meat part")
	f.run(500)
	check(f.has("the loot window is open for body 700"), mode .. ": the matching window opens")
	if f.w.queued[1] then f.w.queued[1]:on_enter() end
	f.run(500)
	check(f.w.looted == 1 and f.count("animation mutant_skin plays for body 700") == 1
		and f.has("done: the skinning animation played"), mode .. ": Loot All and the animation run once")
	if not f.has("done: the skinning animation played") then return end

	local reused, after_done = object(700, "flesh_normal"), {}
	reused.alive_now = false
	f.w.byid[700] = reused
	ui.loot_mutant("flesh_normal", 1, after_done, nil, true, f.env.level.object_by_id(700))
	check(not next(after_done), mode .. ": a later corpse reusing ID 700 stays empty after completion")
end

case("Co-op player fills an empty roll after the host grants use", function()
	grant_after_use("Co-op", "-coop_connect 127.0.0.1:28000 -coop_probe skinp")
end)

case("Server player fills an empty roll after the map server grants use", function()
	grant_after_use("Server", "-coop_connect 127.0.0.1:28000 -coop_operator token -coop_probe skinp")
end)

case("the roll hook cannot attach", function()
	local f = fixture({ knife = true })
	f.env.ui_mutant_loot.loot_mutant = nil
	use_probe_body(f)
	check(#f.w.sent == 0 and f.has("FAIL settle: ui_mutant_loot.loot_mutant is not here"),
		"an unavailable roll hook fails before the corpse use callback")
end)

case("an existing positive roll is preserved", function()
	local f = fixture({ knife = true, roll = 2 })
	local body = use_probe_body(f)
	local loot = {}
	f.env.ui_mutant_loot.loot_mutant("flesh_normal", 1, loot, nil, true, body)
	check(loot.mutant_part_flesh_eye.count == 2 and not loot.mutant_part_flesh_meat, "a positive roll does not get a filler part")
	f.w.roll_override = 0
	local second = {}
	f.env.ui_mutant_loot.loot_mutant("flesh_normal", 1, second, nil, true, body)
	check(not second.mutant_part_flesh_meat, "a positive fresh roll also consumes the authorization")
end)

probe.summary()
