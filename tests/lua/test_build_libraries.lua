-- Anomaly Coop test helper check (not shipped): load_build_libraries of tests\lua\support\script_sets.lua. A real mod
-- script of a build may call a shared library of its build by namespace (the game loads a namespace on its first use);
-- a test that loads that real script loads the library the same way, from the folder the script comes from:
--   current     the script names the library and the library lies beside it: loaded once, the script runs on it
--   historical  an older script that never names the library (no library beside it): nothing is loaded
--   missing     the script names the library and it is not beside it: an error naming both, never a silent skip
--   chained     the library names another library and reads the engine's key bindings at load: the other one loads
--               first, the key bindings stay out of the test's globals
-- Run: tools\test_lua.cmd build_libraries
dofile("tests/lua/support/script_sets.lua")
local PASSES, FAILS = 0, 0
local function check(cond, what)
	if cond then
		PASSES = PASSES + 1
		print("  ok   " .. what)
	else
		FAILS = FAILS + 1
		print("  FAIL " .. what)
	end
end

local DIR = "tests/lua/fixtures/build_libraries/"

-- the way the corpus loaders of the tests run a real script: a module table over the root environment
local function load_user(root, folder)
	local path = DIR .. folder .. "/z_3dss_user.script"
	local fh = assert(io.open(path, "rb"), path)
	local source = fh:read("*a")
	fh:close()
	load_build_libraries(root, path, source)
	local module = setmetatable({}, { __index = root })
	root.z_3dss_user = module
	setfenv(assert(loadstring(source, "@" .. path)), module)()
	return module
end

do
	local root = setmetatable({}, { __index = _G })
	local user = load_user(root, "current")
	local library = rawget(root, "z_3dss_shared")
	check(type(library) == "table", "current: the named library is loaded into the root environment")
	check(user.run(3) == 6, "current: the real script runs on the loaded library")
	load_user(root, "current")
	check(rawget(root, "z_3dss_shared") == library, "current: a second script that names it shares the one library")
end

do
	local root = setmetatable({}, { __index = _G })
	local user = load_user(root, "historical")
	check(rawget(root, "z_3dss_shared") == nil, "historical: a script that does not name the library loads none")
	check(user.run(4) == 8, "historical: the older script runs without it")
end

do
	local root = setmetatable({}, { __index = _G })
	local ok, err = pcall(load_user, root, "missing")
	err = tostring(err)
	check(not ok, "missing: a script that names an absent library is an error")
	check(err:find("z_3dss_shared.script", 1, true) ~= nil and err:find("z_3dss_user.script", 1, true) ~= nil,
		"missing: the error names the library and the script that needs it (" .. err .. ")")
	check(rawget(root, "z_3dss_shared") == nil, "missing: nothing stands in for the absent library")
end

do
	local root = setmetatable({}, { __index = _G })
	local user = load_user(root, "chained")
	check(type(rawget(root, "z_3dss_shared")) == "table" and type(rawget(root, "z_3d_scopes_mcm")) == "table",
		"chained: a library that names another one gets it first")
	check(user.run("scale") == 6, "chained: the real script runs on the library that loaded on the other one")
	check(user.run("laser_key") ~= nil and user.run("switch") ~= nil,
		"chained: a library reads the engine's key bindings while it loads")
	check(rawget(root, "key_bindings") == nil and rawget(root, "DIK_keys") == nil and rawget(root, "bind_to_dik") == nil,
		"chained: the key bindings a library saw are not added to the test's globals")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
