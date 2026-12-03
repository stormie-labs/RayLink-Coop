-- Anomaly Coop test (coop_mods_fixes.script, the stock joint of arszi_psy): the psy death scene of a player the session
-- keeps alive. At psy health 0 the stock arszi_psy takes the input, marks the actor (no NPC takes him for an enemy) and
-- counts its updates; at the 25th it kills him and gives the input back, and only a game load resets the count. In a
-- session the engine refuses that kill (the player goes down), so at the next update the stock takes the input again and
-- its count never meets 25 again: a revive or a respawn gave back a player who could not move, shoot or open the PDA, and
-- a second psy zero never ended. The scene ends in the session's own ways: the refused kill, a revive, a respawn; a scene
-- whose psy health climbed above zero (its count stops there) ends too. The real arszi_psy files run: the stock one (a plain
-- install) and the build's (gamma: its scene is off, it kills through the health), as a Co-op host, a Co-op client and a
-- Server client. Not shipped. Run: tools\test_lua.cmd mods_psy_scene
local PRISTINE = {} -- the globals before this test changes any: each run starts from them
for k, v in pairs(_G) do PRISTINE[k] = v end
dofile("tests/lua/support/script_sets.lua")

PASSES, FAILS = 0, 0

local KILL_AT = 25 -- the stock scene's update that kills
local FLOOR = 0.3 -- a revive's psy health after a lethal one
local BLACK = 5606 -- the stock scene's black screen (c_id_ppe_black_infinite)

