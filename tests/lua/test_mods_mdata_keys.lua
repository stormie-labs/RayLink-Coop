-- Item rider keys and world keys of mods: each adapter declares its own key, with the spelling and the presence test it
-- had, at its game start, before the first load and inventory poll. Core (coop_economy_mdata) declares no mod's key and
-- keeps only the stock stash book (player_created_stashes) as a world key, so the stock stashes travel without Hideout
-- Furniture. Mags Redux is in no build: no adapter registers its vest (carried_mags) or its magazine rider.
-- Roles: cooph, coopc (Co-op), srvw, srvm, srvc (Server), as tests\lua\support\stubs.lua ROLE_ANSWERS states them.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")

local ROLES = { "cooph", "coopc", "srvw", "srvm", "srvc" }
local OURS = { "coop_main", "coop_mode", "coop_mods_core", "coop_economy_core", "coop_economy_mdata", "coop_mods_3dss" }
-- the scripts whose presence each key needs, and the key: the 3DSS adapter's
local THREEDSS = { z_mark_switch = "mark_switch_current_marks", scripted_canted_irons = "scripted_canted_irons",
	magnifier_switch = "magnifier_switch_bone_states" }
-- every script a key of a mod was declared for by Core, and keys of no enabled mod (pouches, speed loaders)
local MOD_SCRIPTS = { "item_exo_device", "z_mark_switch", "scripted_canted_irons", "magnifier_switch", "meat_spoiling",
	"mag_pouches", "speed_loaders" }

local function keys_of(list)
	local out = {}
	for _, k in ipairs(list) do out[k] = true end
	return out
end

-- the economy with a recorder on its declaration (its own calls go through the module table as well)
local function boot(role, present)
	for _, n in ipairs(OURS) do rawset(_G, n, nil) end
	for _, s in ipairs(MOD_SCRIPTS) do rawset(_G, s, present and {} or nil) end
	load_script("coop_main")
	load_script("coop_mode")
	ROLE_INSTALL[role](coop_mode)
	load_script("coop_mods_core")
	local em = load_script("coop_economy_mdata")
	local declared = {}
	local real = em.declare_item_key
	em.declare_item_key = function(key, opts)
		declared[#declared + 1] = key
		return real(key, opts)
	end
	return em, declared
end

for _, role in ipairs(ROLES) do
	print("== " .. role)
	local em, declared = boot(role, true)
	em.on_game_start()
	check(#declared == 0, role .. ": Core declares no mod's item key (" .. table.concat(declared, ", ") .. ")")
	local found, world = false, nil
	for i = 1, 64 do
		local name, v = debug.getupvalue(em.register_world_key, i)
		if name == nil then break end
		if name == "world_keys" then found, world = true, v end
	end
	check(found and type(world) == "table", role .. ": the world key list is found")
	if found then
		check(#world == 1 and world[1] == "player_created_stashes",
			role .. ": Core's world keys are the stock stash book only (" .. table.concat(world, ", ") .. ")")
	end

	-- the 3DSS adapter: its three keys, unchanged, at its game start (before any load_state and poll)
	local present = our_file("scripts", "coop_mods_3dss.script") ~= nil
	check(present, role .. ": the adapter coop_mods_3dss is installed")
	if present then
		local adapter = load_script("coop_mods_3dss")
		adapter.on_game_start()
		local got = keys_of(declared)
		for script, key in pairs(THREEDSS) do
			check(got[key] == true, role .. ": coop_mods_3dss declares " .. key .. " (" .. script .. " present)")
		end
		check(#declared == 3, role .. ": the 3DSS adapter declares its three keys only (" .. table.concat(declared, ", ") .. ")")
	end

	-- without the mod's scripts nothing is declared
	em, declared = boot(role, false)
	em.on_game_start()
	if present then load_script("coop_mods_3dss").on_game_start() end
	check(#declared == 0, role .. ": no 3DSS script, no key (" .. table.concat(declared, ", ") .. ")")
end

-- Mags Redux: none of our adapters names its vest or its rider, and none looks up its scripts.
print("== no Mags Redux")
local named = {}
for _, n in ipairs(our_scripts("coop_mods_")) do
	local path = our_file("scripts", n .. ".script")
	local fh = path and io.open(path, "rb")
	local src = fh and fh:read("*a") or ""
	if fh then fh:close() end
	for _, word in ipairs({ "carried_mags", "mags_storage", "\"magazine_binder\"", "\"magazines\"", "mags_patches" }) do
		if src:find(word, 1, true) then named[#named + 1] = n .. ": " .. word end
	end
end
check(#named == 0, "no adapter serves Mags Redux (" .. table.concat(named, "; ") .. ")")
check(our_file("scripts", "coop_mods_mags.script") == nil, "coop_mods_mags is gone")
-- the route tables of the mods: the common one (the libraries) and G.A.M.M.A.'s (its mods' scripts, its set)
local function route_table(name)
	local route = our_file("configs", name)
	local fh = route and io.open(route, "rb")
	local ltx = fh and fh:read("*a") or ""
	if fh then fh:close() end
	check(ltx ~= "", name .. " is read")
	return ltx
end
local common, gamma = route_table("coop_route_mods.ltx"), route_table("coop_route_mods_gamma.ltx")
for _, key in ipairs({ "magazines", "magazine_binder", "mags_patches", "experience_%*" }) do
	check(not (common:find("\n" .. key .. "%s*=") or gamma:find("\n" .. key .. "%s*=")),
		"the mods' route tables have no route row of " .. key)
end
check(gamma:find("\nmag_support%s*=%s*owner") ~= nil, "coop_route_mods_gamma.ltx keeps WPO's mag_support row")

done("mods_mdata_keys")
