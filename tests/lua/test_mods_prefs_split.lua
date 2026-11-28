-- One mod, one adapter: the small per-player keys of G.A.M.M.A. mods and the attachments of 479 Voiced Actor Refined, each
-- from its own adapter, in every process kind of the two modes (the roles of tests/lua/support/stubs.lua ROLE_ANSWERS).
--   * every key is registered by the adapter of its mod (the scope FOVs by 3DSS's, after that unit's code arrives), in
--     the order its mod's save writes them; across adapters the order is their file names' (disjoint keys);
--   * 479 Voiced Actor Refined: the companion route at load, the standing guard, the companion commands and wounds, the
--     squad distance answers and the injuries at its on_game_start, the voice sharing at the first update of a process
--     whose actor is a player's, all from coop_mods_voiced_actor_refined;
--   * Powered Exos declares its item rider key exo_devices (the code arrives from the item-state unit);
--   * an absent mod registers nothing and says nothing.
local PRISTINE = {}
for k, v in pairs(_G) do PRISTINE[k] = v end

local ROLES = { "cooph", "coopc", "srvw", "srvm", "srvc" }
local PLAYER = { cooph = true, coopc = true, srvw = false, srvm = false, srvc = true }
local ADAPTERS = { "coop_mods_3dss", "coop_mods_gamma_keybinds_fixes", "coop_mods_powered_exos", "coop_mods_remember_belt",
	"coop_mods_screen_space_shaders", "coop_mods_sorting_plus", "coop_mods_voiced_actor_refined", "coop_mods_xchg_3dss" }
-- key -> the adapter that registers it
local OWNER = {
	snk_saved_hud_fov = "coop_mods_3dss", snk_saved_gl_fov = "coop_mods_3dss",
	snk_bas_nvg_flag = "coop_mods_gamma_keybinds_fixes",
	beltMemory = "coop_mods_remember_belt",
	ssfx_saved_reload_time = "coop_mods_screen_space_shaders",
	rax_favorite_itms = "coop_mods_sorting_plus", rax_junk_itms = "coop_mods_sorting_plus",
	varefined_random_long_cd = "coop_mods_voiced_actor_refined",
}
-- the order of the keys of this unit's adapters (file names, then each mod's own order)
local ORDER = { "snk_bas_nvg_flag", "beltMemory", "ssfx_saved_reload_time", "rax_favorite_itms", "rax_junk_itms",
	"varefined_random_long_cd" }

local function fakes()
	local function local_save(keys)
		local data = {}
		for _, k in ipairs(keys) do data[k] = { mine = true } end
		local function save_state(m)
			for _, k in ipairs(keys) do m[k] = data[k] end
		end
		return { on_game_start = function() RegisterScriptCallback("save_state", save_state) end }
	end
	remember_outfit_belt = { on_save_state = function(m) m.beltMemory = {} end }
	agdd_voiced_actor = {
		save_state = function(m) m.varefined_random_long_cd = 0 end,
		actor_speak_base = function() return true end,
		actor_speak_default = function() end,
		squad_with_lang_muffle = function(s) return s end,
		npc_on_hit_callback = function() end,
		squad_near = function() return false end,
		squad_can_hear = function() return false end,
		squad_out = function() return true end,
	}
	zzz_rax_sortingplus_mcm = local_save({ "rax_favorite_itms", "rax_junk_itms" })
	scope_fov_mcm = local_save({ "snk_saved_hud_fov", "snk_saved_gl_fov" })
	bas_nvg_scopes = local_save({ "snk_bas_nvg_flag" })
	ssfx_weapons_dof = local_save({ "ssfx_saved_reload_time" })
	axr_companions_varefined = { actor_speak_npc_joined = function() end, actor_speak_npc_left = function() end }
	axr_companions = { actors_command = function() end, switch_companion_patrol_mode = function() end,
		switch_companion_gather_items = function() end, switch_companion_loot_corpses = function() end }
	for _, suffix in ipairs({ "to_wait_state", "to_follow_state", "to_attack_state", "hide_in_cover", "to_ignore_combat_state",
		"to_attack_only_actor_combat_enemy_state", "to_stealth_substate", "to_default_substate", "to_come_closer",
		"to_move_away", "add_waypoints", "remove_waypoints" }) do
		axr_companions["voiceover_companion_" .. suffix] = function() end
	end
	dialogs_axr_companion = { is_actor_companion = function() return false end }
	zzz_player_injuries = { health = {}, maxhp = {}, timedhp = {}, bhs_concussion = function() end }
	item_exo_device = {}
