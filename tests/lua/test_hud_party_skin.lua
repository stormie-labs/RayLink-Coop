-- The team panel's place and look are the build's declaration ([coop_hud_layout] team_corner, team_skin).
--   The common default (a plain Anomaly install): team_corner = column, team_skin = companion. A player's row IS the stock
--   companion slot of Anomaly (ui_hud.xml companion_list:slot, axr_companions.script UICompanionList) built of the stock
--   slot's own parts at the stock sizes in screen px, plus his nick, standing in the stock companion column: the players
--   from the top slot down, the stock NPC companions from the bottom up, more players in columns further left.
--   The G.A.M.M.A. layer (gamedata_gamma/configs/mod_system_coop_hud_gamma.ltx) keeps the "Visor" rows at the top left.
-- The real scripts coop_util, coop_hud_kit, coop_mode, coop_hud_layout, coop_allies, coop_allies_map and coop_core_hud over
-- the real ltx and xml files, a stub of the game UI that records every window the panel makes. Rects are units of 1024x768.
-- The stock rects are read from the unpacked configs of Anomaly 1.5.2 (configs\ui): ui_hud.xml companion_list (x 949,
-- y 47, slots 90 x 67 screen px, 10 units apart from the bottom up), maingame.xml icons_scroll_view (900, 350, 55 x 270),
-- ui_custom_msgs.xml hud_timer_text (852, 80, 157 x 67) and shooting_get_ready (212..812 x 300..368), messages_window.xml
-- sp_log_list (15, 365, 800 x 270), zone_map_16.xml the minimap (centre 0.122 of the height, background 0.262 of it).
-- PARTY_HEAD=<dir> runs only the Visor dump over the scripts of <dir>\scripts and the ltx <dir>\mod_system_coop.ltx (an older
-- copy, to compare); PARTY_DUMP=<file> writes the Visor dump there.
-- Run: tools\test_lua.cmd hud_party_skin
local HEAD = os.getenv("PARTY_HEAD")
local modes = dofile("tests/lua/support/modes.lua")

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

local function section(name, fn)
	print("== " .. name)
	local ok, err = pcall(fn)
	if not ok then
		FAILS = FAILS + 1
		print("  FAIL section '" .. name .. "' crashed: " .. tostring(err))
	end
end

local function near(a, b, eps) return type(a) == "number" and type(b) == "number" and math.abs(a - b) <= (eps or 1e-6) end

local function readfile(p)
	local fh = io.open(p, "rb")
	if not fh then return nil end
	local s = fh:read("*a")
	fh:close()
	return (s:gsub("\r\n", "\n"))
end

-- a DLTX-like reader: [section] defines, ![section] overrides the keys of an existing one, later files win
local function ltx(paths)
	local data = {}
	for _, path in ipairs(paths) do
		local text = readfile(path)
		check(text ~= nil, "read " .. path)
		local sec
		for line in (text or ""):gmatch("[^\r\n]+") do
			line = line:gsub(";.*$", "")
			local bang, s = line:match("^%s*(!?)%[([%w_]+)%]")
			if s then
				sec = s
				if bang == "!" then check(data[s] ~= nil, path .. " overrides an existing [" .. s .. "]") end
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
local COMMON = "gamedata/configs/mod_system_coop.ltx"
local GAMMA = "gamedata_gamma/configs/mod_system_coop_hud_gamma.ltx"
local SCRIPT_DIR = HEAD and (HEAD .. "/scripts/") or "gamedata/scripts/"

-- ---------------------------------------------------------------- engine stand-ins
local NOW = 100000
local DEV = { width = 1920, height = 1080 }
local function metrics_of(W, H) return { W = W, H = H, kx = 1024 * H / (768 * W), px = 1024 / W, py = 768 / H } end
local ASPECTS = { { "4:3", 1440, 1080 }, { "16:9", 1920, 1080 }, { "21:9", 2560, 1080 } }

local VecMT = {}
VecMT.__index = VecMT
local function vec(x, y, z) return setmetatable({ x = x or 0, y = y or 0, z = z or 0 }, VecMT) end
function VecMT:set(x, y, z)
	if type(x) == "table" then x, y, z = x.x, x.y, x.z end
	self.x, self.y, self.z = x, y, z
	return self
end
function VecMT:distance_to(o)
	local dx, dy, dz = self.x - o.x, self.y - o.y, self.z - o.z
	return math.sqrt(dx * dx + dy * dy + dz * dz)
end

