-- Anomaly Coop, the waiting point of a level change (docs\hud\transition_wait_mockup.png): the placard of
-- scripts\coop_hud_transition.script on top of coop.transition(): the board (the level's name, who is ready, who is missing,
-- who is loading, who comes along), the go (no countdown since the live test of 2026-10-24: the screen darkens, the host
-- player's too), the reminder line of a player who is not at the exit, the guide trip, the keys (only away from the exit: go
-- with the group / cancel it; guide: agree), the feed lines, the compass mark through coop_hud_markers.add_source, nothing
-- outside a session, the assets the script names (XML nodes, atlas textures, eng and rus strings).
-- Real scripts (coop_allies for the palette, coop_hud_transition), real ui_coop_transition.xml / strings / ltx.
-- Run: tools\test_lua.cmd transition   (VERBOSE=1 for logs)
local ROOT = "gamedata/"
local SCRATCH = dofile("tests/lua/support/scratch.lua")

FAILS, PASSES = 0, 0
local function check(cond, what)
	if cond then
		PASSES = PASSES + 1
		print("  ok   " .. what)
	else
		FAILS = FAILS + 1
		print("  FAIL " .. what)
	end
end

local function uniform_line_ends(text)
	local _, crlf = text:gsub("\r\n", "")
	local _, lf = text:gsub("\n", "")
	return lf > 0 and (crlf == 0 or crlf == lf)
end
local function readfile(p)
	local fh = io.open(p, "rb")
	if not fh then return nil end
	local s = fh:read("*a")
	fh:close()
	return s
end

local function near(a, b, eps) return type(a) == "number" and type(b) == "number" and math.abs(a - b) <= (eps or 1e-6) end

