-- The engine's unlocalizer for tests (engine src\xrServerEntities\script_storage.cpp, before a script compiles): for a
-- script listed in a gamedata\configs\unlocalizers\*.ltx section, a column-0 "local a, b = ..." naming a listed variable
-- loses its "local" (a module field from then on) and "local a" becomes "a = nil"; a column-0 "local function f(" of a
-- listed name becomes "function f(" (a module function); one line for one line, so line numbers stay. A test that loads a
-- G.A.M.M.A. script must load it this way, or it passes where the game fails (XCV phantoms, corpse search XP, the guide
-- and the Barrier defense each looked for a local that the game made a field).
--   M.listed(build) -> { script (lower case) = { name = true } }: what the unlocalizers list in a game with the build's
--                      mods and our scripts (below); read once per build
--   M.GAMMA          M.listed("gamma"), read on first use
--   M.source(src, names), M.loadfile(path)   a script's text, or its chunk, the way the engine compiles it
local M = {}
local BS = string.char(92)

-- The unlocalizer declarations of an install of a build: configs\unlocalizers\*.ltx beside the build's scripts input
-- (script_sets.lua build_input_dir) and in our set folders for the build (stubs.lua set_folders). The engine reads
-- every file of gamedata\configs\unlocalizers, whichever mod or set ships it, and the sections of one script add up; a
-- file of a later layer replaces the file of the same name below it (ours over the build's copy of it).
local function declarations(build)
	if rawget(_G, "build_input_dir") == nil then dofile("tests/lua/support/script_sets.lua") end
	if rawget(_G, "set_folders") == nil then setfenv(assert(loadfile("tests/lua/support/stubs.lua")), _G)("shared") end
	local folders = { build_input_dir(build) .. BS .. ".." .. BS .. "configs" .. BS .. "unlocalizers" }
	for _, set in ipairs(set_folders(build)) do
		folders[#folders + 1] = set:gsub("/", BS) .. BS .. "configs" .. BS .. "unlocalizers"
	end
	local by_name, order = {}, {}
	for _, folder in ipairs(folders) do
		local pipe = assert(io.popen('dir /b /a-d "' .. folder .. BS .. '*.ltx" 2>nul'))
		for file in pipe:lines() do
			file = file:gsub("%s+$", "")
			if file ~= "" then
				local key = file:lower()
				if not by_name[key] then order[#order + 1] = key end
				by_name[key] = folder .. BS .. file
			end
		end
		pipe:close()
	end
	local paths = {}
	for _, key in ipairs(order) do paths[#paths + 1] = by_name[key] end
	return paths
end

-- An unlocalizer declaration: "[script]" sections, one variable or function name per line, ";" comments.
local function read_names(path, into)
	local fh = assert(io.open(path, "rb"), "cannot read " .. path)
	local names
	for raw in fh:read("*a"):gmatch("[^\r\n]+") do
		local line = raw:gsub(";.*$", "")
		local section = line:match("^%s*%[([^%]]+)%]")
		if section then
			section = section:lower()
			names = into[section] or {}
			into[section] = names
		elseif names then
			local name = line:match("^%s*([^=]-)%s*=") or line:match("^%s*(.-)%s*$")
			if name and name ~= "" then names[name] = true end
		end
	end
	fh:close()
end

local listed_of = {}
function M.listed(build)
	if listed_of[build] == nil then
		local by_script = {}
		for _, path in ipairs(declarations(build)) do read_names(path, by_script) end
		listed_of[build] = by_script
	end
	return listed_of[build]
end

setmetatable(M, { __index = function(_, k)
	if k == "GAMMA" then return M.listed("gamma") end
end })

function M.source(src, names)
	if not names then return src end
	local out = {}
	for line in (src .. "\n"):gmatch("([^\n]*)\n") do
		local l = line:gsub("\r$", "")
		local rest = l:match("^local[ \t]+(.*)$")
		-- the engine's pattern (^local)([\t ]+)(function)([\t ]+)([_a-zA-Z].*)([\t ]*)(\(.*$) and its name group 5
		local fn = rest and rest:match("^function[ \t]+([_a-zA-Z].*)[ \t]*%(.*$")
		if fn then
			if names[fn] then l = rest end
		elseif rest and not rest:match("^function[ \t]") then
			local body = rest:gsub("%-%-.*$", "")
			local has_value = body:find("=", 1, true) ~= nil
			for v in (body:match("^([^=]*)") or ""):gmatch("[^,]+") do
				if names[v:match("^%s*(.-)%s*$")] then
					l = rest
					if not has_value then
						local code, comment = l:match("^(.-)(%-%-.*)$")
						l = code and (code .. "= nil " .. comment) or (l .. " = nil")
					end
					break
				end
			end
		end
		out[#out + 1] = l
	end
	return table.concat(out, "\n")
end

-- loadfile with the game's unlocalizer for that script (by file name) in an install of G.A.M.M.A.; nil, err as loadfile
function M.loadfile(path)
	local fh = io.open(path, "rb")
	if not fh then return nil, "cannot open " .. path end
	local src = fh:read("*a")
	fh:close()
	local name = path:match("([^/\\]+)%.script$")
	return loadstring(M.source(src, name and M.GAMMA[name:lower()]), "@" .. path)
end

return M
