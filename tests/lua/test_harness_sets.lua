-- The harness finds our files by their script sets (tools\sets.txt), not by the literal folder gamedata\: a file of a
-- build's set is found in that build's run, a file in two set folders is an error (rule S5 of tools\check_sets.py), the
-- adapters a test starts are the ones on disk, and the five processes of the two modes are roles of the harness. Not
-- shipped. Runs once per script variant (a plain install and each build).
-- Run: tools\test_lua.cmd harness_sets
dofile("tests/lua/support/script_sets.lua")
local VARIANT = script_variant()
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
local SCRATCH = dofile("tests/lua/support/scratch.lua")
local BS = string.char(92)
print("== variant " .. VARIANT)

local function listing(dir, mask)
	local out = {}
	local pipe = assert(io.popen('dir /b /a-d "' .. dir .. BS .. mask .. '" 2>nul'))
	for line in pipe:lines() do
		local n = line:gsub("%s+$", "")
		if n ~= "" then out[#out + 1] = n end
	end
	pipe:close()
	table.sort(out)
	return out
end

print("== our_file")
check(type(our_file) == "function" and type(our_scripts) == "function", "the harness has our_file and our_scripts")
check(our_file("scripts", "coop_mods_core.script") == "gamedata/scripts/coop_mods_core.script",
	"coop_mods_core.script is in the common set (gamedata)")
local stash = our_file("configs", "mod_system_coop_stash_gamma.ltx")
if VARIANT == "gamma" then
	check(stash == "gamedata_gamma/configs/mod_system_coop_stash_gamma.ltx", "a file of the gamma set is found in its run: " ..
		tostring(stash))
else
	check(stash == nil, "a file of the gamma set is not in a plain install: " .. tostring(stash))
end
check(our_file("scripts", "coop_no_such_file.script") == nil, "a missing file: nil")
check(our_file("scripts", "coop_menu_theme.script") == "gamedata/scripts/coop_menu_theme.script",
	"a file a build's set replaces by its own (not an adapter, not a declaration): the common one")

-- the same adapter in two set folders
local a, b = SCRATCH .. "set_a", SCRATCH .. "set_b"
for _, dir in ipairs({ a, b }) do
	os.execute('mkdir "' .. (dir .. "/scripts"):gsub("/", BS) .. '" 2>nul')
	local fh = assert(io.open(dir .. "/scripts/coop_mods_twice.script", "wb"))
	fh:write("-- Core\n")
	fh:close()
end
local ok, err = pcall(our_file, "scripts", "coop_mods_twice.script", { a, b })
check(not ok and tostring(err):find("coop_mods_twice.script", 1, true) ~= nil and tostring(err):find("set_b", 1, true) ~= nil,
	"an adapter in two set folders raises, naming both: " .. tostring(err))
check(our_file("scripts", "coop_mods_twice.script", { a }) == a .. "/scripts/coop_mods_twice.script",
	"an explicit folder list is searched")
ok, err = pcall(our_scripts, "coop_mods_tw", nil, { a, b })
check(not ok and tostring(err):find("coop_mods_twice", 1, true) ~= nil, "the scan raises on it too: " .. tostring(err))

print("== our_scripts and MODS_FILES")
local on_disk = {}
for _, n in ipairs(listing("gamedata" .. BS .. "scripts", "coop_mods_*.script")) do
	on_disk[#on_disk + 1] = n:match("^(.-)%.script$")
end
check(#on_disk > 10, "gamedata\\scripts has the adapters: " .. #on_disk)
local scan = our_scripts("coop_mods_")
local in_scan = {}
for _, n in ipairs(scan) do in_scan[n] = true end
local missing = {}
for _, n in ipairs(on_disk) do if not in_scan[n] then missing[#missing + 1] = n end end
check(#missing == 0, "the scan has every gamedata\\scripts\\coop_mods_*.script: missing " .. table.concat(missing, ", "))
local sorted = true
for i = 2, #scan do if scan[i - 1] >= scan[i] then sorted = false end end
check(sorted, "the scan is in name order")
check(MODS_FILES[1] == "coop_mods_core", "MODS_FILES starts with the library coop_mods_core")
local lost = {}
for _, n in ipairs(MODS_FILES) do if not in_scan[n] then lost[#lost + 1] = n end end
check(#lost == 0, "every adapter start_all starts is found by our_file: missing " .. table.concat(lost, ", "))
local plain = our_scripts("coop_mods_", "anomaly")
check(#plain == #on_disk, "the plain run's scan is gamedata\\scripts only: " .. #plain)
-- a hand list drops an adapter a package deleted or renamed, and keeps any other missing name (its load fails loudly)
local here = SCRATCH .. "set_here"
os.execute('mkdir "' .. (here .. "/scripts"):gsub("/", BS) .. '" 2>nul')
local fh = assert(io.open(here .. "/scripts/coop_mods_here.script", "wb"))
fh:write("-- Core\n")
fh:close()
local kept = type(listed_present) == "function" and
	listed_present({ "coop_mods_here", "coop_mods_gone", "coop_npc_idiots", "coop_other_gone" }, { here }) or {}
check(table.concat(kept, " ") == "coop_mods_here coop_other_gone",
	"listed_present drops only a missing adapter or coop_npc_idiots: " .. table.concat(kept, " "))
local listed = rawget(_G, "MODS_LISTED")
check(type(listed) == "table" and listed[1] == "coop_mods_core", "stubs_mods has its hand list MODS_LISTED")
if type(listed) == "table" and type(listed_present) == "function" then
	check(table.concat(MODS_FILES, " ") == table.concat(listed_present(listed), " "),
		"MODS_FILES is MODS_LISTED without the adapters that are not on disk")
end

print("== the five roles under stubs_mods")
local ROLES = { "cooph", "coopc", "srvw", "srvm", "srvc" }
check(type(ROLE_INSTALL) == "table", "stubs_mods has ROLE_INSTALL")
local EXPECT = {
	cooph = { decides_world = true, actor_is_player = true },
	coopc = { decides_world = false, actor_is_player = true },
	srvw = { decides_world = true, actor_is_player = false },
	srvm = { decides_world = false, leads_here = true },
	srvc = { decides_world = false, actor_is_player = true },
}
local function answers(facade, role, where)
	for q, v in pairs(EXPECT[role]) do
		check(facade[q]() == v, where .. " " .. role .. ": " .. q .. "() is " .. tostring(v))
	end
end
make_actor(vec3(0, 0, 0))
if type(ROLE_INSTALL) == "table" then
	start_all(ROLE_INSTALL.cooph)
	answers(coop_mode, "cooph", "start_all")
	for _, role in ipairs(ROLES) do
		ROLE_INSTALL[role](coop_mode)
		answers(coop_mode, role, "stubs_mods")
	end
end

print("== the five roles of the w5 world")
local env = {}
for k, v in pairs(_G) do env[k] = v end
env._G = env
env.dofile = function(path) return setfenv(assert(loadfile(path)), env)() end
setmetatable(env, nil)
env.dofile("tests/lua/support/w5/harness_w5.lua")
check(type(env.W5_ROLES) == "table", "harness_w5 has W5_ROLES")
local role_files = {}
for _, n in ipairs(env.ROLE_FILES or {}) do role_files[n] = true end
missing = {}
for _, n in ipairs(scan) do if not role_files[n] then missing[#missing + 1] = n end end
check(env.ROLE_FILES ~= nil and #missing == 0, "the role machines' world has every adapter of the scan: missing " ..
	table.concat(missing, ", "))
if type(env.W5_ROLES) == "table" then
	for _, role in ipairs(ROLES) do
		check(env.W5_ROLES[role] ~= nil, "W5_ROLES has " .. role)
		env.MACHINES, env.QUEUE = {}, {}
		local M = env.machine(role, nil, { w5 = true })
		env.start_game(M)
		check(type(M.env.coop.sync.request) == "function" and type(M.env.coop.sync.handler) == "function",
			"w5 " .. role .. ": native sync request/handler are available")
		if role == "coopc" or role == "srvc" then
			local proxy = role == "coopc" and 500 or 700
			check(M.env.coop.to_host_id(0) == proxy and M.env.coop.to_local_id(proxy) == 0,
				"w5 " .. role .. ": the player's actor maps to its actual character proxy")
		end
		answers(M.env.coop_mode, role, "w5")
		check(env.FAILS == 0, "w5 " .. role .. ": no failed harness check")
	end
	-- a plain install wraps through no module of a build's set, whatever variant the run is
	local builds = type(env.set_builds) == "function" and env.set_builds() or {}
	local gamma
	for _, b in ipairs(builds) do if b.name == "gamma" then gamma = b end end
	check(gamma ~= nil and gamma.folder == "gamedata_gamma", "set_builds has the gamma build in every run: " ..
		tostring(gamma and gamma.folder))
	local only = SCRATCH .. "set_build_only"
	os.execute('mkdir "' .. (only .. "/scripts"):gsub("/", BS) .. '" 2>nul')
	for _, n in ipairs({ "coop_mods_only_build", "coop_menu_theme" }) do
		fh = assert(io.open(only .. "/scripts/" .. n .. ".script", "wb"))
		fh:write("-- Core\n")
		fh:close()
	end
	local set = type(env.build_set_modules) == "function" and env.build_set_modules({ only }) or {}
	check(set.coop_mods_only_build == true and set.coop_menu_theme == nil,
		"build_set_modules: a module only a build's folder has, not one gamedata\\scripts has too")
	local bad = type(env.wraps_by_set) == "function" and env.wraps_by_set({
		{ phase = "load", key = "mod_a.f", by = "coop_mods_only_build" },
		{ phase = "load", key = "mod_b.g", by = "coop_mods_core" },
	}, set) or {}
	check(#bad == 1 and bad[1] == "mod_a.f by coop_mods_only_build", "wraps_by_set names a wrap by a build's module: " ..
		table.concat(bad, ", "))
	local issues = {}
	for _, i in ipairs(env.ISSUES) do issues[#issues + 1] = i.kind .. ": " .. i.text end
	check(#issues == 0, "the w5 world of the roles has no fake-engine issue: " .. table.concat(issues, " | "))
end

-- Requests use the existing native fake, including asynchronous results and separate sessions.
do
	env.MACHINES, env.QUEUE = {}, {}
	local opts = { files = {} }
	local host = env.machine("cooph", nil, opts)
	local client = env.machine("coopc", nil, opts)
	local server = env.machine("srvw", nil, opts)
	local player = env.machine("srvc", nil, opts)
	local single = env.machine("single", 0, opts)
	local co_op, dedicated, solo
	host.env.coop.sync.handler("test.harness", function(peer, args) return true, "co-op:" .. peer .. ":" .. args.value end)
	server.env.coop.sync.handler("test.harness", function(peer, args) return true, "server:" .. peer .. ":" .. args.value end)
	single.env.coop.sync.handler("test.harness", function(peer, args) return true, "single:" .. peer .. ":" .. args.value end)
	check(client.env.coop.sync.handler("test.harness", function() return true end) == false,
		"a native client cannot register a world handler")
	client.env.coop.sync.request("test.harness", { value = "A" }, function(ok, result) co_op = ok and result end)
	player.env.coop.sync.request("test.harness", { value = "B" }, function(ok, result) dedicated = ok and result end)
	single.env.coop.sync.request("test.harness", { value = "C" }, function(ok, result) solo = ok and result end)
	check(co_op == nil and dedicated == nil and solo == nil, "native request callbacks wait for engine delivery")
	env.pump()
	check(co_op == "co-op:1:A" and dedicated == "server:1:B" and solo == "single:0:C",
		"native requests preserve authenticated peer, result, callbacks and session isolation")
end

done("HARNESS_SETS")
