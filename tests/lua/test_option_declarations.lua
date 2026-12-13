-- Anomaly Coop Lua test: each build's [options_player_default] declarations (configs\coop_content_*.ltx of gamedata and
-- of the build's set folder, tools\sets.txt) against the option's own definition in the build's MCM scripts
-- (<BUILD>_SCRIPTS, the merged scripts of the build's stand). In the game coop_option_defaults puts a declared value
-- without reading the menu (its first read stores the mod's defaults and saves the store), so what the menu allows is
-- checked here: the path exists in a mod's on_mcm_load, once; the option keeps no value by a console command or a function
-- (cmd, functor, curr); the declared mod default matches def, the declared type is the option's (bool a check, number a value 2, text a value 0); the value
-- fits the option's bounds or list, and the declared bounds or list are the option's own, so the game's check of the
-- declaration is the menu's. The mod's source is read, its table of the option evaluated alone with every name it uses
-- standing for an unknown value: no MCM and no mod function runs. Corrupted declarations show the check fails. Not
-- shipped.
dofile("tests/lua/support/stubs.lua")
dofile("tests/lua/support/script_sets.lua")
local decls = dofile("tests/lua/support/option_decls.lua")
load_script_file("coop_util")
local ov = load_script_file("coop_option_values")
local oc = load_script_file("coop_option_class")
print("== option declarations against the mods' menus")

local BS = string.char(92)
local SECTION = "options_player_default"

local function read(path)
	local fh = io.open(path, "rb")
	if not fh then return nil end
	local text = fh:read("*a")
	fh:close()
	return text
end

-- The scripts of a build that define on_mcm_load: { {name, text}, ... }
local function menu_sources(build)
	local dir = build_input_dir(build)
	local out = {}
	local pipe = assert(io.popen('findstr /m /c:"on_mcm_load" "' .. dir .. BS .. '*.script" 2>nul'))
	for line in pipe:lines() do
		local file = line:gsub("%s+$", "")
		local name = file:match("([^" .. BS .. "/]+)%.script$")
		local text = name and read(file:find(BS, 1, true) and file or (dir .. BS .. file))
		if text and text:find("function%s+on_mcm_load") then out[#out + 1] = { name = name, text = text } end
	end
	pipe:close()
	return out
end

-- The `{` of the innermost table holding position `at` of text
local function enclosing(text, at)
	local depth = 0
	for i = at - 1, 1, -1 do
		local c = text:byte(i)
		if c == 125 then -- }
			depth = depth + 1
		elseif c == 123 then -- {
			if depth == 0 then return i end
			depth = depth - 1
		end
	end
end

-- The tables in text whose own field id is `id`
local function tables_with_id(text, id)
	local out = {}
	local pattern = "[{,%s]id%s*=%s*[\"']" .. id:gsub("%p", "%%%0") .. "[\"']"
	local pos = 1
	while true do
		local s, e = text:find(pattern, pos)
		if not s then break end
		local open = enclosing(text, s + 1)
		if open then out[#out + 1] = text:match("^%b{}", open) end
		pos = e + 1
	end
	return out
end

-- Every name an option's table uses stands for one unknown value: indexing or calling it gives it again
local ANY = setmetatable({}, {})
getmetatable(ANY).__index = function() return ANY end
getmetatable(ANY).__call = function() return ANY end
local SANDBOX = setmetatable({}, { __index = function() return ANY end })

-- The option's table in the build's menus: entry | nil, why
local function menu_entry(sources, path)
	local found = {}
	for _, src in ipairs(sources) do
		local scopes = { src.text:sub((src.text:find("function%s+on_mcm_load"))) }
		for seg in path:gmatch("[^/]+") do
			local inner = {}
			for _, scope in ipairs(scopes) do
				local body = scope:sub(1, 1) == "{" and scope:sub(2, -2) or scope
				for _, t in ipairs(tables_with_id(body, seg)) do inner[#inner + 1] = t end
			end
			scopes = inner
		end
		for _, t in ipairs(scopes) do found[#found + 1] = { src = src.name, text = t } end
	end
	if #found == 0 then return nil, "no such option in the build's menus" end
	if #found > 1 then return nil, "the option is defined " .. #found .. " times" end
	local chunk, err = loadstring("return " .. found[1].text, "=" .. found[1].src)
	if not chunk then return nil, "its table in " .. found[1].src .. " cannot be read: " .. tostring(err) end
	local ok, entry = pcall(setfenv(chunk, SANDBOX))
	if not (ok and type(entry) == "table") then return nil, "its table in " .. found[1].src .. " cannot be read" end
	return entry, found[1].src
end

local function list_of(entry)
	local r = ov.rule_of(entry)
	local set = {}
	for k in pairs(r and (entry.val == 2 and r.nums or r.raws) or {}) do set[#set + 1] = tostring(k) end
	table.sort(set)
	return table.concat(set, "|")
end

-- What is wrong with declaration d ({path, raw, entry} as coop_option_class keeps it) against the menus: { why, ... }
local function problems(d, sources)
	local bad = {}
	local me, where = menu_entry(sources, d.path)
	if not me then return { where } end
	if me.cmd ~= nil or me.functor ~= nil or me.curr ~= nil then
		bad[#bad + 1] = "the menu applies it by a command or a function (cmd / functor / curr)"
	end
	if me.val ~= d.entry.val then
		bad[#bad + 1] = string.format("declared type %s, the option keeps %s", tostring(d.entry.val), tostring(me.val))
	end
	if d.entry.def == nil or me.def ~= d.entry.def then
		bad[#bad + 1] = string.format("declared mod default %s, the option's def is %s", tostring(d.entry.def),
			tostring(me.def))
	end
	if me.content == ANY then me.content = function() end end -- a list a name makes is not literal
	for _, k in ipairs({ "min", "max" }) do
		if me[k] == ANY then bad[#bad + 1] = "its " .. k .. " is not a literal" end
	end
	local fits, why = ov.storable(me, d.raw)
	if not fits then bad[#bad + 1] = "the option refuses the value: " .. tostring(why) end
	if d.entry.min ~= nil and (tonumber(me.min) ~= d.entry.min or tonumber(me.max) ~= d.entry.max) then
		bad[#bad + 1] = string.format("declared bounds %s..%s, the option's %s..%s", d.entry.min, d.entry.max,
			tostring(me.min), tostring(me.max))
	end
	local mine, theirs = d.entry.content and list_of(d.entry) or "", type(me.content) == "table" and list_of(me) or ""
	if mine ~= theirs then bad[#bad + 1] = "declared list '" .. mine .. "', the option's '" .. theirs .. "'" end
	if d.entry.val == 2 and d.entry.min == nil and d.entry.content == nil then bad[#bad + 1] = "a number without bounds" end
	return bad, where
end

-- The lines of [options_player_default] in a declaration file (not counting comments and blanks)
local function declared_lines(path)
	local text, n, inside = read(path) or "", 0, false
	for line in text:gmatch("[^\r\n]+") do
		line = line:gsub(";.*$", ""):match("^%s*(.-)%s*$")
		local sec = line:match("^%[(.-)%]")
		if sec then
			inside = sec == SECTION
		elseif inside and line ~= "" then
			check(line:match('=%s*"[^"]+"$') ~= nil, path .. ": quotes protect spaces from the ini reader")
			n = n + 1
		end
	end
	return n
end


-------------------------------------------------------------------------------
-- 1. Each build's declarations against its menus
-------------------------------------------------------------------------------
local checked = 0
for _, b in ipairs(set_builds()) do
	local folders = set_folders(b.name)
	local sources = menu_sources(b.name)
	check(#sources > 0, b.name .. ": the build's scripts define menus (on_mcm_load in " .. #sources .. " scripts)")
	local lines = 0
	for _, name in ipairs(decls.names(folders)) do
		for _, f in ipairs(folders) do
			lines = lines + declared_lines(f .. BS .. "configs" .. BS .. name)
		end
	end
	LOG = {}
	decls.use(oc, folders)
	local list = oc.declared_defaults()
	check(#list == lines, string.format("%s: every declared line is read, none refused (%d of %d)", b.name, #list, lines))
	for _, d in ipairs(list) do
		local bad, where = problems(d, sources)
		check(#bad == 0, string.format("%s: %s = %s (%s) matches the option in %s%s", b.name, d.path, d.raw, d.file,
			tostring(where), #bad > 0 and (": " .. table.concat(bad, "; ")) or ""))
		checked = checked + 1
	end
end
check(checked > 0, "at least one build's value is checked (" .. checked .. ")")


-------------------------------------------------------------------------------
-- 2. The check fails on a corrupted declaration
-------------------------------------------------------------------------------
local gamma = menu_sources("gamma")
local function corrupt(path, text, expect)
	local entry, value, raw = ov.declared(text)
	assert(entry, "the corrupted declaration must pass its own scheme: " .. text .. " (" .. tostring(value) .. ")")
	local bad = problems({ path = path, raw = raw, entry = entry }, gamma)
	local hit = false
	for _, why in ipairs(bad) do
		if why:find(expect, 1, true) then hit = true end
	end
	check(hit, "corrupted " .. path .. " = " .. text .. ": " .. expect .. " (" .. table.concat(bad, "; ") .. ")")
end
local SWITCH = "3d_scopes/scope_settings/shader_switcher"
local OPACITY = "3d_scopes/scope_settings/shader_switcher_opacity"
check(#problems({ path = SWITCH, raw = "false", entry = (ov.declared("bool false mod true")) }, gamma) == 0,
	"the check passes the G.A.M.M.A. declaration as it is")
corrupt("3d_scopes/scope_settings/shader_switch", "bool false mod true", "no such option")
corrupt("3d_scopes/scope_setting/shader_switcher", "bool false mod true", "no such option")
corrupt(SWITCH, "bool false mod false", "declared mod default false, the option's def is true")
corrupt(SWITCH, "number 0 mod 1 in 0..1", "declared type 2, the option keeps 1")
corrupt(SWITCH, "text false mod true", "declared type 0, the option keeps 1")
corrupt(OPACITY, "number 15 mod 5 in 1..20", "the option refuses the value: out of the option's bounds 1..10")
corrupt(OPACITY, "number 5 mod 5 in 1..20", "declared bounds 1..20, the option's 1..10")
corrupt(OPACITY, "number 5 mod 5 in 1|5|10", "declared list '1|10|5', the option's ''")
corrupt(OPACITY, "bool false mod true", "declared type 1, the option keeps 2")
corrupt("3d_scopes/scope_settings", "bool false mod true", "declared type 1, the option keeps nil")

-- options the menu applies by a command or a function, or whose list a name makes
local fake = { { name = "test_menu", text = [[
function on_mcm_load()
	return { id = "tst", sh = true, gr = {
		{ id = "cmd", type = "check", val = 1, def = true, cmd = "r__test_switch" },
		{ id = "fn", type = "check", val = 1, def = true, functor = { test_menu.apply } },
		{ id = "curr", type = "check", val = 1, def = true, curr = { test_menu.read } },
		{ id = "made", type = "list", val = 0, def = "a", content = test_menu.list() },
		{ id = "lim", type = "track", val = 2, min = test_menu.lo, max = 10, def = 5 },
		{ id = "off", type = "check", val = 1, def = false },
		{ id = "missing", type = "check", val = 1 },
		{ id = "ok", type = "check", val = 1, def = true },
	} }
end
]] } }
local function fake_problems(id, text)
	return table.concat(problems({ path = "tst/" .. id, raw = select(3, ov.declared(text)),
		entry = (ov.declared(text)) }, fake), "; ")
end
check(fake_problems("cmd", "bool false mod true"):find("cmd / functor / curr", 1, true), "an option set by a console command fails")
check(fake_problems("fn", "bool false mod true"):find("cmd / functor / curr", 1, true), "an option applied by a function fails")
check(fake_problems("curr", "bool false mod true"):find("cmd / functor / curr", 1, true), "an option read from a function fails")
check(fake_problems("made", "text a mod a"):find("a function makes the option's list", 1, true), "a list a name makes fails")
check(fake_problems("lim", "number 5 mod 5 in 1..10"):find("its min is not a literal", 1, true), "bounds a name gives fail")
check(fake_problems("off", "bool true mod false") == "", "false is a mod default")
check(fake_problems("missing", "bool true mod false"):find("declared mod default", 1, true), "a missing def fails")
check(fake_problems("ok", "bool false mod true") == "", "a plain check passes")

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
