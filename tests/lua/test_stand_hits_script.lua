-- Stand probe coop_zz_hits.script (hits_group, hits_server): the shooter takes the same firing line as single player and
-- fires real rifle shots at fresh targets. The process where hits apply holds each dog and records its first impact for the
-- same-bone comparison. The stock binder model also checks that the capture prevents the dogs from charging the shooter.
local probe = dofile("tests/lua/support/stand_probe.lua")
local check, case, vec = probe.check, probe.case, probe.vec

local DOG, RIFLE, AMMO = "pseudodog_normal", "wpn_ak74", "ammo_5.45x39_fmj"
local AIM_BONE, AIM_ID = "bip01_spine1", 12 -- the bone the shooter aims at, and its id on the fixture dog's model
local TARGETS = 10 -- the dogs of every run
local CLEAR_M = 100
local WAIT_CLEAR_MS = 30000
local RANGE = vec(-82.6, -21.7, -225.4)
local TARGET = vec(-68.6, -21.5, -231.0)
local FIRST_LINE = "[hits-stand] firing line shooter -82.600 -21.700 -225.400, target -68.600 -21.500 -231.000"

local function object(id, section, pos)
	local o = { alive_now = true, pos = pos or vec(0, 0, 0), health = 1 }
	o.id = function() return id end
	o.section = function() return section end
	o.alive = function() return o.alive_now end
	o.position = function() return o.pos end
	o.name = function() return section .. id end
	return o
end

