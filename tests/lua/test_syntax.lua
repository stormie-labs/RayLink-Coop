-- Anomaly Coop: every shipped Lua script (the scripts of every set folder of tools\sets.txt: gamedata\scripts and a
-- build's set, a file the build's set has under a common name too) compiles on the engine's LuaJIT 2.0.4.
-- This was the old "runlua.exe -c" syntax pass, now one check per file. Run: tools\test_lua.cmd syntax
setfenv(assert(loadfile("tests/lua/support/stubs.lua")), getfenv(1))("shared") -- set_folders, our_scripts
local PASSES, FAILS = 0, 0

local names = {}
for _, folder in ipairs(set_folders()) do
	for _, n in ipairs(our_scripts("", nil, { folder })) do names[#names + 1] = folder .. "/scripts/" .. n .. ".script" end
end

if #names == 0 then
	print("  FAIL no scripts found in gamedata/scripts (run from the repository root)")
	FAILS = FAILS + 1
end
for _, name in ipairs(names) do
	local f, err = loadfile(name)
	if f then
		PASSES = PASSES + 1
	else
		FAILS = FAILS + 1
		print("  FAIL " .. name .. ": " .. tostring(err))
	end
end
print(string.format("%d passed, %d failed", PASSES, FAILS))
