-- 294- Autolooter - iTheon (z_auto_looter): its delete of a container's leftovers. One attachment on
-- z_auto_looter.handle_delete; a client asks the box writer (mods.al_del) once the container is quiet; the writer deletes,
-- except a player's death stash, another player's workbench box and a box another process writes; the mod absent, nothing
-- is attached and nothing is said; the item adapter keeps no frame callback while nothing waits (HOT-8). Per role (cooph, coopc: Co-op; srvw, srvm, srvc: Server, as tests\lua\support\stubs.lua
-- ROLE_ANSWERS states them). The Autolooter waits on the item service and reads the parts through item_state.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

local modes = dofile("tests/lua/support/modes.lua")
local ROLE_SETS = { hostplay = { "cooph", "coopc" }, srv_world = { "srvw" }, srv_map = { "srvm", "srvc" }, none = { "none" } }
local WRITER = { cooph = true, srvm = true }
local W

local function boot(role, with_mod)
	for _, n in ipairs({ "coop_main", "coop_mode", "coop_route", "coop_mods_core", "coop_mods_items",
		"coop_mods_item_state", "coop_mods_autolooter" }) do rawset(_G, n, nil) end
	MODE = role == "none" and "sp" or "host"
	local passes, fails = PASSES, FAILS -- a fresh harness for each boot, one count for the file
	dofile("tests/lua/support/stubs_mods.lua")
	PASSES, FAILS = passes, fails
	W = { deleted = {}, looted = 0 }
	z_auto_looter = with_mod and {
		config = { delete_misc = true },
		handle_delete = function(c) W.deleted[c:id()] = true end,
		handle_loot = function() W.looted = W.looted + 1 end,
		collect_items = function() return {} end,
		cond_weapon_disassemble = function() return true end,
		cond_armor_disassemble = function() return true end,
	} or nil
	item_parts = { evaluate_parts = function() end, get_parts_con = function() end }
	function se_load_var() return nil end
	make_actor()
	spawn("coop_player_avatar", vec3(1, 0, 0), nil, { id = 500, kind = "stalker", alive = true })
	local function box(id, sec)
		local _, obj = spawn(sec or "inventory_box", vec3(1, 0, 0), nil, { id = id, kind = "box" })
		return obj
	end
	W.plain, W.bag, W.bench, W.own = box(600), box(601, "coop_death_stash"), box(602), box(603)
	local data = alife_storage_manager.get_state()
	data.workshop_stashes = { [610] = 602, [611] = 603 }
	data.coop_stash_owner = { [610] = 777, [611] = 500 }
	load_script("coop_main")
	load_script("coop_mode")
	if role == "none" then modes.install(coop_mode, "none") else ROLE_INSTALL[role](coop_mode) end
	coop.writes = function() return role == "srvm" end -- the engine's answer for a box of the level
	load_script("coop_mods_core").on_game_start()
	local frames = axr_main.count("actor_on_update")
	load_script("coop_mods_items").on_game_start()
	W.frames = axr_main.count("actor_on_update") - frames -- the item adapter's frame callbacks, nothing waiting yet
	local state = load_script("coop_mods_item_state")
	state.on_game_start()
	state.install_parts(item_parts)
	load_script("coop_mods_autolooter").on_game_start()
	SendScriptCallback("actor_on_first_update")
end

local function count(label)
	local n = 0
	for _, l in ipairs(coop_mods_core.wrapped) do if l == label then n = n + 1 end end
	return n
end

-- a player's ask: straight from the player in a co-op; through the world server, which names him, on a map server
local function from_player(role, t)
	local from = 1
	if role == "srvm" then t._peer, from = 1, 0 end
	coop_main.on_event("mods.al_del", coop_main.encode(t), from)
end

