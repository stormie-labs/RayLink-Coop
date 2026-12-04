-- Anomaly Coop test helper: where a test finds a script that is not ours (not shipped). One resolver for the two script
-- inputs of the suite, both named by tools\check_gates.py --script-inputs and exported by tools\test_lua.cmd:
--   STOCK_SCRIPTS     the stock Anomaly scripts
--   <BUILD>_SCRIPTS   the merged scripts of a build of mods declared in tools\sets.txt (GAMMA_SCRIPTS for "gamma")
-- A script is resolved the way the game layers the files: the build's mods (only the scripts its provider map,
-- tools\builds\<build>.txt, says the build provides), over the engine's script layer (engine\gamedata\scripts, shipped
-- with the modded exes in every install), over the stock scripts. Which file exists in a folder never decides.
--   stock_script(name)          the stock Anomaly file, whatever the variant (a test about the stock code itself)
--   build_script(build, name)   the file the given build runs (a test of a build's mod or adapter)
--   game_script(name)           the file the variant of this run runs (COOP_LUA_VARIANT: "anomaly" = a plain install, or
--                               a build name). tests\lua\run_all.lua runs a test that calls it once per variant, so our
--                               code is tested against the stock version and against every build's version
--   script_variant()            the variant of this run ("anomaly" or a build name)
--   game_script_names(prefix), variant_input_dir(), variant_set_scripts()   the variant's script names, its build's
--                               input folder, its build's own set folder (below); like game_script they need a variant,
--                               so a test calling any of them runs once per variant
--   stock_data_dir(), build_input_dir(build)   the folders the configs lie beside (the stock data, a build's scripts)
-- The three resolvers return a readable path and the layer it comes from ("stock", "engine", or the build's name), or
-- raise an error naming the script, the variant and the input variable: a missing input is a failure, never a silent
-- skip. A name is given without ".script" (case is ignored by the maps, kept for the path).
local BS = string.char(92)
local PLAIN = "anomaly"
local ENGINE_SCRIPTS = "engine" .. BS .. "gamedata" .. BS .. "scripts"

local function readable(path)
	local fh = io.open(path, "rb")
	if fh then fh:close() return true end
	return false
end

local function lines_of(path)
	local fh = io.open(path, "rb")
	if not fh then error("cannot read " .. path, 3) end
	local text = fh:read("*a")
	fh:close()
	return text:gmatch("[^\r\n]+")
end

-- build name -> provider map path, from tools\sets.txt (rows "<name> build <folder> <map>")
local builds
local function build_maps()
	if builds then return builds end
	builds = {}
	for line in lines_of("tools" .. BS .. "sets.txt") do
		local row = line:gsub("#.*$", "")
		local name, kind, folder, map = row:match("^%s*(%S+)%s+(%S+)%s+(%S+)%s*(%S*)%s*$")
		if kind == "build" then builds[name] = { map = map:gsub("/", BS), folder = folder:gsub("/", BS) } end
	end
	return builds
end

-- the scripts a build provides (lower-case name -> true), from its provider map
local function provided(build)
	local b = build_maps()[build]
	if not b then error("no build '" .. tostring(build) .. "' in tools\\sets.txt", 3) end
	if not b.scripts then
		b.scripts = {}
		for line in lines_of(b.map) do
			local name = line:match("^script%s+([^|%s]+)%s*|")
			if name then b.scripts[name:lower()] = true end
		end
	end
	return b.scripts
end

local function input_dir(variable)
	local dir = os.getenv(variable)
	if not dir or dir == "" then
		error(variable .. " is not set: run through tools\\test_lua.cmd (tools\\check_gates.py --script-inputs names it)", 4)
	end
	return dir
end

local function taken(name, path, layer)
	print(string.format("  script %s: %s (%s)", name, path, layer))
	return path, layer
end

function stock_script(name)
	local variable = "STOCK_SCRIPTS"
	local path = input_dir(variable) .. BS .. name .. ".script"
	if not readable(path) then
		error("the stock script " .. name .. ".script is missing: " .. path .. " (input " .. variable .. ")", 2)
	end
	return taken(name, path, "stock")
end

-- The folder of the unpacked stock game data the stock scripts come from (its configs\ beside scripts\), ending in a
-- separator: the stock configs are the same input as the stock scripts.
function stock_data_dir()
	local stock = input_dir("STOCK_SCRIPTS")
	if not readable(stock .. BS .. "_g.script") then
		error("the stock scripts are missing: " .. stock .. BS .. "_g.script (input STOCK_SCRIPTS)", 2)
	end
	return stock .. BS .. ".." .. BS
end

local function as_built(build, name, level)
	if build ~= PLAIN and provided(build)[name:lower()] then
		local variable = build:upper() .. "_SCRIPTS"
		local path = input_dir(variable) .. BS .. name .. ".script"
		if not readable(path) then
			error("build " .. build .. " provides " .. name .. ".script, but it is missing: " .. path .. " (input " ..
				variable .. ")", level)
		end
		return taken(name, path, build)
	end
	local engine = ENGINE_SCRIPTS .. BS .. name .. ".script"
	if readable(engine) then return taken(name, engine, "engine") end
	local stock = input_dir("STOCK_SCRIPTS") .. BS .. name .. ".script"
	if not readable(stock) then
		error(name .. ".script is not in " .. (build == PLAIN and "a plain install" or ("build " .. build)) ..
			": no stock file " .. stock .. " (input STOCK_SCRIPTS)" ..
			(build == PLAIN and "" or ", and tools\\sets.txt's provider map of " .. build .. " does not list it"), level)
	end
	return taken(name, stock, "stock")
end

function build_script(build, name)
	if build == PLAIN then error("build_script: '" .. PLAIN .. "' is no build; use stock_script or game_script", 2) end
	return as_built(build, name, 3)
end

function script_variant()
	local variant = os.getenv("COOP_LUA_VARIANT")
	if not variant or variant == "" then
		error("COOP_LUA_VARIANT is not set: tests\\lua\\run_all.lua runs a test that calls game_script once per variant", 3)
	end
	if variant ~= PLAIN and not build_maps()[variant] then
		error("COOP_LUA_VARIANT=" .. variant .. " is neither '" .. PLAIN .. "' nor a build of tools\\sets.txt", 3)
	end
	return variant
end

function game_script(name)
	return as_built(script_variant(), name, 3)
end

local function listed(dir, prefix, into)
	local pipe = io.popen('dir /b "' .. dir .. BS .. prefix .. '*.script" 2>nul')
	if not pipe then return end
	for line in pipe:lines() do
		local n = line:match("^([%w_]+)%.script%s*$")
		if n then into[n:lower()] = true end
	end
	pipe:close()
end

-- The folder of our scripts installed only with the build of this run's variant (its set in tools\sets.txt), or nil for
-- a plain install.
function variant_set_scripts()
	local variant = script_variant()
	if variant == PLAIN then return nil end
	return build_maps()[variant].folder .. BS .. "scripts"
end

-- The scripts folder of the build of this run's variant (its <BUILD>_SCRIPTS input), or nil for a plain install. A test
-- that reads the build's configs beside its scripts starts here.
function variant_input_dir()
	local variant = script_variant()
	if variant == PLAIN then return nil end
	return build_input_dir(variant)
end

-- The scripts folder of a build (its <BUILD>_SCRIPTS input); its configs lie beside it.
function build_input_dir(build)
	if not build_maps()[build] then error("no build '" .. tostring(build) .. "' in tools\\sets.txt", 2) end
	return input_dir(build:upper() .. "_SCRIPTS")
end

-- The shared libraries of a build's mods: scripts that only define functions (and their file locals) for other mod
-- scripts to call by namespace. The game loads a namespace on its first use (CScriptStorage); the corpus loaders of the
-- tests run one file each, so they load the libraries a real script names before running it.
local BUILD_LIBRARIES = { "z_3dss_shared", "z_3dss_s3ds_config", "z_3d_scopes_mcm" }

-- The engine's key-binding globals (luabind, present in every game process) a library reads while it loads: an MCM
-- defaults table names its keys. A library sees them only where the test's root has none, so a test that models input
-- keeps its own codes and no test's globals change.
local ENGINE_KEYS = {
	key_bindings = setmetatable({}, { __index = function() return -1 end }),
	DIK_keys = setmetatable({}, { __index = function() return -1 end }),
	bind_to_dik = function() return -1 end,
}

local loading = {}

-- load_build_libraries(root, path, source): before a test runs the real mod script source read from path, loads into
-- root (the environment its module looks up) every library of BUILD_LIBRARIES the source names and root lacks. The
-- library is the file beside the script, as the merged scripts of the build lie: a newer build's script that names it
-- runs on the real library, an older script that never names it loads nothing (the older build has no such file), and a
-- script that names an absent library is an error naming both files, never a silent skip or a stand-in. A library that
-- names another one gets it first, as the game's first use of that namespace would load it.
function load_build_libraries(root, path, source)
	local dir = path:match("^(.*[/" .. BS .. "])") or ""
	for _, name in ipairs(BUILD_LIBRARIES) do
		if rawget(root, name) == nil and not loading[name] and source:find("%f[%w_]" .. name .. "%f[^%w_]") then
			local lib = dir .. name .. ".script"
			local fh = io.open(lib, "rb")
			if not fh then
				error(path .. " calls the library " .. name .. ", but " .. lib .. " is missing beside it", 2)
			end
			local text = fh:read("*a"):gsub("^\239\187\191", "")
			fh:close()
			loading[name] = true
			local ok, err = pcall(load_build_libraries, root, lib, text)
			if ok then
				local module = setmetatable({}, { __index = function(_, k)
					local v = root[k]
					if v == nil then v = ENGINE_KEYS[k] end
					return v
				end })
				ok, err = pcall(function() setfenv(assert(loadstring(text, "@" .. lib)), module)() end)
				if ok then rawset(root, name, module) end
			end
			loading[name] = nil
			if not ok then error(err, 0) end
			taken(name, lib, "library")
		end
	end
end

-- The names (lower case, sorted) of every script starting with prefix that the variant of this run has: the stock ones,
-- the engine layer's, and a build's provided ones. game_script resolves each of them.
function game_script_names(prefix)
	local variant = script_variant()
	local stock = input_dir("STOCK_SCRIPTS")
	if not readable(stock .. BS .. "_g.script") then
		error("the stock scripts are missing: " .. stock .. BS .. "_g.script (input STOCK_SCRIPTS)", 2)
	end
	local set = {}
	listed(stock, prefix, set)
	listed(ENGINE_SCRIPTS, prefix, set)
	if variant ~= PLAIN then
		for n in pairs(provided(variant)) do
			if n:sub(1, #prefix) == prefix:lower() then set[n] = true end
		end
	end
	local out = {}
	for n in pairs(set) do out[#out + 1] = n end
	table.sort(out)
	return out
end