local function window(M, path)
	local w = { path = path, visible = true, text = "", x = 0, y = 0, w = 0, h = 0, heading = 0 }
	function w:SetText(t) self.text = tostring(t) end
	function w:GetText() return self.text end
	function w:SetTextColor(c) self.color = c end
	function w:GetWidth() return self.w end
	function w:GetHeight() return self.h end
	function w:SetWndPos(v) self.x, self.y = v.x, v.y end
	function w:SetWndSize(v) self.w, self.h = v.x, v.y end
	function w:Show(b) self.visible = b end
	function w:IsShown() return self.visible end
	function w:InitTexture(t) self.texture = t end
	function w:SetStretchTexture() end
	function w:SetTextureColor(c) self.tcolor = c end
	function w:SetEllipsis(on) self.ellipsis = on end
	function w:AdjustWidthToText() self.w = #self.text * 7 * 1024 / DEV.width end
	function w:EnableHeading() end
	function w:SetHeading(r) self.heading = r end
	function w:SetProgressPos(p) self.progress = p end
	function w:SetFont(f) self.font = f end
	M.made[#M.made + 1] = w
	return w
end

local function xml_stub(M)
	local x = {}
	function x:ParseFile(f) self.file = f end
	function x:InitStatic(path) return window(M, path) end
	x.InitTextWnd = x.InitStatic
	x.InitProgressBar = x.InitStatic
	function x:NodeExist() return false end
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

local SCRIPTS = { "coop_util", "coop_hud_kit", "coop_hud_hold", "coop_mode", "coop_hud_layout", "coop_allies", "coop_allies_map",
	"coop_core_hud" }

-- A player's process. opts.ini: the system ini; opts.self: own peer; opts.others: { { peer, nick, dist | nil (no character
-- here), life (engine survival word), bleed_ms, respawn_ms, status = { h, s, i } | nil, stale = true, away = true } };
-- opts.seats: the session's seats; opts.npc: the stock companion list (alife ids) and opts.se: id -> { stalker, alive }.
local function machine(opts)
	local M = { made = {}, hud = {}, objects = {}, players = {}, handlers = {}, payloads = {} }
	local env = setmetatable({}, { __index = _G })
	env._G = env
	M.env = env
	env.printf = function() end
	env.time_global = function() return NOW end
	env.GetARGB = function(a, r, g, b) return a * 16777216 + r * 65536 + g * 256 + b end
	env.vector2 = function() return { set = function(self, x, y) self.x, self.y = x, y return self end } end
	env.vector = function() return vec() end
	env.CScriptXmlInit = function() return xml_stub(M) end
	env.device = function() return { width = DEV.width, height = DEV.height, cam_pos = vec(0, 1.7, 0), cam_dir = vec(0, 0, 1) } end
	env.class = class_stub
	env.super = function() end
	env.CUIScriptWnd = CUIScriptWnd
	env.get_hud = function()
		return { AddDialogToRender = function(_, w) M.hud[w] = true end, RemoveDialogToRender = function(_, w) M.hud[w] = nil end }
	end
	env.main_hud_shown = function() return true end
	env.GetFontSmall = function() return "font_small" end
	env.ini_sys = opts.ini
	env.RegisterScriptCallback = function() end
	env.UnregisterScriptCallback = function() end
	env.AddScriptCallback = function() end
	env.CreateTimeEvent = function() end
	env.game = { translate_string = function(id) return id end }
	local ObjMT = {}
	ObjMT.__index = ObjMT
	function ObjMT:position() return vec(self._p.x, self._p.y, self._p.z) end
	function ObjMT:character_icon() return "ui_npc_icon" end
	function ObjMT:id() return self._id end
	M.actor = setmetatable({ _id = 0, _p = vec(0, 0, 0), health = 1 }, ObjMT)
	env.db = { actor = M.actor, storage = {} }
	env.level = {
		present = function() return true end,
		object_by_id = function(id) return M.objects[id] end,
		map_has_object_spot = function() return 0 end,
		map_add_object_spot = function() end,
		map_change_spot_hint = function() end,
		map_remove_object_spot = function() end,
	}
	local by_avatar = {}
	local api = {
		is_active = function() return true end,
		is_player = function() return true end,
		is_live = function() return true end,
		self_id = function() return opts.self end,
		players = function() return M.players end,
		spot_is_local = function(t) return t:sub(1, 5) == "coop_" end,
		life_of = function(id) local o = by_avatar[id] return o and o.life or nil end,
		bleed_left = function(id) local o = by_avatar[id] return o and o.bleed_ms or nil end,
		respawn_left = function(id) local o = by_avatar[id] return o and o.respawn_ms or nil end,
		send_event = function() return true end,
		session_info = function() return { max_players = opts.seats or 8, players = M.players } end,
	}
	env.coop = api
	M.players[#M.players + 1] = { id = opts.self, nick = "me", avatar_id = 0, is_self = true }
	for _, o in ipairs(opts.others or {}) do
		local id = 500 + o.peer
		by_avatar[id] = o
		M.players[#M.players + 1] = { id = o.peer, nick = o.nick or ("p" .. o.peer), avatar_id = id, is_self = false }
		if o.dist then M.objects[id] = setmetatable({ _id = id, _p = vec(0, 0, o.dist) }, ObjMT) end
	end
	table.sort(M.players, function(a, b) return a.id < b.id end)
	env.coop_main = {
		add_event_handler = function(ev, f) M.handlers[ev] = f return true end,
		encode = function() return "" end,
		decode = function(p) return M.payloads[p] or {} end,
	}
	-- the stock companion list (axr_companions) and the ALife records it names
	if opts.npc then
		env.axr_companions = { list_actor_squad_by_id = function() return opts.npc end }
	end
	if opts.axr then env.axr_companions = opts.axr end
	local se = opts.se or {}
	env.alife_object = function(id)
		local s = se[id]
		if not s then return nil end
		return { clsid = function() return s.stalker and 1 or 2 end, alive = function() return s.alive end }
	end
	env.IsStalker = function(_, cls) return cls == 1 end
	for _, name in ipairs(SCRIPTS) do
		local src = assert(readfile(SCRIPT_DIR .. name .. ".script") or readfile("gamedata/scripts/" .. name .. ".script"),
			"no " .. name .. ".script")
		local mod = setmetatable({}, { __index = env })
		env[name] = mod
		local f = assert(loadstring(src, "@" .. name .. ".script"))
		setfenv(f, mod)
		f()
	end
	local away = {}
	for _, o in ipairs(opts.others or {}) do away[o.peer] = o.away end
	modes.install(env.coop_mode, opts.mode or "hostplay", {
		where = function(peer) return away[peer] and "away" or "here" end,
		hook = function(name)
			if name == "levels.elsewhere_text" then
				return function(peer) return away[peer] and (opts.elsewhere_text or "Cordon") or nil end
			end
			if name == "levels.module" and not opts.no_levels_module then
				return function()
					return { map_of = function(peer) return away[peer] and (opts.map_name or "Cordon") or nil end }
				end
			end
			return nil
		end,
	})
	env.coop_core_hud.on_game_start()
	-- the statuses: the stale ones 20 s ago, the others now
	local h = M.handlers["core.status"]
	local function send(o, at)
		NOW = at
		local key = "p" .. o.peer
		M.payloads[key] = { h = o.status.h, s = o.status.s, f = "", i = o.status.i }
		h(key, o.peer)
	end
	local t0 = NOW
	for _, o in ipairs(opts.others or {}) do if o.status and o.stale then send(o, t0) end end
	for _, o in ipairs(opts.others or {}) do if o.status and not o.stale then send(o, t0 + 20000) end end
	NOW = t0 + 20000
	return M
end

local function panel(M)
	local P = M.env.coop_core_hud.UICoopParty()
	P:Refresh(NOW)
	local shown = {}
	for _, r in ipairs(P.rows) do if r.base.e.visible then shown[#shown + 1] = r end end
	return P, shown
end

-- the seven other players of a co-op session, one per state
local LONG = "Strelok_the_Marked_One"
local function seven()
	return {
		{ peer = 0, nick = "host", dist = 29, status = { h = 0.6, s = "alive", i = "ui_icon_p0" } },
		{ peer = 1, dist = 12, life = "wounded", bleed_ms = 42000, status = { h = 0.01, s = "down", i = "ui_icon_p1" } },
		{ peer = 2, dist = 40, life = "dead", respawn_ms = 21000, status = { h = 0, s = "dead", i = "ui_icon_p2" } },
		{ peer = 4, dist = 8, status = { h = 0.9, s = "alive", i = "ui_icon_p4" }, stale = true },
		{ peer = 5 }, -- his character is not in this world: loading
		{ peer = 6, away = true }, -- on another map
		{ peer = 7, nick = LONG, dist = 250 },
	}
end
local function others15(from)
	local list = {}
	for p = from, from + 14 do list[#list + 1] = { peer = p, dist = 10 + p, status = { h = 1, s = "alive", i = "ui_icon" } } end
	return list
end

-- every window of a machine, one line each (the Visor dump)
local function r4(v) return type(v) == "number" and string.format("%.4f", v) or tostring(v) end
local function dump(M)
	local out = {}
	for i, w in ipairs(M.made) do
		out[#out + 1] = table.concat({ i, w.path, r4(w.x), r4(w.y), r4(w.w), r4(w.h), tostring(w.texture), tostring(w.tcolor),
			tostring(w.color), tostring(w.visible), w.text, r4(w.heading), r4(w.progress) }, " | ")
	end
	return table.concat(out, "\n")
end

-- ================================================================ the Visor of the G.A.M.M.A. layer
local VISOR_INI = HEAD and { HEAD .. "/mod_system_coop.ltx" } or { COMMON, GAMMA }
local VISOR_PARTS = { bracket = true, name = true, name_sh = true, host = true, dist = true, dist_sh = true, arrow = true,
	icon = true, timer = true, timer_sh = true, head = true }

-- the scenes in visor_scene's order and the digests of their dumps made over the Visor's scripts before the companion skin
local VISOR_SCENES = { "4:3, 7 others", "4:3, 15 others", "16:9, 7 others", "16:9, 15 others", "21:9, 7 others",
	"21:9, 15 others" }
local VISOR_DIGESTS = {
	["4:3, 7 others"] = "e11040c2", ["4:3, 15 others"] = "01a35a7d", ["16:9, 7 others"] = "a70f97a0",
	["16:9, 15 others"] = "8ff45e22", ["21:9, 7 others"] = "b60ae382", ["21:9, 15 others"] = "a7e6f552",
}

-- FNV-1a, 32 bits, of a string, as 8 hex digits (the product split so that it stays exact in a double)
local function digest(s)
	local h = 2166136261
	for i = 1, #s do
		h = bit.bxor(h, s:byte(i))
		h = bit.tobit(bit.lshift(h, 24) + h * 403)
	end
	return bit.tohex(h)
end

local function visor_scene(lines)
	for _, a in ipairs(ASPECTS) do
		DEV.width, DEV.height = a[2], a[3]
		for _, set in ipairs({ { seats = 8, self = 3, others = seven() }, { seats = 16, self = 15, others = others15(0) } }) do
			NOW = 100000
			local M = machine({ ini = ltx(VISOR_INI), seats = set.seats, self = set.self, others = set.others })
			local P = panel(M)
			for k = 1, 6 do
				NOW = NOW + 333
				P:Frame(NOW)
			end
			NOW = NOW + 1000
			P:Refresh(NOW)
			P:Frame(NOW)
			lines[#lines + 1] = ("# %s, %d others\n"):format(a[1], #set.others) .. dump(M)
		end
	end
	DEV.width, DEV.height = 1920, 1080
end

if HEAD then
	section("the Visor dump of " .. HEAD, function()
		local lines = {}
		visor_scene(lines)
		local path = os.getenv("PARTY_DUMP")
		if path then
			local fh = assert(io.open(path, "wb"))
			fh:write(table.concat(lines, "\n"))
			fh:close()
		end
		check(#lines == 6, "six scenes dumped")
		for i, text in ipairs(lines) do print(("  digest %s %s"):format(VISOR_SCENES[i], digest(text))) end
	end)
	print(("== %d passed, %d failed"):format(PASSES, FAILS))
	os.exit(FAILS == 0 and 0 or 1)
end

for _, mode in ipairs(modes.names()) do
	if mode ~= "none" then
		section("voice icon in the Visor party HUD (" .. mode .. ")", function()
			local M = machine({ ini = ltx({ COMMON, GAMMA }), mode = mode, self = 1,
				others = { { peer = 0, nick = "host", dist = 12 } } })
			local talking = true
			M.env.coop.voice_peer_speaking = function(peer) return talking and peer == 0 end
			local P, rows = panel(M)
			local voice = rows[1].voice.e
			check(voice.visible and voice.texture == "coop_hud_mic", "the speaking peer has a microphone icon")
			check(voice.tcolor == M.env.GetARGB(255, 125, 255, 207), "the microphone icon uses the voice color")
			talking = false
			P:Refresh(NOW)
			check(not voice.visible, "the icon disappears when the peer stops speaking")
		end)
	end
end

local U = 768 / 1080

section("the build's declaration: the profile defaults", function()
	local M = machine({ ini = ltx({ COMMON }), self = 0, others = {} })
	local Lay = M.env.coop_hud_layout
	local L = Lay.get()
	check(L.team_corner == "column" and L.team_skin == "companion", "a plain install: the stock companion column, the companion"
		.. " look (" .. tostring(L.team_corner) .. ", " .. tostring(L.team_skin) .. ")")
	check(Lay.party_skin(L) == Lay.SKINS.companion, "the companion skin is picked")
	local names = {}
	for k in pairs(Lay.SKINS) do names[#names + 1] = k end
	table.sort(names)
	check(table.concat(names, ",") == "companion,visor", "the skins are companion and visor, nothing else (" ..
		table.concat(names, ",") .. ")")
	check(table.concat(Lay.CHOICES.team_skin, ",") == "companion,visor"
		and table.concat(Lay.CHOICES.team_corner, ",") == "column,right,left", "the words: companion | visor, column | right | left")
	local N = machine({ ini = nil, self = 0, others = {} }).env.coop_hud_layout.get()
	check(N.team_corner == "column" and N.team_skin == "companion", "no ini: the script's defaults are the same")
	for k, v in pairs(N) do
		if type(v) == "number" and (k:find("^team_") or k:find("^col_")) then
			check(L[k] == v, "the common ltx and the script agree on " .. k)
		end
	end
	local odd = ltx({ COMMON })
	odd.data.coop_hud_layout.team_corner, odd.data.coop_hud_layout.team_skin = "middle", "Visor ; a comment"
	local O = machine({ ini = odd, self = 0, others = {} }).env.coop_hud_layout.get()
	check(O.team_corner == "column" and O.team_skin == "visor", "a word not in the list keeps the default; any case counts")
	-- the removed looks are gone everywhere
	local files = { "gamedata/scripts/coop_hud_layout.script", "gamedata/scripts/coop_core_hud.script", COMMON,
		"gamedata/configs/ui/ui_coop_core.xml", GAMMA }
	for _, f in ipairs(files) do
		local t = (readfile(f) or ""):lower()
		local left = {}
		for _, p in ipairs({ '"card"', "card = {", "skins.card", "card skin", "card look", '"stock"', "stock = {",
			"skins.stock", "stock skin", "stock look", "stock | visor", "card | visor" }) do
			if t:find(p, 1, true) then left[#left + 1] = p end
		end
		if t:find("team_skin%s*=%s*stock") or t:find("team_skin%s*=%s*card") then left[#left + 1] = "team_skin = stock|card" end
		check(#left == 0, f .. ": no card or stock skin left (" .. table.concat(left, ", ") .. ")")
	end
	for _, f in ipairs({ "gamedata/scripts/coop_hud_layout.script", "gamedata/scripts/coop_core_hud.script" }) do
		local t = (readfile(f) or ""):lower()
		check(not t:find("gamma", 1, true) and not t:find("g.a.m.m.a", 1, true), f .. " names no build of mods")
	end
	-- the keys only the removed looks read are gone
	local sec = ltx({ COMMON }).data.coop_hud_layout
	for _, k in ipairs({ "team_row", "team_strip_w", "team_strip_h", "team_name_x", "team_name_y", "team_name_h",
		"team_name_max", "team_star", "team_dist_gap", "team_dist_y", "team_dist_h", "team_arrow", "team_arrow_y", "team_seg_x",
		"team_seg_y", "team_seg_w", "team_seg_h", "team_seg_gap", "team_seg_empty_alpha", "team_status", "team_status_gap",
		"team_timer_h" }) do
		check(sec[k] == nil and Lay.DEFAULTS[k] == nil, "no dead key " .. k)
	end
	for _, k in ipairs({ "team_x", "team_right", "team_top", "team_bottom", "team_minimap_gap", "col_x", "col_top", "col_slots",
		"col_step", "col_below", "col_gap", "col_side" }) do
		check(sec[k] ~= nil and Lay.DEFAULTS[k] ~= nil, "the live key " .. k .. " stays")
	end
end)

section("G.A.M.M.A.: the Visor at the top left, unchanged", function()
	local M = machine({ ini = ltx({ COMMON, GAMMA }), seats = 8, self = 3, others = seven() })
	local Lay, H = M.env.coop_hud_layout, M.env.coop_core_hud
	local G = Lay.get()
	local S = Lay.party_skin(G)
	check(G.team_corner == "left" and G.team_skin == "visor" and S == Lay.SKINS.visor, "the G.A.M.M.A. layer: left, the Visor")
	check(G.team_x == 18 and G.team_top == 20 and G.team_bottom == 590, "team_x 18, team_top 20, team_bottom 590")
	check(near(H.row_pitch(G, 7), 58 * U) and near(H.row_pitch(G, 8), 46 * U) and near(H.compact_pitch(G), 46 * U),
		"58 px at 1080 up to 7 rows, 46 px beyond")
	check(S.row_h == 42 and S.right == 248 and S.mark_w == 8 and S.nick_x == 14 and S.dist_r == 222 and S.seg_w == 38
		and S.seg_gap == 4 and S.seg_y == 33 and S.icon_cx == 240 and S.timer_x == 190 and S.bar == "segments"
		and S.depth and S.beats and S.fonts and S.atlas and S.col_rows == nil, "the Visor row: its numbers")
	for _, a in ipairs(ASPECTS) do
		local m = metrics_of(a[2], a[3])
		for _, n in ipairs({ 1, 7, 15 }) do
			local pitch = H.row_pitch(G, n)
			local per, cols, w, _, bw, h = H.shape(S, m, n, pitch)
			local x, y = H.corner_place(G, m, bw, h)
			check(per == n and cols == 1 and near(w, 248 * U * m.kx) and near(x, 18 * m.kx) and y == 20
				and near(h, (n - 1) * pitch + 42 * U), ("%s, %d rows: one column at 18 * kx, 20"):format(a[1], n))
		end
	end
	local P, shown = panel(M)
	check(#shown == 7, "7 Visor rows shown (" .. #shown .. ")")
	local KX = 1024 * 1080 / (768 * 1920)
	for i, r in ipairs(shown) do
		check(near(r.base.e.x, 18 * KX) and near(r.top, 20 + (i - 1) * 58 * U), "Visor row " .. i .. ": at the top left, 58 px apart")
		for k in pairs(VISOR_PARTS) do check(r[k] ~= nil, "Visor row " .. i .. " has its " .. k) end
		check(r.segs and #r.segs == 4 and r.pulses and #r.pulses == 8, "Visor row " .. i .. ": 4 segments, 8 beats")
		check(r.plate == nil and r.face == nil and r.danger == nil and r.role == nil and r.hp == nil and r.line == nil,
			"Visor row " .. i .. ": no part of the companion slot")
	end
	-- every window of the six Visor scenes (place, size, texture, colour, visibility, text, heading, progress) against the
	-- digests of the Visor before the companion skin; on a difference PARTY_DUMP=<file> writes this dump and PARTY_HEAD=<dir>
	-- with PARTY_DUMP the reference one over that copy of the scripts: the two files show the first different window
	local lines = {}
	visor_scene(lines)
	local path = os.getenv("PARTY_DUMP")
	if path then
		local fh = assert(io.open(path, "wb"))
		fh:write(table.concat(lines, "\n"))
		fh:close()
	end
	check(#lines == 6, "the Visor scenes ran at 4:3, 16:9, 21:9 for 7 and 15 others")
	for i, text in ipairs(lines) do
		local got, want = digest(text), VISOR_DIGESTS[VISOR_SCENES[i]]
		check(got == want, ("the Visor scene %s: every window as before (digest %s, the reference %s)"):format(VISOR_SCENES[i],
			got, tostring(want)))
	end
end)

-- ================================================================ the companion row
local STOCK = { plate = { 0, 0, 90, 67 }, face = { 5, 4, 80, 51 }, danger = { 5, 4, 80, 51 }, role = { 74, 4, 11, 11 },
	line = { 5, 4, 80, 51 }, hp = { 5, 57, 80, 4 } }
local PARTS = { "base", "plate", "face", "danger", "role_sh", "role", "line", "hp", "nick" }

section("a companion row: the stock slot's parts at the stock sizes, the nick, nothing else", function()
	for _, a in ipairs(ASPECTS) do
		DEV.width, DEV.height = a[2], a[3]
		local m = metrics_of(a[2], a[3])
		NOW = 100000
		local M = machine({ ini = ltx({ COMMON }), seats = 8, self = 3, others = seven() })
		local before = #M.made
		local P, shown = panel(M)
		local W = M.env.GetARGB
		check(#P.rows == 7 and #shown == 7, a[1] .. ": 7 rows made and shown")
		-- the windows made: the root and per row exactly these
		local paths = {}
		for i = before + 1, #M.made do paths[M.made[i].path] = (paths[M.made[i].path] or 0) + 1 end
		local want = { team_row = 8, ["team_row:plate"] = 7, ["team_row:face"] = 7, ["team_row:danger"] = 7,
			["team_row:role"] = 14, ["team_row:line"] = 7, ["team_row:hp"] = 7, ["team_row:nick"] = 14 }
		local same = true
		for k, v in pairs(want) do if paths[k] ~= v then same = false end end
		for k in pairs(paths) do if not want[k] then same = false end end
		local got = {}
		for k, v in pairs(paths) do got[#got + 1] = k .. "=" .. v end
		table.sort(got)
		check(same, a[1] .. ": per row a plate, a portrait, a danger indicator, a mark and its shadow, a text line, a health bar"
			.. " and the nick (with its measure), nothing else (" .. table.concat(got, ", ") .. ")")
		local r = shown[1]
		local keys = {}
		for k, v in pairs(r) do if type(v) == "table" and v.e then keys[#keys + 1] = k end end
		table.sort(keys)
		local wantk = {}
		for _, k in ipairs(PARTS) do wantk[#wantk + 1] = k end
		table.sort(wantk)
		check(table.concat(keys, ",") == table.concat(wantk, ","), a[1] .. ": the row's parts (" .. table.concat(keys, ",") .. ")")
		local function rect(t, b, tag)
			check(near(t.e.x, b[1] * m.px) and near(t.e.y, b[2] * m.py) and near(t.e.w, b[3] * m.px) and near(t.e.h, b[4] * m.py),
				("%s: %s at (%g, %g) %g x %g screen px (%.2f, %.2f, %.2f x %.2f)"):format(a[1], tag, b[1], b[2], b[3], b[4],
				t.e.x, t.e.y, t.e.w, t.e.h))
		end
		for i, row in ipairs(shown) do
			local tag = "row " .. i
			for k, b in pairs(STOCK) do rect(row[k], b, tag .. " " .. k) end
			check(near(row.role_sh.e.x, row.role.e.x + 1) and near(row.role_sh.e.y, row.role.e.y + 2)
				and near(row.role_sh.e.w, row.role.e.w) and row.role_sh.e.tcolor == W(255, 0, 0, 0),
				tag .. ": the mark's black shadow at (+1, +2) units, as the stock's")
			check(row.plate.e.texture == "ui_inGame2_companion_hud_slot" and row.plate.e.tcolor == W(150, 255, 255, 255),
				tag .. ": the stock plate at alpha 150")
			check(row.danger.e.texture == "ui_inGame2_companion_danger_indicator" and row.danger.e.tcolor == W(100, 255, 255, 255),
				tag .. ": the stock danger indicator at alpha 100")
			check(row.line.e.color == W(255, 200, 200, 200) and row.nick.e.color == W(255, 200, 200, 200),
				tag .. ": text 200, 200, 200")
			check(row.line.e.font == "font_small" and row.nick.e.font == "font_small",
				tag .. ": the text in the engine's small font, as the stock list sets it (" .. tostring(row.line.e.font) .. ")")
			check(near(row.nick.e.x, 5 * m.px) and near(row.nick.e.y, 4 * m.py) and row.nick.e.w <= 66 * m.px + 1e-6,
				tag .. ": the nick in the box's top left, not wider than 66 px")
			local peer = row.view.peer
			local mark = peer == 0 and "ui_minimap_squad_leader" or "ui_minimap_point"
			check(row.role.e.texture == mark and row.role_sh.e.texture == mark, tag .. ": the mark " .. mark)
			check(row.role.e.tcolor == W(255, M.env.coop_allies.color(peer)), tag .. ": the mark in his colour")
			check(row.nick.e.text == row.view.nick and row.nick.e.ellipsis == true, tag .. ": his nick, with the ellipsis")
		end
	end
	DEV.width, DEV.height = 1920, 1080
end)

section("a companion row: what it shows by the player's state", function()
	NOW = 100000
	local M = machine({ ini = ltx({ COMMON }), seats = 8, self = 3, others = seven() })
	local P, shown = panel(M)
	local W = M.env.GetARGB
	local Map = M.env.coop_allies_map
	local by = {}
	for _, r in ipairs(shown) do by[r.view.peer] = r end
	local WHITE = W(255, 255, 255, 255)
	local function row(peer) return by[peer] or error("no row for peer " .. peer) end
	-- alive, the host: the metres, his portrait, his health
	check(row(0).line.e.text == Map.format_distance(29) and row(0).line.e.visible ~= false, "alive: the metres (" ..
		row(0).line.e.text .. ")")
	check(row(0).face.e.texture == "ui_icon_p0" and row(0).face.e.tcolor == WHITE, "alive: his portrait, not darkened")
	check(near(row(0).hp.e.progress, 0.6) and not row(0).danger.e.visible, "alive: health 0.6, no danger indicator")
	-- down: the bleed-out timer, the danger indicator steady
	check(row(1).line.e.text == "0:42", "down: the bleed-out timer (" .. row(1).line.e.text .. ")")
	check(row(1).danger.e.visible == true, "down: the danger indicator shown")
	-- dead: the return timer, a darkened portrait, an empty bar
	check(row(2).line.e.text == "0:21", "dead: the return timer (" .. row(2).line.e.text .. ")")
	check(row(2).face.e.texture == "ui_icon_p2" and row(2).face.e.tcolor ~= WHITE and row(2).face.e.tcolor ~= nil,
		"dead: his portrait darkened by the texture colour")
	check(row(2).hp.e.progress == 0 and not row(2).danger.e.visible, "dead: the bar empty, no danger indicator")
	-- no signal, loading: the stock noise and the panel's word
	check(row(4).line.e.text == Map.state_text("unknown") and row(4).face.e.texture == "ui\\ui_noise",
		"no signal: the noise and '" .. row(4).line.e.text .. "'")
	check(row(5).line.e.text == "loading" and row(5).face.e.texture == "ui\\ui_noise" and row(5).hp.e.progress == 0,
		"loading: the noise, 'loading', an empty bar (" .. row(5).line.e.text .. ")")
	-- on another map: the map's name
	check(row(6).line.e.text == "Cordon", "on another map: the map's name (" .. row(6).line.e.text .. ")")
	-- no portrait in his status: the stock noise (his character's icon is not a portrait he sent); the long nick cut to the
	-- room left of the mark
	check(row(7).face.e.texture == "ui\\ui_noise", "no portrait in the status: the stock noise (" ..
		tostring(row(7).face.e.texture) .. ")")
	check(near(row(7).nick.e.w, 66 * 1024 / 1920), "a long nick: cut at 66 px (" .. row(7).nick.e.w .. ")")
	check(near(row(0).nick.e.w, #"host" * 7 * 1024 / 1920), "a short nick: its own width")
	-- frames: the timers count down; nothing else moves
	for _ = 1, 4 do
		NOW = NOW + 500
		P:Frame(NOW)
	end
	check(row(1).line.e.text == "0:40" and row(2).line.e.text == "0:19", "two seconds on: 0:40 and 0:19 (" ..
		row(1).line.e.text .. ", " .. row(2).line.e.text .. ")")
	check(row(1).danger.e.visible == true and row(1).danger.e.tcolor == W(100, 255, 255, 255), "the danger indicator steady")
	-- a frame makes no table and no string while nothing changes
	NOW = NOW + 100
	P:Frame(NOW)
	local sets = 0
	local mt = row(1).line.e
	local orig = mt.SetText
	mt.SetText = function(self, t) sets = sets + 1 return orig(self, t) end
	-- the JIT off while counting: its traces are memory the collector counts too
	local J = rawget(_G, "jit")
	if J then J.off() J.flush() end
	for _ = 1, 50 do P:Frame(NOW) end
	collectgarbage("collect")
	collectgarbage("stop")
	local k0 = collectgarbage("count")
	for _ = 1, 200 do P:Frame(NOW) end
	local grew = collectgarbage("count") - k0
	collectgarbage("restart")
	if J then J.on() end
	check(sets == 0 and grew < 0.5, ("200 frames in one second: no text set, %.2f KB allocated"):format(grew))
	-- the panel's code: no pcall(function in the frame and the refresh
	local src = readfile("gamedata/scripts/coop_core_hud.script") or ""
	for _, name in ipairs({ "Update", "Refresh", "Frame", "FillCompanion", "AnimateCompanion", "ColumnSpot" }) do
		local body = src:match("\nfunction UICoopParty:" .. name .. "%(.-\nend\n")
		check(body ~= nil and not body:find("pcall(function", 1, true), "UICoopParty:" .. name .. " has no pcall(function")
	end
end)

section("a companion row on another map: the map's name, cut inside the 80 px box in both languages", function()
	-- the stand-in's text width (AdjustWidthToText: 7 px a byte); the engine draws a text with the ellipsis cut to its
	-- window (CUILines::Draw, GetElipsisText at the window's width), without it the whole text
	local function drawn(w)
		local tw = #w.text * 7 * 1024 / DEV.width
		return w.ellipsis and math.min(tw, w.w) or tw
	end
	local BOX = 80 * 1024 / 1920
	for _, c in ipairs({
		{ "eng", "On another map: Army Warehouses", "Army Warehouses" },
		{ "rus", "\208\157\208\176 \208\180\209\128\209\131\208\179\208\190\208\185 \208\186\208\176\209\128\209\130\208\181: "
			.. "\208\144\209\128\208\188\208\181\208\185\209\129\208\186\208\184\208\181 \209\129\208\186\208\187\208\176\208\180\209\139",
			"\208\144\209\128\208\188\208\181\208\185\209\129\208\186\208\184\208\181 \209\129\208\186\208\187\208\176\208\180\209\139" },
	}) do
		for _, no_module in ipairs({ false, true }) do
			NOW = 100000
			local M = machine({ ini = ltx({ COMMON }), seats = 8, self = 3, others = seven(), elsewhere_text = c[2],
				map_name = c[3], no_levels_module = no_module })
			local _, shown = panel(M)
			local r
			for _, x in ipairs(shown) do if x.view.peer == 6 then r = x end end
			local tag = c[1] .. (no_module and ", no levels module" or "")
			local want = no_module and c[2] or c[3]
			check(r ~= nil and r.line.e.text == want, tag .. ": the line says " .. (no_module and "the panel's sentence"
				or "the map's name") .. " (" .. (r and r.line.e.text or "no row") .. ")")
			check(r ~= nil and r.line.e.ellipsis == true and r.line.e.w <= BOX + 1e-6 and drawn(r.line.e) <= BOX + 1e-6,
				("%s: drawn %.1f units, the box %.1f"):format(tag, r and drawn(r.line.e) or -1, BOX))
		end
	end
end)

-- ================================================================ the place: the stock companion column
section("the stock NPC companions: the stock list and the stock filter", function()
	local base = { ini = ltx({ COMMON }), self = 0, others = {} }
	local function count(o)
		local t = {}
		for k, v in pairs(base) do t[k] = v end
		for k, v in pairs(o) do t[k] = v end
		return machine(t).env.coop_core_hud.npc_cards()
	end
	check(count({}) == 0, "no axr_companions: no NPC cards")
	check(count({ axr = { list_actor_squad_by_id = 7 } }) == 0, "axr_companions without the function: no NPC cards")
	check(count({ axr = { list_actor_squad_by_id = function() error("broken") end } }) == 0, "a list that raises: none")
	local se = { [11] = { stalker = true, alive = true }, [12] = { stalker = true, alive = true },
		[13] = { stalker = true, alive = false }, [14] = { stalker = true, alive = true }, [15] = { stalker = false, alive = true } }
	check(count({ npc = { 11, 12, 13, 14, 15 }, se = se }) == 4, "living stalkers in slots 1, 2, 4: the highest card is slot 4")
	check(count({ npc = { 13, 15 }, se = se }) == 0, "a dead one and a mutant: no card shown")
	check(count({ npc = { 11, 12, 14, 11, 12, 14, 11, 12, 14, 11 }, se = se }) == 8, "more than 8: the stock shows 8")
end)

local function overlap(a, b, gap)
	gap = gap or 0
	return a.l < b.r + gap and a.r > b.l - gap and a.t < b.b + gap and a.b > b.t - gap
end

section("the column: 7 and 15 players with 0, 3 and 8 NPC companions at 4:3, 16:9 and 21:9", function()
	local M = machine({ ini = ltx({ COMMON }), self = 0, others = {} })
	local Lay = M.env.coop_hud_layout
	local L = Lay.get()
	local S = Lay.party_skin(L)
	check(L.col_x == 949 and L.col_top == 47 and L.col_slots == 8 and L.col_step == 10, "the stock column: 949, 47, 8 slots,"
		.. " 10 units apart")
	local no_room = {}
	for _, a in ipairs(ASPECTS) do
		local m = metrics_of(a[2], a[3])
		local w, h = 90 * m.px, 67 * m.py
		local pitch = h + 10
		local mm = { l = 0, t = 0, r = 0.75 * 0.122 * 1024 + 0.262 * 768 / 2 * m.kx, b = (0.122 + 0.131) * 768 }
		local keep = {
			{ "stock weapon / artefact icons", { l = 900, t = 350, r = 955, b = 620 }, true },
			{ "stock centre text", { l = 212, t = 300, r = 812, b = 368 } },
			{ "stock PDA news", { l = 15, t = 365, r = 815, b = 635 } },
			{ "stock timer text", { l = 852, t = 80, r = 1009, b = 147 } },
			{ "the minimap", mm },
		}
		for _, k in ipairs({ 0, 3, 8 }) do
			local npc_top = Lay.npc_top(L, m, k)
			check(k == 0 and npc_top == nil or near(npc_top, 47 + (8 - k) * pitch), ("%s, %d NPC: their top card"):format(a[1], k))
			for _, n in ipairs({ 7, 15 }) do
				local tag = ("%s, %d players, %d NPC"):format(a[1], n, k)
				local out, cw, ch = Lay.column_slots(L, S, m, n, npc_top, { mm })
				check(near(cw, w) and near(ch, h), tag .. ": cards of 90 x 67 screen px")
				if #out < n then no_room[#no_room + 1] = tag .. " (" .. #out .. ")" end
				check(#out == n, tag .. ": every player has a slot (" .. #out .. ")")
				local ok_screen, ok_keep, ok_npc, ok_apart, ok_grid = true, true, true, true, true
				local first_col = 0
				for i, s in ipairs(out) do
					local box = { l = s.x, t = s.y, r = s.x + w, b = s.y + h }
					if box.l < 0 or box.t < 0 or box.r > 1024 or box.b > 768 then ok_screen = false end
					if s.y < 147 + L.col_gap then ok_keep = false end
					for _, kp in ipairs(keep) do
						local exempt = kp[3] and near(s.x, 949)
						if not exempt and overlap(box, kp[2], kp[2] == mm and L.team_minimap_gap or 0) then ok_keep = false end
					end
					for j = 8 - k, 7 do
						if j >= 0 and j <= 7 and overlap(box, { l = 949, t = 47 + j * pitch, r = 949 + w, b = 47 + j * pitch + h }) then
							ok_npc = false
						end
					end
					for j = 1, i - 1 do
						local o = out[j]
						if overlap(box, { l = o.x, t = o.y, r = o.x + w, b = o.y + h }) then ok_apart = false end
					end
					local gj = (s.y - 47) / pitch
					local gc = (949 - s.x) / (w + 8 * m.px)
					if not (near(gj, math.floor(gj + 0.5), 1e-6) and near(gc, math.floor(gc + 0.5), 1e-6)) then ok_grid = false end
					if near(s.x, 949) then first_col = first_col + 1 end
				end
				check(ok_screen, tag .. ": on the screen")
				check(ok_keep, tag .. ": off the stock icons (left of the column), the centre text, the PDA news, the timer text, the minimap")
				check(ok_npc, tag .. ": off the NPC cards")
				check(ok_apart, tag .. ": no two cards overlap")
				check(ok_grid, tag .. ": on the stock grid")
				if k == 0 then
					check(first_col == math.min(n, 6) and near(out[1].x, 949) and near(out[1].y, 47 + 2 * pitch),
						tag .. ": the stock column first, from its first free slot down (" .. first_col .. ")")
				elseif k == 8 then
					check(first_col == 0, tag .. ": the stock column is full of NPC cards")
				end
			end
		end
	end
	check(#no_room == 0, "no combination without room (" .. table.concat(no_room, "; ") .. ")")
end)

section("the panel in the column: the rows on the slots, the NPC cards kept", function()
	for _, a in ipairs(ASPECTS) do
		DEV.width, DEV.height = a[2], a[3]
		local m = metrics_of(a[2], a[3])
		local se, ids = {}, {}
		for i = 1, 3 do ids[i] = 40 + i se[40 + i] = { stalker = true, alive = true } end
		NOW = 100000
		local M = machine({ ini = ltx({ COMMON }), seats = 16, self = 15, others = others15(0), npc = ids, se = se })
		local P, shown = panel(M)
		local Lay = M.env.coop_hud_layout
		local L = Lay.get()
		local out = Lay.column_slots(L, Lay.party_skin(L), m, 15, Lay.npc_top(L, m, 3), nil)
		check(#shown == 15, a[1] .. ": 15 rows shown (" .. #shown .. ")")
		local same = true
		for i, r in ipairs(shown) do
			if not (out[i] and near(r.base.e.x, out[i].x) and near(r.base.e.y, out[i].y) and r.view.peer == i - 1) then same = false end
		end
		check(same, a[1] .. ": row i on slot i, the players in peer order")
		check(P.bounds and near(P.bounds.r, 949 + 90 * m.px) and P.bounds.t >= 147, a[1] .. ": the panel's bounds")
	end
	DEV.width, DEV.height = 1920, 1080
end)

section("ui_coop_core.xml team_row: the stock nodes of the companion slot", function()
	local xml = readfile("gamedata/configs/ui/ui_coop_core.xml") or ""
	local row = xml:match("<team_row.-</team_row>") or ""
	local function node(k) return row:match("<" .. k .. "[%s>].-</" .. k .. ">") or row:match("<" .. k .. "%s[^>]-/>") end
	local hp = node("hp") or ""
	check(hp:find("ui_inGame2_companion_health_bar", 1, true) and hp:find('r="62" g="74" b="74"', 1, true)
		and hp:find('<min_color r="255" g="50" b="50"/>', 1, true) and hp:find('<middle_color r="255" g="255" b="80"/>', 1, true)
		and hp:find('<max_color r="70" g="255" b="120"/>', 1, true), "hp: the stock bar, its colours and background")
	for _, k in ipairs({ "line", "nick" }) do
		local t = node(k) or ""
		check(t:find('font="letterica16"', 1, true) and t:find('r="200" g="200" b="200"', 1, true), k .. ": letterica16, 200")
	end
	check((node("line") or ""):find('align="r" vert_align="b"', 1, true), "line: right / bottom, as the stock distance")
	check((node("nick") or ""):find('align="l" vert_align="t"', 1, true), "nick: left / top")
	for _, k in ipairs({ "plate", "face", "danger", "role" }) do check(node(k) ~= nil, "team_row:" .. k) end
	for _, k in ipairs({ "hp_red", "hp_grey", "hp_over", "big" }) do check(node(k) == nil, "no dead node team_row:" .. k) end
end)

print(("== %d passed, %d failed"):format(PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
