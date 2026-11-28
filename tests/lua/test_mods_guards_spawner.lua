-- xcvb's Guards Spawner (guards_spawner): the squads it made, guarded_smarts, are a table of the world's save. Its adapter
-- coop_mods_guards_spawner declares it with coop_mode.share_down: the world server hands it to the map servers, which run
-- the mod's on_enemy_eval. Every process registers the share (the Core's registry is the same everywhere); only a Server
-- process reads it, so a Co-op game is unchanged: nobody reads or writes the mod's table. The common Server tables file
-- (coop_srv_levels_tables) no longer names the mod.
-- Roles: cooph, coopc (Co-op), srvw, srvm, srvc (Server), as tests\lua\support\stubs.lua ROLE_ANSWERS states them.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")

local ROLES = { "cooph", "coopc", "srvw", "srvm", "srvc" }
local SERVER = { srvw = true, srvm = true, srvc = true }

-- the mod's table, counting every read and write of guarded_smarts
local reads, writes = 0, 0
local function mod_table(start)
	local held = start
	return setmetatable({}, {
		__index = function(_, k) if k == "guarded_smarts" then reads = reads + 1 return held end end,
		__newindex = function(_, k, v) if k == "guarded_smarts" then writes = writes + 1 held = v else rawset(_, k, v) end end,
	})
end

local function boot(role)
	for _, n in ipairs({ "coop_quests_core", "coop_mode", "coop_srv_levels_tables", "coop_mods_guards_spawner" }) do
		rawset(_G, n, nil)
	end
	load_script("coop_main")
	load_script("coop_quests_core")
	load_script("coop_mode")
	ROLE_INSTALL[role](coop_mode)
	local tables = load_script("coop_srv_levels_tables")
	local present = our_file("scripts", "coop_mods_guards_spawner.script") ~= nil
	check(present, role .. ": the adapter coop_mods_guards_spawner is installed")
	local adapter = present and load_script("coop_mods_guards_spawner") or nil
	tables.on_game_start()
	if adapter then adapter.on_game_start() end
	return adapter
end

for _, role in ipairs(ROLES) do
	print("== " .. role)
	reads, writes = 0, 0
	guards_spawner = mod_table({ zat_b5 = { 300 } })
	local adapter = boot(role)
	local entry = coop_quests_core.shared().down.guards
	check(entry ~= nil and entry.every == 15000, role .. ": the guards table is declared to the map servers every 15 s")
	check(reads == 0 and writes == 0, role .. ": declaring it reads and writes nothing of the mod")
	if adapter then
		local src = debug.getinfo(entry.get, "S").source
		check(src:find("coop_mods_guards_spawner", 1, true) ~= nil, role .. ": the share is the adapter's, not the common tables file's")
	end
	if entry and SERVER[role] then
		local got = entry.get()
		check(got and got.zat_b5 and got.zat_b5[1] == 300, role .. ": the world server reads the mod's squads")
		entry.set({ jup_b1 = { 7 } })
		check(writes == 1 and entry.get().jup_b1[1] == 7, role .. ": a map server takes the world server's table as it is")
	end
	if entry then
		guards_spawner = nil
		check(entry.get() == nil, role .. ": without the mod there is nothing to share")
		entry.set({ x = 1 })
		check(rawget(_G, "guards_spawner") == nil, role .. ": and nothing is written for a mod that is not there")
	end
end

-- The common Server tables file names no Guards Spawner script (one mod - one adapter).
local f = assert(io.open(assert(our_file("scripts", "coop_srv_levels_tables.script")), "rb"))
local src = f:read("*a") f:close()
check(not src:find("guards_spawner", 1, true), "coop_srv_levels_tables no longer names guards_spawner")

done("mods guards spawner")
