-- Anomaly Coop test helper: the stock scripts a run's variant declares replaced, as the game reads them.
-- A build's set carries configs\mod_system_coop_stock_<build>.ltx (tools/build_scan.py --declare writes it): section
-- [coop_stock_replaced] of system.ltx, one stock script per key. A plain install has no such section, so nothing is
-- replaced there. coop_mods_core.replaces_stock asks ini_sys:section_exist and ini_sys:line_exist; a joint with a stock
-- script (wrap policy "stock") attaches only where its script is not declared.
--   local replaced = dofile("tests/lua/support/stock_replaced.lua")
--   replaced.names(variant)        -> { [script] = true } of the variant's set, or nil for a plain install ("anomaly")
--   replaced.answer(ini, variant)  makes ini (an ini_sys stand-in) answer that section; other sections keep its answers
local SECTION = "coop_stock_replaced"
local BS = string.char(92)

local function set_folder(variant)
	local fh = assert(io.open("tools" .. BS .. "sets.txt", "rb"), "cannot read tools\\sets.txt")
	local text = fh:read("*a")
	fh:close()
	for line in text:gmatch("[^\r\n]+") do
		local name, kind, folder = line:gsub("#.*$", ""):match("^%s*(%S+)%s+(%S+)%s+(%S+)")
		if kind == "build" and name == variant then return folder end
	end
	error("stock_replaced: no build '" .. tostring(variant) .. "' in tools\\sets.txt", 3)
end

local function names(variant)
	if variant == "anomaly" then return nil end
	local path = set_folder(variant) .. "/configs/mod_system_coop_stock_" .. variant .. ".ltx"
	local fh = assert(io.open(path, "rb"), "stock_replaced: the declaration " .. path .. " is missing")
	local text = fh:read("*a")
	fh:close()
	local out, inside = {}, false
	for line in text:gmatch("[^\r\n]+") do
		line = line:gsub(";.*$", "")
		local sec = line:match("^%s*%[(.-)%]")
		if sec then
			inside = sec == SECTION
		elseif inside then
			local k = line:match("^%s*([%w_]+)%s*=")
			if k then out[k:lower()] = true end
		end
	end
	assert(next(out) ~= nil, "stock_replaced: " .. path .. " declares no stock script")
	return out
end

local function answer(ini, variant)
	local set = names(variant)
	local section_exist, line_exist = ini.section_exist, ini.line_exist
	ini.section_exist = function(self, s)
		if s == SECTION then return set ~= nil end
		return section_exist ~= nil and section_exist(self, s) or false
	end
	ini.line_exist = function(self, s, k)
		if s == SECTION then return set ~= nil and set[tostring(k):lower()] == true end
		return line_exist ~= nil and line_exist(self, s, k) or false
	end
	return set
end

return { names = names, answer = answer }
