-- The task list of the context line (coop_main.context_line, read by the launcher's error reports) in every process kind:
-- a map server holds only copies of the world's tasks and lists none; every other process lists its task manager's.
-- The Server layer answers it in its "context" hook (own_tasks); Core asks no pair of facade answers for it.
-- Roles: cooph, coopc (Co-op), srvw, srvm, srvc (Server), as tests\lua\support\stubs.lua ROLE_ANSWERS states them.
-- Run: tools\test_lua.cmd context_tasks
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")

local ROLES = { "cooph", "coopc", "srvw", "srvm", "srvc" }
local LISTS = { cooph = true, coopc = true, srvw = true, srvm = false, srvc = true }
local ROLE = { cooph = "host", coopc = "client", srvw = "host", srvm = "mapserver", srvc = "client" }

local LINES
printf = function(fmt, ...)
	local ok, s = pcall(string.format, fmt, ...)
	s = ok and s or tostring(fmt)
	if s:find("[coop] context", 1, true) then LINES[#LINES + 1] = s end
end
level = level or {}
level.name = function() return "l01_escape" end
local reads
task_manager = { get_task_manager = function()
	reads = reads + 1
	return { task_info = { zed = {}, alpha = {} } }
end }

make_actor()
for _, role in ipairs(ROLES) do
	for _, n in ipairs({ "coop_main", "coop_mode", "coop_mods_core", "coop_hostplay_mode", "coop_srv_mode" }) do rawset(_G, n, nil) end
	LINES, reads = {}, 0
	load_script("coop_main")
	load_script("coop_mode")
	load_script("coop_mods_core")
	coop_main.on_game_start()
	ROLE_INSTALL[role](coop_mode)
	SendScriptCallback("actor_on_update")
	local line = LINES[1] or ""
	check(#LINES == 1, role .. ": one context line (" .. #LINES .. ")")
	check(line:find("role=" .. ROLE[role] .. " ", 1, true) ~= nil, role .. ": role=" .. ROLE[role] .. " (" .. line .. ")")
	if LISTS[role] then
		check(line:find("quests=alpha,zed", 1, true) ~= nil and reads == 1, role .. ": its own tasks are listed (" .. line .. ")")
	else
		check(line:find("quests=$") ~= nil and reads == 0, role .. ": only copies here, no task read and none listed (" .. line .. ")")
	end
end

-- The decision is the Server layer's: Core's context line asks no pair of facade answers (CODE_RULES LAYER-1).
local fh = assert(io.open("gamedata/scripts/coop_main.script", "rb"))
local src = fh:read("*a")
fh:close()
check(not src:find("leads_for_world_elsewhere", 1, true), "coop_main asks the mode layer's context, not leads_for_world_elsewhere()")

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
