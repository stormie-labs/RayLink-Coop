-- The companion bring resets a brought member's animation state with sim_squad_scripted.reset_animation, a file local of
-- the script (engine\gamedata\scripts, the script layer of every install). Our own unlocalizer declares it, so a plain
-- install reaches it too; a build that already exposes it through its own file still works, as the engine keeps one set of
-- names per script. The name is declared exactly once among our unlocalizer files (gamedata and the engine layer).
-- Both modes run the same bring code on the authority of the player's level (the Co-op host, the Server's map server), so
-- the declaration serves both; tests\lua\test_companion_trip.lua covers the bring in each mode.
local U = dofile("tests/lua/support/unlocalize.lua")
local BS = string.char(92)
local passed, failed = 0, 0
local function check(ok, what)
	if ok then passed = passed + 1 else failed = failed + 1; print("FAIL " .. what) end
end

local function read(path)
	local fh = assert(io.open(path, "rb"), "cannot read " .. path)
	local s = fh:read("*a"):gsub("\r", "")
	fh:close()
	return s
end

-- script -> name -> { files that declare it } over our unlocalizer folders
local declared = {}
for _, dir in ipairs({ "gamedata" .. BS .. "configs" .. BS .. "unlocalizers",
		"engine" .. BS .. "gamedata" .. BS .. "configs" .. BS .. "unlocalizers" }) do
	local pipe = assert(io.popen('dir /b /a-d "' .. dir .. BS .. '*.ltx" 2>nul'))
	for name in pipe:lines() do
		name = name:gsub("%s+$", "")
		if name ~= "" then
			local section
			for line in (read(dir .. BS .. name) .. "\n"):gmatch("([^\n]*)\n") do
				line = line:gsub(";.*$", ""):gsub("^%s+", ""):gsub("%s+$", "")
				local s = line:match("^%[([^%]]+)%]")
				if s then
					section = s:lower()
				elseif section and line ~= "" then
					local key = line:match("^([^=%s]+)")
					declared[section] = declared[section] or {}
					declared[section][key] = declared[section][key] or {}
					table.insert(declared[section][key], name)
				end
			end
		end
	end
	pipe:close()
end

local files = declared.sim_squad_scripted and declared.sim_squad_scripted.reset_animation or {}
check(#files == 1, "sim_squad_scripted.reset_animation is declared once in our unlocalizers (" .. table.concat(files, ", ") .. ")")

local names = {}
for key in pairs(declared.sim_squad_scripted or {}) do names[key] = true end
local path = "engine" .. BS .. "gamedata" .. BS .. "scripts" .. BS .. "sim_squad_scripted.script"
local source = U.source(read(path), names)
check(source:find("\nfunction reset_animation%(npc%)") ~= nil and source:find("\nlocal function reset_animation%(") == nil,
	"the engine makes reset_animation a module function of sim_squad_scripted")

print(string.format("unlocalizer_companions: %d passed, %d failed", passed, failed))
if failed > 0 then error("unlocalizer companions failed") end
