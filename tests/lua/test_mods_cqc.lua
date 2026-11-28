-- The combat attachments of G.A.M.M.A. Close Quarter Combat (grok_bo, momo_multihit_fix):
--   - momo's multi-hit fix: one network bullet through two bones is one hit (the shooter, the receiver and the bullet id
--     name it), on the machine whose actor is a player; the slot is momo's wrapper inside the damage balancer's handler,
--     so it lives in the balancer's adapter (coop_mods_gamma_actor_damage_balancer) with every step on that handler,
--     wrapped once with the old label "momo_multihit_fix.actor_on_before_hit:bullet_id";
--   - Grok's stalker hit, in coop_mods_gamma_close_quarter_combat (grok_bo.npc_on_before_hit, rewritten by coop_npc_compat): a forwarded axe wound keeps the swing's
--     power through the 281- Axes Remodel adapter (coop_mods_axes_remodel.axe_base_power), registered at load before compat
--     compiles the handler, under the old label "combat_fixes.grok_axe_rewrite".
-- An absent mod is quiet; a renamed function is a loud line with the label. Roles: cooph, coopc (Co-op), srvw, srvm, srvc
-- (Server), as tests\lua\support\stubs.lua ROLE_ANSWERS states them.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")

local ROLES = { "cooph", "coopc", "srvw", "srvm", "srvc" }
local PLAYER_HERE = { cooph = true, coopc = true, srvc = true } -- coop_mode.actor_is_player() in the role
local MOMO_LABEL = "momo_multihit_fix.actor_on_before_hit:bullet_id"
local AXE_LABEL = "combat_fixes.grok_axe_rewrite"
local READ_POWER = 'local wpn_hit_power = ui_wpn_params.read_float(sec, "", "hit_power")'
hit = { fire_wound = 8, wound = 9 }

local function log_since(n, text)
	for i = n + 1, #LOG do
		if LOG[i]:find(text, 1, true) then return true end
	end
	return false
end

-- The mods as G.A.M.M.A. has them loaded: the balancer's handler, momo's wrapper over it (it keeps the balancer's in its
-- upvalue gbo_adb), Grok's ballistics entry in compat's rewrite list, the axes table of 281- Axes Remodel.
local function world(opts)
	ADB_CALLS = 0
	local function gbo_adb() ADB_CALLS = ADB_CALLS + 1 end
	local function momo_wrapper(h, bone, flags) return gbo_adb(h, bone, flags) end
	MOMO_WRAPPER = momo_wrapper
	for _, n in ipairs({ "grok_actor_damage_balancer", "momo_multihit_fix", "half_damage", "coop_npc_compat", "grok_bo",
		"coop_mods_core", "coop_mode", "coop_mods_gamma_close_quarter_combat", "coop_mods_axes_remodel",
		"coop_mods_gamma_actor_damage_balancer" }) do
		rawset(_G, n, nil)
	end
	if not opts.no_momo then
		rawset(_G, "momo_multihit_fix", {})
		rawset(_G, "grok_actor_damage_balancer", { actor_on_before_hit = opts.renamed and function() end or momo_wrapper })
	end
	if not opts.no_axes then rawset(_G, "half_damage", { new_axes = { wpn_axe = true } }) end
	REWRITES = { { module = "grok_bo", name = "npc_on_before_hit" } }
	rawset(_G, "coop_npc_compat", { _function_rewrites = function() return REWRITES end })
	rawset(_G, "grok_bo", {})
end

