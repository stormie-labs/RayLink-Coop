-- The NPC mods' adapters: each mod of the NPC group installs from its own adapter (coop_mods_<mod>.script), asks the mode
-- only through the facade, stays quiet without its mod and is loud when its mod changed. The XCV adapter registers the
-- squad attachment for NPC compatibility startup so companions' rule is installed first.
dofile("tests/lua/support/harness_npc.lua")
local modes = dofile("tests/lua/support/modes.lua")
dofile("tests/lua/support/script_sets.lua")

-- The answers of the five processes of the two modes: the Co-op host, a Co-op client, the world server, a map server, a
-- Server player's client.
local ROLES = {
	cooph = { set = "hostplay" },
	coopc = { set = "hostplay", over = { decides_world = false, leads_here = false, is_player_mirror = true } },
	srvw = { set = "srv_world" },
	srvm = { set = "srv_map" },
	srvc = { set = "hostplay", over = { decides_world = false, leads_here = false, is_player_mirror = true } },
	none = { set = "none" },
}
local ROLE_NAMES = { "cooph", "coopc", "srvw", "srvm", "srvc" }
local DECIDES = { cooph = true, coopc = false, srvw = true, srvm = true, srvc = false }

-- axr_main runs on_game_start in file-name order: the adapters of the NPC mods, then coop_npc_compat.
local ADAPTERS = { "coop_mods_gamma_ai_rework", "coop_mods_gamma_no_npc_ff", "coop_mods_gamma_psy_rework",
	"coop_mods_night_mutants", "coop_mods_peace_zone", "coop_mods_xcv_phantoms", "coop_mods_xcv_phantoms_fix" }
local PHANTOM_ADAPTERS = { "coop_mods_gamma_psy_rework", "coop_mods_xcv_phantoms", "coop_mods_xcv_phantoms_fix" }
local NEW_ADAPTERS = { "coop_mods_gamma_sin_mutants", "coop_mods_stealth_kill_detection", "coop_mods_stealth_overhaul",
	"coop_mods_weapon_cover_tilt" }

if script_variant() == "anomaly" then
	for _, group in ipairs({ ADAPTERS, NEW_ADAPTERS }) do
		for _, name in ipairs(group) do
			check(not our_file("scripts", name .. ".script"), "plain Anomaly has no " .. name)
		end
	end
	check(not our_file("configs", "coop_route_npc_gamma.ltx"), "plain Anomaly has no build-specific NPC routes")
	print(string.format("%d passed, %d failed", PASSES, FAILS))
	return
end

local function answers(role)
	local r = ROLES[role]
	local over = {}
	for k, v in pairs(r.over or {}) do over[k] = function() return v end end
	return r.set, over
end

local function boot(role)
	reset_world()
	local M = machine(DECIDES[role] and "host" or "client", DECIDES[role] and 0 or 1,
		DECIDES[role] and { [0] = 0, [1] = 500 } or { [0] = 500, [1] = 0 })
	local E = M.env
	if role == "none" then E.coop.is_active = function() return false end end
	local proxy = M.add(make_obj(500, 100, 0, 0))
	E.story_objects = { object_id_by_story_id = { actor = 0 } }
	E.getFS = function() return { exist = function() return false end, update_path = function() return "absent/x.script" end } end
	E.UnregisterScriptCallback = function(name, f)
		local list = M.callbacks[name] or {}
		for i = #list, 1, -1 do if list[i] == f then table.remove(list, i) end end
	end
	E.coop_main.callback_registered = function(name, f)
		for _, v in ipairs(M.callbacks[name] or {}) do if v == f then return true end end
		return false
	end
	E.xr_combat_ignore = { fighting_with_actor_npcs = {} }
	if not E.coop_trust then load_script(M, "coop_trust") end
	load_script(M, "coop_npc_players")
	local facade = load_script(M, "coop_mode")
	modes.live(facade, function(name) return load_script(M, name) end)
	local set, over = answers(role)
	modes.install(facade, set, over)
	load_script(M, "coop_mods_core")
	return M, E, proxy
