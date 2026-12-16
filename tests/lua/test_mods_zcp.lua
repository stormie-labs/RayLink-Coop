-- G.A.M.M.A. ZCP 1.4 Balanced Spawns (smr_loot) through its one adapter, coop_mods_gamma_zcp. The scripts are loaded by
-- name (no start_all), so no other adapter's leg is in this run. Per role (cooph, coopc: Co-op; srvw, srvm, srvc:
-- Server, as tests\lua\support\stubs.lua ROLE_ANSWERS states them):
--   one attachment of the adapter on smr_loot.try_spawn, which also gives the opener his loot notice (the credit of the
--   mod's PDA message is the adapter's; coop_credit_events, started before or after it, attaches nothing to smr_loot);
--   the box writer rolls, only while the mod's setting allows it; a refused opening does not spend the box's one roll;
--   a confirmed window (a player's container_opened) rolls with the opener's character as the actor, once a box, never
--   for a player's stash or a death stash (the section coop_death names, read at the roll); a direct roll of the writer
--   is not deduplicated;
--   the corpse writer rolls the mod's death loot once, by both settings;
--   in both start orders of the adapter and the credit file, a refused roll gives no notice.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
local modes = dofile("tests/lua/support/modes.lua")
dofile("tests/lua/support/script_sets.lua")

if script_variant() == "anomaly" then
	check(not our_file("scripts", "coop_mods_gamma_zcp.script"), "plain Anomaly has no ZCP adapter")
	done("mods zcp")
	return
end

local ROLES = { "cooph", "coopc", "srvw", "srvm", "srvc" }
local WRITER = { cooph = true, srvm = true } -- the process that writes a box of the level
local W

-- The mod as G.A.M.M.A. ships it in the parts the adapter reaches: try_spawn and try_spawn_mag, the file locals
-- boxes (one roll a box), pda_message and npc_on_death_callback (registered at its first update).
local function fake_mods()
	local boxes = {}
	local function pda_message(kind) W.local_notices = W.local_notices + 1 end
	local function npc_on_death_callback(npc) W.death_rolls[npc:id()] = (W.death_rolls[npc:id()] or 0) + 1 end
	local function physic_object_on_use_callback(box, who)
		if boxes[box:id()] then return end
		boxes[box:id()] = true
		W.use_rolls = W.use_rolls + 1
	end
	local m = {}
	function m.try_spawn(box)
		W.rolls[#W.rolls + 1] = { box = box:id(), actor = db.actor:id() }
		pda_message("repair")
	end
	function m.try_spawn_mag(box) W.mags = W.mags + 1 end
	function m.on_game_start()
		RegisterScriptCallback("actor_on_first_update", function()
			RegisterScriptCallback("npc_on_death_callback", npc_on_death_callback)
			RegisterScriptCallback("physic_object_on_use_callback", physic_object_on_use_callback)
		end)
	end
	function m.boxes_seen(id) return boxes[id] end
	smr_loot = m
	smr_amain_mcm = { get_config = function(k) assert(k == "smr_enabled") return W.enabled end }
	smr_loot_mcm = { get_config = function(k)
		if k == "npc_spawn" then return W.npc_enabled end
		if k == "send_message" then return true end
	end }
end

-- order: "credit first" (the game's name order), "adapter first", or nil (no credit service)
local function boot(role, order, configure)
	for _, n in ipairs({ "coop_main", "coop_mode", "coop_route", "coop_mods_core", "coop_mods_items",
		"coop_mods_gamma_zcp", "coop_credit", "coop_credit_events", "coop_npc_players" }) do
		rawset(_G, n, nil)
	end
	MODE = "host"
	local passes, fails = PASSES, FAILS -- a fresh harness for each boot, one count for the file
	dofile("tests/lua/support/stubs_mods.lua")
	PASSES, FAILS = passes, fails
	W = { rolls = {}, mags = 0, local_notices = 0, death_rolls = {}, use_rolls = 0, enabled = true, npc_enabled = true }
	fake_mods()
	if configure then configure(smr_loot) end
	for _, name in ipairs({ "npc_on_death_callback", "physic_object_on_use_callback" }) do AddScriptCallback(name) end
	make_actor()
	spawn("coop_player_avatar", vec3(1, 0, 0), nil, { id = 500, kind = "stalker", alive = true })
	spawn("coop_player_avatar", vec3(1, 0, 0), nil, { id = 700, kind = "stalker", alive = true })
	local function box(id, sec)
		local _, obj = spawn(sec or "inventory_box", vec3(1, 0, 0), nil, { id = id, kind = "box" })
		return obj
	end
	W.box, W.second, W.stash, W.death = box(600), box(601), box(602, "inv_backpack"), box(603, "coop_death_stash")
	local _, body = spawn("stalker", vec3(1, 0, 0), nil, { id = 605, kind = "stalker", alive = false })
	W.body = body
	alife_storage_manager.get_state().player_created_stashes = { [602] = "itm_backpack" }
	load_script("coop_main")
	load_script("coop_mode")
	if role == "none" then
		modes.install(coop_mode, role)
		MODE = "sp"
	else
		ROLE_INSTALL[role](coop_mode)
	end
	-- the engine's answer for an object of the level: a map server writes its own (a world server keeps no level)
	coop.writes = function() return role == "srvm" end
	load_script("coop_mods_core").on_game_start()
	local credit = order and load_script("coop_credit_events")
	if order == "credit first" then credit.on_game_start() end
	load_script("coop_mods_items").on_game_start()
	local present = our_file("scripts", "coop_mods_gamma_zcp.script") ~= nil
	local adapter = present and load_script("coop_mods_gamma_zcp")
	if adapter then adapter.on_game_start() end
	if order == "adapter first" then credit.on_game_start() end
	smr_loot.on_game_start()
	SendScriptCallback("actor_on_first_update")
	return present
end

local function labels()
	local out = {}
	for i, label in ipairs(coop_mods_core.wrapped) do
		if label:find("^smr_loot%.try_spawn") and not label:find("^smr_loot%.try_spawn_mag") then out[#out + 1] = label end
	end
	return out
end

for _, role in ipairs(ROLES) do
	print("== " .. role)
	local present = boot(role)
	check(present, role .. ": the adapter coop_mods_gamma_zcp is installed")
	local death_attachments = 0
	for _, label in ipairs(coop_mods_core.wrapped) do
		if label == "smr_loot.npc_on_death_callback" then death_attachments = death_attachments + 1 end
	end
	check(death_attachments == 1, role .. ": ZCP records one death callback attachment (got " .. death_attachments .. ")")
	local l = labels()
	check(#l == 1 and l[1] == "smr_loot.try_spawn", role .. ": one attachment on smr_loot.try_spawn: " .. table.concat(l, ", "))
	check(coop_mode.writes(W.box:id()) == (WRITER[role] == true), role .. ": the box writer is the expected process")

	-- the setting refuses: neither a direct roll nor a client's opening rolls, and the box keeps its one roll
	W.enabled = false
	smr_loot.try_spawn(W.box)
	smr_loot.try_spawn_mag(W.box)
	coop_mods_core.on_container_opened(1, W.box:id())
	check(#W.rolls == 0 and W.mags == 0, role .. ": a disabled ZCP rolls nothing")
	W.enabled = true
	coop_mods_core.on_container_opened(1, W.box:id())
	coop_mods_core.on_container_opened(1, W.box:id())
	if WRITER[role] then
		-- the opener's character on this process, as the engine names it (coop.avatar_of)
		local opener = coop_mods_core.avatar(1)
		check(#W.rolls == 1 and W.rolls[1].box == 600 and opener and W.rolls[1].actor == opener:id() and opener:id() ~= 0,
			role .. ": a client's confirmed window rolls once, with the opener's character as the actor (#"
				.. tostring(W.rolls[1] and W.rolls[1].actor) .. ")")
		check(smr_loot.boxes_seen(600) == true, role .. ": the roll is booked in the mod's own table of boxes")
	else
		check(#W.rolls == 0, role .. ": no opening rolls where the box is not written")
	end
	coop_mods_core.on_container_opened(1, W.stash:id())
	coop_mods_core.on_container_opened(1, W.death:id())
	check(#W.rolls == (WRITER[role] and 1 or 0), role .. ": a player's stash and a death stash are never rolled for a window")
	local _, bag = spawn("coop_test_other_bag", vec3(1, 0, 0), nil, { id = 604, kind = "box" })
	local section = coop_death.STASH_SECTION
	coop_death.STASH_SECTION = "coop_test_other_bag"
	coop_mods_core.on_container_opened(1, bag:id())
	coop_death.STASH_SECTION = section
	check(#W.rolls == (WRITER[role] and 1 or 0), role .. ": the death stash is the section coop_death names at the roll")
	local before = #W.rolls
	smr_loot.try_spawn(W.second)
	smr_loot.try_spawn(W.second)
	smr_loot.try_spawn_mag(W.second)
	check(#W.rolls == before + (WRITER[role] and 2 or 0) and W.mags == (WRITER[role] and 1 or 0),
		role .. ": the writer's own rolls pass the admission and are not deduplicated")

	SendScriptCallback("npc_on_death_callback", W.body)
	check((W.death_rolls[605] or 0) == (WRITER[role] and 1 or 0), role .. ": the corpse writer rolls the death loot once")
	W.npc_enabled = false
	SendScriptCallback("npc_on_death_callback", W.body)
	W.npc_enabled, W.enabled = true, false
	SendScriptCallback("npc_on_death_callback", W.body)
	W.enabled = true
	check((W.death_rolls[605] or 0) == (WRITER[role] and 1 or 0), role .. ": the death loot honors both settings")

	-- the opener's notice is the adapter's one attachment, in both start orders of the adapter and the credit file
	for _, order in ipairs({ "credit first", "adapter first" }) do
		boot(role, order)
		l = labels()
		check(#l == 1 and l[1] == "smr_loot.try_spawn", role .. ", " .. order .. ": one attachment on smr_loot.try_spawn: "
			.. table.concat(l, ", "))
		W.enabled = false
		local sends = sent_count("mods.credit_zcp_loot")
		coop_mods_core.on_container_opened(1, W.box:id())
		smr_loot.try_spawn(W.box)
		check(#W.rolls == 0 and W.local_notices == 0 and sent_count("mods.credit_zcp_loot") == sends,
			role .. ", " .. order .. ": a refused roll gives no notice")
		W.enabled = true
		coop_mods_core.on_container_opened(1, W.box:id())
		coop_mods_core.on_container_opened(1, W.box:id())
		check(#W.rolls == (WRITER[role] and 1 or 0) and W.local_notices == 0,
			role .. ", " .. order .. ": a confirmed window rolls once and its notice is the opener's, not this machine's")
		check(sent_count("mods.credit_zcp_loot") == sends + (WRITER[role] and 1 or 0),
			role .. ", " .. order .. ": the opener's notice goes to his machine once")
	end
end

do
	boot("none")
	smr_loot.try_spawn(W.box)
	SendScriptCallback("npc_on_death_callback", W.body)
	check(#W.rolls == 1 and W.local_notices == 1 and W.death_rolls[W.body:id()] == 1,
		"none: the mod's own roll, notice and death callback run once")
	check(#labels() == 1 and sent_count("mods.credit_zcp_loot") == 0,
		"none: one attachment keeps the notices on this machine")
end

do
	boot("cooph", nil, function(smr) smr.try_spawn = function() end end)
	local found = false
	for _, entry in ipairs(coop_mods_core.unattached) do
		if entry.label == "smr_loot PDA message (opener)" then found = true end
	end
	check(found and log_has("smr_loot PDA message (opener)"), "a missing private PDA message is reported")
end

-- Count the weather rolls in the installed binder with two players on the same level.
for _, role in ipairs({ "cooph", "srvm" }) do
	local pulse, reads, rolls = false, 0, 0
	boot(role, nil, function()
		coop_npc_world = nil
		bind_anomaly_field = { pulse_anomaly_update = function() error("stock pulse in an active session") end }
		smr_anomalies_mcm = { get_config = function(k)
			assert(k == "pulse")
			reads = reads + 1
			return pulse
		end }
	end)
	local world = coop_npc_world or load_script("coop_npc_world")
	coop_npc_players = coop_npc_players or load_script("coop_npc_players")
	coop_npc_players.everyone = function() return { db.actor, level.object_by_id(500) } end
	world.on_game_start()
	level_weathers = { get_weather_manager = function() return { get_curr_weather = function() return "storm" end } end }
	local original = math.random
	math.random = function(n) assert(n == 100) rolls = rolls + 1 return 100 end
	local function tick(delay)
		NOW = NOW + delay
		bind_anomaly_field.pulse_anomaly_update()
	end
	tick(0)
	tick(120001)
	check(rolls == 0 and reads > 0, role .. ": a disabled pulse skips the roll for both players")
	pulse = true
	tick(1)
	check(rolls == 0, role .. ": enabling the pulse respects the timer")
	tick(120001)
	check(rolls == 2, role .. ": an enabled pulse rolls once per player")
	pulse = false
	tick(120001)
	check(rolls == 2, role .. ": switching off again takes effect without restarting")
	pulse = nil
	tick(120001)
	check(rolls == 4, role .. ": missing option retains the stock roll")
	for _, value in ipairs({ 0, "0", "false" }) do
		pulse = value
		tick(120001)
		check(rolls == 4, role .. ": disabled value " .. tostring(value) .. " from the game record")
	end
	world.set_pulse_rule(nil)
	tick(120001)
	check(rolls == 6, role .. ": a world without a pulse rule still rolls for both players")
	math.random = original
end

done("mods zcp")
