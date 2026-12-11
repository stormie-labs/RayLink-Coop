-- Split levels: the far view works on what the task scripts read while they run. This reads the scripts each script variant
-- runs (script_sets.lua: a plain install, and every build with its mods' winners over the stock; tests never read the
-- owner's MO2 folder or game) and fails on what would slip past it:
--   a script that keeps level.object_by_id, level.name and the like in a file-scope local before coop_quests_core wraps them;
--   a file-scope local of db.anomaly_by_name (the far view swaps that table for one call) or of alife (the same);
--   `.online` of a smart in a task script that no rewrite of coop_npc_compat covers: it is a field of a C++ class;
--   a rewrite of coop_npc_compat that does not fit the profile's version.
-- A missing script input fails the run, naming its variable. Run: tools\test_lua.cmd far_scan
PASSES, FAILS = 0, 0
local function check(cond, what)
	if cond then
		PASSES = PASSES + 1
	else
		FAILS = FAILS + 1
		print("  FAIL " .. what)
	end
end

local BS = string.char(92)
dofile("tests/lua/support/script_sets.lua")

local function read(path)
	local fh = io.open(path, "rb")
	if not fh then return nil end
	local s = fh:read("*a")
	fh:close()
	return s
end

-- the scripts of this variant: a name it does not have reads as nil
local present = {}
for _, n in ipairs(game_script_names("")) do present[n] = true end
local function winner(name)
	return present[name:lower()] and read((game_script(name))) or nil
end

-- every tasks_*.script the variant has, and the task helpers some builds add
local names = { task_functor = true, task_status_functor = true, nta_utils = true, new_tasks_addon_tasks_utils = true }
for _, n in ipairs(game_script_names("tasks_")) do names[n] = true end

local sources = {}
local count = 0
for n in pairs(names) do
	sources[n] = winner(n)
	if sources[n] then count = count + 1 end
end
check(count >= 20, "the task scripts of the profile are found (" .. count .. ")")

-- The rewrites of coop_npc_compat, from its source: a table of plain pairs, read as Lua.
local compat = assert(read("gamedata" .. BS .. "scripts" .. BS .. "coop_npc_compat.script"))
local body = compat:match("local REWRITES = (%b{})")
assert(body, "REWRITES not found in coop_npc_compat")
local REWRITES = assert(loadstring("return " .. body))()

-- every pair of one version, in order: the text, or nil and the first pair that does not fit
local function applied(src, pairs_list)
	for _, pr in ipairs(pairs_list) do
		local out, at = {}, 1
		local n = 0
		while true do
			local i, j = src:find(pr[1], at, true)
			if not i then break end
			n = n + 1
			out[#out + 1] = src:sub(at, i - 1)
			out[#out + 1] = pr[2]
			at = j + 1
		end
		out[#out + 1] = src:sub(at)
		if not (n >= 1 and (pr.all or n == 1)) then return nil, pr[1] end
		src = table.concat(out)
	end
	return src
end

-- as coop_npc_compat.rewrite_version: the recipe's pairs, else its `newer` pairs for a later version of the script
local function rewritten(name, src)
	local recipe = REWRITES[name]
	if not recipe then return src end
	local out, misfit = applied(src, recipe)
	if not out and recipe.newer then out = applied(src, recipe.newer) end
	check(out ~= nil, name .. ": a rewrite does not fit the profile: " .. tostring(misfit))
	return out or src
end

local CAUGHT_LOCAL = { "level%.object_by_id", "level%.name", "level%.vertex_id" }
local SWAPPED_LOCAL = { "db%.anomaly_by_name", "alife%s*$", "alife%s*,", "simulation_objects%.is_on_the_actor_level" }
local WRAPPED_BY = "coop_quests_core"

for name, src in pairs(sources) do
	for line in src:gmatch("[^\r\n]+") do
		local value = line:match("^local%s+[%w_,%s]+=%s*(.+)$")
		if value then
			if name < WRAPPED_BY then
				for _, pat in ipairs(CAUGHT_LOCAL) do
					check(not value:find(pat), name .. " keeps it in a local before the far view is there: " .. line)
				end
			end
			for _, pat in ipairs(SWAPPED_LOCAL) do
				check(not value:find(pat), name .. " keeps in a local what the far view swaps: " .. line)
			end
		end
	end
	local after = rewritten(name, src)
	for var in after:gmatch("([%w_]*sm[a-z]*t)%.online") do
		check(false, name .. ": " .. var .. ".online is not rewritten")
	end
	-- a smart under another name (tasks_assault walks SIMBOARD.smarts_by_names with `v`)
	for line in after:gmatch("[^\r\n]+") do
		if line:find("smarts_by_names", 1, true) and line:find(".online", 1, true) then
			check(false, name .. ": a smart's .online: " .. line)
		end
	end
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