end

local function scenario(role, present)
	MODE = (role == "cooph" or role == "srvw" or role == "srvm") and "host" or "client"
	dofile("tests/lua/support/stubs_mods.lua")
	make_actor()
	local declared = {}
	coop_economy_mdata = { declare_item_key = function(k) declared[#declared + 1] = k end }
	if present then fakes() end
	local stock = present and {
		speak = agdd_voiced_actor.actor_speak_base, near = agdd_voiced_actor.squad_near,
		command = axr_companions.actors_command, concussion = zzz_player_injuries.bhs_concussion,
	}
	local logs = {}
	local base_printf = printf
	printf = function(fmt, ...)
		local ok, line = pcall(string.format, fmt, ...)
		logs[#logs + 1] = ok and line or tostring(fmt)
		if base_printf then return base_printf(fmt, ...) end
	end
	MODS_FILES = listed_present({ "coop_mods_core", "coop_mods_pdata" })
	for _, n in ipairs(listed_present(ADAPTERS)) do MODS_FILES[#MODS_FILES + 1] = n end
	table.sort(MODS_FILES)
	-- start_all's steps, with the file of each caller of coop_mods_pdata.register noted once every file is loaded (the
	-- adapters register their keys at their on_game_start)
	load_script("coop_main")
	for _, n in ipairs(MODE_FILES) do load_script(n) end
	LAZY_LOADED = {}
	for _, n in ipairs(MODS_FILES) do
		if not LAZY_LOADED[n] then load_script(n) end
	end
	local by, via, saved = {}, nil, {}
	local P = coop_mods_pdata
	local register, register_saved = P.register, P.register_saved
	local function caller()
		local info = debug.getinfo(3, "S")
		return tostring(info and info.source):match("([%w_]+)%.script$")
	end
	P.register = function(key, opts)
		by[key] = via or caller()
		return register(key, opts)
	end
	-- the keys a mod's own save writes are registered through coop_mods_pdata.register_saved: their adapter is its caller
	P.register_saved = function(...)
		via = caller()
		saved[via] = true
		local n = register_saved(...)
		via = nil
		return n
	end
	coop_main.on_game_start()
	for _, n in ipairs(MODE_FILES) do _G[n].on_game_start() end
	ROLE_INSTALL[role](coop_mode)
	for _, n in ipairs(MODS_FILES) do _G[n].on_game_start() end
	coop_mods_core.finish_startup()
	SendScriptCallback("actor_on_first_update")
	local C = coop_mods_core
	local label = role .. (present and "" or " (mods absent)") .. ": "

	if not present then
		local any = false
		for key in pairs(OWNER) do any = any or P.owns(key) end
		check(not any and next(declared) == nil, label .. "no key registered, no item key declared")
		local loud = false
		for _, e in ipairs(C.unattached) do
			if not e.message or e.message:sub(1, 2) == "! " then
				for _, what in ipairs({ "misc.prefs", "misc.voiced_actor", "misc.bhs", "misc.exo", "voice_fx", "compui",
					"actor_voice" }) do
					if e.label:find(what, 1, true) == 1 then loud = true end
				end
			end
		end
		check(not loud, label .. "no adapter says a point is missing")
		logs = {}
		coop_main.print_status()
		local said = false
		for _, l in ipairs(logs) do
			for _, tag in ipairs({ "[sorting_plus]", "[remember_belt]", "[gamma_keybinds_fixes]", "[screen_space_shaders]",
				"[voiced_actor_refined]", "[powered_exos]" }) do
				if l:find(tag, 1, true) then said = true end
			end
		end
		check(not said, label .. "no status line of an adapter whose mod is absent")
		return
	end

	-- the reader of the keys a mod's own save writes is coop_mods_pdata's: no adapter keeps a copy of it
	for _, n in ipairs({ "coop_mods_gamma_keybinds_fixes", "coop_mods_remember_belt", "coop_mods_screen_space_shaders",
		"coop_mods_sorting_plus" }) do
		check(saved[n], label .. n .. " registers its keys through coop_mods_pdata.register_saved")
	end
	-- each key by its own adapter
	for key, owner in pairs(OWNER) do
		check(P.owns(key) and by[key] == owner, label .. key .. " registered by " .. owner .. " (" .. tostring(by[key]) .. ")")
	end
	local at = {}
	for i, key in ipairs(P.registered()) do at[key] = i end
	local ordered = true
	for i = 2, #ORDER do ordered = ordered and at[ORDER[i - 1]] and at[ORDER[i]] and at[ORDER[i - 1]] < at[ORDER[i]] end
	check(ordered, label .. "the keys in the order of the adapters' file names, each mod's in its save's order")
	check(at.snk_saved_hud_fov and at.snk_saved_gl_fov and at.snk_saved_hud_fov < at.snk_saved_gl_fov
		and at.snk_saved_gl_fov < at.snk_bas_nvg_flag, label .. "the scope FOVs first (3DSS), in its save's order")
	for _, e in ipairs(C.unattached) do
		if e.label:find("misc.prefs.", 1, true) == 1 then check(false, label .. "a prefs probe did not attach: " .. tostring(e.message)) end
	end
	check(table.concat(declared, ",") == "exo_devices", label .. "Powered Exos declares its item rider key exo_devices ("
		.. table.concat(declared, ",") .. ")")

	-- 479 Voiced Actor Refined: one adapter
	local function from_adapter(f)
		local info = type(f) == "function" and debug.getinfo(f, "S")
		return info and tostring(info.source):find("coop_mods_voiced_actor_refined.script", 1, true) ~= nil
	end
	check(agdd_voiced_actor.actor_speak_base ~= stock.speak and from_adapter(agdd_voiced_actor.actor_speak_base),
		label .. "the actor's voice line is the adapter's (standing guard, and the sharing where the actor is a player's)")
	check(agdd_voiced_actor.squad_near ~= stock.near and from_adapter(agdd_voiced_actor.squad_near),
		label .. "the squad distance answers are the adapter's")
	check(from_adapter(axr_companions.actors_command), label .. "the companion commands are the adapter's")
	check(zzz_player_injuries.bhs_concussion ~= stock.concussion and from_adapter(zzz_player_injuries.bhs_concussion),
		label .. "the injuries' concussion waits for a standing player: the adapter's")
	check(coop_mods_pdata.owns("coop_bhs_parts") and coop_mods_pdata.owns("head_tbl"), label .. "the injuries' parts are per player")
	local pos = {}
	for i, l in ipairs(C.wrapped) do
		if pos[l] == nil then pos[l] = i end
	end
	local function before(a, b) return pos[a] ~= nil and pos[b] ~= nil and pos[a] < pos[b] end
	check(before("voice_fx.companion_route", "voice_fx.actors_command")
		and before("voice_fx.actors_command", "voice_fx.actor_speak_npc_joined")
		and before("voice_fx.actor_speak_npc_joined", "voice_fx.actor_speak_npc_left")
		and before("voice_fx.actor_speak_npc_left", "voice_fx.stock_wound")
		and before("voice_fx.stock_wound", "compui.squad_near")
		and before("compui.squad_near", "compui.squad_can_hear") and before("compui.squad_can_hear", "compui.squad_out"),
		label .. "the labels in the order they had: route (load), commands, wounds (on_game_start), squad answers")
	if PLAYER[role] then
		check(before("compui.squad_out", "actor_voice.share"), label .. "the voice sharing last, at the first update")
	else
		check(pos["actor_voice.share"] == nil, label .. "no voice sharing where the actor is nobody's")
	end
end

local passed, failed = 0, 0
local function run(role, present)
	local env = {}
	for k, v in pairs(PRISTINE) do env[k] = v end
	env._G = env
	env.loadstring = function(...)
		local f, err = loadstring(...)
		if f then setfenv(f, env) end
		return f, err
	end
	env.dofile = function(path)
		local f = assert(loadfile(path))
		setfenv(f, env)
		return f()
	end
	setfenv(scenario, env)
	setfenv(fakes, env)
	local ok, e = pcall(scenario, role, present)
	passed, failed = passed + (env.PASSES or 0), failed + (env.FAILS or 0)
	if not ok then
		failed = failed + 1
		print("  FAIL " .. role .. ": " .. tostring(e))
	end
end
for _, role in ipairs(ROLES) do
	run(role, true)
	run(role, false)
end
print(string.format("mods prefs split: %d passed, %d failed", passed, failed))
if failed > 0 then error("MODS PREFS SPLIT FAILED") end