-- ---------------------------------------------------------------- tiny readers
local function xml_nodes(file)
	local raw = readfile(file)
	if not raw then return {}, false end
	local src = raw:gsub("<!%-%-.-%-%->", ""):gsub("<%?.-%?>", "")
	local nodes, stack = {}, {}
	for close, tag, attrs, selfclose in src:gmatch("<(/?)([%w_]+)([^>]-)(/?)>") do
		if close == "/" then
			table.remove(stack)
		else
			stack[#stack + 1] = tag
			local a = {}
			for k, v in attrs:gmatch('([%w_]+)%s*=%s*"([^"]*)"') do a[k] = v end
			local path = table.concat(stack, ":", 2)
			nodes[path] = nodes[path] or a
			if selfclose == "/" then table.remove(stack) end
		end
	end
	return nodes, true
end

local function ltx(paths)
	local data = {}
	for _, path in ipairs(paths) do
		local sec
		for line in (readfile(path) or ""):gmatch("[^\r\n]+") do
			line = line:gsub(";.*$", "")
			local s = line:match("^%s*%[([%w_]+)%]")
			if s then
				sec = s
				data[sec] = data[sec] or {}
			elseif sec then
				local k, v = line:match("^%s*([%w_%$]+)%s*=%s*(.-)%s*$")
				if k then data[sec][k] = v end
			end
		end
	end
	return {
		section_exist = function(_, s) return data[s] ~= nil end,
		line_exist = function(_, s, k) return data[s] ~= nil and data[s][k] ~= nil end,
		r_string = function(_, s, k) return data[s][k] end,
		data = data,
	}
end

local function string_ids(file)
	local ids = {}
	for id, text in (readfile(file) or ""):gmatch('<string id="([%w_]+)">%s*<text>(.-)</text>') do ids[id] = text end
	return ids
end

local XML = { ["ui_coop_transition.xml"] = xml_nodes(ROOT .. "configs/ui/ui_coop_transition.xml") }
local TEXTURE_OF = {}
for tag, tex in (readfile(ROOT .. "configs/ui/ui_coop_transition.xml") or ""):gmatch("<([%w_]+)[^>]*>%s*<texture>([%w_]+)</texture>") do
	TEXTURE_OF["coop_transition:" .. tag] = tex
end
local INI = ltx({ ROOT .. "configs/mod_system_coop.ltx" })
local STR_ENG = string_ids(ROOT .. "configs/text/eng/st_coop_transition.xml")
local STR_RUS = string_ids(ROOT .. "configs/text/rus/st_coop_transition.xml")
-- the stock level names the script asks the string table for (configs\text\eng\st_levels.xml of the game)
local LEVELS_ENG = { l01_escape = "Cordon", zaton = "Zaton", k00_marsh = "Great Swamps" }
local LEVELS_RUS = { l01_escape = "RUS_CORDON", zaton = "RUS_ZATON" }
local MISSING = {}

-- ---------------------------------------------------------------- engine stand-ins
local NOW = 100000
local DEV = { width = 1920, height = 1080 }
local CREATED = 0

local function window(path, a)
	a = a or {}
	CREATED = CREATED + 1
	local w = { path = path, children = {}, visible = true, text = "", heading = 0, texture = TEXTURE_OF[path],
		x = tonumber(a.x) or 0, y = tonumber(a.y) or 0, w = tonumber(a.width) or 0, h = tonumber(a.height) or 0 }
	function w:SetText(t) self.text = tostring(t) end
	function w:SetTextColor(c) self.color = c end
	function w:SetWndPos(v) self.x, self.y = v.x, v.y end
	function w:SetWndSize(v) self.w, self.h = v.x, v.y end
	function w:Show(b) self.visible = b end
	function w:IsShown() return self.visible end
	function w:InitTexture(t) self.texture = t end
	function w:SetStretchTexture(b) self.stretch = b end
	function w:SetTextureColor(c) self.tcolor = c; self.tcolor_calls = (self.tcolor_calls or 0) + 1 end
	function w:SetTextAlignment(a) self.align = a end
	return w
end

local function xml_stub()
	local x = { nodes = {} }
	function x:ParseFile(f) self.file = f; self.nodes = XML[f] or {} end
	local function init(self, path, parent)
		if not self.nodes[path] then MISSING[#MISSING + 1] = tostring(self.file) .. ":" .. path end
		local w = window(path, self.nodes[path])
		if parent and parent.children then parent.children[#parent.children + 1] = w end
		return w
	end
	x.InitStatic, x.InitTextWnd = init, init
	return x
end

local function class_stub(name)
	local env = getfenv(2)
	return function(base)
		local c = {}
		c.__index = c
		setmetatable(c, {
			__index = base,
			__call = function(cls, ...)
				local o = setmetatable({}, cls)
				if cls.__init then cls.__init(o, ...) end
				return o
			end,
		})
		env[name] = c
	end
end
local CUIScriptWnd = { Update = function() end }

local DIK_F, DIK_G = 33, 34
local BIND_USE, BIND_OTHER = 10, 11

-- A machine: the engine stand-ins and the real scripts. opts.coop = false: an exe without the co-op namespace.
local function machine(self_peer, opts)
	opts = opts or {}
	local M = { peer = self_peer, log = {}, cb = {}, cb_added = {}, hud = {}, console = {}, feed = {}, sources = {}, polls = 0, pp = {} }
	local env = setmetatable({}, { __index = function(_, k)
		local v = _G[k]
		if v == nil then
			UNKNOWN = UNKNOWN or {}
			UNKNOWN[k] = true
		end
		return v
	end })
	env._G = env
	M.env = env
	function env.printf(fmt, ...)
		local ok, line = pcall(string.format, fmt, ...)
		line = ok and line or tostring(fmt)
		M.log[#M.log + 1] = line
		if os.getenv("VERBOSE") then print("    [" .. self_peer .. "] " .. line) end
	end
	env.time_global = function() return NOW end
	local STR = opts.rus and STR_RUS or STR_ENG
	local LEVELS = opts.rus and LEVELS_RUS or LEVELS_ENG
	env.game = { translate_string = function(id) return STR[id] or LEVELS[id] or id end }
	env.GetARGB = function(a, r, g, b) return a * 16777216 + r * 65536 + g * 256 + b end
	env.vector2 = function() return { set = function(self, x, y) self.x, self.y = x, y return self end } end
	env.CScriptXmlInit = function() return xml_stub() end
	env.device = function()
		if M.break_device then error("device() is gone") end
		return { width = DEV.width, height = DEV.height }
	end
	env.class = class_stub
	env.super = function() end
	env.CUIScriptWnd = CUIScriptWnd
	env.get_hud = function()
		return { AddDialogToRender = function(_, w) M.hud[w] = true end, RemoveDialogToRender = function(_, w) M.hud[w] = nil end }
	end
	env.main_hud_shown = function() return M.hud_shown ~= false end
	env.ini_sys = opts.ini or INI
	env.RegisterScriptCallback = function(name, f)
		M.cb[name] = M.cb[name] or {}
		table.insert(M.cb[name], f)
	end
	env.AddScriptCallback = function(name) M.cb_added[#M.cb_added + 1] = name end
	env.exec_console_cmd = function(cmd) M.console[#M.console + 1] = cmd end
	env.level = { add_pp_effector = function(file, id, cyclic) M.pp[#M.pp + 1] = { file = file, id = id, cyclic = cyclic } end }
	env.DIK_keys = { DIK_F = DIK_F, DIK_G = DIK_G }
	env.key_bindings = { kUSE = BIND_USE }
	env.dik_to_bind = function(dik) return dik == DIK_F and BIND_USE or BIND_OTHER end
	env.db = { actor = { id = function() return 0 end } }
	-- opts.fare: the fare of a yes from afar is here too (coop_transition_fare.script, the real one) with the player's money;
	-- M.told: the prices of his yes the engine was given (coop.transition_fare), what the decider takes before the go
	M.money, M.paid, M.tips, M.rules, M.told = opts.money or 5000, {}, {}, opts.rules or {}, {}
	if opts.fare then
		env.db.actor.money = function() return M.money end
		env.db.actor.give_money = function(_, n)
			M.money = M.money + n
			M.paid[#M.paid + 1] = -n
		end
		env.db.actor.position = function() return { x = 0, y = 0, z = 0 } end
		env.coop_economy_core = {
			rule = function(key) return M.rules[key] end,
			player = function() return nil end,
			tip = function(text) M.tips[#M.tips + 1] = text end,
		}
	end
	M.active = opts.active ~= false
	if opts.coop ~= false then
		env.coop = {
			is_active = function() return M.active end,
			is_host = function() return M.active and self_peer == 0 end,
			is_client = function() return M.active and self_peer ~= 0 end,
			is_live = function() return M.active end,
			self_id = function() return self_peer end,
			levels = { split = function() return M.maps ~= nil end },
			players = function()
				return { { id = 0, nick = "player_a", is_self = self_peer == 0 }, { id = 1, nick = "player_b", is_self = self_peer == 1 },
					{ id = 2, nick = "Guest", is_self = self_peer == 2 } }
			end,
			transition = function()
				M.polls = M.polls + 1
				if M.fail then error("the engine is gone") end
				return M.t, M.ended
			end,
		}
		if opts.fare then
			env.coop.transition_fare = function(attempt, quote, fare)
				M.told[#M.told + 1] = { attempt = attempt, fare = fare }
				return true
			end
		end
	end
	env.coop_core_chat = { system = function(text) M.feed[#M.feed + 1] = text end }
	env.coop_srv_levels = { map_of = function(peer) return M.maps and M.maps[peer] or nil end }
	env.coop_hud_markers = {
		add_source = function(name, fn, every) M.sources[name] = { fn = fn, every = every } return true end,
	}
	local scripts = { "coop_util", "coop_hud_kit", "coop_hud_hold", "coop_mode", "coop_hostplay_mode", "coop_srv_mode", "coop_allies", "coop_hud_transition" }
	if opts.fare then scripts[#scripts + 1] = "coop_transition_fare" end
	for _, name in ipairs(scripts) do
		local src = readfile(ROOT .. "scripts/" .. name .. ".script")
		local mod = setmetatable({}, { __index = env })
		env[name] = mod
		if src then
			local f, err = loadstring(src, "@" .. name .. ".script")
			if f then
				setfenv(f, mod)
				local ok, e = pcall(f)
				if not ok then print("  load error " .. name .. ": " .. tostring(e)) end
			else
				print("  syntax error " .. name .. ": " .. tostring(err))
			end
		end
	end
	env.coop_hostplay_mode.on_game_start()
	env.coop_srv_mode.on_game_start()
	M.A, M.T = env.coop_allies, env.coop_hud_transition
	for _, name in ipairs({ "coop_allies", "coop_hud_transition" }) do
		local m = env[name]
		if rawget(m, "on_game_start") then
			local ok, e = pcall(m.on_game_start)
			if not ok then print("  on_game_start " .. name .. ": " .. tostring(e)) end
		end
	end
	return M
end

local function fire(M, name, ...)
	for _, f in ipairs(M.cb[name] or {}) do f(...) end
end

-- frames: 16 ms each for `ms` milliseconds
local function run(M, ms)
	local t_end = NOW + (ms or 0)
	repeat
		fire(M, "actor_on_update")
		for w in pairs(M.hud) do w:Update() end
		NOW = NOW + 16
	until NOW >= t_end
end

local function win(M) return M.T.get_window() end

local function alpha_of(c) return c and math.floor(c / 16777216) or nil end
local function rgb_of(c)
	if not c then return nil end
	local v = c % 16777216
	return math.floor(v / 65536), math.floor(v / 256) % 256, v % 256
end
local function is_rgb(c, rgb)
	local r, g, b = rgb_of(c)
	return r == rgb[1] and g == rgb[2] and b == rgb[3]
end

-- every visible window of the overlay: { path, text, x, y, w, h, color, tcolor, texture }
local function visible(M)
	local out = {}
	local function walk(node, ox, oy)
		for _, c in ipairs(node.children or {}) do
			if c.visible then
				local ax, ay = ox + c.x, oy + c.y
				out[#out + 1] = { path = c.path, text = c.text, x = ax, y = ay, w = c.w, h = c.h, color = c.color, tcolor = c.tcolor,
					texture = c.texture, node = c }
				walk(c, ax, ay)
			end
		end
	end
	local w = win(M)
	if w then walk(w.root, 0, 0) end
	return out
end

local function texts(M)
	local set, list = {}, {}
	for _, e in ipairs(visible(M)) do
		if e.text and e.text ~= "" then
			set[e.text] = (set[e.text] or 0) + 1
			list[#list + 1] = e.text
		end
	end
	return set, list
end

local function count_path(M, path)
	local n = 0
	for _, e in ipairs(visible(M)) do if e.path == path then n = n + 1 end end
	return n
end

-- the text window itself, not its 1 px shadow (black)
local function find_text(M, text)
	for _, e in ipairs(visible(M)) do
		if e.text == text and e.color then
			local r, g, b = rgb_of(e.color)
			if r + g + b > 0 then return e end
		end
	end
end

-- a board as the engine reports it
local function board(M, o)
	o = o or {}
	local me = o.me or { peer = M.peer, host = M.peer == 0, in_zone = true, ready = true, dist = 3, confirm = false }
	local t = {
		state = o.state or "waiting", kind = o.kind or "exit", level = o.level or "l01_escape", changer = 16601,
		ready = o.ready or 2, total = o.total or 3, load_ms = o.load_ms or 0,
		rows = o.rows or { { peer = 0, mark = "ready", dist = 2 }, { peer = 1, mark = "ready", dist = 3 }, { peer = 2, mark = "away", dist = 118 } },
		me = me, pos = (o.pos ~= false) and { x = 10, y = 2, z = 30 } or nil,
	}
	if o.kind == "guide" then t.changer, t.pos = nil, nil end
	return t
end

local C_WHITE = { 244, 245, 246 }
local KX = function() return 1024 * DEV.height / (768 * DEV.width) end

-- ================================================================ 1. what the script names exists
print("== assets")
local c_before = CREATED
local M0 = machine(0)
M0.t = board(M0)
run(M0, 300)
local OVERLAY_WINDOWS = CREATED - c_before
local W0 = win(M0)
check(W0 ~= nil, "in a session the overlay is on the HUD")
check(#MISSING == 0, "every XML node the script asks for exists in ui_coop_transition.xml (" .. table.concat(MISSING, ", ") .. ")")
check(next(XML["ui_coop_transition.xml"]) ~= nil, "ui_coop_transition.xml is read")
do
	local x16 = xml_nodes(ROOT .. "configs/ui/ui_coop_transition_16.xml")
	local same = next(x16) ~= nil
	for path, a in pairs(XML["ui_coop_transition.xml"]) do
		if not x16[path] then same = false end
		for k, v in pairs(a) do if x16[path] and x16[path][k] ~= v then same = false end end
	end
	check(same, "ui_coop_transition_16.xml has the same nodes and attributes")
end
do
	local descr = readfile(ROOT .. "configs/ui/textures_descr/ui_coop_hud.xml") or ""
	local DESCR = {}
	for id in descr:gmatch('<texture id="([%w_]+)"') do DESCR[id] = true end
	local xml_src = readfile(ROOT .. "configs/ui/ui_coop_transition.xml") or ""
	local used, undefined = 0, {}
	for id in xml_src:gmatch("<texture>([%w_]+)</texture>") do
		used = used + 1
		if not DESCR[id] then undefined[#undefined + 1] = id end
	end
	check(used >= 5 and #undefined == 0, "every texture of the XML is in the HUD atlas (" .. used .. " used, missing: " .. table.concat(undefined, ", ") .. ")")
	local fonts_ok = true
	for tag in xml_src:gmatch("<text [^>]*>") do if not tag:find('font="', 1, true) then fonts_ok = false end end
	check(fonts_ok, "every text node names a font")
end
do
	-- the placard's script and the fare of a yes from afar it shows (coop_transition_fare.script)
	local script = (readfile(ROOT .. "scripts/coop_hud_transition.script") or "") .. (readfile(ROOT .. "scripts/coop_transition_fare.script") or "")
	local ids = {}
	for id in script:gmatch('"(st_coop_transition_[%w_]+)"') do ids[id] = true end
	local miss_e, miss_r = {}, {}
	for id in pairs(ids) do
		if not STR_ENG[id] then miss_e[#miss_e + 1] = id end
		if not STR_RUS[id] then miss_r[#miss_r + 1] = id end
	end
	check(next(ids) ~= nil and #miss_e == 0 and #miss_r == 0, "every st_coop_transition_* id of the two scripts is in eng and rus (" .. table.concat(miss_e, ",") .. "|" .. table.concat(miss_r, ",") .. ")")
	local unused = {}
	for id in pairs(STR_ENG) do if not ids[id] then unused[#unused + 1] = id end end
	check(#unused == 0, "and the tables hold nothing the scripts do not use (" .. table.concat(unused, ",") .. ")")
	local keys_ok = true
	for _, id in ipairs({ "st_coop_transition_hint_cancel", "st_coop_transition_hint_consent", "st_coop_transition_hint_confirm" }) do
		keys_ok = keys_ok and (STR_ENG[id] or ""):find("$$ACTION_USE$$", 1, true) ~= nil and (STR_RUS[id] or ""):find("$$ACTION_USE$$", 1, true) ~= nil
	end
	check(keys_ok, "the key hints take the use key from the engine ($$ACTION_USE$$), not a hard-coded F")
	local raw = readfile(ROOT .. "configs/text/rus/st_coop_transition.xml") or ""
	check(raw:find("\207\197\208\197\213\206\196", 1, true) ~= nil, "rus strings are cp1251 (the head \"ПЕРЕХОД\")")
	check(uniform_line_ends(raw), "and have uniform line ends")
end

-- ================================================================ 2. the pure parts
print("== pure parts")
local T = M0.T
check(T.level_title("l01_escape") == "Cordon" and T.level_title("zaton") == "Zaton" and T.level_title("") == "?" and T.level_title(nil) == "?"
	and T.level_title("some_mod_level") == "some_mod_level", "the level's title: the string table's name, the raw name if it has none, ? if unknown")
check(T.head_text({ kind = "exit" }) == STR_ENG.st_coop_transition_head and T.head_text({ kind = "guide" }) == STR_ENG.st_coop_transition_head_guide,
	"the head: TRANSITION, TRANSITION . GUIDE")
check(T.count_text({ ready = 2, total = 3 }) == "2 / 3" and T.count_text({ ready = 0, total = 0 }) == "0 / 0", "the count: ready / total")
check(T.status_text({ state = "waiting", kind = "exit" }) == STR_ENG.st_coop_transition_waiting
	and T.status_text({ state = "waiting", kind = "guide" }) == STR_ENG.st_coop_transition_waiting_guide
	and T.status_text({ state = "going", kind = "exit" }) == STR_ENG.st_coop_transition_all_here, "the status line: waiting, waiting for the answer, everyone is here (the go)")
check(rawget(T, "countdown_digit") == nil, "no countdown digit: the group goes the moment everybody is ready (owner 2026-10-24)")

local ROWS = T.row_texts(board(M0, { rows = {
	{ peer = 0, mark = "ready", dist = 2 }, { peer = 1, mark = "away", dist = 118.4 }, { peer = 2, mark = "loading" },
	{ peer = 3, mark = "down" }, { peer = 4, mark = "elsewhere", dist = 40 }, { peer = 5, mark = "away" } }, load_ms = 41200 }))
check(#ROWS == 6 and ROWS[1].text == STR_ENG.st_coop_transition_row_ready and ROWS[1].tone == "ready", "a ready row: here, bright")
check(ROWS[2].text == "118 m" and ROWS[2].tone == "dim" and not ROWS[2].ready, "a missing one: the metres to the exit, dim")
check(ROWS[3].text == string.format(STR_ENG.st_coop_transition_row_loading_left, 42), "a loading one: loading and the seconds left of the minute (rounded up, 41.2 s shows 42)")
check(ROWS[3].tone == "amber", "... in amber")
check(ROWS[4].text == STR_ENG.st_coop_transition_row_down and ROWS[4].tone == "muted", "a downed one: not waited for")
check(ROWS[5].text == STR_ENG.st_coop_transition_row_elsewhere, "one at another exit says so")
check(ROWS[6].text == "..." or ROWS[6].text == "?" or ROWS[6].text:find("^%.%.%.") ~= nil, "no distance known: dots, not a made-up number")
do
	local along = T.row_texts(board(M0, { rows = { { peer = 1, mark = "ready", dist = 240, consent = true }, { peer = 2, mark = "ready", dist = 2 } } }))
	check(along[1].text == STR_ENG.st_coop_transition_row_consent and along[1].tone == "ready" and along[1].ready,
		"one who comes along from afar: 'comes along', bright, ready (no metres)")
	check(along[2].text == STR_ENG.st_coop_transition_row_ready, "... the one at the exit: here")
end
check(ROWS[1].nick == "player_a" and ROWS[2].nick == "player_b" and ROWS[3].nick == "Guest" and ROWS[4].nick == "player 3", "nicks come from coop.players(), a stranger is player N")
do
	local r0, g0, b0 = M0.A.color(0)
	local r2, g2, b2 = M0.A.color(2)
	check(ROWS[1].rgb[1] == r0 and ROWS[1].rgb[2] == g0 and ROWS[1].rgb[3] == b0 and ROWS[3].rgb[1] == r2 and ROWS[3].rgb[2] == g2 and ROWS[3].rgb[3] == b2,
		"each in his slot's colour of the palette")
end
local loading_nominute = T.row_texts(board(M0, { rows = { { peer = 2, mark = "loading" } }, load_ms = 0 }))
check(loading_nominute[1].text == STR_ENG.st_coop_transition_row_loading, "loading without a running minute: just loading")
local guide_rows = T.row_texts(board(M0, { kind = "guide", rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready" }, { peer = 2, mark = "away" } } }))
check(guide_rows[1].text == STR_ENG.st_coop_transition_row_asked and guide_rows[2].text == STR_ENG.st_coop_transition_row_agreed
	and guide_rows[3].text == STR_ENG.st_coop_transition_row_wait, "a guide trip: the host asked, the others agreed, the rest owe an answer")

-- the key hint
local function me(o)
	local m = { peer = 1, host = false, in_zone = true, ready = true, confirm = false }
	for k, v in pairs(o or {}) do m[k] = v end
	return m
end
-- owner 2026-10-24: "holding a key for a quick transition is fine, but only for those who are NOT standing in the transition
-- zone": at the exit there is nothing to hold (he withdraws by stepping out), the host has no "go now" any more
local others_wait = { { peer = 0, mark = "ready", dist = 2 }, { peer = 1, mark = "away", dist = 240 }, { peer = 2, mark = "away", dist = 118 } }
check(T.hint_kind(board(M0, { me = me({ host = true, peer = 0 }) })) == nil, "the host at an exit: no key (no 'go now')")
check(T.hint_kind(board(M0, { me = me() })) == nil, "a player at an exit: no key, he steps out to withdraw")
check(T.hint_kind(board(M0, { me = me({ in_zone = true, ready = false }) })) == nil, "... nor while the board has not caught up")
check(T.hint_kind(board(M0, { me = me({ in_zone = false, ready = false }), rows = others_wait })) == "consent",
	"away from the exit somebody waits at: hold to go with the group")
check(T.hint_kind(board(M0, { me = me({ host = true, peer = 2, in_zone = false, ready = false }), rows = others_wait })) == "consent",
	"... the host player too")
check(T.hint_kind(board(M0, { me = me({ in_zone = false, ready = false }), rows = { { peer = 1, mark = "away" }, { peer = 2, mark = "away" } } })) == nil,
	"away, but nobody else waits there: no key")
check(T.hint_kind(board(M0, { me = me({ in_zone = false, ready = true, consent = true }), rows = others_wait })) == "cancel",
	"coming along: hold again to cancel it")
check(T.hint_kind(board(M0, { me = me({ in_zone = false, ready = false, consent = true }), rows = others_wait })) == "cancel",
	"... also before the board shows it")
check(T.hint_kind(board(M0, { state = "going", me = me({ in_zone = false, ready = false }), rows = others_wait })) == nil, "the group goes: no key")
check(T.hint_kind(board(M0, { kind = "guide", me = me({ in_zone = false, ready = false, confirm = true }) })) == "confirm", "a guide trip I have not answered: hold to agree")
check(T.hint_kind(board(M0, { kind = "guide", me = me({ in_zone = false, ready = true }) })) == "cancel", "... once I agreed: hold to cancel")
check(T.hint_kind(board(M0, { kind = "guide", me = me({ host = true, peer = 0, in_zone = false, ready = true }) })) == "cancel", "the host of a guide trip: hold to call it off")
check(T.hint_kind(nil) == nil, "no board, no key")
check(T.hold_ms("consent") == 1000 and T.hold_ms("cancel") == 1000 and T.hold_ms("confirm") == 1000 and T.hold_ms("go") == nil and T.hold_ms("nope") == nil,
	"the holds: 1 s each; no 'go'")
check(T.hint_text("consent") == STR_ENG.st_coop_transition_hint_consent and T.hint_text("cancel") == STR_ENG.st_coop_transition_hint_cancel
	and T.hint_text("confirm") == STR_ENG.st_coop_transition_hint_confirm and T.hint_text("go") == "", "the hint texts")

-- the reminder of a player who is not at the exit
local away = board(M0, { me = me({ in_zone = false, ready = false, dist = 118.4 }), rows = { { peer = 0, mark = "away" }, { peer = 1, mark = "away" }, { peer = 2, mark = "ready", dist = 3 } } })
local rem = T.reminder(away)
check(rem and rem.nick == "Guest" and rem.text == string.format(STR_ENG.st_coop_transition_remind, "Cordon", 118), "the reminder: who waits, where, how far (118.4 m shows 118)")
local two = board(M0, { me = me({ in_zone = false, ready = false, dist = 10 }), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "away" }, { peer = 2, mark = "ready" } } })
rem = T.reminder(two)
check(rem and rem.nick:find("player_a", 1, true) and rem.nick:find("1", 1, true), "two waiting: the first and 'and 1 more'")
local nodist = T.reminder(board(M0, { me = me({ in_zone = false, ready = false, dist = nil }), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "away" } } }))
check(nodist and not nodist.text:find("m$"), "a distance not known: no distance in the line")
check(T.reminder(board(M0, { me = me() })) == nil, "at the exit myself: the board, not the reminder")
check(T.reminder(board(M0, { kind = "guide", me = me({ in_zone = false, ready = false, confirm = true }), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "away" } } })) == nil,
	"a guide trip is a board for everybody, not a reminder")
check(T.reminder(nil) == nil, "no board, no reminder")
check(T.shows_board(board(M0)) == true and T.shows_board(away) == false and T.shows_board(board(M0, { kind = "guide", me = me({ in_zone = false, ready = false, confirm = true }) })) == true
	and T.shows_board(nil) == false, "the board is for the ones at the exit and for a guide trip")
local along = board(M0, { me = me({ in_zone = false, ready = true, consent = true, dist = 240 }), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready", consent = true }, { peer = 2, mark = "away" } } })
check(T.shows_board(along) == true and T.reminder(along) == nil, "one who comes along sees the board, not the reminder")
check(T.shows_board(board(M0, { me = me({ in_zone = false, ready = false, consent = true }) })) == true, "... from the moment he held the key")
local going_away = board(M0, { state = "going", ready = 2, total = 2, me = me({ in_zone = false, ready = false, dist = 30 }), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "down" } } })
check(T.shows_board(going_away) == true and T.reminder(going_away) == nil, "the group goes: everybody sees the board (a downed one too), no reminder")

-- the feed
local function feed(prev, cur, who)
	return T.feed_events(prev, cur, who or 1)
end
local p0 = board(M0, { me = me(), rows = { { peer = 0, mark = "away" }, { peer = 1, mark = "ready" }, { peer = 2, mark = "away" } } })
local p1 = board(M0, { me = me(), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready" }, { peer = 2, mark = "away" } } })
local ev = feed(nil, p1)
check(#ev == 1 and ev[1] == "player_a waits at the exit to Cordon", "the first board: the other one who is ready is announced (not me)")
ev = feed(p0, p1)
check(#ev == 1 and ev[1] == "player_a waits at the exit to Cordon", "a player gets ready: his line")
check(#feed(p1, p1) == 0, "nothing new: nothing said")
local c1 = board(M0, { state = "going", ready = 3, total = 3, me = me(), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready" }, { peer = 2, mark = "ready" } } })
ev = feed(p1, c1)
local joined = table.concat(ev, "|")
check(#ev == 1 and joined:find("Guest waits at the exit", 1, true) ~= nil, "the go: only who got ready in that step is announced (no countdown line)")
check(not joined:find("moving in", 1, true) and not joined:find("cancelled", 1, true), "... nothing about seconds or a cancel")
check(#feed(c1, nil) == 0, "the board gone after the go: nothing (it went, nothing was cancelled)")
check(#feed(p1, nil) == 0 and #feed(p1, p0) == 0, "a player steps back, everybody leaves: no 'cancelled' line either")
ev = feed(p1, board(M0, { me = me(), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready" }, { peer = 2, mark = "ready", consent = true } } }))
check(#ev == 1 and ev[1] == string.format(STR_ENG.st_coop_transition_feed_consent, "Guest", "Cordon"), "one who comes along from afar: his own line")
local g1 = board(M0, { kind = "guide", level = "zaton", me = me({ in_zone = false, ready = false, confirm = true }), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "away" } } })
ev = feed(nil, g1)
check(#ev == 1 and ev[1] == "player_a suggests moving to Zaton (guide)", "a guide trip: who suggests it")
check(#feed(nil, board(M0, { me = me({ host = true, peer = 0 }), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "away" } } }), 0) == 0, "my own readiness is not announced to me")

-- the compass mark
local marks = T.marks(away)
check(#marks == 1 and marks[1].kind == "transition" and near(marks[1].pos.x, 10) and near(marks[1].pos.y, 2) and near(marks[1].pos.z, 30) and marks[1].label == "Guest"
	and marks[1].priority and marks[1].priority > 30 and marks[1].key == "exit" and marks[1].range == 0, "the exit as a compass mark: a transition at its place, labelled with the waiting player, above the allies")
do
	local r2, g2, b2 = M0.A.color(2)
	check(marks[1].color[1] == r2 and marks[1].color[2] == g2 and marks[1].color[3] == b2, "in his colour")
end
check(#T.marks(board(M0, { me = me() })) == 0, "at the exit myself: no mark")
check(#T.marks(board(M0, { kind = "guide", pos = false, me = me({ in_zone = false, ready = false }) })) == 0, "a guide trip has no place: no mark")
check(#T.marks(nil) == 0, "no board: no marks")
check(M0.sources.transition ~= nil and type(M0.sources.transition.fn) == "function", "the source is added to coop_hud_markers at start")
M0.t = away
check(#M0.sources.transition.fn(NOW) == 1, "and gives the mark from the live board")
M0.t = nil
check(#M0.sources.transition.fn(NOW) == 0, "nothing when nobody waits")

-- ================================================================ 3. the board
print("== board")
local M = machine(1)
M.t = nil
run(M, 200)
local w = win(M)
check(w ~= nil and not w.g_board.visible and not w.g_remind.visible, "nobody waits: nothing on screen")
check(M.polls > 5, "the overlay asks the engine every frame (" .. M.polls .. ")")
M.t = board(M, { me = me() })
run(M, 16)
check(w.g_board.visible and (alpha_of(w.bg.e.tcolor) or 0) < 80, "a board appears: it fades in, not at once")
run(M, 300)
local set = texts(M)
check(w.g_board.visible and not w.g_remind.visible, "waiting at the exit: the board is on, the reminder is not")
check(set[STR_ENG.st_coop_transition_head] and set["Cordon"] and set["2 / 3"] and set[STR_ENG.st_coop_transition_waiting], "head, the level's name, 2 / 3 and the status line are on it")
check(set["player_a"] and set["player_b"] and set["Guest"], "all three players are listed")
check(set[STR_ENG.st_coop_transition_row_ready] == 4, "'here' for the two who are ready (a text and its shadow each)")
check(set["118 m"] and not set[STR_ENG.st_coop_transition_hint_cancel], "the missing one with the metres; at the exit no key hint")
check(count_path(M, "coop_transition:bar") == 0 and count_path(M, "coop_transition:hint") == 0, "... no bar, no hint line")
check(count_path(M, "coop_transition:stripe") == 3, "a stripe per player")
local nick_a = find_text(M, "player_a")
check(nick_a and is_rgb(nick_a.color, { M.A.color(0) }) and alpha_of(nick_a.color) == 255, "the host's nick in his colour, bright")
local nick_c = find_text(M, "Guest")
check(nick_c and is_rgb(nick_c.color, { M.A.color(2) }) and alpha_of(nick_c.color) < 255 and alpha_of(nick_c.color) > 120, "the missing one's nick dimmed")
check(count_path(M, "coop_transition:seg") == 3, "a segment per player")
local on, off = 0, 0
for _, e in ipairs(visible(M)) do
	if e.path == "coop_transition:seg" then
		if (alpha_of(e.tcolor) or 0) >= 250 then on = on + 1 elseif (alpha_of(e.tcolor) or 0) > 20 and (alpha_of(e.tcolor) or 0) < 80 then off = off + 1 end
	end
end
check(on == 2 and off == 1, "two white segments, one dim")
check(not find_text(M, "5") and count_path(M, "coop_transition:big") == 0, "no big digit")
-- placement: centred under the compass, in 1024x768 units
do
	local bg
	for _, e in ipairs(visible(M)) do if e.path == "coop_transition:bg" then bg = e end end
	local lay = T.layout()
	local kx = KX()
	check(bg and near(bg.x + bg.w / 2, 512, 1.5), "the placard is centred on the screen (" .. tostring(bg and (bg.x + bg.w / 2)) .. ")")
	check(bg and bg.y >= lay.top - lay.pad_y - 0.5 and bg.y <= lay.top, "its top is under the compass bar (top " .. tostring(lay.top) .. ")")
	local head
	for _, e in ipairs(visible(M)) do if e.path == "coop_transition:head" and e.text == STR_ENG.st_coop_transition_head then head = e end end
	check(head and near(head.x, 512 - lay.width * kx / 2 + 16 * kx, 1.5), "the left edge of the column is width/2 * kx left of the middle (nothing stretches on a wide screen)")
end
-- the level is renamed: the string table decides
local lvl = find_text(M, "Cordon")
check(lvl ~= nil, "the level name is the string table's (\"Cordon\")")

-- the go: the count stays (no digit), the status says everyone is here
M.t = board(M, { state = "going", ready = 3, total = 3, me = me(), rows = c1.rows })
run(M, 300)
set = texts(M)
check(set["3 / 3"] and set[STR_ENG.st_coop_transition_all_here] ~= nil, "the go: 3 / 3 and 'everyone is here'")
check(count_path(M, "coop_transition:big") == 0 and not set["5"] and not set["1"], "no countdown digit")
check(not set[STR_ENG.st_coop_transition_hint_cancel] and not set[STR_ENG.st_coop_transition_hint_consent], "... and no key")
-- loading player with the minute running
M.t = board(M, { ready = 2, total = 3, load_ms = 33000, me = me(), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready" }, { peer = 2, mark = "loading" } } })
run(M, 300)
local _, list = texts(M)
local joined_texts = table.concat(list, "|")
check(joined_texts:find("loading", 1, true) and joined_texts:find("33", 1, true), "a loading player: 'loading', 33 s of his minute")
-- a row more or less
M.t = board(M, { ready = 1, total = 1, me = me(), rows = { { peer = 1, mark = "ready" } } })
run(M, 300)
check(count_path(M, "coop_transition:stripe") == 1, "one player: one row")
M.t = board(M, { me = me(), total = 8, ready = 3, rows = (function()
	local r = {}
	for i = 0, 7 do r[#r + 1] = { peer = i, mark = i < 3 and "ready" or "away", dist = 10 * i } end
	return r
end)() })
run(M, 300)
check(count_path(M, "coop_transition:stripe") == 8 and count_path(M, "coop_transition:seg") == 8, "eight players: eight rows and eight segments")
M.t = board(M, { me = me(), total = 12, ready = 3, rows = (function()
	local r = {}
	for i = 0, 11 do r[#r + 1] = { peer = i, mark = "away" } end
	return r
end)() })
run(M, 300)
check(count_path(M, "coop_transition:stripe") <= 8, "a corrupt board with more rows than the session holds: eight at most, no window made")
local made_before = CREATED
M.t = board(M, { me = me() })
run(M, 600)
check(CREATED == made_before, "a frame never makes a window (the pools are built with the overlay)")

-- ================================================================ 4. the reminder
print("== reminder")
M.t = away
run(M, 400)
set = texts(M)
w = win(M)
check(w.g_remind.visible and not w.g_board.visible, "not at the exit: the reminder, no board")
check(set["Guest"] and set[string.format(STR_ENG.st_coop_transition_remind, "Cordon", 118)], "his nick and the line with the place and the metres")
local rn = find_text(M, "Guest")
check(rn and is_rgb(rn.color, { M.A.color(2) }) and alpha_of(rn.color) == 255, "the nick in his colour")
check(set[STR_ENG.st_coop_transition_hint_consent] ~= nil and count_path(M, "coop_transition:remind_hint") == 2,
	"under it the key: hold to go with the group (a text and its shadow, centred)")
do
	local track
	for _, e in ipairs(visible(M)) do if e.path == "coop_transition:bar" and e.w > 0 then track = e end end
	check(track ~= nil, "... over the bar the hold fills")
end
-- the player comes to the exit: the reminder gives way to the board
M.t = board(M, { me = me() })
run(M, 600)
check(win(M).g_board.visible and not win(M).g_remind.visible, "he reaches the exit: the board")
-- hud hidden (inventory, PDA): nothing on top
M.hud_shown = false
run(M, 400)
check(not win(M).g_board.visible and not win(M).g_remind.visible, "an open inventory / PDA: no overlay on top")
M.hud_shown = true
run(M, 400)
check(win(M).g_board.visible, "and it is back when it closes")

-- ================================================================ somebody on another map (owner 2026-11-02)
print("== on another map")
do
	local Ma = machine(1)
	local Ta = Ma.T
	Ma.maps = { [2] = "Swamps", [0] = "Cordon" }
	local rows = { { peer = 0, mark = "ready", dist = 2 }, { peer = 1, mark = "away", dist = 40 }, { peer = 2, mark = "away", other = true } }
	local list = Ta.row_texts(board(Ma, { rows = rows }))
	check(list[3].text == string.format(STR_ENG.st_coop_transition_row_map, "Swamps") and list[3].tone == "dim" and not list[3].ready,
		"his row says where he is")
	Ma.maps = {}
	check(Ta.row_texts(board(Ma, { rows = rows }))[3].text == "on another map", "a map nobody can name: on another map")
	Ma.maps = { [2] = "Swamps", [0] = "Cordon" }
	local away_me = { peer = 1, host = false, in_zone = false, ready = false, confirm = false }
	local t = board(Ma, { rows = rows, me = away_me })
	check(Ta.hint_kind(t) == "blocked", "no yes from afar while somebody is on another map")
	check(Ta.hold_ms("blocked") == nil, "and there is nothing to hold")
	check(Ta.hint_text("blocked", t) == string.format(STR_ENG.st_coop_transition_hint_blocked, "Guest", "Swamps"), "the window says who and where")
	local trip = board(Ma, { kind = "guide", rows = rows, me = { peer = 1, in_zone = false, ready = false, confirm = true } })
	check(Ta.hint_kind(trip) == "blocked", "the same for a trip")
	local asked = board(Ma, { kind = "guide", rows = rows, me = { peer = 0, host = true, in_zone = false, ready = true } })
	check(Ta.hint_kind(asked) == "cancel", "the one who asked can always take it back")
	local gone = { { peer = 0, mark = "ready" }, { peer = 1, mark = "away" }, { peer = 2, mark = "down", other = true } }
	check(Ta.hint_kind(board(Ma, { rows = gone, me = away_me })) == "consent", "a dead player on another map is no reason")
	Ma.t = t
	run(Ma, 400)
	fire(Ma, "on_key_press", DIK_F)
	run(Ma, 1500)
	check(#Ma.console == 0 and Ma.T.hold_state() == nil, "the key does nothing")
	check(win(Ma).g_remind.visible, "the reminder stays")
	-- the one who is away himself
	local Mz = machine(2)
	Mz.maps = { [0] = "Cordon", [2] = "Swamps" }
	local there = board(Mz, { rows = rows, level = "l13u_warlab", me = { peer = 2, in_zone = false, ready = false, confirm = false } })
	local rem = Mz.T.reminder(there)
	check(rem and rem.text == string.format(STR_ENG.st_coop_transition_remind_map, "Cordon", Mz.T.level_title("l13u_warlab")),
		"who is away himself is told where the group meets")
end

-- ================================================================ 5. a guide trip
print("== guide")
M.t = g1
run(M, 400)
set = texts(M)
check(win(M).g_board.visible and set[STR_ENG.st_coop_transition_head_guide] and set["Zaton"], "a guide trip: the board even for one who is not at an exit; 'Zaton'")
check(set[STR_ENG.st_coop_transition_waiting_guide] and set[STR_ENG.st_coop_transition_hint_confirm], "waiting for the answers; hold to agree")
check(set[STR_ENG.st_coop_transition_row_asked] and set[STR_ENG.st_coop_transition_row_wait], "the host 'asked', I owe an answer")

-- ================================================================ 6. the keys
print("== keys")
-- away from the exit somebody waits at: the key held 1 s = go with the group
local MK = machine(1)
MK.t = away
run(MK, 400)
fire(MK, "on_key_press", DIK_G)
run(MK, 1500)
check(#MK.console == 0, "another key does nothing")
fire(MK, "on_key_press", DIK_F)
local hs = MK.T.hold_state()
check(hs and hs.kind == "consent" and hs.fraction == 0, "the use key held away from the exit starts a hold to go with the group")
run(MK, 500)
hs = MK.T.hold_state()
check(hs and near(hs.fraction, 0.5, 0.08), "half way after 0.5 s of the 1 s")
local bar_fill
for _, e in ipairs(visible(MK)) do if e.path == "coop_transition:bar" and e.w > 0 and (alpha_of(e.tcolor) or 0) > 200 then bar_fill = e end end
check(bar_fill ~= nil, "the bar over the hint is filling")
fire(MK, "on_key_release", DIK_F)
run(MK, 1500)
check(#MK.console == 0 and MK.T.hold_state() == nil, "let go early: nothing happens, the hold is gone")
fire(MK, "on_key_press", DIK_F)
run(MK, 1100)
check(#MK.console == 1 and MK.console[1] == "coop_transition_consent", "held for a second: coop_transition_consent, once")
run(MK, 1500)
check(#MK.console == 1, "still held: it is not repeated")
-- the engine takes it: he comes along (the board now), the same key held again calls it off
MK.t = board(MK, { me = me({ in_zone = false, ready = true, consent = true, dist = 118 }),
	rows = { { peer = 0, mark = "away" }, { peer = 1, mark = "ready", consent = true }, { peer = 2, mark = "ready", dist = 3 } } })
run(MK, 400)
check(#MK.console == 1 and MK.T.hold_state() == nil, "the hint changed under the held key: nothing more, the hold is gone")
check(win(MK).g_board.visible and texts(MK)[STR_ENG.st_coop_transition_hint_cancel] ~= nil, "coming along: the board, 'hold to cancel'")
fire(MK, "on_key_release", DIK_F)
fire(MK, "on_key_press", DIK_F)
run(MK, 1100)
check(#MK.console == 2 and MK.console[2] == "coop_transition_cancel", "held again: coop_transition_cancel")
fire(MK, "on_key_release", DIK_F)
-- at the exit: nothing to hold, the key is the game's own (the host's too: no "go now")
for _, peer in ipairs({ 1, 0 }) do
	local MX = machine(peer)
	MX.t = board(MX, { me = me({ host = peer == 0, peer = peer }) })
	run(MX, 400)
	fire(MX, "on_key_press", DIK_F)
	run(MX, 2000)
	check(#MX.console == 0 and MX.T.hold_state() == nil, (peer == 0 and "the host" or "a player") .. " at the exit: the use key is left alone")
end
-- a guide trip to agree to
local MG = machine(1)
MG.t = g1
run(MG, 400)
fire(MG, "on_key_press", DIK_F)
run(MG, 1100)
check(#MG.console == 1 and MG.console[1] == "coop_transition_confirm", "agreeing to a guide trip: coop_transition_confirm")
fire(MG, "on_key_release", DIK_F)
-- nobody waits anywhere I could join: the key is the game's own
local MN = machine(1)
MN.t = board(MN, { me = me({ in_zone = false, ready = false }), rows = { { peer = 0, mark = "away" }, { peer = 1, mark = "away" } } })
run(MN, 400)
fire(MN, "on_key_press", DIK_F)
run(MN, 2000)
check(#MN.console == 0 and MN.T.hold_state() == nil, "nobody else at the exit: the use key is left alone")

-- live 2026-10-24 (build 15, G.A.M.M.A.): "the key is not held, it is pressed once - I cannot hold it to go with my mate".
-- G.A.M.M.A. passes every key through on_before_key_press first (level_input.script), and any mod may take it there
-- (flags.ret_value = false): then on_key_press never comes. The key's own hold events (on_key_hold, every frame while it
-- is down) start the hold as well and keep it; when they stop (its release went elsewhere) the hold is over.
print("== keys: G.A.M.M.A. input")
local function run_holding(M, ms)
	local t_end = NOW + (ms or 0)
	repeat
		fire(M, "on_key_hold", DIK_F)
		fire(M, "actor_on_update")
		for w in pairs(M.hud) do w:Update() end
		NOW = NOW + 16
	until NOW >= t_end
end
local MH = machine(1)
MH.t = away
run(MH, 400)
run_holding(MH, 1100)
check(#MH.console == 1 and MH.console[1] == "coop_transition_consent",
	"the press taken by another mod: the key's hold events alone go with the group after a second")
local started = false
for _, line in ipairs(MH.log) do if line:find("use key held", 1, true) then started = true end end
check(started, "... and the log says the hold started")
fire(MH, "on_key_release", DIK_F)
-- the hold events stop without a release (it went to another script): the hold ends, nothing goes out
local MS = machine(1)
MS.t = away
run(MS, 400)
run_holding(MS, 500)
run(MS, 1500)
check(#MS.console == 0 and MS.T.hold_state() == nil, "the key's events stop half way: the hold is over, nothing goes out")
-- a frame without the HUD (a mod's window flashing up under the key) does not drop the hold
local MV = machine(1)
MV.t = away
run(MV, 400)
fire(MV, "on_key_press", DIK_F)
run_holding(MV, 300)
MV.hud_shown = false
run_holding(MV, 50)
MV.hud_shown = true
run_holding(MV, 800)
check(#MV.console == 1 and MV.console[1] == "coop_transition_consent", "the HUD hidden for a moment under the held key: it still goes")
fire(MV, "on_key_release", DIK_F)
-- the press alone (no hold events at all, as before): released after 0.3 s - the log says why nothing went out
local ML = machine(1)
ML.t = away
run(ML, 400)
fire(ML, "on_key_press", DIK_F)
run(ML, 300)
fire(ML, "on_key_release", DIK_F)
local why = false
for _, line in ipairs(ML.log) do if line:find("let go", 1, true) then why = true end end
check(#ML.console == 0 and why, "let go early: nothing goes out, the log says the key was let go")
-- the board goes while the key is held
local MZ = machine(1)
MZ.t = away
run(MZ, 400)
fire(MZ, "on_key_press", DIK_F)
run(MZ, 300)
MZ.t = nil
run(MZ, 2000)
check(#MZ.console == 0 and MZ.T.hold_state() == nil, "the board went away while the key was held: no command")
-- an inventory open: the key belongs to it
local MI = machine(1)
MI.t = away
run(MI, 400)
MI.hud_shown = false
fire(MI, "on_key_press", DIK_F)
run(MI, 1500)
check(#MI.console == 0, "an open inventory / PDA: the key is not taken")

-- ================================================================ 6b. the go: the screen darkens (owner 2026-10-24)
print("== the go")
for _, peer in ipairs({ 1, 0 }) do
	local MD = machine(peer)
	MD.t = board(MD, { me = me({ host = peer == 0, peer = peer }) })
	run(MD, 2000)
	check(#MD.pp == 0, (peer == 0 and "the host player" or "a player") .. " waiting at the exit: no darkening")
	MD.t = board(MD, { state = "going", ready = 3, total = 3, me = me({ host = peer == 0, peer = peer }), rows = c1.rows })
	run(MD, 1000)
	check(#MD.pp == 1 and MD.pp[1].file == "sleep_fade.ppe" and MD.pp[1].id == 1313 and MD.pp[1].cyclic == false,
		"the group goes: " .. (peer == 0 and "the host player's" or "his") .. " screen darkens once (sleep_fade.ppe, the stock id 1313)")
	MD.hud_shown = false
	MD.t = nil
	run(MD, 200)
	MD.t = board(MD, { state = "going", ready = 3, total = 3, me = me({ host = peer == 0, peer = peer }), rows = c1.rows })
	run(MD, 300)
	check(#MD.pp == 2, "another go (after the board was gone): again, inventory open or not")
end
do
	local MW = machine(1)
	MW.t = away
	run(MW, 3000)
	check(#MW.pp == 0, "a player away from the exit while the board waits: no darkening")
	MW.t = board(MW, { state = "going", ready = 2, total = 2, me = me({ in_zone = false, ready = false, dist = 30 }), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "down" } } })
	run(MW, 300)
	check(#MW.pp == 1 and win(MW).g_board.visible, "a downed one goes with the group: his screen darkens too, the board says so")
end

-- ================================================================ 6a. a yes from afar has a fare
-- Owner 2026-11-16: "when somebody goes to another map and the vote starts, the others who are far are offered to pay, by the
-- logic of the fast travel mod, to go with him; so that nobody abuses the transitions". 118 m without that mod: 1.7 RU a metre,
-- rounded to 100 = 200 RU.
print("== the fare of a yes from afar")
-- Exercise the engine view and real hold callbacks, including a withdrawal crossing the verdict. The yes gives the engine its
-- price for its attempt once; this machine never moves money, and tells the player the price once, at the go of the attempt the
-- decider accepted his yes for.
local function told_tips(p, part)
	local n = 0
	for _, text in ipairs(p.tips) do if tostring(text):find(part, 1, true) then n = n + 1 end end
	return n
end
for _, case in ipairs({"retry", "slow", "explicit", "gap", "locked", "race", "early", "hold", "requote"}) do
	local p = machine(1, { fare = true, money = 5000 })
	local function show(id, ready, state, ms)
		p.t = board(p, { kind = "guide", state = state, ready = ready and 2 or 1, total = 2,
			me = me({ peer = 1, in_zone = false, ready = ready, confirm = not ready }),
			rows = { {peer = 0, mark = "ready", dist = 0}, {peer = 1, mark = ready and "ready" or "away", dist = 1000} } })
		p.t.attempt, p.ended = id, false
		p.t.me.metres, p.t.me.quote, p.t.me.free = 1000, id+1, false
		p.t.me.paid = state=="going" and (case=="locked" or case=="race" or case=="gap") and 1700 or 0
		run(p, ms or 300)
	end
	local function hold()
		fire(p, "on_key_press", DIK_F)
		run(p, 1100)
		fire(p, "on_key_release", DIK_F)
	end
	show(15, false, "waiting")
	if case == "requote" then
		fire(p, "on_key_press", DIK_F)
		run(p, 450)
		p.t.me.quote = 99
		run(p, 650)
		fire(p, "on_key_release", DIK_F)
		check(#p.console == 0 and #p.told == 0, "holding across quotes must not authorize the new price")
	elseif case == "hold" then
		fire(p, "on_key_press", DIK_F)
		run(p, 450)
		show(16, false, "waiting", 650)
		fire(p, "on_key_release", DIK_F)
		check(#p.console == 0 and #p.told == 0, "holding across attempts must not authorize the next trip")
	else
		hold()
		check(p.console[1] == "coop_transition_confirm", "guest authorized first attempt " .. case)
		check(#p.told == 1 and p.told[1].attempt == 15 and p.told[1].fare == 1700,
			"the yes gave the engine its price for its own attempt " .. case)
		show(15, true, "waiting")
		local id, accepted = 15, false
		if case == "locked" or case == "race" or case == "early" then
			if case == "locked" then show(15, true, "decided") end
			hold()
			check(#p.console == (case == "locked" and 1 or 2), "cancel only before the decision " .. case)
			accepted = case ~= "early"
			if not accepted then show(15, false, "waiting") end
			show(15, accepted, "decided")
		else
			p.t, p.ended = nil, case == "explicit"
			run(p, 300)
			if case == "retry" or case == "slow" then id = 16 end
			accepted = case == "gap"
			show(id, true, "waiting", case == "slow" and 8000 or 300)
		end
		show(id, case ~= "early", "going", 1000)
		check(#p.paid == 0 and p.money == 5000 and #p.told == 1 and #p.pp == 1,
			"the player's machine moves no money and tells the engine no other price " .. case)
		check(told_tips(p, "1700") == (accepted and 1 or 0), "the price is told once, only for the accepted attempt " .. case)
	end
end
for _, peer in ipairs({0, 1}) do
	local p = machine(peer)
	p.t = board(p, {kind = "guide", state = "decided", me = me({peer = peer, ready = true, in_zone = false})})
	run(p, 300)
	fire(p, "on_key_press", DIK_F)
	run(p, 1200)
	fire(p, "on_key_release", DIK_F)
	check(not p.T.hint_kind(p.t) and #p.console == 0 and #p.pp == 0, "decision closes input before fade for peer " .. peer)
end
-- The native board prepares the inventories, then returns to idle on timeout.
-- The next attempt needs a new consent. Only its committed Going has side effects.
do
	local host, guest = machine(0), machine(1, { fare = true, money = 5000 })
	local callbacks = 0
	host.env.SendScriptCallback = function(name)
		if name == "on_before_level_changing" then callbacks = callbacks + 1 end
	end
	local function show(state, agreed, ms, attempt)
		for _, player in ipairs({ host, guest }) do
			local mine = player == host or agreed
			player.t = state and board(player, { state = state, kind = "guide", ready = agreed and 2 or 1, total = 2,
				me = me({ peer = player.peer, host = player == host, in_zone = false, ready = mine, confirm = not mine }),
				rows = { { peer = 0, mark = "ready", dist = 0 }, { peer = 1, mark = agreed and "ready" or "away", dist = 1000 } } })
			if player.t then
				player.t.attempt = attempt
				player.t.me.metres, player.t.me.quote, player.t.me.free = 1000, attempt, player == host
				player.t.me.paid = state=="going" and player==guest and 1700 or 0
			end
			run(player, ms)
		end
	end
	for attempt = 1, 2 do
		show("waiting", false, 300, attempt)
		check(guest.env.coop_transition_fare.agree(guest.t), "the guest consents to this guide trip")
		check(#guest.told == attempt and guest.told[attempt].attempt == attempt and guest.told[attempt].fare == 1700,
			"each attempt's yes gives the engine its own price")
		show("waiting", true, 10000, attempt)
		if attempt == 1 then show(nil, false, 300) end
		check(#guest.paid == 0 and callbacks == 0 and #host.pp + #guest.pp == 0 and #guest.tips == 0,
			"waiting or timing out never charges, changes the world, fades or tells a price")
	end
	show("going", true, 1000, 2)
	check(#guest.paid == 0 and callbacks == 1 and #host.pp == 1 and #guest.pp == 1 and told_tips(guest, "1700") == 1,
		"only the committed retry runs the guide callback and each fade once and tells its price once")
end
do
	away.attempt, away.me.quote, away.me.metres, away.me.free = 40, 100, 118.4, false
	local MF = machine(1, { fare = true, money = 5000 })
	MF.t = away
	run(MF, 400)
	local hint_seen
	for text in pairs(texts(MF)) do if text:find("200", 1, true) and text:find("go with the group", 1, true) then hint_seen = text end end
	check(hint_seen ~= nil, "away from the exit: the hint of the key names the price (" .. tostring(hint_seen) .. ")")
	fire(MF, "on_key_press", DIK_F)
	run(MF, 1100)
	check(#MF.console == 1 and MF.console[1] == "coop_transition_consent", "he has the money: the key sends coop_transition_consent")
	check(#MF.told == 1 and MF.told[1].fare == 200, "the engine holds the price of his yes, 200 RU, before the command goes")
	check(#MF.paid == 0, "nothing is taken while the group waits")
	fire(MF, "on_key_release", DIK_F)
	local coming = { me = me({ in_zone = false, ready = true, consent = true, dist = 118 }),
		rows = { { peer = 0, mark = "away" }, { peer = 1, mark = "ready", consent = true }, { peer = 2, mark = "ready", dist = 3 } } }
	MF.t = board(MF, coming)
	run(MF, 3000)
	check(#MF.paid == 0 and #MF.tips == 0, "he comes along and the group still waits for the third: still nothing")
	coming.state, coming.rows[1].mark = "going", "ready"
	coming.me.paid = 200
	MF.t = board(MF, coming)
	run(MF, 1000)
	check(#MF.paid == 0 and told_tips(MF, "200") == 1, "the group goes: he is told it cost 200 RU, once; the decider took it")
	check(#MF.pp == 1, "and the screen darkens as before")
end
do
	-- Without the quote the command must not go.
	local MX = machine(1, { fare = true, money = 5000 })
	MX.env.coop.transition_fare = function() error("the engine is gone") end
	MX.t = away
	run(MX, 400)
	fire(MX, "on_key_press", DIK_F)
	run(MX, 1100)
	fire(MX, "on_key_release", DIK_F)
	check(#MX.console == 0, "the engine refused the quote")
end
do
	local MP = machine(1, { fare = true, money = 50 })
	MP.t = away
	run(MP, 400)
	local poor
	for text in pairs(texts(MP)) do if text:find("200", 1, true) and text:find("50", 1, true) then poor = text end end
	check(poor ~= nil and not poor:find("hold", 1, true), "not enough money: the hint says what it takes and what he has (" .. tostring(poor) .. ")")
	fire(MP, "on_key_press", DIK_F)
	run(MP, 1100)
	check(#MP.console == 0, "the key held to the end sends nothing")
	check(#MP.tips == 1, "and he is told why, once")
	run(MP, 1500)
	check(#MP.console == 0 and #MP.tips == 1, "still held: nothing more")
	fire(MP, "on_key_release", DIK_F)
end
do
	-- he agreed and took it back
	local MC = machine(1, { fare = true })
	MC.t = away
	run(MC, 400)
	fire(MC, "on_key_press", DIK_F)
	run(MC, 1100)
	fire(MC, "on_key_release", DIK_F)
	local coming = { me = me({ in_zone = false, ready = true, consent = true, dist = 118 }),
		rows = { { peer = 0, mark = "away" }, { peer = 1, mark = "ready", consent = true }, { peer = 2, mark = "ready", dist = 3 } } }
	MC.t = board(MC, coming)
	run(MC, 400)
	fire(MC, "on_key_press", DIK_F)
	run(MC, 1100)
	fire(MC, "on_key_release", DIK_F)
	check(MC.console[2] == "coop_transition_cancel", "(he cancels)")
	MC.t = board(MC, { state = "going", ready = 2, total = 2, me = me({ in_zone = false, ready = false, dist = 118 }),
		rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "down" }, { peer = 2, mark = "ready" } } })
	run(MC, 600)
	check(#MC.paid == 0 and #MC.tips == 0, "a yes taken back costs nothing, whatever happens next")
end
do
	-- the world's rule off: everything as before
	local MO = machine(1, { fare = true, rules = { transition_fare = false } })
	MO.t = away
	MO.t.me.free = true
	run(MO, 400)
	check(texts(MO)[STR_ENG.st_coop_transition_hint_consent] ~= nil, "the rule off: the hint as it was")
	fire(MO, "on_key_press", DIK_F)
	run(MO, 1100)
	fire(MO, "on_key_release", DIK_F)
	MO.t = board(MO, { state = "going", ready = 3, total = 3, me = me({ in_zone = false, ready = true, consent = true, dist = 118 }),
		rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready", consent = true }, { peer = 2, mark = "ready" } } })
	run(MO, 600)
	check(#MO.console == 1 and #MO.paid == 0 and #MO.tips == 0 and (#MO.told == 0 or MO.told[1].fare == 0),
		"the key goes and the go is free")
end

-- ================================================================ 7. the feed, live
print("== feed")
local MF = machine(1)
MF.t = board(MF, { me = me(), rows = { { peer = 0, mark = "away" }, { peer = 1, mark = "ready" }, { peer = 2, mark = "away" } } })
run(MF, 200)
check(#MF.feed == 0, "I arrive alone: nothing to say")
MF.t = board(MF, { me = me(), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready" }, { peer = 2, mark = "away" } } })
run(MF, 200)
check(#MF.feed == 1 and MF.feed[1] == "player_a waits at the exit to Cordon", "a player arrives: one line in the feed")
run(MF, 2000)
check(#MF.feed == 1, "and only one")
MF.t = board(MF, { me = me(), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready" }, { peer = 2, mark = "away" } } })
run(MF, 200)
check(#MF.feed == 1, "a player steps back: no 'cancelled' line (nothing was counting)")
local n = #MF.feed
-- a player who flaps does not fill the feed
for i = 1, 6 do
	MF.t = board(MF, { me = me(), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready" }, { peer = 2, mark = (i % 2 == 0) and "ready" or "away" } } })
	run(MF, 400)
end
local flap_lines = 0
for i = n + 1, #MF.feed do if MF.feed[i]:find("Guest waits", 1, true) then flap_lines = flap_lines + 1 end end
check(flap_lines <= 1, "a player who steps in and out is announced once in ten seconds, not each time (" .. flap_lines .. ")")

-- ================================================================ 8. outside a session, errors, rus
print("== robustness")
local MO = machine(0, { active = false })
MO.t = board(MO)
run(MO, 400)
check(win(MO) == nil and next(MO.hud) == nil, "no session: no overlay")
local MX = machine(0, { coop = false })
run(MX, 200)
check(win(MX) == nil and MX.sources.transition == nil, "an exe without co-op: nothing runs")
local ME = machine(1)
ME.t = board(ME, { me = me() })
run(ME, 300)
ME.fail = true
run(ME, 400)
check(win(ME) ~= nil and not win(ME).g_board.visible, "the engine call fails: the board goes, nothing raises")
ME.fail = false
run(ME, 400)
check(win(ME).g_board.visible, "and it is back when the call works again")
ME.break_device = true
local ok_dev = pcall(run, ME, 600)
check(ok_dev, "a broken device() does not take the frame down")
ME.break_device = false
local MR = machine(1, { rus = true })
MR.t = board(MR, { me = me() })
run(MR, 400)
local rset = texts(MR)
check(rset[STR_RUS.st_coop_transition_head] and rset[STR_RUS.st_coop_transition_waiting] and rset["RUS_CORDON"], "the russian strings and the russian level name")
MR.t = away
run(MR, 400)
rset = texts(MR)
check(rset[STR_RUS.st_coop_transition_hint_consent] ~= nil, "... and the key hint of one who is away (go with the group)")
MR.T.print_status()
check(#MR.log > 0 and MR.log[#MR.log]:find("transition: overlay", 1, true) ~= nil, "print_status says what the overlay did")
-- the session ends: the overlay goes
M.active = false
run(M, 400)
check(win(M) == nil and next(M.hud) == nil, "the session ends: the overlay is taken off the HUD")
M.active = true
M.t = board(M, { me = me() })
run(M, 400)
check(win(M) ~= nil, "a new session: the overlay is back")
fire(M, "actor_on_net_destroy")
check(win(M) == nil, "a level change (actor_on_net_destroy): the overlay is taken off")

-- ================================================================ 8b. geometry for a visual check against the mockup
-- temp/lua/hud_transition_<name>.txt, read by temp/transition_wait/render_dump.py: every visible static / text window under the
-- overlay's root, in 1024x768 units, tab separated (path, x, y, w, h, texture colour, text colour, texture, text).
local function dump(name, MM)
	local fh = io.open(SCRATCH .. "hud_transition_" .. name .. ".txt", "wb")
	if not fh then return end
	local TAB, NL = string.char(9), string.char(10)
	fh:write(("screen" .. TAB .. "%d" .. TAB .. "%d" .. NL):format(DEV.width, DEV.height))
	for _, e in ipairs(visible(MM)) do
		local text = (e.text or ""):gsub("%c", " ")
		fh:write(table.concat({ e.path, ("%.3f"):format(e.x), ("%.3f"):format(e.y), ("%.3f"):format(e.w), ("%.3f"):format(e.h),
			tostring(e.tcolor or ""), tostring(e.color or ""), e.texture or "", text }, TAB) .. NL)
	end
	fh:close()
end
do
	local MV = machine(1)
	MV.t = board(MV, { me = me(), ready = 2, total = 3 })
	run(MV, 500)
	dump("board", MV)
	MV.t = board(MV, { state = "going", ready = 3, total = 3, me = me(), rows = c1.rows })
	run(MV, 500)
	dump("going", MV)
	MV.t = board(MV, { ready = 2, total = 3, load_ms = 42000, me = me(), rows = { { peer = 0, mark = "ready" }, { peer = 1, mark = "ready" }, { peer = 2, mark = "loading" } } })
	run(MV, 500)
	dump("loading", MV)
	MV.t = away
	run(MV, 500)
	dump("reminder", MV)
	MV.t = g1
	run(MV, 500)
	dump("guide", MV)
end

-- ================================================================ 9. cost
print("== cost")
local MP = machine(1)
MP.t = board(MP, { me = me() })
run(MP, 400)
local t0 = os.clock()
local frames = 400
for i = 1, frames do
	MP.t = board(MP, { state = (i % 300 < 100) and "going" or "waiting", me = me(),
		rows = { { peer = 0, mark = "ready", dist = 2 }, { peer = 1, mark = "ready", dist = i % 9 }, { peer = 2, mark = "away", dist = 100 + i % 50 } } })
	fire(MP, "actor_on_update")
	for w2 in pairs(MP.hud) do w2:Update() end
	NOW = NOW + 16
end
local per_frame = (os.clock() - t0) * 1000 / frames
print(("  info %.3f ms per frame in the stubs"):format(per_frame))
check(per_frame < 0.5, "the Lua side of a frame is well under half a millisecond in the stubs (" .. string.format("%.3f", per_frame) .. " ms)")

-- ================================================================
local unk = {}
for k in pairs(UNKNOWN or {}) do unk[#unk + 1] = tostring(k) end
table.sort(unk)
-- coop_transition_fare: a machine without that script (the HUD asks for it and goes on without); getFS: coop_util.module
-- looks for the script's file first
local allowed = { profile_timer = true, system_ini = true, coop_core_player = true, coop_hud_ping = true, coop_transition_fare = true,
	getFS = true }
local bad = {}
for _, k in ipairs(unk) do if not allowed[k] then bad[#bad + 1] = k end end
check(#bad == 0, "no reads of undefined globals (" .. table.concat(bad, ", ") .. ")")
print(("== %d passed, %d failed"):format(PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