local function boot(role, opts)
	world(opts)
	LOG = {}
	load_script("coop_main")
	load_script("coop_mode")
	load_script("coop_mods_core")
	coop_main.on_game_start()
	ROLE_INSTALL[role](coop_mode)
	coop_mods_core.on_game_start()
	AddScriptCallback("actor_on_before_hit")
	if grok_actor_damage_balancer then
		RegisterScriptCallback("actor_on_before_hit", grok_actor_damage_balancer.actor_on_before_hit)
	end
	-- axr_main loads every module before it calls any on_game_start, in file-name order
	local names = { "coop_mods_axes_remodel", "coop_mods_gamma_actor_damage_balancer", "coop_mods_gamma_close_quarter_combat" }
	local loaded = {}
	for _, n in ipairs(names) do
		local present = our_file("scripts", n .. ".script") ~= nil
		check(present, role .. ": the adapter " .. n .. " is installed")
		if present then loaded[#loaded + 1] = load_script(n) end
	end
	for _, m in ipairs(loaded) do m.on_game_start() end
	SendScriptCallback("actor_on_first_update")
	coop_mods_core.print_status()
end

make_actor()
for _, role in ipairs(ROLES) do
	print("== " .. role)
	boot(role, {})
	local labels = rawget(coop_mods_core, "wrapped") or {}
	local n = 0
	for _, label in ipairs(labels) do if label == MOMO_LABEL then n = n + 1 end end
	check(n == 1, role .. ": momo's slot is wrapped once, with its old label (" .. table.concat(labels, ", ") .. ")")
	check(not log_since(0, "did not attach (" .. MOMO_LABEL), role .. ": momo's slot attached")
	local function bullet(id)
		local h = { power = 1, type = hit.fire_wound, bullet_id = id, draftsman = db.actor }
		local flags = {}
		grok_actor_damage_balancer.actor_on_before_hit(h, 1, flags)
		return h, flags
	end
	bullet(100)
	local dup, flags = bullet(100)
	if PLAYER_HERE[role] then
		check(ADB_CALLS == 1 and dup.power == 0 and flags.ret_value == false, role .. ": one bullet through two bones is one hit")
		bullet(101)
		check(ADB_CALLS == 2, role .. ": the next bullet is a hit of its own")
	else
		check(ADB_CALLS == 0, role .. ": no player's actor here: the balancer does not run")
	end
	local route = coop_mods_core.mod("coop_route")
	local function registered(f) return axr_main.has("actor_on_before_hit", route and route.wrapper_of("actor_on_before_hit", f) or f) end
	check(registered(grok_actor_damage_balancer.actor_on_before_hit) and not registered(MOMO_WRAPPER),
		role .. ": the handler the mod registered by value is swapped for the wrapped one")
	local pair = REWRITES[1][1]
	check(pair and pair[1] == READ_POWER and pair[2]:find("coop_mods_axes_remodel.axe_base_power(shit, sec, wpn_hit_power)", 1, true),
		role .. ": Grok's stalker hit reads a forwarded axe wound's power through the axes adapter")
	check(#REWRITES[1] == 1, role .. ": the rewrite is added once")
end

print("== absent mods are quiet")
boot("cooph", { no_momo = true, no_axes = true })
check(not log_since(0, "did not attach (" .. MOMO_LABEL), "without momo's fix no loud line about its slot")
check(not log_since(0, "did not attach (" .. AXE_LABEL), "without 281- Axes Remodel no loud line about Grok's rewrite")
check(REWRITES[1][1] == nil, "and Grok's handler is not rewritten")

print("== a renamed function is loud")
boot("cooph", { renamed = true })
check(log_since(0, "did not attach (" .. MOMO_LABEL), "a balancer handler without momo's wrapper is a loud line with the label")

-- The adapters name only their own mod's scripts: CQC no axes script, Axes Remodel no CQC script.
local function source(name)
	local path = our_file("scripts", name .. ".script")
	if not path then return "" end
	local f = assert(io.open(path, "rb")) local s = f:read("*a") f:close() return s
end
check(not source("coop_mods_gamma_close_quarter_combat"):find("half_damage", 1, true), "CQC names no Axes Remodel script")
check(not source("coop_mods_gamma_close_quarter_combat"):find("grok_actor_damage_balancer", 1, true),
	"CQC names no damage balancer script: the steps on the balancer's handler are in one adapter")
check(not source("coop_mods_axes_remodel"):find("grok_bo", 1, true), "Axes Remodel names no CQC script")
check(our_file("scripts", "coop_mods_combat_fixes.script") == nil, "the mixed combat adapter is gone")

done("mods cqc")