local function run(role, variant, path)
	MODE = role == "cooph" and "host" or "client"
	dofile("tests/lua/support/stubs_mods.lua")
	local actor = make_actor()
	-- what arszi_psy asks of the actor
	actor.cast_Actor = function()
		return { conditions = function()
			return { SetPsyBar = function() end, BoosterForEach = function() end }
		end }
	end
	actor.item_in_slot = function() return nil end
	actor.iterate_belt = function() end
	actor.character_community = function() return "stalker" end
	actor.set_character_community = function() end
	local health_zeroed = 0
	actor.set_health_ex = function(_, h) if h <= 0 then health_zeroed = health_zeroed + 1 end end
	-- the engine: the level's input lock, the post effects, the game clock (two in-game seconds per arszi update)
	local input_off, enables = false, 0
	level.disable_input = function() input_off = true end
	level.enable_input = function()
		input_off = false
		enables = enables + 1
	end
	local ppe = {}
	level.add_pp_effector = function(_, id) ppe[id] = true end
	level.remove_pp_effector = function(id) ppe[id] = nil end
	level.set_pp_effector_factor = function() end
	local clock = 0
	game.get_game_time = function()
		return { t = clock, diffSec = function(self, other) return self.t - other.t end }
	end

	local A = load_script("arszi_psy", path)
	A.on_game_load() -- the game's load: psy health 1, stage and count reset
	A.actor_on_update() -- its first update only takes the time
	MODS_FILES = { "coop_debug_drain", "coop_mods_core", "coop_mods_fixes", "coop_mods_pdata" }
	start_all(ROLE_INSTALL[role])
	coop_route.on_game_start() -- the tick service (coop_route.every) runs from its frame handler
	SendScriptCallback("actor_on_first_update")

	local scene_kind = variant == "anomaly"
	local what = role .. ", " .. variant .. "'s arszi_psy: "
	local function updates(n) -- arszi_psy's own updates (each one an in-game second apart and more)
		for _ = 1, n do
			clock = clock + 2
			A.actor_on_update()
		end
	end
	local function frames(n) -- the session's frames: the tick service of coop_route runs the joint's checks
		for _ = 1, n or 1 do
			NOW = NOW + 600
			SendScriptCallback("actor_on_update")
		end
	end
	local function marked() -- the stock's mark: an NPC does not take the actor for an enemy
		local flags = {}
		A.on_enemy_eval(nil, actor, flags)
		return flags.override == true and flags.result == false
	end
	local function revive() SendScriptCallback("coop_actor_revived", 1, nil) end
	local function psy() return A.get_psy_health() end

	print("== " .. what)
	if scene_kind then
		-- 1. psi takes the player: the stock's scene holds the input until its kill
		A.set_psy_health(-0.05)
		updates(1)
		frames(2)
		check(input_off and marked() and ppe[BLACK], what .. "psy 0: the stock's scene takes the input, marks him, blacks the screen")
		updates(KILL_AT - 2)
		frames(1)
		check(input_off and actor._killed == nil, what .. "the scene holds on until its kill (joint leaves a running scene alone)")
		updates(1)
		check(actor._killed == 1, what .. "the scene's 25th update kills him (the session refuses it: he goes down)")
		-- 2. the kill refused: the scene ends here, it does not start again over the down state
		frames(1)
		updates(3)
		frames(1)
		check(not input_off, what .. "after the refused kill the input stays his (the stock's next update would take it again)")
		check(not marked() and not ppe[BLACK], what .. "after the refused kill no mark, no black screen")
		check(psy() >= FLOOR, what .. "after the refused kill the psy health is off its lethal value (" .. tostring(psy()) .. ")")
		-- 3. revived; psi takes him a second time: a whole scene again, ending in a kill, not in a locked body
		revive()
		frames(1)
		check(not input_off and not marked(), what .. "revived: the input is his, no mark")
		A.set_psy_health(-0.05)
		updates(1)
		check(input_off, what .. "a second psy 0: the scene starts again")
		updates(KILL_AT - 1)
		check(actor._killed == 2, what .. "a second psy 0 after a revive kills him at the 25th update again (" ..
			tostring(actor._killed) .. ")")
		frames(1)
		updates(2)
		check(not input_off and not marked(), what .. "the second refused kill: the input is his again")

		-- 4. psi takes him while down; the revive comes before the scene's kill: it ends the scene
		A.set_psy_health(-0.05)
		updates(10)
		frames(1)
		check(input_off and marked(), what .. "psy 0 while down: a running scene")
		revive()
		check(not input_off and not marked(), what .. "a revive in the middle of the scene gives the input back, no mark")
		check(psy() == FLOOR, what .. "a revive lifts a lethal psy health to " .. FLOOR .. " (" .. tostring(psy()) .. ")")
		local killed = actor._killed
		updates(KILL_AT + 5)
		frames(1)
		check(actor._killed == killed and not input_off, what .. "after the revive the old scene does not kill him later")

		-- 5. a scene whose psy health climbs above zero: its count stops, the stock never gives the input back
		A.set_psy_health(-0.0005)
		updates(1) -- regeneration first (0.0005): 0 -> the scene starts
		check(input_off and marked(), what .. "psy 0 again: a running scene")
		updates(2) -- 0.0005, 0.001: above zero, the stock skips its scene
		frames(1)
		check(not input_off and not marked(), what .. "a scene whose psy health climbed above zero ends: input back, no mark")

		-- 6. a running scene, then the bleeding out and a respawn: a fresh body that moves
		A.set_psy_health(-0.05)
		updates(5)
		check(input_off and marked(), what .. "psy 0: a running scene before the respawn")
		coop_mods_core.on_actor_respawned()
		check(psy() == 1 and not input_off and not marked() and not ppe[BLACK],
			what .. "a respawn: psy health 1, the input his, no mark, no black screen")
		updates(KILL_AT + 5)
		check(not input_off, what .. "after the respawn no scene")

		-- 7. no session (single player): the stock's kill ends the game, the joint changes nothing
		local is_active = coop.is_active
		coop.is_active = function() return false end
		A.set_psy_health(-0.05)
		updates(KILL_AT + 1)
		frames(2)
		check(input_off and psy() < 0, what .. "single player: the stock's own scene, untouched")
		coop.is_active = is_active
		frames(1)
		A.set_psy_health(1)
		updates(1)
	else
		-- the build's version has no scene: psy 0 sets the health to 0 (the session puts him down), no input taken
		A.set_psy_health(-0.05)
		updates(2)
		frames(2)
		check(health_zeroed >= 1 and not input_off and enables == 0,
			what .. "psy 0: the health goes to 0, the input is never taken (" .. health_zeroed .. ", " .. enables .. ")")
		check(psy() < 0, what .. "the joint leaves the build's psy health alone while he is down (" .. tostring(psy()) .. ")")
		revive()
		check(psy() == FLOOR and enables == 0, what .. "a revive lifts a lethal psy health to " .. FLOOR ..
			", the input untouched (" .. tostring(psy()) .. ", " .. enables .. ")")
		local zeroed = health_zeroed
		updates(5)
		check(health_zeroed == zeroed, what .. "after the revive the psy health does not put him down again")
		coop_mods_core.on_actor_respawned()
		check(psy() == 1 and enables == 0, what .. "a respawn: psy health 1, the input untouched")
	end
	-- a revive keeps psy damage that is not lethal
	A.set_psy_health(0.5)
	updates(1)
	local before = psy()
	revive()
	check(psy() == before, what .. "a revive keeps a psy health that is not lethal (" .. tostring(psy()) .. ")")
	check(coop_mods_core.stats.errors == 0, what .. "no Lua errors (" .. coop_mods_core.stats.errors .. ")")
end

-- f runs in globals of its own, made from the ones before this test changed any
local function isolated(f, label, ...)
	local env = {}
	for k, v in pairs(PRISTINE) do env[k] = v end
	env._G = env
	env.loadstring = function(...)
		local g, err = loadstring(...)
		if g then setfenv(g, env) end
		return g, err
	end
	env.dofile = function(p)
		local g = assert(loadfile(p))
		setfenv(g, env)
		return g()
	end
	env.stock_script, env.build_script = stock_script, build_script
	setfenv(f, env)
	local ok, e = pcall(f, ...)
	PASSES, FAILS = PASSES + (env.PASSES or 0), FAILS + (env.FAILS or 0)
	if not ok then
		FAILS = FAILS + 1
		print("  FAIL " .. label .. ": " .. tostring(e))
	end
end

local SCRIPTS = { { "anomaly", (stock_script("arszi_psy")) }, { "gamma", (build_script("gamma", "arszi_psy")) } }
for _, role in ipairs({ "cooph", "coopc", "srvc" }) do
	for _, v in ipairs(SCRIPTS) do
		isolated(run, role .. " " .. v[1], role, v[1], v[2])
	end
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