end

for _, role in ipairs(ROLE_NAMES) do
	local M, E = boot(role)
	load_script(M, "coop_route")
	local comp = load_script(M, "coop_npc_companions")
	local orig = function() return "enemy rule" end
	local first, second = { onEvalEnemy = orig }, { escorteval = orig }
	E.companion_enemy_first, E.companion_enemy_second = first, second
	assert(comp.offer_enemy_eval(first, "onEvalEnemy", 1))
	assert(comp.offer_enemy_eval(second, "escorteval", 2))
	comp.on_game_start()
	local sites = E.coop_mods_core.timing_sites
	check(sites[first] and sites[first].onEvalEnemy == "companions.onEvalEnemy"
		and sites[second] and sites[second].escorteval == "companions.escorteval",
		role .. ": both companion enemy-rule aliases are recorded as core attachments")
	check(first.onEvalEnemy == second.escorteval and first.onEvalEnemy ~= orig,
		role .. ": both companion enemy-rule aliases share one wrapper")
end

local function start(M, list)
	local out = {}
	for _, name in ipairs(list) do
		local a = load_script(M, name)
		a.on_game_start()
		out[name] = a
	end
	return out
end

-- The mods, shaped as their scripts: module functions, a private callback registered by value, file locals.
local function mods(E)
	local t = {}
	local verification_npc = { [20] = 15 }
	local function npc_on_hit_callback(npc, amount, _, who) return "hit" end
	t.ai = {
		on_game_start = function() E.RegisterScriptCallback("npc_on_hit_callback", npc_on_hit_callback) end,
		scheme_camper = function(enemy) return enemy:id() == E.db.actor:id() end,
		scheme_cover = function(enemy) return enemy:id() == E.db.actor:id() end,
		verification = function() return verification_npc end,
	}
	E.schemes_ai_gamma = t.ai
	t.ff = {}
	function t.ff.npc_on_before_hit(npc, h, bone, flags)
		if h.draftsman:id() == E.db.actor:id() then return end
		h.power = 0
	end
	function t.ff.on_game_start() E.RegisterScriptCallback("npc_on_before_hit", t.ff.npc_on_before_hit) end
	E.grok_no_npc_friendly_fire = t.ff
	t.night = { se_obj_outside_spawn_radius = function(se) return se.position:distance_to(E.db.actor:position()) > 75 end }
	E.night_mutants = t.night
	t.peace = { npcs_friendly_to_community = function() return true end, level_is_bar = function() return true end }
	E.gameplay_peace_zone = t.peace
	local psy_table = { actor_psy_health = 0.9 }
	t.psy = { get_ppe_intensity = function() return (1 - psy_table.actor_psy_health) * 0.5 end,
		set_psy_health = function(v) t.psy.set_to = v end }
	E.arszi_psy = t.psy
	E.coop_economy_mdata = { player_value = function() return { actor_psy_health = 0.2 } end }
	local spawned_phantoms, psi_hit_power = {}, 3
	t.xcv = { power = function() return psi_hit_power end }
	t.psi_calls = {}
	function t.xcv.psi_health_hit(enable) t.psi_calls[#t.psi_calls + 1] = enable end
	function t.xcv.monster_on_update(npc) return spawned_phantoms[npc:id()] end
	function t.xcv.on_game_start() E.RegisterScriptCallback("monster_on_update", t.xcv.monster_on_update) end
	-- Maybelline's fix: its replacement of xcv's actor_on_update reads the original's private settings as globals
	function t.xcv.actor_on_update() return xcv_phantoms and xcv_phantoms.phantom_frequency end
	E.xcv_phantoms = t.xcv
	E.r_file_as_string = function() return "local phantom_frequency = 30\nlocal phantoms_appear_at = 5\n" end
	E.coop_route = { script_of = function(f) return f == t.xcv.actor_on_update and "xcv_phantoms_fix" or nil end,
		inherit_source = function() end }
	t.squads = { sim_squad_scripted = { get_current_task = function(self) return "stock" end } }
	E.sim_squad_scripted = t.squads
	local function monster_on_update() end
	t.manager = { on_game_start = function() E.RegisterScriptCallback("monster_on_update", monster_on_update) end }
	E.phantom_manager = t.manager
	return t
end

-- Every slot the adapters of this file attach to, by name: { name -> value now }.
local function slots(t)
	local _, ai_hit = debug.getupvalue(t.ai.on_game_start, 2)
	local _, dynamic = debug.getupvalue(t.manager.on_game_start, 2)
	return {
		["schemes_ai_gamma.npc_on_hit_callback"] = ai_hit,
		["schemes_ai_gamma.scheme_camper"] = t.ai.scheme_camper,
		["schemes_ai_gamma.scheme_cover"] = t.ai.scheme_cover,
		["grok_no_npc_friendly_fire.npc_on_before_hit"] = t.ff.npc_on_before_hit,
		["night_mutants.se_obj_outside_spawn_radius"] = t.night.se_obj_outside_spawn_radius,
		["gameplay_peace_zone.npcs_friendly_to_community"] = t.peace.npcs_friendly_to_community,
		["arszi_psy.get_ppe_intensity"] = t.psy.get_ppe_intensity,
		["xcv_phantoms.monster_on_update"] = t.xcv.monster_on_update,
		["xcv_phantoms.psi_health_hit"] = t.xcv.psi_health_hit,
		["xcv_phantoms.actor_on_update"] = t.xcv.actor_on_update,
		["sim_squad_scripted.get_current_task"] = t.squads.sim_squad_scripted.get_current_task,
		["phantom_manager.monster_on_update"] = dynamic,
	}
end

local function changed(before, after)
	local out = {}
	for k, v in pairs(after) do if before[k] ~= v then out[#out + 1] = k end end
	table.sort(out)
	return table.concat(out, " ")
end

local function read(path)
	local fh = assert(io.open(assert(our_file("scripts", path), path), "rb"))
	local s = fh:read("*a")
	fh:close()
	return s
end

-- The adapters ask the mode only through the facade: no context of the NPC group's own role answers.
for _, name in ipairs(ADAPTERS) do
	local src = read(name .. ".script")
	check(not src:find("host_on", 1, true) and not src:find("is_client", 1, true) and not src:find("is_world_server", 1, true),
		name .. ": the facade's questions only")
	check(src:sub(1, 3) == "-- " and src:find("_test = {", 1, true) ~= nil, name .. ": layer label first, one _test table")
end

-- The adapters of the stealth, tilt, silent kill and Sin mods, moved out of the NPC group's common files. Stealth
-- Overhaul's player banks keep the NPC group's own questions of their exact move (coop_npc_players.host_on, is_client).
local FACADE_ONLY = { coop_mods_gamma_sin_mutants = true, coop_mods_stealth_kill_detection = true,
	coop_mods_weapon_cover_tilt = true }
for _, name in ipairs(NEW_ADAPTERS) do
	local path = our_file("scripts", name .. ".script")
	check(path ~= nil and path:find("gamedata_gamma", 1, true) == 1, name .. ": the adapter is in the build's set")
	local src = path and read(name .. ".script") or ""
	if FACADE_ONLY[name] then
		check(src ~= "" and not src:find("host_on", 1, true) and not src:find("is_client", 1, true)
			and not src:find("is_world_server", 1, true), name .. ": the facade's questions only")
	end
	check(src:sub(1, 3) == "-- " and select(2, src:gsub("\n_test = {", "")) == 1, name .. ": layer label first, one _test table")
end

-- The router keys a handler by the file it is written in: the moved world handlers keep the level's authority. The pairs
-- of the build's adapters are the build's route table (coop_route_npc_gamma.ltx); the common table names no adapter of a
-- build outside its comments, and no pair of a handler coop_npc_adapters no longer has.
do
	local function config(name)
		local path = our_file("configs", name)
		if not path then return "" end
		local fh = assert(io.open(path, "rb"))
		local s = fh:read("*a")
		fh:close()
		return s
	end
	local build, common = config("coop_route_npc_gamma.ltx"), config("coop_route_npc.ltx")
	for _, pair in ipairs({ "npc_on_hit_callback@coop_mods_gamma_ai_rework", "npc_on_before_hit@coop_mods_gamma_no_npc_ff",
		"npc_on_before_hit@coop_mods_peace_zone", "monster_on_update@coop_mods_xcv_phantoms",
		"npc_on_before_hit@coop_mods_stealth_overhaul" }) do
		local pattern = "\n" .. pair:gsub("%p", "%%%0") .. "%s*=%s*level"
		check(build:find("%[route_pairs%]") ~= nil and build:find(pattern) ~= nil,
			"the build's route table keeps " .. pair .. " on the level's authority")
	end
	local named = {}
	for line in common:gmatch("[^\r\n]+") do
		if line:find("coop_mods_", 1, true) and not line:match("^%s*;") then named[#named + 1] = line end
	end
	check(common ~= "" and #named == 0, "the common route table names no adapter of a build: " .. table.concat(named, " | "))
	for _, dead in ipairs({ "npc_on_hit_callback@coop_npc_adapters", "npc_on_before_hit@coop_npc_adapters" }) do
		check(not common:find("\n" .. dead, 1, true), "the common route table has no pair " .. dead .. " (no such handler)")
	end
end

-- The adapters' startup order is the file-name order: before NPC compatibility, the phantom ones psy, XCV, its fix.
do
	local sorted = {}
	for i, n in ipairs(ADAPTERS) do sorted[i] = n end
	sorted[#sorted + 1] = "coop_npc_compat"
	table.sort(sorted)
	check(sorted[#sorted] == "coop_npc_compat", "every NPC mod adapter starts before coop_npc_compat")
	check(PHANTOM_ADAPTERS[1] < PHANTOM_ADAPTERS[2] and PHANTOM_ADAPTERS[2] < PHANTOM_ADAPTERS[3],
		"the phantom adapters start psy, contact and squad, fix by their names")
end

for _, role in ipairs(ROLE_NAMES) do
	local M, E, proxy = boot(role)
	local t = mods(E)
	local steps = {}
	local K = load_script(M, "coop_npc_compat")
	local was = slots(t)
	local contact_wrapper
	for _, name in ipairs(ADAPTERS) do
		start(M, { name })
		if name == "coop_mods_xcv_phantoms" then contact_wrapper = t.xcv.psi_health_hit end
		local now = slots(t)
		steps[name] = changed(was, now)
		was = now
	end
	t.ai.on_game_start(); t.ff.on_game_start(); t.xcv.on_game_start(); t.manager.on_game_start()
	load_script(M, "coop_npc_phantoms")
	load_script(M, "coop_npc_adapters")
	local class = t.squads.sim_squad_scripted
	check(not steps.coop_mods_xcv_phantoms:find("sim_squad_scripted.get_current_task", 1, true),
		role .. ": XCV leaves the squad slot for companions' startup")
	-- The companions' startup supplies the inner rule for this slot.
	local companion_task = function() return "companion" end
	class.get_current_task = companion_task
	was = slots(t)
	K.on_game_start()
	local after_compat = slots(t)
	steps.coop_npc_compat = changed(was, after_compat)
	check(class.get_current_task ~= companion_task and class.get_current_task({ id = 100 }) == "companion",
		role .. ": XCV wraps the companions' result from NPC compatibility startup")

	check(steps.coop_mods_gamma_ai_rework == "schemes_ai_gamma.npc_on_hit_callback schemes_ai_gamma.scheme_camper "
		.. "schemes_ai_gamma.scheme_cover", role .. ": AI Rework changes its own slots: " .. steps.coop_mods_gamma_ai_rework)
	check(steps.coop_mods_gamma_no_npc_ff == "grok_no_npc_friendly_fire.npc_on_before_hit",
		role .. ": No NPC Friendly Fire changes its own slot: " .. steps.coop_mods_gamma_no_npc_ff)
	check(steps.coop_mods_night_mutants == "night_mutants.se_obj_outside_spawn_radius",
		role .. ": Night Mutants changes its own slot: " .. steps.coop_mods_night_mutants)
	check(steps.coop_mods_peace_zone == "gameplay_peace_zone.npcs_friendly_to_community",
		role .. ": the peace zone changes its own slot: " .. steps.coop_mods_peace_zone)
	check(steps.coop_mods_gamma_psy_rework == "arszi_psy.get_ppe_intensity",
		role .. ": Psy rework changes its own slot: " .. steps.coop_mods_gamma_psy_rework)
	check(steps.coop_mods_xcv_phantoms == "xcv_phantoms.monster_on_update xcv_phantoms.psi_health_hit",
		role .. ": XCV phantoms change their own contact slots: " .. steps.coop_mods_xcv_phantoms)
	check(steps.coop_mods_xcv_phantoms_fix == "xcv_phantoms.actor_on_update",
		role .. ": the XCV fix changes its own slot: " .. steps.coop_mods_xcv_phantoms_fix)
	check(steps.coop_npc_compat == "phantom_manager.monster_on_update sim_squad_scripted.get_current_task",
		role .. ": NPC compatibility startup binds the stock phantoms and runs the registered squad attachment: "
			.. steps.coop_npc_compat)

	-- one wrap of xcv_phantoms.psi_health_hit, the contact's: it applies the fix's switch enable_psi_hit first (the fix
	-- turns the psy hit of a phantom off), then the contact
	local psi_labels = 0
	for _, label in ipairs(E.coop_mods_core.wrapped) do
		if label == "xcv_phantoms.contact" or label:find("psi_health_hit", 1, true) then psi_labels = psi_labels + 1 end
	end
	check(t.xcv.psi_health_hit == contact_wrapper and psi_labels == 2,
		role .. ": one wrap of psi_health_hit, the contact's, next to its monster_on_update (" .. psi_labels .. " labels)")
	t.xcv.psi_health_hit(true)
	t.xcv.enable_psi_hit = false
	t.xcv.psi_health_hit(true)
	t.xcv.enable_psi_hit = nil
	check(t.psi_calls[1] == true and t.psi_calls[2] == false and #t.psi_calls == 2,
		role .. ": psi_health_hit honours the fix's enable_psi_hit in a session (" .. tostring(t.psi_calls[1]) .. ", "
			.. tostring(t.psi_calls[2]) .. ")")
	local squad_label = false
	for _, label in ipairs(E.coop_mods_core.wrapped) do
		if label == "xcv_phantoms.squad" then squad_label = true end
	end
	check(squad_label, role .. ": the squad place is attached through coop_mods_core.wrap (xcv_phantoms.squad)")

	local native = {}
	for _, a in ipairs(K._applied()) do if a:sub(1, 13) == "native:phanto" then native[#native + 1] = a end end
	check(#native == 1 and native[1] == "native:phantoms", role .. ": compat lists the stock phantoms only: " .. table.concat(native, " "))
	local listed = {}
	for _, name in ipairs(PHANTOM_ADAPTERS) do
		for _, a in ipairs(M.env[name]._test.applied()) do listed[#listed + 1] = a end
	end
	check(table.concat(listed, " ") == "native:phantom_psy native:phantom_contact native:phantom_squad native:phantom_xcv_fix",
		role .. ": the phantom adapters report psy, contact, squad, fix: " .. table.concat(listed, " "))

	-- npc_on_before_hit: the mod's handler swapped in place, the peace zone's own handler once
	local hits = M.callbacks.npc_on_before_hit or {}
	local ff_n = 0
	for _, f in ipairs(hits) do if f == t.ff.npc_on_before_hit then ff_n = ff_n + 1 end end
	check(ff_n == 1 and #hits == 2, role .. ": npc_on_before_hit holds the wrapped mod handler and the peace zone's, once each")

	-- the facade decides: the decider runs a player's case, a player's machine leaves it to the decider
	local npc = M.add(make_obj(20, 100, 0, 0))
	local by_player, by_npc = { draftsman = proxy, power = 1 }, { draftsman = M.add(make_obj(30, 100, 0, 0)), power = 1 }
	t.ff.npc_on_before_hit(npc, by_player, 0, {})
	t.ff.npc_on_before_hit(npc, by_npc, 0, {})
	if DECIDES[role] then
		check(by_player.power == 1 and by_npc.power == 0, role .. ": a player's shot counts, NPC-to-NPC friendly fire stays off")
		check(t.ai.scheme_camper(proxy) == true, role .. ": AI schemes run as the player")
	else
		check(by_player.power == 1 and by_npc.power == 1, role .. ": a player's machine leaves the hit to the decider")
		check(t.ai.scheme_camper(proxy) == false, role .. ": AI schemes are the mod's here")
	end
	local log = table.concat(M.log, "\n")
	check(not log:find("! mod", 1, true), role .. ": every point attached, nothing loud")
end

do
	local M, E = boot("none")
	local t = mods(E)
	local class = t.squads.sim_squad_scripted
	local task = class.get_current_task
	local K = load_script(M, "coop_npc_compat")
	start(M, { "coop_mods_xcv_phantoms", "coop_mods_xcv_phantoms_fix" })
	check(class.get_current_task == task, "none: XCV defers the squad attachment to NPC compatibility startup")
	K.on_game_start()
	check(class.get_current_task ~= task and class.get_current_task({ id = 100 }) == "stock",
		"none: XCV keeps the stock squad result")
	t.xcv.enable_psi_hit = false
	t.xcv.psi_health_hit(true)
	check(t.psi_calls[1] == true and #t.psi_calls == 1, "none: XCV keeps the stock psi hit argument")
end

-- The mods of the four adapters, shaped as their scripts: Stealth Overhaul's formula with its six file locals and its hit
-- handler registered by value (tests\lua\test_npc_stealth_facts.lua runs the real visual_memory_manager), Weapon Cover
-- Tilt's two questions, the meeting's safemode condition, Sin's two handlers registered by value, Stealth Kill Detection.
local function stealth_mods(E)
	local t = {}
	local env = setmetatable({ IsMoveState = function() return false end }, { __index = E })
	E.level.actor_moving_state = function() return 1 end -- the facts' poll of this machine's player
	setfenv(assert(loadstring([[
		local vision_memory, marked, actor_marked = {}, {}, 0
		local jacketmult, get_camo_k, pewpewmult = 1, 0, 0
		function get_visible_value(npc, who)
			return vision_memory, marked, actor_marked, jacketmult, get_camo_k, pewpewmult
		end
		function npc_on_before_hit(npc, h) return marked end
		function on_game_start() RegisterScriptCallback("npc_on_before_hit", npc_on_before_hit) end
	]], "@visual_memory_manager.script")), env)()
	t.visual = env
	E.stealth_mcm, E.visual_memory_manager = {}, env
	E.weapon_cover_tilt = { is_tilt_enabled = function() return false end, is_tilt_key_pressed = function() return false end }
	t.conditions = { actor_is_safemode = function() return false end }
	E.xr_conditions = t.conditions
	t.sin = {}
	function t.sin.monster_on_before_hit() end
	function t.sin.on_enemy_eval() end
	function t.sin.on_game_start()
		E.RegisterScriptCallback("monster_on_before_hit", t.sin.monster_on_before_hit)
		E.RegisterScriptCallback("on_enemy_eval", t.sin.on_enemy_eval)
	end
	E.grok_sin_allied_to_mutants = t.sin
	E.stealth_kill_detection = { send_on_skill_cb = function() end }
	t.silent = {}
	E.coop_npc_world = { on_silent_kill = function(f) t.silent[#t.silent + 1] = f return true end }
	return t
end

local function stealth_slots(t)
	return {
		["visual_memory_manager.get_visible_value"] = t.visual.get_visible_value,
		["visual_memory_manager.npc_on_before_hit"] = t.visual.npc_on_before_hit,
		["xr_conditions.actor_is_safemode"] = t.conditions.actor_is_safemode,
		["grok_sin_allied_to_mutants.monster_on_before_hit"] = t.sin.monster_on_before_hit,
		["grok_sin_allied_to_mutants.on_enemy_eval"] = t.sin.on_enemy_eval,
	}
end

-- Each of the four adapters attaches its own slots once, a second start of each changes nothing, and the stealth facts
-- the two stealth adapters ask for register their shared callbacks once.
local SHARED_FACTS = { "actor_on_update", "load_state", "coop_on_world_leaving", "coop_world_back", "on_level_changing",
	"actor_on_net_destroy", "npc_on_net_destroy" }
local SLOTS_OF = {
	coop_mods_gamma_sin_mutants = "grok_sin_allied_to_mutants.monster_on_before_hit grok_sin_allied_to_mutants.on_enemy_eval",
	coop_mods_stealth_kill_detection = "",
	coop_mods_stealth_overhaul = "visual_memory_manager.get_visible_value visual_memory_manager.npc_on_before_hit",
	coop_mods_weapon_cover_tilt = "",
}
for _, role in ipairs(ROLE_NAMES) do
	local M, E = boot(role)
	local t = stealth_mods(E)
	t.visual.on_game_start()
	t.sin.on_game_start()
	load_script(M, "coop_npc_stealth_facts")
	load_script(M, "coop_credit")
	local relations = load_script(M, "coop_npc_relations")
	local present = true
	for _, name in ipairs(NEW_ADAPTERS) do present = present and our_file("scripts", name .. ".script") ~= nil end
	check(present, role .. ": the four adapters are installed")
	local steps, was = {}, stealth_slots(t)
	for _, name in ipairs(present and NEW_ADAPTERS or {}) do
		start(M, { name })
		local now = stealth_slots(t)
		steps[name] = changed(was, now)
		was = now
	end
	relations.on_game_start()
	for _, name in ipairs(NEW_ADAPTERS) do
		check(steps[name] == SLOTS_OF[name], role .. ": " .. name .. " changes its own slots at its start: "
			.. tostring(steps[name]))
	end
	M.fire("actor_on_update")
	local first = changed(was, stealth_slots(t))
	check(first == "xr_conditions.actor_is_safemode", role .. ": Weapon Cover Tilt wraps the safemode condition at the first "
		.. "update, after every script's start: " .. first)
	was = stealth_slots(t)
	for _, name in ipairs(present and NEW_ADAPTERS or {}) do M.env[name].on_game_start() end
	M.fire("actor_on_update")
	check(changed(was, stealth_slots(t)) == "", role .. ": a second start of each adapter attaches nothing again")
	check(#t.silent == 1, role .. ": Stealth Kill Detection listens to the silent kills of coop_npc_world once (" .. #t.silent .. ")")
	local hits, sin_hits = 0, 0
	for _, f in ipairs(M.callbacks.npc_on_before_hit or {}) do
		if f == t.visual.npc_on_before_hit then hits = hits + 1 end
	end
	for _, f in ipairs(M.callbacks.monster_on_before_hit or {}) do
		if f == t.sin.monster_on_before_hit then sin_hits = sin_hits + 1 end
	end
	check(hits == 1 and #(M.callbacks.npc_on_before_hit or {}) == 1 and sin_hits == 1,
		role .. ": the wrapped hit handlers replace the mods' registrations, once each")
	local once = true
	for _, name in ipairs(SHARED_FACTS) do
		local n = 0
		for _, f in ipairs(M.callbacks[name] or {}) do
			if debug.getinfo(f, "S").source == "@coop_npc_stealth_facts.script" then n = n + 1 end
		end
		once = once and n == 1
	end
	check(once and #(M.callbacks.actor_on_weapon_fired or {}) == 1,
		role .. ": the stealth facts of the two adapters register their shared callbacks once")
	local labels = {}
	for _, label in ipairs(E.coop_mods_core.wrapped) do labels[label] = (labels[label] or 0) + 1 end
	check(labels["npc.stealth_facts"] == 1 and labels["stealth_overhaul.banks"] == 1 and labels["npc.wct_safemode"] == 1
		and labels["npcrel.sin_shooter"] == 1 and labels["npcrel.sin_behaviour"] == 1,
		role .. ": every attachment is a wrap of coop_mods_core under its label, once per mod function")
	check(not table.concat(M.log, "\n"):find("! mod", 1, true), role .. ": every point of the four adapters attached, nothing loud")
end

-- An absent mod is quiet; a mod without the function the adapter attaches to is loud, in the log and in coop_status.
do
	local M = boot("cooph")
	start(M, ADAPTERS)
	for _, name in ipairs(NEW_ADAPTERS) do
		if our_file("scripts", name .. ".script") then start(M, { name }) end
	end
	M.fire("actor_on_update")
	check(#M.env.coop_mods_core.unattached == 0 and not table.concat(M.log, "\n"):find("!", 1, true),
		"absent mods: the adapters are quiet")
end
do
	local M, E = boot("cooph")
	E.schemes_ai_gamma = { scheme_cover = function(enemy) return true end }
	E.grok_no_npc_friendly_fire = { renamed = function() end }
	E.night_mutants = {}
	E.gameplay_peace_zone = { level_is_bar = function() return true end }
	E.arszi_psy = {}
	E.coop_economy_mdata = { player_value = function() end }
	E.xcv_phantoms = { psi_health_hit = function() end }
	E.grok_sin_allied_to_mutants = {}
	E.stealth_mcm, E.visual_memory_manager = {}, {}
	E.level.actor_moving_state = function() return 1 end
	E.weapon_cover_tilt = { is_tilt_enabled = function() return false end, is_tilt_key_pressed = function() return false end }
	E.xr_conditions = {}
	E.stealth_kill_detection = {}
	E.coop_npc_world = { on_silent_kill = function() end }
	load_script(M, "coop_npc_compat")
	load_script(M, "coop_npc_stealth_facts")
	load_script(M, "coop_credit")
	start(M, ADAPTERS)
	for _, name in ipairs(NEW_ADAPTERS) do
		if our_file("scripts", name .. ".script") then start(M, { name }) end
	end
	M.fire("actor_on_update")
	local labels = {}
	for _, e in ipairs(E.coop_mods_core.unattached) do labels[e.label] = e.message end
	local log = table.concat(M.log, "\n")
	for _, label in ipairs({ "gamma_ai_rework.hit_callback", "ai_rework.scheme_camper", "gamma_no_npc_ff.npc_on_before_hit",
		"night_mutants.se_obj_outside_spawn_radius", "peace_zone.npcs_friendly_to_community", "gamma_psy_rework.get_ppe_intensity",
		"xcv_phantoms.contact", "npcrel.sin_shooter", "npcrel.sin_behaviour", "stealth_overhaul.banks", "npc.wct_safemode",
		"credit_silent_kill" }) do
		check(labels[label] and labels[label]:find("changed", 1, true) and log:find(label, 1, true),
			"a changed mod is loud: " .. label .. " (" .. tostring(labels[label]) .. ")")
	end
end

-- A respawned player's fresh psy health (coop_mods_core "actor_respawned") is the stock joint's in coop_mods_fixes:
-- arszi_psy is stock and Psy rework keeps the members it uses, so a plain install has it too. The Psy rework adapter
-- installed beside it adds no second reset.
do
	local M, E = boot("cooph")
	local t = mods(E)
	local sets, set = 0, t.psy.set_psy_health
	t.psy.set_psy_health = function(v) sets = sets + 1 return set(v) end
	start(M, { "coop_mods_fixes", "coop_mods_gamma_psy_rework" })
	E.coop_mods_core.on_actor_respawned()
	check(t.psy.set_to == 1 and sets == 1,
		"a respawn sets arszi's psy health to 1 once, from the common stock joint, with the Psy rework adapter (" .. sets .. ")")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