local function fixture(line, opts)
	opts = opts or {}
	local w = { inv = {}, objects = {}, byid = {}, runs = {}, requests = {}, created = {}, presses = 0, looks = 0, tps = {},
		kill_after = opts.kill_after or 5, mag = opts.mag or 30, ammo_type = opts.ammo_type or 0, released = 0,
		sent_away = {}, aimed_at = {} }
	local env = {}
	local actor = object(0, "actor", vec(0, 0, 0))
	actor.object = function(_, sec) return w.inv[sec] end
	actor.move_to_slot = function(_, o, slot) w.slotted = { o = o, slot = slot } end
	actor.activate_slot = function(_, n) if n == 3 and w.slotted and w.slotted.slot == 3 then w.active = w.slotted.o end end
	actor.active_item = function() return w.active end
	actor.game_vertex_id = function() return 7 end
	actor.actor_look_at_point = function(_, p) w.looks, w.look = w.looks + 1, p end
	actor.set_actor_position = function(_, p)
		actor.pos = vec(p.x, p.y, p.z)
		w.tps[#w.tps + 1] = { x = p.x, y = p.y, z = p.z, how = "stock" }
	end
	w.actor = actor
	local function add(o)
		w.objects[#w.objects + 1] = o
		w.byid[o:id()] = o
		return o
	end
	w.add = add
	local function item(sec)
		local o = add(object(100 + #w.created, sec))
		w.created[#w.created + 1] = sec
		if sec == RIFLE then
			o.get_ammo_in_magazine = function() return w.mag end
			o.get_ammo_type = function() return w.ammo_type end
		end
		w.inv[sec] = o
		return o
	end
	-- a dog; online = it comes online the way the game spawns it (the binder's net spawn callback)
	local function dog(id, pos, online)
		local d = add(object(id, DOG, vec(pos.x, pos.y, pos.z)))
		d.bone_position = function(_, bone)
			w.aimed_at[bone] = (w.aimed_at[bone] or 0) + 1
			return bone == AIM_BONE and vec(d.pos.x, d.pos.y + 0.6, d.pos.z) or nil
		end
		-- the engine's bone lookup on the dog's model (65535: no such bone)
		d.bone_id = function(_, name)
			if opts.no_bone_ids then return 65535 end
			return name == AIM_BONE and AIM_ID or 65535
		end
		d.get_script = function() return d.captured end
		d.action = function() return d.act end
		d.set_enemy_callback = function(_, fn) d.enemy_cb = fn end
		if opts.patrol then d.captured, d.act = true, "patrol" end
		-- the engine's enemy choice: the shooter's character near it, unless its enemy callback says he is none
		d.get_enemy = function()
			local target = w.shooter_body or actor
			if not d.alive_now or target.pos:distance_to(d.pos) > 60 then return nil end
			if d.enemy_cb and d.enemy_cb(d, target) ~= true then return nil end
			return target
		end
		local spawned = env.f and env.f.callbacks.monster_on_net_spawn
		if online and spawned then spawned(d, {}) end
		return d
	end
	w.wild_dog = function(id, pos) return dog(id, pos, true) end
	local function dog_at(pos, online)
		local id = 300 + (w.dogs_spawned or 0)
		w.dogs_spawned, w.target_presses = id - 299, 0
		w.dog = dog(id, pos, online)
		return w.dog
	end
	w.dog_at = dog_at
	-- The stock monster binder where the dog's AI runs, each frame after the scripts' updates (bind_monster.script
	-- generic_object_binder:update): its monster_on_update callback first, then a capture is released while the monster has
	-- an enemy, and a free dog with an enemy charges him and darts around him.
	local function binder(d)
		local updated = env.f.callbacks.monster_on_update
		if updated then updated(d, {}) end
		local enemy = d.get_enemy()
		if not enemy then return end
		if d.captured then w.released = w.released + 1 end
		d.captured, d.act = false, nil
		local dx, dz = enemy.pos.x - d.pos.x, enemy.pos.z - d.pos.z
		local len = math.sqrt(dx * dx + dz * dz)
		if len > 2 then
			d.pos = vec(d.pos.x + 0.5 * dx / len, d.pos.y, d.pos.z + 0.5 * dz / len)
		else
			w.dart = -(w.dart or 0.5)
			d.pos = vec(d.pos.x + w.dart, d.pos.y, d.pos.z)
		end
	end
	local where_ai_runs = opts.binder
	if where_ai_runs == nil then
		where_ai_runs = line:find("-zz_hits sp", 1, true) or line:find("hitsh", 1, true) or line:find("-coop_mapserver", 1, true)
	end
	local last
	local f = probe.load("tools/stand/coop_zz_hits.script", line, {
		db = { actor = actor },
		key_bindings = { kWPN_FIRE = 5, kWPN_RELOAD = 6 },
		SYS_GetParam = function(kind, sec, key, default)
			assert(kind == 2 and sec == AMMO and key == "box_size")
			return opts.box_size or 15
		end,
		bind_to_dik = function(a, index) return index == -1 and 1000 + a or 0 end,
		coop_util = { module = function(name) return name == "grok_bo" and opts.grok_bo or nil end },
		se_load_var = opts.se_load_var,
		IsStalker = function(o) return o:section() == "stalker" end,
		IsMonster = function(o) return o:section() == DOG or o:section() == "flesh" end,
		IsAnomaly = function(o) return o:section():find("^zone_") ~= nil end,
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
			get_game_difficulty = function() return 1 end,
			press_action = function(key)
				if key ~= 1005 then return end
				w.presses = w.presses + 1
				w.target_presses = (w.target_presses or 0) + 1
				-- a shot that hits: where hits apply the engine runs the monster's hit callback with the shooter
				local hit, death = env.f.callbacks.monster_on_hit_callback, env.f.callbacks.monster_on_death_callback
				local d = w.dog
				if d and d.alive_now and hit then
					d.health = d.health - 0.2
					-- the bone the shot lands on: opts.bone_of(dog number, its press number), else the aimed one
					local bone = opts.bone_of and opts.bone_of(w.dogs_spawned, w.target_presses) or AIM_ID
					hit(d, 0.2, vec(), w.shooter_body or actor, bone)
					if w.target_presses >= w.kill_after then
						d.alive_now = false
						death(d, w.shooter_body or actor)
					end
				elseif d and d.alive_now and w.target_presses >= w.kill_after then
					d.alive_now = false -- the decider's death reaches the shooter's machine
				end
			end,
			release_action = function(key) if key == 1005 then w.fire_released = (w.fire_released or 0) + 1 end end,
		},
		alife_create_item = function(sec, owner) assert(owner == actor) return item(sec) end,
		alife_create = function(sec, pos, lv, gv)
			w.alife = { sec = sec, lv = lv, gv = gv }
			return dog_at(pos, true)
		end,
		xr_logic = {
			mob_capture = function(o, reset) o.captured, o.act = true, not reset and o.act or nil end,
			mob_release = function(o) o.captured, o.act = false, nil end,
		},
		anim = setmetatable({ stand_idle = 1 }, { __call = function(_, x) return { anim = x } end }),
		cond = setmetatable({ time_end = 2 }, { __call = function(_, x, ms) return { cond = x, ms = ms } end }),
		look = setmetatable({ direction = 3 }, { __call = function(_, kind, facing)
			assert(kind == 3)
			return facing
		end }),
		action = function(o, _, facing) o.act, o.facing = true, facing end,
		axr_main = { config = { w_value = function(_, a, b, c) w.mcm = { a, b, c } end, save = function() w.saved = true end } },
		coop = {
			is_live = function() return true end,
			to_host_id = function(id) return id end,
			debug = { state = function() return { on = true } end },
			players = function() return opts.players or {} end,
			sync = { request = function(name, args, cb)
				w.requests[#w.requests + 1] = { name = name, args = args }
				if name == "coop.dbg.target" and args.cmd == "release" then
					-- the debug's release: the authority takes the object out of the world
					w.sent_away[#w.sent_away + 1] = args
					local o = opts.release_works and w.byid[args.t]
					if o then o.alive_now = false end
					cb(opts.release_works == true, opts.release_works and "deleted" or "refused")
				elseif name == "coop.dbg.self" and args.cmd == "tp" then
					w.tps[#w.tps + 1] = { x = args.x, y = args.y, z = args.z, how = "debug" }
					if opts.tp_moves ~= false then actor.pos = vec(args.x, args.y, args.z) end
					cb(opts.tp_moves ~= false, "teleported")
				elseif opts.decider_makes_dog then
					dog_at(vec(args.x, args.y, args.z), true)
				end
				return true
			end },
		},
		coop_mode = { where = function() return "here" end },
		coop_debug_client = { SCHEMA = 1, run = function(id, ctx)
			w.runs[#w.runs + 1] = { id = id, ctx = ctx }
			for _ = 1, ctx.n do item(ctx.sec) end
			return true
		end },
	})
	env.f = f
	f.w = w
	local run = f.run
	function f.run(ms)
		local stop = f.now + ms
		while f.now < stop do
			run(50, 50)
			if w.before_binder then w.before_binder() end
			if where_ai_runs then
				for _, o in ipairs(w.objects) do
					if o:section() == DOG and o.alive_now then binder(o) end
				end
			end
			if w.on_frame then w.on_frame() end
		end
	end
	-- runs until cond() holds, at most ms; true when it held
	function f.until_(cond, ms)
		local stop = f.now + ms
		while f.now < stop do
			if cond() then return true end
			f.run(50)
		end
		return cond()
	end
	return f
end

-- the Loners of the village around where he starts
local function village(f)
	for i, p in ipairs({ vec(5, 0, 5), vec(-8, 0, 12), vec(0, 0, 30), vec(20, 0, -15) }) do
		f.w.add(object(700 + i, "stalker", p))
	end
end

local function nearest_creature(f, pos)
	local best = math.huge
	for _, o in ipairs(f.w.objects) do
		if (o:section() == "stalker" or o:section() == "flesh" or (o:section() == DOG and o ~= f.w.dog)) and o.alive_now then
			best = math.min(best, o.pos:distance_to(pos))
		end
	end
	return best
end

case("single player: the whole count", function()
	local f = fixture("-fsltx fsgame_s.ltx -zz_hits sp -silent_error_mode -start server(all/single/alife/new) client(localhost)")
	village(f)
	local wild = f.w.wild_dog(399, vec(0, 0, 25)) -- a dog of the map near the start
	check(f.has("[hits-stand] armed: shooter where hits apply") and f.callbacks.monster_on_hit_callback ~= nil,
		"single player: the shooter, and the hits apply here")
	check(f.w.mcm and f.w.mcm[2] == "npe/general/enable" and f.w.mcm[3] == false and f.w.saved, "G.A.M.M.A.'s tutorials off")
	f.run(19000)
	check(#f.w.created == 0 and #f.w.tps == 0, "nothing before 20 s")
	check(f.has("[hits-stand] authority holds the dog 399 at 25.0 m"), "a dog near the shooter is held where hits apply")
	f.run(2000)
	local boxes = 0
	for i = 2, #f.w.created do if f.w.created[i] == AMMO then boxes = boxes + 1 end end
	-- G.A.M.M.A.'s box of 5.45 FMJ holds 15: 200 rounds are 14 boxes, enough for ten dogs at the most shots a run has needed
	check(f.w.created[1] == RIFLE and boxes == 14 and boxes == #f.w.created - 1 and #f.w.runs == 0,
		"the rifle and 200 rounds of its ammo by the stock calls, not the session's debug (" .. boxes .. " box(es))")
	check(f.w.slotted and f.w.slotted.slot == 3 and f.w.active == f.w.inv[RIFLE], "the rifle into its slot and in hand")
	check(#f.w.tps == 1 and f.w.tps[1].how == "stock" and f.w.alife == nil, "then he moves by the stock teleport, before any dog")
	local spot = vec(f.w.tps[1].x, f.w.tps[1].y, f.w.tps[1].z)
	check(nearest_creature(f, spot) > CLEAR_M, "to a spot with nobody within 100 m (" .. nearest_creature(f, spot) .. " m)")
	check(f.until_(function() return f.w.alife ~= nil end, 8000), "the dog is made once the spot is seen empty")
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 is empty: nobody within 100 m, no anomaly within 25 m"), "the spot is named")
	check(f.has("[hits-stand] authority lets the dog 399 go: 265 m from the shooter"), "the map's dog is let go once he moved")
	check(wild.captured == false and wild.enemy_cb == nil, "released to its own AI")
	check(f.w.alife.sec == DOG and f.w.alife.lv == 42 and f.w.alife.gv == 7, "the dog by the stock call at the vertex")
	check(math.abs(f.w.dog.pos:distance_to(f.w.actor.pos) - 15.08) < 0.01, "15 m from the shooter")
	f.run(500)
	check(f.w.dog.captured == true and f.w.dog.act == true and f.has("[hits-stand] authority holds the dog 300 at 15.1 m from the shooter, difficulty 1"),
		"held still where hits apply")
	check(f.w.dog.facing:distance_to(vec(0.371391, 0, 0.928477)) < 0.00001, "the authority turns the target broadside to the firing line")
	check(f.w.dog.enemy_cb ~= nil and f.w.dog.enemy_cb(f.w.dog, f.w.actor) == false and f.w.dog.get_enemy() == nil,
		"the held dog judges nobody its enemy")
	f.run(2500)
	check(f.has("[hits-stand] the dog 300 stands at 15.1 m") and f.w.released == 0, "the binder keeps the capture: it stands, the shots start")
	f.run(110000)
	check(f.w.presses == 5 * TARGETS and f.w.looks >= 5 * TARGETS and f.w.look and math.abs(f.w.look.y - (TARGET.y + 0.6)) < 0.01,
		"five shots per dog, each aimed at the chest")
	check(f.count("[hits-stand] hit 5 by the shooter: 0.200000 off, bone 12") == TARGETS, "each hit of the shooter counted")
	check(f.count("[hits-stand] dead after 5 hit(s) by the shooter, 0 by others, at 15.1 m, difficulty 1") == TARGETS, "the count at each death")
	check(f.count(", sample target ") == TARGETS and f.has("[hits-stand] shooter done: 50 shot(s) on 10 target(s)") and not f.has("FAIL"), "done")
end)

-- the shots of each dog land on these bones in turn: the aimed one only on the third shot
local function strays_first(_, press)
	return ({ 21, 0, AIM_ID, 21, AIM_ID })[press] or AIM_ID
end

case("single player: the sample of each dog is its first impact on the aimed bone", function()
	local f = fixture("-zz_hits sp", { bone_of = strays_first })
	check(f.until_(function() return f.has("shooter done:") end, 140000), "the shooter finishes")
	check(f.w.aimed_at[AIM_BONE] == f.w.looks and f.w.looks >= 5 * TARGETS, "every shot is aimed at " .. AIM_BONE)
	local asked = 0
	for _ in pairs(f.w.aimed_at) do asked = asked + 1 end
	check(asked == 1, "and at no other bone")
	check(f.count(", sample target ") == TARGETS, "one sample per dog (" .. f.count(", sample target ") .. ")")
	check(f.count("[hits-stand] hit 3 by the shooter: 0.200000 off, bone 12, health 0.400000, dist 15.") == TARGETS
		and f.count(", sample target ") == f.count("hit 3 by the shooter"), "each sample is the third hit, the first on the aimed bone")
	check(f.count("bone 21, health") == 2 * TARGETS and f.count("bone 0, health") == TARGETS, "the impacts on other bones are logged")
	for _, l in ipairs(f.log) do
		if l:find(", sample target ", 1, true) and not l:find(" bone 12,", 1, true) then check(false, "a sample off the aimed bone: " .. l) end
	end
	check(f.count(" hit 5 by the shooter: 0.200000 off, bone 12") == TARGETS
		and f.count(" hit 5 by the shooter: 0.200000 off, bone 12, health 0.000000, dist 15.") == TARGETS
		and not f.last(" hit 5 by the shooter"):find("sample", 1, true), "a later aimed impact is no second sample")
	check(f.has("[hits-stand] target 300: the aimed bone bip01_spine1 is bone 12"), "the aimed bone's id is named per target")
	check(f.count("[hits-stand] stray impacts: ") == 1
		and f.has("[hits-stand] stray impacts: 20 on bone(s) 0, 21; 0 of 10 target(s) without an impact on the aimed bone"),
		"the impacts on other bones before each sample are counted in one summary (" .. tostring(f.last("stray impacts")) .. ")")
	check(f.has("[hits-stand] shooter done: 50 shot(s) on 10 target(s)") and not f.has("FAIL"), "every dog of the run is shot")
end)

case("a dog never hit on the aimed bone within the bound is a failed trial, and the next dog is shot", function()
	-- the first dog takes eight impacts on another bone and lives on; the ninth lands on the aimed bone but is past the bound
	local f = fixture("-zz_hits sp", { kill_after = 10, bone_of = function(dog, press)
		if dog == 1 then return press <= 8 and 21 or AIM_ID end
		return AIM_ID
	end })
	check(f.until_(function() return f.has("shooter done:") end, 240000), "the shooter finishes")
	check(f.has("[hits-stand] target 300: no impact on the aimed bone bip01_spine1 (bone 12) in 8 hit(s), bones hit: 21"),
		"the failed trial is named with the bones it hit (" .. tostring(f.last("no impact")) .. ")")
	check(f.has("[hits-stand] hit 9 by the shooter: 0.200000 off, bone 12") and not f.last("hit 9 by the shooter"):find("sample", 1, true)
		and not f.has("sample target 300"), "an aimed impact past the bound is not a sample")
	check(f.count(", sample target ") == TARGETS - 1 and f.has("sample target 301"), "the other dogs give their samples")
	check(f.has("[hits-stand] stray impacts: 8 on bone(s) 21; 1 of 10 target(s) without an impact on the aimed bone"),
		"the summary counts the strays and the failed trial (" .. tostring(f.last("stray impacts")) .. ")")
	check(f.has("[hits-stand] shooter done: 100 shot(s) on 10 target(s)") and not f.has("FAIL"), "the run goes on to the last dog")
end)

case("a dog that dies before an impact on the aimed bone is a failed trial", function()
	local f = fixture("-zz_hits sp", { bone_of = function(dog) return dog == 2 and 0 or AIM_ID end })
	check(f.until_(function() return f.has("shooter done:") end, 140000), "the shooter finishes")
	local failed, dead
	for i, l in ipairs(f.log) do
		if l:find("target 301: no impact on the aimed bone bip01_spine1 (bone 12) in 5 hit(s), bones hit: 0", 1, true) then failed = i end
		if l:find("dead after 5 hit(s) by the shooter, 0 by others, at 15.1 m, difficulty 1, target 301", 1, true) then dead = i end
	end
	check(failed and dead and failed < dead, "the failed trial is named before its death line")
	check(f.count(", sample target ") == TARGETS - 1 and not f.has("sample target 301"), "it gives no sample")
	check(f.has("[hits-stand] stray impacts: 5 on bone(s) 0; 1 of 10 target(s) without an impact on the aimed bone"), "the summary")
end)

case("a dog without the aimed bone fails the probe by name", function()
	local f = fixture("-zz_hits sp", { no_bone_ids = true })
	check(f.until_(function() return f.has("[hits-stand] FAIL ") end, 60000)
		and f.has("[hits-stand] FAIL aim: the target 300 has no bone bip01_spine1"), "named (" .. tostring(f.last("FAIL")) .. ")")
	check(f.count(", sample target ") == 0, "and no sample")
end)

case("the binder model: a capture alone does not hold a dog that has an enemy", function()
	-- what the hold is tested against: capturing again every frame without the enemy callback leaves the dog under its own AI
	-- between the binder's release and the next capture (the shooter's role holds nothing: the frames' captures are the test's)
	local f = fixture("-fsltx fsgame_t.ltx -coop_probe hitsp", { binder = true })
	local d = f.w.wild_dog(302, vec(0, 0, 15))
	f.w.before_binder = function()
		if not d.captured then d.captured, d.act = true, true end
	end
	f.run(2000)
	local moved = d.pos:distance_to(vec(0, 0, 15))
	check(f.w.released >= 30 and moved > 5, "released at each binder update, it charges the shooter (" .. f.w.released .. " releases, "
		.. moved .. " m)")
end)

case("a session's shooter", function()
	local f = fixture("-fsltx fsgame_t.ltx -coop_nick hits_tester -coop_probe hitsp", { decider_makes_dog = true })
	village(f)
	check(f.callbacks.monster_on_hit_callback == nil and f.has("[hits-stand] armed: shooter "), "the shooter's machine counts nothing")
	f.run(21000)
	check(#f.w.runs == 2 and f.w.runs[1].id == "spawn_item" and f.w.runs[1].ctx.sec == RIFLE and f.w.runs[1].ctx.at == "inv"
		and f.w.runs[2].ctx.sec == AMMO and f.w.runs[2].ctx.n == 14, "the rifle and 14 ammo boxes (200 rounds) from the debug")
	local tp = f.w.requests[1]
	check(tp and tp.name == "coop.dbg.self" and tp.args.cmd == "tp" and tp.args.v == 1 and #f.w.tps == 1 and f.w.tps[1].how == "debug",
		"he moves by the debug's tp")
	check(tp and vec(tp.args.x, tp.args.y, tp.args.z):distance_to(RANGE) < 0.01, "to the same spot as single player's")
	check(f.has("[hits-stand] tp answer: true teleported"), "the answer is logged")
	check(f.until_(function() return #f.w.requests >= 2 end, 8000), "then the dog is asked")
	local r = f.w.requests[2]
	check(r and r.name == "coop.dbg.spawn" and r.args.cmd == "spawn_object" and r.args.sec == DOG and r.args.at == "point"
		and r.args.lv == 42 and r.args.v == 1 and vec(r.args.x, r.args.y, r.args.z):distance_to(TARGET) < 0.01, "the dog from the debug at the vertex point 15 m from the spot")
	f.run(110000)
	check(f.w.presses == 5 * TARGETS and f.count("[hits-stand] the dog is dead on the shooter's machine after 5 shot(s)") == TARGETS,
		"the shooter fires at each dog until it dies, at every dog of the run: his machine does not see the bone a shot lands on")
	check(f.w.aimed_at[AIM_BONE] == f.w.looks and f.w.looks >= 5 * TARGETS, "every shot is aimed at " .. AIM_BONE)
	check(f.has("shooter done: 50 shot(s) on 10 target(s)"), "the session shooter finishes all ten trials")
end)

case("a spot that is not empty once he is there", function()
	local f = fixture("-zz_hits sp")
	village(f)
	local came = false
	f.w.on_frame = function()
		-- a stalker of the map comes online near the first spot once he arrives, and stays
		if not came and #f.w.tps == 1 and f.w.actor.pos:distance_to(RANGE) < 0.01 then
			came = true
			f.w.add(object(777, "stalker", vec(RANGE.x, RANGE.y, RANGE.z + 40)))
		end
	end
	f.run(22000)
	check(f.until_(function() return f.has(" waits: ") end, 5000)
		and f.has("[hits-stand] the spot -82.6 -21.7 -225.4 waits: stalker 777 at 40 m"),
		"he waits for the first spot, naming who is there")
	f.run(WAIT_CLEAR_MS - 2000)
	check(#f.w.tps == 1 and not f.has("is not empty"), "and stays there while the wait lasts")
	check(f.until_(function() return #f.w.tps == 2 end, 40000), "then he moves on to another spot")
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 is not empty: stalker 777 at 40 m"), "the first spot is named with who is there")
	check(f.count(" waits: ") == 2 and f.has("[hits-stand] the spot -82.6 -21.7 -175.4 waits: stalker 777 at 10 m")
		and f.has("[hits-stand] the spot -82.6 -21.7 -175.4 is passed over: stalker 777 at 10 m"),
		"the next spot the stalker crowds is waited for too, then passed over by name")
	check(f.has("[hits-stand] the spot -63.5 -21.7 -179.2 is passed over: stalker 777 at 20 m"),
		"past the two waits a crowded spot is passed over at once, by name")
	local spot = vec(f.w.tps[2].x, f.w.tps[2].y, f.w.tps[2].z)
	check(nearest_creature(f, spot) > CLEAR_M, "the next spot has nobody within 100 m (" .. nearest_creature(f, spot) .. " m)")
	check(f.until_(function() return f.w.alife ~= nil end, 8000), "and the dog comes there")
	check(math.abs(f.w.dog.pos:distance_to(f.w.actor.pos) - 15.08) < 0.01 and not f.has("FAIL"), "15 m from him")
end)

-- the looks at the first spot, counted where the probe asks the level for what is around it
local function count_looks(f)
	local seen = { n = 0 }
	local iterate = f.env.level.iterate_nearest
	f.env.level.iterate_nearest = function(pos, r, fn)
		if r == CLEAR_M and pos:distance_to(RANGE) < 1 then seen.n = seen.n + 1 end
		return iterate(pos, r, fn)
	end
	return seen
end

case("somebody by the first spot who walks away: the session's shooter waits and takes it", function()
	local f = fixture("-fsltx fsgame_t.ltx -coop_nick hits_tester -coop_probe hitsp", { decider_makes_dog = true })
	village(f)
	local walker = f.w.add(object(778, "stalker", vec(RANGE.x, RANGE.y, RANGE.z + 40)))
	local looks = count_looks(f)
	f.run(21000)
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 waits: stalker 778 at 40 m") and #f.w.tps == 0,
		"the first spot waits for the stalker by it, before any move")
	looks.n = 0
	f.run(10000)
	check(#f.w.tps == 0 and looks.n >= 8 and looks.n <= 12, "he looks at it about once a second (" .. looks.n .. " looks in 10 s)")
	walker.pos = vec(RANGE.x + 300, RANGE.y, RANGE.z) -- it walks off
	check(f.until_(function() return #f.w.tps == 1 end, 1500), "he goes there within a look of it leaving")
	check(vec(f.w.tps[1].x, f.w.tps[1].y, f.w.tps[1].z):distance_to(RANGE) < 0.01, "to the first spot, the one single player takes")
	check(f.until_(function() return f.w.requests[#f.w.requests].name == "coop.dbg.spawn" end, 8000), "the dog is asked there")
	check(f.has(FIRST_LINE) and f.count(" waits: ") == 1 and not f.has("is passed over") and not f.has("is not empty")
		and not f.has("FAIL"), "single player's firing line, the wait named once")
end)

case("somebody who comes by once he is there and goes: he waits and keeps the spot", function()
	local f = fixture("-zz_hits sp")
	village(f)
	local walker
	f.w.on_frame = function()
		if not walker and #f.w.tps == 1 and f.w.actor.pos:distance_to(RANGE) < 0.01 then
			walker = f.w.add(object(779, "flesh", vec(RANGE.x + 30, RANGE.y, RANGE.z)))
		end
	end
	f.run(26000)
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 waits: flesh 779 at 30 m") and f.w.alife == nil,
		"the look once he is there waits for the flesh")
	f.run(10000)
	check(#f.w.tps == 1 and f.w.alife == nil, "he stays, no dog yet")
	walker.alive_now = false -- killed: a dead one shoots nothing
	check(f.until_(function() return f.w.alife ~= nil end, 1500), "the dog comes within a look")
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 is empty") and f.has(FIRST_LINE) and #f.w.tps == 1
		and not f.has("is not empty") and not f.has("FAIL"), "single player's firing line")
end)

case("a spot is waited for 30 s in all, before he moves and once he is there", function()
	local f = fixture("-zz_hits sp")
	local first = f.w.add(object(781, "stalker", vec(RANGE.x, RANGE.y, RANGE.z + 50)))
	f.run(21000)
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 waits: stalker 781 at 50 m") and #f.w.tps == 0, "the first spot waits")
	f.run(19000)
	first.pos = vec(RANGE.x + 400, RANGE.y, RANGE.z) -- it leaves 20 s into the wait
	local second
	f.w.on_frame = function()
		if not second and #f.w.tps == 1 then second = f.w.add(object(782, "stalker", vec(RANGE.x, RANGE.y, RANGE.z + 60))) end
	end
	check(f.until_(function() return #f.w.tps == 1 end, 1500), "he goes there")
	check(f.until_(function() return f.has("is not empty") end, 20000)
		and f.has("[hits-stand] the spot -82.6 -21.7 -225.4 is not empty: stalker 782 at 60 m"), "another comes by there and stays")
	check(f.now <= 20300 + WAIT_CLEAR_MS + 1100, "the wait ends 30 s after he first saw the spot crowded (at " .. f.now .. " ms)")
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 waits: stalker 782 at 60 m")
		and f.count("[hits-stand] the spot -82.6 -21.7 -225.4 waits: ") == 2, "each wait at the first spot is named when it starts")
end)

case("another player's character by the first spot is nobody", function()
	local players = {
		{ id = 1, nick = "hoster", avatar_id = 60, is_self = false },
		{ id = 2, nick = "hits_tester", avatar_id = 0, is_self = true },
	}
	local f = fixture("-fsltx fsgame_t.ltx -coop_nick hits_tester -coop_probe hitsp", { decider_makes_dog = true, players = players })
	f.w.add(object(60, "stalker", vec(RANGE.x + 5, RANGE.y, RANGE.z + 20)))
	f.run(21000)
	check(#f.w.tps == 1 and vec(f.w.tps[1].x, f.w.tps[1].y, f.w.tps[1].z):distance_to(RANGE) < 0.01 and not f.has(" waits: "),
		"he goes to the first spot at once")
	f.run(6000)
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 is empty") and f.has(FIRST_LINE) and not f.has("FAIL"),
		"and takes it: the other player's character does not shoot the dog")
	local g = fixture("-fsltx fsgame_t.ltx -coop_nick hits_tester -coop_probe hitsp", { decider_makes_dog = true, players = players })
	g.w.add(object(61, "stalker", vec(RANGE.x + 5, RANGE.y, RANGE.z + 20)))
	g.run(21000)
	check(g.has("[hits-stand] the spot -82.6 -21.7 -225.4 waits: stalker 61 at 21 m") and #g.w.tps == 0,
		"a stalker of the map there is still somebody")
end)

case("single player without the co-op module", function()
	local f = fixture("-zz_hits sp")
	f.env.coop = nil
	local walker = f.w.add(object(783, "stalker", vec(RANGE.x, RANGE.y, RANGE.z + 40)))
	f.run(21000)
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 waits: stalker 783 at 40 m") and not f.has("FAIL"),
		"the map's stalkers are judged without coop.players (" .. tostring(f.last("FAIL")) .. ")")
	walker.alive_now = false
	check(f.until_(function() return f.w.alife ~= nil end, 8000) and f.has(FIRST_LINE) and not f.has("FAIL"), "and the first spot is his")
end)

case("single player: somebody by the first spot is taken out of the world, and the first spot is his", function()
	local f = fixture("-zz_hits sp")
	village(f)
	local out = {}
	f.env.alife_release_id = function(id) out[#out + 1] = id f.w.byid[id].alive_now = false end
	f.w.add(object(785, "pseudodog_grey_weak", vec(RANGE.x, RANGE.y, RANGE.z + 61)))
	f.env.IsMonster = function(o) return o:section() == DOG or o:section() == "flesh" or o:section() == "pseudodog_grey_weak" end
	f.run(21000)
	check(#out == 1 and out[1] == 785
		and f.has("[hits-stand] pseudodog_grey_weak 785 at 61 m is taken out (single player): true nil"),
		"the stock release takes it out, named (" .. tostring(f.last("taken out")) .. ")")
	check(f.until_(function() return f.w.alife ~= nil end, 10000) and #f.w.tps == 1
		and vec(f.w.tps[1].x, f.w.tps[1].y, f.w.tps[1].z):distance_to(RANGE) < 0.01, "he takes the first spot, the dog comes")
	check(f.has(FIRST_LINE) and not f.has("is passed over") and not f.has("FAIL"), "single player's firing line")
end)

case("single player: a monster that roams up to him while he fires is taken out and the run goes on", function()
	local f = fixture("-zz_hits sp")
	village(f)
	local out, cat = {}, nil
	f.env.alife_release_id = function(id) out[#out + 1] = id f.w.byid[id].alive_now = false end
	f.w.on_frame = function()
		if not cat and f.has("[hits-stand] the dog 300 stands at") then
			local p = f.w.actor.pos
			cat = f.w.add(object(787, "flesh", vec(p.x + 20, p.y, p.z)))
		end
	end
	check(f.until_(function() return f.has("shooter done:") end, 140000), "the shooter finishes")
	check(cat ~= nil and #out == 1 and out[1] == 787 and f.has("[hits-stand] flesh 787 by the shooter is taken out (single player): true nil"),
		"the flesh by him is taken out once, named (" .. tostring(f.last("taken out")) .. ")")
	check(f.has("[hits-stand] shooter done: 50 shot(s) on 10 target(s)") and not f.has("FAIL"), "every dog of the run is shot")
end)

case("a session's shooter asks the debug to take somebody out by the first spot", function()
	local f = fixture("-fsltx fsgame_t.ltx -coop_nick hits_tester -coop_probe hitsp", { decider_makes_dog = true, release_works = true })
	village(f)
	f.w.add(object(786, "stalker", vec(RANGE.x, RANGE.y, RANGE.z + 40)))
	f.run(21000)
	local r = f.w.sent_away[1]
	check(#f.w.sent_away == 1 and r.cmd == "release" and r.t == 786 and r.ok == true and r.v == 1,
		"one release of the stalker, confirmed, by its host id")
	check(f.has("[hits-stand] release answer for 786: true deleted"), "the answer is logged")
	check(f.until_(function() return f.w.requests[#f.w.requests].name == "coop.dbg.spawn" end, 10000) and #f.w.tps == 1
		and vec(f.w.tps[1].x, f.w.tps[1].y, f.w.tps[1].z):distance_to(RANGE) < 0.01, "he takes the first spot, the dog is asked")
	check(f.has(FIRST_LINE) and not f.has("is passed over") and not f.has("FAIL"), "single player's firing line")
end)

case("an anomaly by a spot passes it over at once", function()
	local f = fixture("-zz_hits sp")
	-- somebody 95 m from the first spot, iterated first, and an anomaly 10 m from it: the anomaly stays, so it decides
	f.w.add(object(784, "stalker", vec(RANGE.x, RANGE.y, RANGE.z - 95)))
	f.w.add(object(801, "zone_mine_field", vec(RANGE.x, RANGE.y, RANGE.z + 10)))
	f.run(20500)
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 is passed over: the anomaly zone_mine_field 801 at 10 m"),
		"the first spot is passed over by the anomaly's name (" .. tostring(f.last("the spot")) .. ")")
	check(#f.w.tps == 1 and vec(f.w.tps[1].x, f.w.tps[1].y, f.w.tps[1].z):distance_to(vec(RANGE.x, RANGE.y, RANGE.z + 50)) < 0.01
		and not f.has(" waits: "), "at once, to the next spot")
	check(f.until_(function() return f.w.alife ~= nil end, 8000) and not f.has("FAIL"), "the dog comes there")
end)

case("an anomaly by the dog's point", function()
	local f = fixture("-zz_hits sp")
	-- 28 m from the first spot (far enough for it), 13 m from the dog's point there
	f.w.add(object(800, "zone_mine_field", vec(TARGET.x + 13, TARGET.y, TARGET.z)))
	f.run(22000)
	f.until_(function() return #f.w.tps == 2 end, 10000)
	check(f.has("[hits-stand] the spot -82.6 -21.7 -225.4 is not empty: the anomaly zone_mine_field 800 at 13 m"), "the anomaly is named")
	check(#f.w.tps == 2 and not f.has(" waits: "), "he moves on without a wait")
	check(f.until_(function() return f.w.alife ~= nil end, 8000) and not f.has("FAIL"), "the dog comes at the next spot")
end)

case("nowhere empty", function()
	local f = fixture("-zz_hits sp")
	local follower = f.w.add(object(900, "flesh"))
	f.w.on_frame = function() follower.pos = vec(f.w.actor.pos.x + 10, f.w.actor.pos.y, f.w.actor.pos.z) end -- a flesh wherever he goes
	f.run(150000)
	check(#f.w.tps == 6 and f.has("[hits-stand] FAIL clear: no empty spot: 6 tried, the last one: flesh 900 at 10 m"),
		"six spots and every one has somebody: fails by name within the step's time (" .. tostring(f.last("FAIL")) .. ")")
	check(f.count(" waits: ") == 2 and f.has(" is passed over: flesh 900 at "), "two waits, then crowded spots passed over at once")
	check(f.w.alife == nil, "and no dog is made")
end)

case("a move that does not come", function()
	local f = fixture("-fsltx fsgame_t.ltx -coop_nick hits_tester -coop_probe hitsp", { tp_moves = false })
	f.run(40000)
	check(f.has("[hits-stand] FAIL clear: the move to -82.6 -21.7 -225.4 did not come in 15 s (he is at 0.0 0.0 0.0)"),
		"a tp that never moves him fails by name (" .. tostring(f.last("FAIL")) .. ")")
end)

case("where a session's hits apply", function()
	local body = object(50, "coop_player_avatar", vec(0, 0, 0))
	local players = { { id = 2, nick = "hits_tester", avatar_id = 50, is_self = false } }
	local f = fixture("-fsltx fsgame_h.ltx -coop_host 1 -coop_probe hitsh", { players = players })
	f.w.add(body)
	f.w.shooter_body = body
	check(f.callbacks.monster_on_hit_callback ~= nil and f.has("[hits-stand] armed: where hits apply"), "the playing host counts")
	local dog = f.w.dog_at(vec(0, 0, 15))
	f.run(500)
	check(dog.captured and f.has("[hits-stand] authority holds the dog 300 at 15.0 m from the shooter"), "the dog near the shooter's character is held")
	f.run(3000)
	check(dog.captured and dog.pos.z == 15 and f.w.released == 0, "the binder keeps the capture: it stands")
	dog.enemy_cb = nil -- a scheme reset puts the stock enemy callback back
	f.run(100)
	check(dog.enemy_cb ~= nil and dog.captured, "the hold is put back at the next update")
	local hit, death = f.callbacks.monster_on_hit_callback, f.callbacks.monster_on_death_callback
	hit(dog, 0.3, vec(), body, 11)
	hit(dog, 0.1, vec(), object(77, "stalker"), 3)
	hit(dog, 0.3, vec(), body, 11)
	hit(object(301, DOG), 0.5, vec(), body, 1)
	body.pos = vec(0, 0, 200) -- a held dog with hits counted is kept whatever he does
	f.run(100)
	check(not f.has("lets the dog 300 go"), "the dog he hit is kept")
	death(dog, body)
	check(f.has("[hits-stand] hit by another: stalker77 77"), "another's hit is apart")
	check(f.has("[hits-stand] dead after 2 hit(s) by the shooter, 1 by others, at 15.0 m, difficulty 1"), "only the shooter's hits on that dog count")
	local map = fixture("-fsltx fsgame_ms3.ltx -coop_mapserver 3 -silent_error_mode", { players = players })
	check(map.callbacks.monster_on_hit_callback ~= nil and map.has("[hits-stand] armed: where hits apply"), "a map server counts")
	check(fixture("-fsltx fsgame_t.ltx -coop_probe hitspx").callbacks.actor_on_update == nil, "another role is not armed")
end)

case("an error of the hold inside the binder's callback", function()
	local f = fixture("-zz_hits sp")
	local d = f.w.wild_dog(303, vec(0, 0, 10))
	check(f.has("[hits-stand] authority holds the dog 303 at 10.0 m"), "held at its net spawn")
	d.set_enemy_callback = function() error("no enemy manager") end
	f.run(500)
	check(f.count("[hits-stand] FAIL hold: ") == 1, "the binder's callback goes on; the probe names its error once ("
		.. f.count("[hits-stand] FAIL hold: ") .. ")")
end)

case("another ammo in the magazine", function()
	local f = fixture("-zz_hits sp", { ammo_type = 2 })
	f.run(22500)
	check(f.has("[hits-stand] FAIL ready: the magazine holds ammo type 2, not ammo_5.45x39_fmj") and #f.w.created == 15,
		"a rifle loaded with another ammo fails before the dog")
end)

case("a dog that does not die", function()
	local f = fixture("-zz_hits sp", { kill_after = 1000 })
	f.run(90000)
	check(f.has("[hits-stand] FAIL fire: the dog is alive after 40 shots") and f.w.presses == 40, "40 shots and alive: fails by name")
end)

local function deciding_hit_samples(mode, line)
	local body = object(50, "coop_player_avatar", vec(0, 0, 0))
	local players = { { id = 2, nick = "hits_tester", avatar_id = 50, is_self = false } }
	local f = fixture(line, { players = players, patrol = true })
	f.w.add(body)
	f.w.shooter_body = body
	local hit, death = f.callbacks.monster_on_hit_callback, f.callbacks.monster_on_death_callback
	for i = 1, 5 do
		local d = f.w.wild_dog(400 + i, vec(0, 0, 15))
		d.health = 0.794723
		body.pos = vec(0, 0, -0.125)
		hit(d, 0.205277, vec(), body, 12)
		hit(d, 0.103456, vec(), body, 23)
		local second = f.last("hit 2 by the shooter: 0.103456 off, bone 23")
		check(second and not second:find(", sample target ", 1, true), mode .. ": the different second hit is never a sample")
		check(d.facing and d.facing:distance_to(vec(0.371391, 0, 0.928477)) < 0.00001,
			mode .. ": the fixture displaces the previous patrol with a broadside view")
		check(f.has("0.205277 off, bone 12, health 0.794723, dist 15.125000 m, ammo " .. AMMO .. ", sample target " .. (400 + i)),
			mode .. ": fresh target " .. i .. " records actual impact and distance on the decider")
		hit(d, 1, vec(), body, "from_death_callback")
		d.alive_now = false
		death(d, body)
		check(f.has("difficulty 1, target " .. (400 + i)), mode .. ": the death summary names its sampled target " .. i)
		f.run(50)
	end
	check(f.count(", sample target ") == 5, mode .. ": five fresh targets yield five samples, one each")
	check(f.count(", barrel ") == 0, mode .. ": stock Anomaly samples omit the barrel field")
	check(f.count("bone from_death_callback") == 0, mode .. ": synthetic deaths are excluded from damage")
	check(f.count("[hits-stand] dead after ") == 5, mode .. ": every death still has a diagnostic")
	local d = f.w.wild_dog(410, vec(0, 0, 15))
	local stranger = object(77, "stalker")
	hit(d, 0.205277, vec(), body, 12)
	hit(d, 1, vec(), stranger, "from_death_callback")
	d.alive_now = false
	death(d, stranger)
	check(f.has("dead after 1 hit(s) by the shooter, 1 by others"), mode .. ": a lethal outside hit still contaminates the trial")
	check(f.count("bone from_death_callback") == 0, mode .. ": a lethal outside hit is not a damage sample")
	local immune = f.w.wild_dog(411, vec(0, 0, 15))
	hit(immune, 0, vec(), body, 12)
	check(f.has("0.000000 off, bone 12, health 1.000000, dist 15.125000 m, ammo " .. AMMO .. ", sample target 411"),
		mode .. ": a numeric impact with zero health loss is still a measurement")
	immune.alive_now = false
	death(immune, body)
	local stray = f.w.wild_dog(412, vec(0, 0, 15))
	stray.health = 0.85
	hit(stray, 0.15, vec(), body, 23)
	stray.health = 0.644723
	hit(stray, 0.205277, vec(), body, 12)
	check(f.has("[hits-stand] hit 1 by the shooter: 0.150000 off, bone 23") and not f.last("hit 1 by the shooter: 0.150000 off, bone 23"):find("sample", 1, true),
		mode .. ": an impact on another bone first is no sample")
	check(f.has("[hits-stand] hit 2 by the shooter: 0.205277 off, bone 12, health 0.644723, dist 15.125000 m, ammo " .. AMMO .. ", sample target 412"),
		mode .. ": the first impact on the aimed bone is the sample on the decider")
end

case("Co-op collects fresh-target samples on the playing host", function()
	deciding_hit_samples("Co-op", "-fsltx fsgame_h.ltx -coop_host 1 -coop_probe hitsh")
end)

case("Server collects fresh-target samples on the player's map server", function()
	deciding_hit_samples("Server", "-fsltx fsgame_ms1.ltx -coop_mapserver 1")
end)

local function barrel_sample(mode, line)
	local single = line == "-zz_hits sp"
	local shooter_id = single and 0 or 50
	local players = { { id = 2, nick = "hits_tester", avatar_id = shooter_id, is_self = false } }
	local f = fixture(line, { players = players, grok_bo = {}, se_load_var = function(id, name, key)
		if id == 80 and name == RIFLE .. "80" and key == "parts" then return { barrel_545 = 50, bolt = 98 } end
	end })
	local body = single and f.w.actor or f.w.add(object(shooter_id, "coop_player_avatar"))
	f.w.shooter_body = body
	local rifle = f.w.add(object(80, RIFLE))
	body.active_item = function() return object(81, RIFLE) end
	local before, hit, death = f.callbacks.monster_on_before_hit, f.callbacks.monster_on_hit_callback, f.callbacks.monster_on_death_callback
	check(f.has("[hits-stand] ballistics grok_bo"), mode .. ": the decider declares that barrel readings are required")
	local d = f.w.wild_dog(390, vec(0, 0, 15))
	if before then before(d, { draftsman = body, weapon_id = rifle:id() }, 12) end
	hit(d, 0.205277, vec(), body, 12)
	check(f.has(", sample target 390, barrel 0.724864"), mode .. ": the first impact records the actual hit rifle's corrected barrel condition")
	d.alive_now = false
	death(d, body)
	local missing = f.w.wild_dog(391, vec(0, 0, 15))
	if before then before(missing, { draftsman = body, weapon_id = 99 }, 12) end
	hit(missing, 0.205277, vec(), body, 12)
	check(f.has(", sample target 391, barrel unavailable"), mode .. ": an unreadable hit weapon gives no barrel reading")
end

case("single player reads the barrel used on impact", function()
	barrel_sample("Single player", "-zz_hits sp")
end)

case("Co-op measures the remote rifle on the playing host", function()
	barrel_sample("Co-op", "-fsltx fsgame_h.ltx -coop_host 1 -coop_probe hitsh")
end)

case("Server measures the remote rifle on the player's map server", function()
	barrel_sample("Server", "-fsltx fsgame_ms1.ltx -coop_mapserver 1")
end)

case("the two session shooters share single player's firing line", function()
	local single = fixture("-zz_hits sp")
	local coop = fixture("-coop_connect 127.0.0.1:28000 -coop_probe hitsp", { decider_makes_dog = true })
	local server = fixture("-coop_connect 127.0.0.1:28000 -coop_operator token -coop_probe hitsp", { decider_makes_dog = true })
	for i, f in ipairs({ single, coop, server }) do
		f.w.actor.pos = vec(10 * i, 0, 20 * i)
		f.cam_dir = vec(i, 0, 3 - i)
		f.run(28000)
	end
	local placement = "firing line shooter -82.600 -21.700 -225.400, target -68.600 -21.500 -231.000"
	check(single.has(placement) and coop.has(placement), "Co-op: actual initial position and camera heading do not change the firing line")
	check(single.has(placement) and server.has(placement), "Server: actual initial position and camera heading do not change the firing line")
end)

probe.summary()
