-- Anomaly Coop test helper: ini_sys as an install of a script variant reads our parts of system.ltx (not shipped). The game
-- merges every configs\mod_system_*.ltx into system.ltx in file name order (DLTX): "[s]" makes a section, "![s]" changes one
-- an earlier file made. A plain install ("anomaly") has the files of the common set (gamedata); a build's install has the
-- files of its own set folder too (tools\sets.txt). Only what the tests read is modelled: sections, "key = value" and bare
-- keys, ";" comments.
--   set_ini(variant) -> ini with section_exist, line_exist, r_string_ex, r_float_ex, r_bool_ex, r_line_count (and .sections,
--                       the data)
local BS = string.char(92)

local function set_folders(variant)
	local folders = { "gamedata" }
	if variant == "anomaly" then return folders end
	local fh = assert(io.open("tools" .. BS .. "sets.txt", "rb"), "cannot read tools\\sets.txt")
	local found
	for line in fh:read("*a"):gmatch("[^\r\n]+") do
		local name, kind, folder = line:gsub("#.*$", ""):match("^%s*(%S+)%s+(%S+)%s+(%S+)")
		if name == variant and kind == "build" then found = folder end
	end
	fh:close()
	assert(found, "set_ini: no build '" .. tostring(variant) .. "' in tools\\sets.txt")
	folders[#folders + 1] = found
	return folders
end

local function system_parts(folders)
	local files = {}
	for _, folder in ipairs(folders) do
		local dir = folder .. BS .. "configs"
		local pipe = assert(io.popen('dir /b /a-d "' .. dir .. BS .. 'mod_system_*.ltx" 2>nul'))
		for name in pipe:lines() do
			name = name:gsub("%s+$", "")
			if name ~= "" then files[#files + 1] = { name = name:lower(), path = dir .. BS .. name } end
		end
		pipe:close()
	end
	table.sort(files, function(a, b) return a.name < b.name end)
	return files
end

function set_ini(variant)
	-- The radio DLTX files extend these sections from the stock system.ltx includes.
	local sections = { detector_radio = {}, upgrades_properties = {} }
	for _, file in ipairs(system_parts(set_folders(variant))) do
		local fh = assert(io.open(file.path, "rb"), "cannot read " .. file.path)
		local current
		for raw in fh:read("*a"):gmatch("[^\r\n]+") do
			local line = raw:gsub(";.*$", ""):gsub("^%s+", ""):gsub("%s+$", "")
			local bang, name = line:match("^(!?)%[([^%]]+)%]")
			if name then
				if bang == "!" then
					assert(sections[name], file.path .. ": ![" .. name .. "] changes a section no earlier file made")
				else
					sections[name] = sections[name] or {}
				end
				current = sections[name]
			elseif current and line ~= "" then
				local key, value = line:match("^([^=]-)%s*=%s*(.*)$")
				if key then current[key] = value else current[line] = "" end
			end
		end
		fh:close()
	end
	local ini = { sections = sections }
	function ini.section_exist(_, s) return sections[s] ~= nil end
	function ini.line_exist(_, s, k) return sections[s] ~= nil and sections[s][k] ~= nil end
	function ini.r_string_ex(_, s, k, default)
		local v = sections[s] and sections[s][k]
		if v == nil then return default end
		return v
	end
	function ini.r_float_ex(_, s, k, default)
		local v = sections[s] and tonumber(sections[s][k])
		if v == nil then return default end
		return v
	end
	function ini.r_bool_ex(_, s, k, default)
		local v = sections[s] and sections[s][k]
		if v == nil then return default end
		v = v:lower()
		return v == "true" or v == "1" or v == "on" or v == "yes"
	end
	function ini.r_line_count(_, s)
		local n = 0
		for _ in pairs(sections[s] or {}) do n = n + 1 end
		return n
	end
	return ini
end