for _, mod in ipairs({ "coop_mods_items", "coop_mods_item_state" }) do
	local file = assert(io.open(assert(our_file("scripts", mod .. ".script")), "rb"))
	local source = file:read("*a")
	file:close()
	check(not source:find("z_auto_looter", 1, true), mod .. ": the Autolooter has one adapter")
end

local function scenario(role)
	print("== " .. role)
	boot(role, true)
	check(count("z_auto_looter.handle_delete") == 1, role .. ": one attachment on z_auto_looter.handle_delete")
	check(W.frames == 0, role .. ": HOT-8: the item adapter adds no frame callback while no spent item waits")
	local mirror = role == "coopc" or role == "srvc"
	local _, gun = spawn("wpn_ak", vec3(1, 0, 0), W.plain:id(), { kind = "weapon" })
	function gun:name() return "looted_weapon" end
	local weapon = z_auto_looter.cond_weapon_disassemble(gun)
	local armor = z_auto_looter.cond_armor_disassemble(gun)
	check(count("item_state.parts_cond_weapon_disassemble") == 1
		and count("item_state.parts_cond_armor_disassemble") == 1 and weapon == not mirror and armor == not mirror,
		role .. ": Autolooter's parts readers defer only on a player mirror")
	if mirror then
		local ask = coop_mods_item_state.asking_parts(gun:id())
		check(ask and ask.q == 1, role .. ": the parts readers share one ask for the item")
	end
	if role == "none" then
		z_auto_looter.handle_delete(W.plain)
		check(W.deleted[600] and not sent("mods.al_del"), role .. ": delete keeps stock behavior")
	elseif WRITER[role] then
		if role == "srvm" then
			-- The native generation query is local to processes with a player.
			coop.object_generation = function() return nil end
			z_auto_looter.handle_delete(W.plain)
			check(W.deleted[600], role .. ": the map writer needs no player HUD to delete a local box")
			W.deleted[600] = nil
		end
		z_auto_looter.handle_delete(W.bag)
		check(not W.deleted[601], role .. ": the writer's own delete leaves a death stash")
		from_player(role, { c = W.plain:id() })
		from_player(role, { c = W.bag:id() })
		from_player(role, { c = W.bench:id() })
		check(W.deleted[600] and not W.deleted[601] and not W.deleted[602],
			role .. ": a player's ask deletes a plain box, never a death stash or another player's workbench box")
	else
		z_auto_looter.handle_delete(W.plain)
		check(not W.deleted[600], role .. ": a box another process writes is not deleted here")
		if role == "coopc" or role == "srvc" then
			check(sent("mods.al_del") == nil, role .. ": the ask waits until the container is quiet")
			run_time_events(8000)
			check(W.looted == 1 and sent("mods.al_del") ~= nil and sent("mods.al_del").c == W.plain:id(),
				role .. ": looted once more, then the writer is asked to delete")
		end
	end
	-- boot loads a fresh harness, whose log starts empty: every line in it is the absent boot's
	boot(role, false)
	local loud = 0
	for i = 1, #LOG do
		if LOG[i]:find("z_auto_looter", 1, true) and LOG[i]:find("! ", 1, true) then loud = loud + 1 end
	end
	check(count("z_auto_looter.handle_delete") == 0 and loud == 0, role .. ": the mod absent: nothing attached, nothing said")
	coop_mods_core.print_status()
	for _, key in ipairs({ "cond_weapon_disassemble", "cond_armor_disassemble" }) do
		check(log_has("mod z_auto_looter optional in this build: script absent, adapter inactive (item_state.parts_"
			.. key .. "/" .. key .. ")") ~= nil, role .. ": absent Autolooter retains the optional report for " .. key)
	end
end

if script_variant() == "anomaly" then
	check(not our_file("scripts", "coop_mods_autolooter.script"), "plain Anomaly has no Autolooter adapter")
else
	for _, set in ipairs(modes.names()) do
		for _, role in ipairs(ROLE_SETS[set]) do scenario(role) end
	end
end

done("mods autolooter")
