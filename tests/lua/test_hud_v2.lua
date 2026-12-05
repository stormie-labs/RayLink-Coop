-- Anomaly Coop HUD v2 (docs\HUD_V2.md) stub test: the compass bar, the marker data of the core, the ping, the team
-- panel (variant B), the player's switches and the Tactical Compass adapter. Real scripts (coop_allies, coop_allies_map,
-- coop_core_hud, coop_hud_markers, coop_hud_compass, coop_hud_ping, coop_hud_tc, coop_menu_options, modxml_coop_hud),
-- real ui_coop_core.xml / ui_coop_compass.xml paths, real mod_system_coop.ltx palette, real eng strings.
-- Run: tools\test_lua.cmd hud_v2   (VERBOSE=1 for logs)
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

local function readfile(p)
	local fh = io.open(p, "rb")
	if not fh then return nil end
	local s = fh:read("*a")
	fh:close()
	return s
end

local function near(a, b, eps) return type(a) == "number" and type(b) == "number" and math.abs(a - b) <= (eps or 1e-6) end

-- ---------------------------------------------------------------- tiny XML reader (element paths -> attributes)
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
local XML = {
	["ui_coop_core.xml"] = xml_nodes(ROOT .. "configs/ui/ui_coop_core.xml"),
	["ui_coop_compass.xml"] = xml_nodes(ROOT .. "configs/ui/ui_coop_compass.xml"),
}
MISSING = {}

-- strings: eng tables of the HUD (translate_string answers them, "<id>" for anything else)
STR = {}
for _, f in ipairs({ "st_coop_hud.xml", "st_coop_allies.xml", "st_coop_checkpoints.xml", "st_coop_rest.xml" }) do
	local s = readfile(ROOT .. "configs/text/eng/" .. f) or ""
	for id, text in s:gmatch('<string id="([%w_]+)">%s*<text>(.-)</text>') do STR[id] = text end
end

-- ---------------------------------------------------------------- engine stand-ins
local NOW = 100000
local DEV = { width = 1920, height = 1080 }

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
function VecMT:add(o) self.x, self.y, self.z = self.x + o.x, self.y + o.y, self.z + o.z return self end
function VecMT:sub(o) self.x, self.y, self.z = self.x - o.x, self.y - o.y, self.z - o.z return self end
function VecMT:mul(k) self.x, self.y, self.z = self.x * k, self.y * k, self.z * k return self end
function VecMT:mad(a, b, k)
	if k == nil then a, b, k = self, a, b end
	self.x, self.y, self.z = a.x + b.x * k, a.y + b.y * k, a.z + b.z * k
	return self
end
function VecMT:magnitude() return math.sqrt(self.x * self.x + self.y * self.y + self.z * self.z) end
function VecMT:normalize()
	local m = self:magnitude()
	if m > 0 then self:mul(1 / m) end
	return self
end

-- camera: position and direction of the device (heading in degrees, N = +z, E = +x)
local CAM = { pos = vec(0, 1.7, 0), dir = vec(0, 0, 1) }
local function look(deg)
	local r = math.rad(deg)
	CAM.dir = vec(math.sin(r), 0, math.cos(r))
end
-- a point at bearing `deg`, `dist` m away from the camera's ground point, height y
local function at(deg, dist, y)
	local r = math.rad(deg)
	return vec(CAM.pos.x + math.sin(r) * dist, y or 0, CAM.pos.z + math.cos(r) * dist)
end

local function window(path, a)
	a = a or {}
	local w = { path = path, children = {}, visible = true, text = "", heading = 0,
		x = tonumber(a.x) or 0, y = tonumber(a.y) or 0, w = tonumber(a.width) or 0, h = tonumber(a.height) or 0 }
	function w:SetText(t) self.text = tostring(t) end
	function w:GetText() return self.text end
	function w:SetTextColor(c) self.color = c end
	function w:GetHeight() return self.h end
	function w:GetWidth() return self.w end
	function w:SetWndPos(v) self.x, self.y = v.x, v.y end
	function w:GetWndPos() return { x = self.x, y = self.y } end
	function w:SetWndSize(v) self.w, self.h = v.x, v.y end
	function w:Show(b) self.visible = b end
	function w:IsShown() return self.visible end
	function w:InitTexture(t) self.texture = t end
	function w:SetStretchTexture(b) self.stretch = b end
	function w:SetTextureColor(c) self.tcolor = c end
	function w:SetProgressPos(p) self.progress = p end
	function w:SetEllipsis(b) self.ellipsis = b end
	function w:AdjustWidthToText() self.w = #self.text * 7 * 1024 / DEV.width end -- ~7 px per glyph
	function w:SetFont() end
	function w:SetTextAlignment(al) self.align = al end
	function w:EnableHeading(b) self.heading_on = b end
	function w:SetHeading(r) self.heading = r end
	function w:GetHeading() return self.heading end
	function w:SetAutoDelete() end
	return w
end

local function xml_stub()
	local x = { nodes = {} }
	function x:ParseFile(f) self.file = f; self.nodes = XML[f] or {} end
	local function init(self, path, parent)
		if not self.nodes[path] then MISSING[#MISSING + 1] = tostring(self.file) .. ":" .. path end
		local w = window(path, self.nodes[path])
		w.heading_on = self.nodes[path] and self.nodes[path].heading == "1" or false
		if parent and parent.children then parent.children[#parent.children + 1] = w end
		return w
	end
	x.InitStatic, x.InitTextWnd, x.InitProgressBar = init, init, init
	function x:NodeExist(name) return name:match("^coop_ally_%d$") ~= nil or name == "coop_ally_down" or name == "coop_ally_dead" end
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

-- minimal ltx reader for mod_system_coop.ltx (sections, k = v, ; comments); a list of files is read in order, a later
-- file's ![section] overriding keys as DLTX does
local function ltx(paths)
	local data = {}
	for _, path in ipairs(type(paths) == "table" and paths or { paths }) do
		local sec
		for line in (readfile(path) or ""):gmatch("[^\r\n]+") do
			line = line:gsub(";.*$", "")
			local s = line:match("^%s*!?%[([%w_]+)%]")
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
-- the Visor panel at the top left is the G.A.M.M.A. layer's declaration (the common default: test_hud_party_skin)
local INI = ltx({ ROOT .. "configs/mod_system_coop.ltx", "gamedata_gamma/configs/mod_system_coop_hud_gamma.ltx" })

-- ---------------------------------------------------------------- the machine
local SCRIPTS = { "coop_util", "coop_hud_kit", "coop_hud_hold", "coop_mode", "coop_hostplay_mode", "coop_srv_mode", "coop_trust", "coop_hud_layout", "coop_allies", "coop_allies_map", "coop_core_hud", "coop_hud_markers", "coop_hud_compass", "coop_hud_ping",
	"coop_hud_tc", "coop_menu_options", "modxml_coop_hud" }
local NET = {} -- machines of the session, by peer id
local MOUSE_5, CHAT_TEAM = 341, 77

local function machine(self_peer, opts)
	opts = opts or {}
	local M = { peer = self_peer, log = {}, cb = {}, spots = {}, hud = {}, players = {}, objects = {}, sent = {}, handlers = {},
		sounds = {}, console = {}, options = {}, life = {}, bleed = {}, rest = {}, binds = {} }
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
	env.game = {
		translate_string = function(id) return STR[id] or id end,
		world2ui = function(p)
			if M.w2ui then return M.w2ui(p) end
			return { x = -9999, y = 0 }
		end,
	}
	env.GetARGB = function(a, r, g, b) return a * 16777216 + r * 65536 + g * 256 + b end
	env.vector2 = function() return { set = function(self, x, y) self.x, self.y = x, y return self end } end
	env.vector = function() return vec() end
	env.CScriptXmlInit = function() return xml_stub() end
	env.device = function()
		return { width = DEV.width, height = DEV.height, cam_pos = CAM.pos, cam_dir = CAM.dir, f_time_delta = 0.016 }
	end
	env.class = class_stub
	env.super = function() end
	env.CUIScriptWnd = CUIScriptWnd
	env.get_hud = function()
		return { AddDialogToRender = function(_, w) M.hud[w] = true end, RemoveDialogToRender = function(_, w) M.hud[w] = nil end }
	end
	env.main_hud_shown = function() return M.hud_shown ~= false end
	env.ini_sys = INI
	env.RegisterScriptCallback = function(name, f)
		M.cb[name] = M.cb[name] or {}
		table.insert(M.cb[name], f)
	end
	env.UnregisterScriptCallback = function(name, f)
		for i, g in ipairs(M.cb[name] or {}) do if g == f then table.remove(M.cb[name], i) break end end
	end
	env.AddScriptCallback = function() end
	env.DIK_keys = { MOUSE_5 = MOUSE_5, DIK_F15 = 102, DIK_F8 = 66 }
	env.key_bindings = { kCHAT = 42, kCHAT_TEAM = CHAT_TEAM }
	env.dik_to_bind = function(dik) return M.binds[dik] or 999 end
	env.bind_to_dik = function(action)
		for dik, a in pairs(M.binds) do if a == action then return dik end end
		return 0
	end
	env.exec_console_cmd = function(c)
		M.console[#M.console + 1] = c
		local act, key = c:match("^bind (%S+) (%S+)$")
		if act == "chat_team" and key == "kF8" then M.binds[66] = CHAT_TEAM end
	end
	env.Check_UI = function() return M.ui_open == true end
	env.sound_object = function(path)
		local s = { path = path }
		function s:play() M.sounds[#M.sounds + 1] = path end
		return s
	end
	env.axr_main = { config = {
		r_value = function(_, sec, key, typ, def)
			local v = M.options[key]
			if v == nil then return def end
			return v
		end,
		w_value = function(_, sec, key, v) M.options[key] = v end,
		save = function() M.saved = (M.saved or 0) + 1 end,
	} }
	env.ui_options = nil

	-- objects: the actor (0) and avatars
	local ObjMT = {}
	ObjMT.__index = ObjMT
	function ObjMT:position() return vec(self._p.x, self._p.y, self._p.z) end
	function ObjMT:character_icon() return "ui_npc_icon" end
	function ObjMT:character_community() return "actor_stalker" end
	function ObjMT:alive() return self._alive ~= false end
	function ObjMT:id() return self._id end
	function ObjMT:parent() return self._parent end
	function ObjMT:is_active_task(t) return t and t._active == true end
	-- the engine's tasks (CGameTask): the actor's get_task, the task's PDA spot (v2.1)
	M.etasks = {}
	local TaskMT = {}
	TaskMT.__index = TaskMT
	function TaskMT:get_map_object_id() return self._obj or 65535 end
	function TaskMT:get_map_location() return self._spot or "" end
	function TaskMT:get_id() return self._id end
	function M.etask(id, t)
		t._id = id
		M.etasks[id] = setmetatable(t, TaskMT)
		return M.etasks[id]
	end
	function ObjMT:get_task(id) return M.etasks[id] end
	M.actor = setmetatable({ _id = 0, _p = vec(0, 0, 0), health = 1 }, ObjMT)
	M.objects[0] = M.actor
	function M.object(id, p) M.objects[id] = setmetatable({ _id = id, _p = p }, ObjMT) return M.objects[id] end
	env.db = { actor = M.actor, storage = {} }
	env.level = {
		present = function() return true end,
		name = function() return M.level or "l01_escape" end,
		object_by_id = function(id) return M.objects[id] end,
		map_has_object_spot = function(id, t) return M.spots[t .. "@" .. id] and 1 or 0 end,
		map_add_object_spot = function(id, t, h) M.spots[t .. "@" .. id] = h end,
		map_change_spot_hint = function(id, t, h) M.spots[t .. "@" .. id] = h end,
		map_remove_object_spot = function(id, t) M.spots[t .. "@" .. id] = nil end,
		map_get_object_spot_static = function() return nil end,
		-- modded exes (level_script.cpp): every spot of an object, { { spot_type, text } } (a new table each call)
		map_get_object_spots_by_id = function(id)
			M.spot_calls = (M.spot_calls or 0) + 1
			if M.spot_idx_at ~= NOW then -- the index of M.spots by object, rebuilt once a frame
				M.spot_idx_at, M.spot_idx = NOW, {}
				for key, hint in pairs(M.spots) do
					local t, sid = key:match("^(.+)@(%d+)$")
					sid = tonumber(sid)
					if sid then
						M.spot_idx[sid] = M.spot_idx[sid] or {}
						table.insert(M.spot_idx[sid], { spot_type = t, text = hint or "" })
					end
				end
			end
			local out = {}
			for i, s in ipairs(M.spot_idx[id] or {}) do out[i] = { spot_type = s.spot_type, text = s.text } end
			return out
		end,
		map_get_object_minimap_spot_static = function() return nil end,
		get_target_dist = function() return M.target_dist or 0 end,
		get_target_pos = function() return M.target_pos or vec(0, 0, 0) end,
	}
	M.active = opts.active ~= false
	env.coop = {
		is_active = function() return M.active end,
		is_host = function() return M.active and self_peer == 0 end,
		is_client = function() return M.active and self_peer ~= 0 end,
		is_live = function() return M.active end,
		self_id = function() return self_peer end,
		players = function() return M.players end,
		send_event = function(name, payload, target)
			M.sent[#M.sent + 1] = { name = name, payload = payload, target = target }
			return true
		end,
		spot_is_local = function(t) return t:sub(1, 5) == "coop_" end,
		life_of = function(id) return M.life[id] end,
		bleed_left = function(id) return M.bleed[id] end,
		rest = { state_of = function(id) return M.rest[id] or "awake" end, hours_of = function() return 0 end },
		checkpoint = { get = function(lid) return lid == 0 and M.camp or nil end },
	}
	-- coop_main stand-in: the flat codec + handler registry
	local cm = {}
	local function esc(s) return (s:gsub("[%%;=]", function(c) return string.format("%%%02X", c:byte()) end)) end
	local function unesc(s) return (s:gsub("%%(%x%x)", function(h) return string.char(tonumber(h, 16)) end)) end
	function cm.encode(t)
		local keys = {}
		for k in pairs(t) do keys[#keys + 1] = tostring(k) end
		table.sort(keys)
		local out = {}
		for _, k in ipairs(keys) do
			local v = t[k]
			local s = type(v) == "number" and ("n" .. tostring(v)) or type(v) == "boolean" and (v and "b1" or "b0") or ("s" .. tostring(v))
			out[#out + 1] = esc(k) .. "=" .. esc(s)
		end
		return table.concat(out, ";")
	end
	function cm.decode(str)
		local t = {}
		for pair in tostring(str):gmatch("[^;]+") do
			local k, v = pair:match("^([^=]*)=(.*)$")
			if k then
				k, v = unesc(k), unesc(v)
				local tag, body = v:sub(1, 1), v:sub(2)
				t[k] = tag == "n" and tonumber(body) or tag == "b" and body == "1" or body
			end
		end
		return t
	end
	function cm.add_event_handler(name, f) M.handlers[name] = f end
	env.coop_main = cm
	for _, name in ipairs(SCRIPTS) do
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
		else
			M.missing_script = (M.missing_script or "") .. " " .. name
		end
	end
	M.allies, M.hudm, M.markers, M.compass, M.ping, M.tc = env.coop_allies, env.coop_core_hud, env.coop_hud_markers,
		env.coop_hud_compass, env.coop_hud_ping, env.coop_hud_tc
	for _, name in ipairs(SCRIPTS) do
		local m = env[name]
		if rawget(m, "on_game_start") then
			local ok, e = pcall(m.on_game_start)
			if not ok then print("  on_game_start " .. name .. ": " .. tostring(e)) end
		end
	end
	NET[self_peer] = M
	return M
end

local function fire(M, name, ...)
	for _, f in ipairs(M.cb[name] or {}) do f(...) end
end

-- the engine's script event transport: a client reaches the host (target 0), the host one peer (N) or everybody (-1)
local function deliver()
	local moved = true
	while moved do
		moved = false
		for peer, M in pairs(NET) do
			local q = M.sent
			M.sent = {}
			M.sent_all = M.sent_all or {}
			for _, e in ipairs(q) do
				M.sent_all[#M.sent_all + 1] = e
				for p2, M2 in pairs(NET) do
					if p2 ~= peer and (e.target == -1 or e.target == nil or e.target == p2) then
						local h = M2.handlers[e.name]
						if h then h(e.payload, peer, e.name) moved = true end
					end
				end
			end
		end
	end
end

-- frames: 60 fps for ms milliseconds on every machine of the session
local function run(ms, only)
	local t_end = NOW + (ms or 0)
	repeat
		for _, M in pairs(only and { only } or NET) do
			fire(M, "actor_on_update")
			for w in pairs(M.hud) do w:Update() end
		end
		deliver()
		NOW = NOW + 16
	until NOW >= t_end
end

local function status(M, peer, s, h, b)
	local t = { h = h or 1, s = s, f = "actor_stalker", i = "" }
	if b then t.b = b end
	M.handlers["core.status"](M.env.coop_main.encode(t), peer)
end

local function count_log(M, pat)
	local n = 0
	for _, s in ipairs(M.log) do if s:find(pat, 1, true) then n = n + 1 end end
	return n
end

local function by_kind(list, kind, field, value)
	local out = {}
	for _, m in ipairs(list or {}) do
		if m.kind == kind and (field == nil or m[field] == value) then out[#out + 1] = m end
	end
	return out
end

local function alpha_of(c) return c and math.floor(c / 16777216) or nil end
local function rgb_of(c)
	if not c then return nil end
	local v = c % 16777216
	return math.floor(v / 65536), math.floor(v / 256) % 256, v % 256
end

-- Geometry dump for a visual check against docs\hud\hud_v2_mockup.png (temp\lua\hud_v2_<name>.txt, read by
-- temp\hud_v2\render_dump.py): every visible static / text window under `root`, in 1024x768 units, tab separated.
local function dump(name, windows)
	local fh = io.open(SCRATCH .. "hud_v2_" .. name .. ".txt", "wb")
	if not fh then return end
	local TAB = string.char(9)
	for _, w in ipairs(windows) do
		if w.visible then
			local text = (w.text or ""):gsub("%c", " ")
			fh:write(table.concat({ w.path, ("%.3f"):format(w.ax or w.x), ("%.3f"):format(w.ay or w.y), ("%.3f"):format(w.w),
				("%.3f"):format(w.h), tostring(w.tcolor or ""), tostring(w.color or ""), w.texture or "", text,
				("%.4f"):format(w.heading or 0) }, TAB) .. string.char(10))
		end
	end
	fh:close()
end
local function flatten(root, ox, oy, out)
	out = out or {}
	for _, c in ipairs(root.children or {}) do
		c.ax, c.ay = (ox or 0) + c.x, (oy or 0) + c.y
		out[#out + 1] = c
		flatten(c, c.ax, c.ay, out)
	end
	return out
end

-- ================================================================ 1. strip math
print("== strip math")
NET = {}
local M = machine(0, { active = false })
check(M.missing_script == nil, "all HUD v2 scripts exist (missing:" .. tostring(M.missing_script) .. ")")
local C = M.compass
local ok_api = type(C.heading_of) == "function" and type(C.place) == "function" and type(C.tick_list) == "function"
check(ok_api, "compass math helpers exported")
if ok_api then
	check(near(C.heading_of(vec(0, 0, 1)), 0) and near(C.heading_of(vec(1, 0, 0)), 90) and near(C.heading_of(vec(0, 0, -1)), 180)
		and near(C.heading_of(vec(-1, 0, 0)), 270), "heading: N = +z 0, E = +x 90, S 180, W 270")
	check(C.heading_of(vec(0, 1, 0)) == nil, "looking straight up: no heading")
	check(near(C.bearing(vec(0, 0, 0), vec(10, 5, 10)), 45), "bearing ignores height (NE = 45)")
	check(near(C.rel_angle(10, 350), 20) and near(C.rel_angle(350, 10), -20) and near(C.rel_angle(190, 0), -170) and near(C.rel_angle(180, 0), 180),
		"relative angle wraps to (-180, 180]")
	local x, side = C.place(0, 160, 200, 10)
	check(near(x, 0) and side == 0, "centre maps to 0")
	x, side = C.place(40, 160, 200, 10)
	check(near(x, 100) and side == 0, "40 deg of a 160 deg field = half of the half width")
	x, side = C.place(-40, 120, 200, 10)
	check(near(x, -133.333, 0.01) and side == 0, "FOV 120: -40 deg -> -2/3 of the half width")
	x, side = C.place(79, 160, 200, 10)
	check(near(x, 190) and side == 1, "beyond the field minus the edge pad: pinned to the right edge")
	x, side = C.place(-170, 160, 200, 10)
	check(near(x, -190) and side == -1, "behind on the left: pinned to the left edge")
	check(near(C.edge_alpha(0, 200, 0.16), 1) and near(C.edge_alpha(200, 200, 0.16), 0) and near(C.edge_alpha(168, 200, 0.16), 0.5),
		"edge fade over the last 16 % of the width")
	local ticks = {}
	local n = C.tick_list(247, 160, ticks)
	local letters, mids = {}, 0
	for i = 1, n do
		if ticks[i].letter then letters[#letters + 1] = ticks[i].deg end
		if ticks[i].mid then mids = mids + 1 end
	end
	check(n == 32 and table.concat(letters, ",") == "180,225,270,315", "heading 247, FOV 160: 32 marks, letters S SW W NW (" .. n .. ", " .. table.concat(letters, ",") .. ")")
	check(mids == 6, "15 deg marks between the letters: 6 (" .. mids .. ")")
	check(near(C.smooth_k(16, 50), 1 - math.exp(-16 / 50)), "frame interpolation factor 1 - exp(-dt / tau)")
	check(near(C.step_alpha(0, 1, 75, 150), 0.5) and near(C.step_alpha(1, 0, 300, 150), 0), "fade in / out: linear 150 ms")
	local items = { { x = 0, w = 40, pri = 30, want = true }, { x = 10, w = 40, pri = 50, want = true }, { x = 150, w = 40, pri = 10, want = true },
		{ x = 160, w = 10, pri = 5, want = false } }
	C.pick_labels(items, 4)
	check(items[2].show and not items[1].show and items[3].show and not items[4].show, "labels: higher priority wins a collision, a far one stays")
	check(C.fov_of("200") == 200 and C.fov_of(130) == 160 and C.fov_of(nil) == 160 and C.fov_of(120) == 120, "FOV option: 120 / 160 / 200, else 160")
	-- Visor arc (hud_v2.js cpos / cang / cscale / calpha, markGeom)
	check(type(C.arc_point) == "function" and type(C.tier_of) == "function", "Visor arc helpers exported")
	if C.arc_point then
		local x, y = C.arc_point(0, 372, 64, 21, 0)
		local x2, y2 = C.arc_point(90, 372, 64, 21, 0)
		local _, yl = C.arc_point(-30, 372, 64, 21, 2)
		local _, yr = C.arc_point(30, 372, 64, 21, 2)
		check(near(x, 0) and near(y, 64) and near(x2, 372) and near(y2, 85), "arc: x = R sin th, y = y0 + sag (1 - cos th)")
		check(near(yr - yl, 2), "arc: tilt moves the ends in opposite directions (tilt sin th)")
		check(near(C.arc_angle(0, 372, 21, 0), 0) and C.arc_angle(40, 372, 21, 0) > 0 and near(C.arc_angle(-40, 372, 21, 0), -C.arc_angle(40, 372, 21, 0)),
			"arc slope: 0 at the centre, down to the right, symmetric")
		check(near(C.arc_scale(0), 1) and near(C.arc_scale(90), 0.64), "scale along the arc 1 .. 0.64")
		check(near(C.arc_alpha(0, 82), 1) and near(C.arc_alpha(50, 82), 1) and near(C.arc_alpha(84, 82), 0), "ends fade 50 .. 84 deg")
		check(near(C.arc_th(80, 160, 82), 82) and near(C.arc_th(-60, 120, 82), -82), "the field fills +-82 deg of the arc")
		check(C.tier_of({ priority = 30 }) == 1 and C.tier_of({ priority = 50 }) == 1 and C.tier_of({ priority = 20 }) == 1
			and C.tier_of({ priority = 22 }) == 1 and C.tier_of({ priority = 10 }) == 2 and C.tier_of({ priority = 5 }) == 2
			and C.tier_of({ priority = 10, tier = 1 }) == 1, "levels (R56): allies, pings, waypoint, active task always; the rest by look")
		check(near(C.look_vis(10, 0, 20, 4), 1) and near(C.look_vis(25, 0, 20, 4), 0) and near(C.look_vis(25, 1, 20, 4), 1),
			"look window +-20 deg (fading over 4), detail shows all")
		check(near(C.focus_of(5, 12), 1) and near(C.focus_of(13, 12), 0), "focus +-12 deg")
		check(C.icon_of({ kind = "ally" }, true) == "coop_h3_ally" and C.icon_of({ kind = "ally" }, false) == "coop_hud_chevron"
			and C.icon_of({ kind = "stash", state = "player" }, true) == "coop_h3_stash_own" and C.icon_of({ kind = "npc", state = "trader" }, true) == "coop_h3_trader"
			and C.icon_of({ kind = "ally", state = "spec" }, true) == "coop_h3_ally_spectator" and C.icon_of({ kind = "x", icon = "mine" }, true) == "mine",
			"icons: the Visor atlas when present, else the old ones; a marker's own icon wins")
	end
end

-- ================================================================ 2. marker sources
print("== marker sources")
NET = {}
NOW = 200000
M = machine(2)
local MK = M.markers
M.players = {
	{ id = 0, nick = "hosty", avatar_id = 500, is_self = false },
	{ id = 1, nick = "p1", avatar_id = 501, is_self = false },
	{ id = 2, nick = "me", avatar_id = 0, is_self = true },
	{ id = 3, nick = "p3", avatar_id = 503, is_self = false },
	{ id = 4, nick = "p4", avatar_id = 504, is_self = false },
	{ id = 5, nick = "p5", avatar_id = 505, is_self = false },
	{ id = 6, nick = "p6", avatar_id = 506, is_self = false },
	{ id = 7, nick = "p7", avatar_id = nil, is_self = false },
}
M.object(500, vec(20, 0, 20))
M.object(501, vec(0, 0, -30))
M.object(503, vec(-10, 0, 0))
M.object(504, vec(-10, 0, 5))
M.object(505, vec(5, 0, 50))
M.object(506, vec(6, 0, 60))
status(M, 0, "alive", 1)
status(M, 1, "down", 0.01, 40)
status(M, 3, "dead", 0)
status(M, 4, "spec", 1)
status(M, 6, "respawn", 1)
NOW = NOW - 16000
status(M, 5, "alive", 1) -- reported 16 s ago: no signal
NOW = NOW + 16000
-- tasks
local function task(active) return { _active = active } end
M.env.task_manager = { get_task_manager = function() return M.tm end }
M.tm = { task_info = {
	t_active = { t = task(true), current_target = 900, status = "selected" },
	t_other = { t = task(false), current_target = 901, status = "normal" },
	t_done = { t = task(false), current_target = 902, status = "completed" },
	t_gone = { t = task(false), current_target = 903, status = "normal" }, -- no object here
} }
M.object(900, vec(100, 0, 0))
M.object(901, vec(0, 0, 200))
M.object(902, vec(0, 0, 10))
-- camp
M.camp = { kind = "tent", source = 960, level = "l01_escape" }
M.object(960, vec(-50, 0, -50))
run(300, M)
local list = (type(MK.list) == "function") and MK.list() or {}
local allies = by_kind(list, "ally")
local function ally(peer) for _, m in ipairs(allies) do if m.peer == peer then return m end end end
check(#allies == 6, "an ally marker for every other player with an avatar (6, got " .. #allies .. ")")
local a0, a1, a3, a4, a5, a6 = ally(0), ally(1), ally(3), ally(4), ally(5), ally(6)
local A = M.allies
local function same_rgb(c, r, g, b) return c and c[1] == r and c[2] == g and c[3] == b end
check(a0 and a0.state == "alive" and a0.label == "hosty" and same_rgb(a0.color, A.color(0)) and a0.priority == 30 and near(a0.pos.x, 20),
	"alive ally: his colour, nick, priority 30, avatar position")
check(a1 and a1.state == "down" and same_rgb(a1.color, A.state_color("down")) and a1.priority == 40, "down ally: red, priority 40 (above an ally)")
check(a3 and a4 and a6 and a3.state == "dead" and a4.state == "spec" and a6.state == "respawn" and same_rgb(a3.color, A.state_color("dead"))
	and same_rgb(a4.color, A.state_color("dead")) and same_rgb(a6.color, A.state_color("dead")), "dead / spectating / returning: grey")
check(a5 and a5.state == "unknown" and same_rgb(a5.color, A.color(5)), "no signal: his colour (the position is live)")
local tasks = by_kind(list, "task")
local ta, to = by_kind(tasks, "task", "state", "active")[1], by_kind(tasks, "task", "state", "other")[1]
check(#tasks == 2 and ta and to and ta.priority == 20 and to.priority == 10 and near(ta.pos.x, 100) and near(to.pos.z, 200),
	"tasks: the active one (priority 20) and the others (10); done ones and targets not here are skipped")
local camp = by_kind(list, "camp")[1]
check(camp and camp.state == "tent" and near(camp.pos.x, -50) and same_rgb(camp.color, 146, 190, 154), "own camp: tent, sage colour")
-- death marks: the engine's callback on every machine; the mark lives while the host's PDA spot is on the object
M.object(950, vec(30, 0, 0))
M.spots["secondary_task_location@950"] = "x"
fire(M, "coop_death_marker", 501, 950, "corpse")
M.object(951, vec(31, 0, 0))
fire(M, "coop_death_marker", 503, 951, "drop")
run(1100, M)
list = MK.list()
local deaths = by_kind(list, "death")
local d1 = by_kind(deaths, "death", "state", "corpse")[1]
check(#deaths == 2 and d1 and d1.label == "p1" and near(d1.pos.x, 30), "death marks: corpse (nick of the fallen) and drop")
check(by_kind(deaths, "death", "state", "drop")[1] ~= nil, "a drop mark before the host's spot came: kept for the grace time")
M.spots["secondary_task_location@950"] = nil
run(11000, M)
list = MK.list()
check(by_kind(by_kind(list, "death"), "death", "state", "corpse")[1] == nil, "the host's spot came and went (picked up / emptied): the mark goes")
-- the bag of a player on a map server's level: its spot may never reach this machine, the bag itself is here
local bag = by_kind(by_kind(list, "death"), "death", "state", "drop")[1]
check(bag ~= nil and near(bag.pos.x, 31), "a mark whose spot never came stays while its object stands")
M.objects[951] = nil
run(1100, M)
bag = by_kind(MK.list(), "death")[1]
check(bag ~= nil and near(bag.pos.x, 31), "too far to be online: the bag is where it was last seen")
M.object(951, vec(31, 0, 0)).is_inv_box_empty = function() return true end
run(1100, M)
check(#by_kind(MK.list(), "death") == 0, "the bag is emptied: the mark goes")
-- camp of another kind / level
M.camp = { kind = "arrival", level = "l01_escape", x = 7, y = 0, z = 9 }
run(1100, M)
local arrival = by_kind(MK.list(), "camp")[1]
check(arrival and arrival.state == "arrival" and near(arrival.pos.x, 7) and near(arrival.pos.z, 9), "an arrival point: the camp marker at its place")
M.camp = { kind = "arrival", level = "l02_garbage", x = 7, y = 0, z = 9 }
run(1100, M)
check(#by_kind(MK.list(), "camp") == 0, "an arrival point of another level: no marker")
M.camp = { kind = "campfire", source = 960, level = "l02_garbage" }
run(1100, M)
check(#by_kind(MK.list(), "camp") == 0, "a camp on another level: no marker")
M.camp = { kind = "campfire", source = 960, level = "l01_escape" }
run(1100, M)
check((by_kind(MK.list(), "camp")[1] or {}).state == "campfire", "campfire camp")
-- a mod's source
local calls = 0
local okadd = MK.add_source and MK.add_source("mymod", function()
	calls = calls + 1
	return { { key = "a", kind = "poi", pos = vec(1, 2, 3), color = { 10, 20, 30 }, label = "Hut" },
		{ key = "bad", kind = "poi" } } -- no position: dropped and counted
end)
check(okadd == true, "add_source accepts a mod's source")
calls = 0
for _ = 1, 62 do MK.list(); NOW = NOW + 16 end -- ~1 s of frames
local poi = by_kind(MK.list(), "poi")[1]
check(poi and poi.key == "mymod/a" and poi.label == "Hut" and poi.priority == 10, "mod marker: key prefixed with the source, default priority 10")
check(calls >= 8 and calls <= 11, "sources are asked ~10 times a second, not every frame (" .. calls .. ")")
check((MK.bad_count and MK.bad_count("mymod") or 0) > 0, "a marker without a position is dropped and counted")
MK.add_source("broken", function() error("boom") end)
run(300, M)
list = MK.list()
check(#by_kind(list, "ally") == 6 and (MK.error_count and MK.error_count("broken") or 0) > 0, "a failing source is counted, the others still come")
check(count_log(M, "broken") >= 1 and count_log(M, "broken") <= 2, "a failing source is logged once, not every refresh")
MK.remove_source("broken")
MK.remove_source("mymod")
-- outside a session: tasks and camps stay, allies and pings go
M.active = false
run(1100, M)
list = MK.list()
check(#by_kind(list, "ally") == 0 and #by_kind(list, "task") == 2 and #by_kind(list, "camp") == 1, "single player: tasks and camp, no allies")
M.active = true

-- ================================================================ 3. the compass bar
print("== compass")
NET = {}
NOW = 300000
M = machine(2)
M.players = {
	{ id = 0, nick = "player_a", avatar_id = 500, is_self = false },
	{ id = 1, nick = "Guest", avatar_id = 501, is_self = false },
	{ id = 2, nick = "me", avatar_id = 0, is_self = true },
}
look(247)
M.object(500, at(255, 26)) -- 8 deg right of the centre (the mockup has 11: outside the 10 deg of the spec)
M.object(501, at(30, 71))
status(M, 0, "alive", 0.86)
status(M, 1, "down", 0.18, 42)
M.env.task_manager = { get_task_manager = function() return M.tm end }
M.tm = { task_info = {
	a = { t = task(true), current_target = 900, status = "selected" },
	b = { t = task(false), current_target = 901, status = "normal" },
} }
M.object(900, at(212, 312))
M.object(901, at(296, 150, 20)) -- 20 m above
-- the Visor atlas is there (coop_hud_compass checks ui\coop\ui_coop_hud3.dds once per window)
M.env.getFS = function() return { exist = function(_, root, name) if root == "$game_textures$" and name == M.env.coop_hud_compass.ATLAS .. ".dds" then return 1 end end } end
run(400, M)
local W = M.compass.get_window and M.compass.get_window()
check(W ~= nil and M.hud[W] == true, "compass window on the HUD")
local miss_c, miss_o = {}, {}
for _, m in ipairs(MISSING) do if m:find("ui_coop_compass", 1, true) then miss_c[#miss_c + 1] = m else miss_o[#miss_o + 1] = m end end
check(#miss_c == 0, "compass built from the XML (missing: " .. table.concat(miss_c, ", ") .. ")")
check(#miss_o == 0, "cards built from the XML (missing: " .. table.concat(miss_o, ", ") .. ")")
local KX = 1024 * DEV.height / (768 * DEV.width) -- px@768 -> units across
local LA = M.env.coop_hud_layout.get()
-- Visor arc (TZ 6.13): x = cx + R sin th (* kx), y = y0 + sag (1 - cos th); th = rel * 82 / (fov / 2)
local function arc_x(rel, f) return 512 + LA.arc_r * math.sin(math.rad(rel * LA.arc_half / ((f or 160) / 2))) * KX end
local function arc_y(rel, f) return LA.arc_y0 + LA.arc_sag * (1 - math.cos(math.rad(rel * LA.arc_half / ((f or 160) / 2)))) end
if W then
	check(W.h3 == true, "the Visor atlas found (getFS stub): coop_h3_* icons")
	check(W.heading and W.heading.text == "247" .. string.char(176), "heading text 247 deg (" .. tostring(W.heading and W.heading.text) .. ")")
	check(near(LA.arc_r, 372 * 768 / 1080, 0.1) and near(LA.arc_y0, 64 * 768 / 1080, 0.1) and near(LA.arc_sag, 21 * 768 / 1080, 0.1)
		and LA.arc_half == 82, "arc numbers of the design (R 372, y0 64, sag 21 px at 1080, +-82 deg)")
	-- the plate: #0C0D0A at a_shade 0.25 (calm)
	check(W.bg.tcolor == M.env.GetARGB(64, 12, 13, 10), "plate #0C0D0A at ~0.25 (" .. tostring(alpha_of(W.bg.tcolor)) .. ")")
	-- the line: segments along the arc, rotated, warm white
	local segs_on, seg_ok = 0, true
	for i, s in ipairs(W.segs or {}) do
		if s.visible then
			segs_on = segs_on + 1
			local r, g, b = rgb_of(s.tcolor)
			seg_ok = seg_ok and r == 241 and g == 236 and b == 223 and s.heading_on
		end
	end
	check(segs_on >= 38 and seg_ok, "the arc line: rotated warm-white segments (" .. segs_on .. ")")
	local s1_, sN = W.segs[1], W.segs[#W.segs]
	check(s1_.heading > 0 and sN.heading < 0 and near(s1_.y, sN.y, 1e-6) and s1_.y > W.segs[#W.segs / 2].y,
		"the arc bends down to both ends, symmetric, segments follow the slope")
	local function shown_letter(deg) local t = W.letters and W.letters[deg] return t and t.visible and t end
	local sw = shown_letter(225)
	check(shown_letter(180) and sw and shown_letter(270) and shown_letter(315) and not shown_letter(0) and not shown_letter(90),
		"letters on screen: S SW W NW")
	check(sw and near(sw.x + sw.w / 2, arc_x(225 - 247), 2) and sw.y + sw.h / 2 < arc_y(225 - 247), "SW at its angle, above the arc")
	local lr, lg, lb = rgb_of(W.letters[225].color)
	check(lr == 241 and lg == 236 and lb == 223, "letters warm white #F1ECDF")
	check(alpha_of(W.letters[270].color) > alpha_of(W.letters[225].color), "N E S W brighter than the in-between letters")
	-- calm: ticks every 15 deg only (167..327: 180, 195 ... 315), perpendicular to the arc, no numbers
	local nt, left_pos, right_neg = 0, true, true
	for _, t in ipairs(W.ticks or {}) do
		if t.visible then
			nt = nt + 1
			local cxk = t.x + t.w / 2
			if cxk < 500 and not (t.heading > 0) then left_pos = false end
			if cxk > 524 and not (t.heading < 0) then right_neg = false end
		end
	end
	check(nt == 10, "calm: a tick every 15 deg: 10 in the field (" .. nt .. ")")
	check(left_pos and right_neg, "ticks turned with the arc (left / right in opposite directions)")
	local dg = 0
	for _, d in ipairs(W.digits or {}) do if d.visible then dg = dg + 1 end end
	check(dg == 0, "calm: no numbers on the scale")
	check(W.center.visible ~= false and near(W.center.x + W.center.w / 2, 512, 0.01), "the centre line at the middle")
	-- markers
	local function slot(key_part)
		for _, s in ipairs(W.slots or {}) do
			if s.key and s.key:find(key_part, 1, true) and s.icon.visible then return s end
		end
	end
	dump("compass", flatten(W.root, W.root.x, W.root.y))
	local s0 = slot("ally:0")
	check(s0 and s0.icon.texture == "coop_h3_ally", "ally: the Visor icon")
	local sc8 = 0.64 + 0.36 * math.cos(math.rad(8 * 82 / 80))
	check(s0 and near(s0.icon.h, LA.arc_icon_ally * sc8, 0.01) and near(s0.icon.h, 22 * 768 / 1080 * sc8, 0.1), "ally icon 22 px at 1080 (" .. tostring(s0 and s0.icon.h) .. ")")
	check(s0 and alpha_of(s0.icon.tcolor) >= 254 and select(1, rgb_of(s0.icon.tcolor)) == 217, "ally: full alpha, in his colour (sand)")
	local x0 = s0 and (s0.icon.x + s0.icon.w / 2) or 0
	check(near(x0, arc_x(255 - 247), 1.5), "ally at his bearing on the arc (x " .. string.format("%.1f", x0) .. ")")
	check(s0 and s0.icon.y > arc_y(8) and s0.stem.visible, "icons hang under the arc on a stem")
	check(s0 and s0.label.visible and s0.label.text == "player_a" and s0.info.visible and s0.info.text == "26 m",
		"ally in the focus (8 deg): nick, then distance (" .. tostring(s0 and s0.label.text) .. " / " .. tostring(s0 and s0.info.text) .. ")")
	local s1 = slot("ally:1")
	check(s1 and s1.icon.texture == "coop_h3_ally_down", "downed ally: the down icon")
	check(s1 and s1.side.visible and s1.side.texture == "coop_hud_tri_right" and s1.icon.x + s1.icon.w / 2 > arc_x(75),
		"downed ally behind on the right: pinned to the right end with an arrow")
	check(s1 and not s1.label.visible and not s1.info.visible, "a pinned marker has no label")
	local a_s1 = s1 and alpha_of(s1.icon.tcolor)
	run(240, M)
	check(s1 and alpha_of(s1.icon.tcolor) ~= a_s1, "downed ally pulses")
	local st = slot("task:a")
	check(st and st.icon.texture == "coop_h3_task_active" and same_rgb({ rgb_of(st.icon.tcolor) }, 241, 236, 223),
		"active task: sight icon, warm white")
	check(st and not st.label.visible and not st.info.visible, "active task off the focus: icon only (R56)")
	check(st and math.abs(alpha_of(st.icon.tcolor) - 64) <= 3, "level 1 off the focus, 310 m (past fade_ref_m 300): a_main 0.72 x 0.35 (" .. tostring(st and alpha_of(st.icon.tcolor)) .. ")")
	check(not slot("task:b"), "other task 49 deg off: level 2, not shown out of the +-20 deg look window")
	-- height: the other task is 20 m above; turn to it: it shows, with the distance and an up arrow
	look(296)
	run(300, M)
	local so = slot("task:b")
	check(so and so.icon.texture == "coop_h3_task_other" and so.info.visible and so.updown.visible and so.updown.texture == "coop_hud_tri_up",
		"looked at: other task with its distance and an up arrow")
	look(247)
	run(300, M)
	-- draw order: the higher priority is attached later (drawn on top)
	local i0, i1
	for i, s in ipairs(W.slots) do if s == s0 then i0 = i end if s == s1 then i1 = i end end
	check(i0 and i1 and i1 > i0, "a downed ally draws above an ally")
	-- interpolation: the ally moves 10 m sideways; the icon follows over a few frames
	local before = s0.icon.x
	M.objects[500]._p = at(265, 26)
	run(120, M) -- the next marker refresh
	local mid = s0.icon.x
	run(500, M)
	local after = s0.icon.x
	local target = arc_x(265 - 247) - s0.icon.w / 2
	check(mid > before and mid < after - 0.5 and near(after, target, 1.5), "movement is interpolated over frames (" ..
		string.format("%.1f -> %.1f -> %.1f, target %.1f", before, mid, after, target) .. ")")
	check(not s0.label.visible and not s0.info.visible, "ally 18 deg off: out of the focus, icon only")
	-- fade in / out (a level-2 marker within the look window)
	M.tm.task_info.c = { t = task(false), current_target = 902, status = "normal" }
	M.object(902, at(250, 80))
	run(112, M)
	local sc = slot("task:c")
	local fa = sc and alpha_of(sc.icon.tcolor) or 255
	run(300, M)
	check(sc and fa < alpha_of(sc.icon.tcolor), "a new marker fades in (" .. tostring(fa) .. " -> " .. tostring(sc and alpha_of(sc.icon.tcolor)) .. ")")
	M.tm.task_info.c = nil
	run(112, M)
	check(sc and sc.icon.visible, "a gone marker fades out, not cut")
	run(300, M)
	check(not (sc and sc.icon.visible and sc.key and sc.key:find("task:c", 1, true)), "faded out after ~150 ms")
	-- labels never overlap: the ally back in the focus, a ping right next to him: the ping's label wins
	M.objects[500]._p = at(255, 26)
	local ping_m = { key = "p", kind = "ping", pos = at(257, 30), color = { 217, 177, 96 }, priority = 50 }
	M.markers.add_source("t", function() return { ping_m } end)
	run(700, M)
	local sp = slot("t/p")
	check(sp and sp.icon.texture == "coop_h3_ping" and not sp.core.visible, "ping: the Visor icon (no separate dot)")
	check(sp and sp.info.visible and not s0.label.visible and not s0.info.visible, "ping next to the ally: the ping's label shows, the ally's is hidden")
	-- a fresh ping shows its distance off the focus for 3 s
	ping_m.pos, ping_m.born = at(277, 30), NOW
	run(300, M)
	check(sp.info.visible and sp.info.text == "30 m", "fresh ping 30 deg off: distance for 3 s (" .. tostring(sp.info.text) .. ")")
	run(3000, M)
	check(not sp.info.visible, "after 3 s: icon only")
	M.markers.remove_source("t")
	-- detail (coop_hud_depth.detail, Tab): every 5 deg tick, numbers, every kind with labels
	local DEP = { dx = 0, dy = 0, tilt = 0, det = true }
	M.env.coop_hud_depth = { offset = function(l) if l == "far" then return DEP.dx, DEP.dy end return 0, 0 end,
		tilt = function() return DEP.tilt end, detail = function() return DEP.det end }
	run(700, M)
	nt, dg = 0, 0
	for _, t in ipairs(W.ticks) do if t.visible then nt = nt + 1 end end
	for _, d in ipairs(W.digits) do if d.visible then dg = dg + 1 end end
	check(nt == 32, "detail: a tick every 5 deg (" .. nt .. ")")
	check(dg == 4, "detail: numbers of the scale at 15 deg, not at the letters, not near the centre: 195 210 285 300 (" .. dg .. ")")
	local sb = slot("task:b")
	check(sb and sb.info.visible, "detail: the other task 49 deg off is shown with its distance")
	check(W.bg.tcolor == M.env.GetARGB(84, 12, 13, 10), "detail: plate at 0.33")
	DEP.det = false
	run(700, M)
	check(not slot("task:b"), "detail released: back to the calm view")
	-- depth: the whole compass on the far layer, the ends of the arc sway in opposite directions
	DEP.dx, DEP.dy, DEP.tilt = 3, -2, 1.5
	run(100, M)
	check(near(W.root.x, 3) and near(W.root.y, -2), "depth: the compass moves by offset('far')")
	local l_y, r_y = W.segs[1].y, W.segs[#W.segs].y
	check(l_y < r_y - 2, "depth: tilt raises the left end and lowers the right one (" .. string.format("%.2f / %.2f", l_y, r_y) .. ")")
	M.env.coop_hud_depth = nil
	run(100, M)
	check(near(W.root.x, 0) and near(W.root.y, 0) and near(W.segs[1].y, W.segs[#W.segs].y, 1e-6), "no depth module: no movement")
	-- FOV option
	M.objects[500]._p = at(265, 26)
	run(600, M)
	M.compass.set_fov(120)
	run(200, M)
	check(near(s0.icon.x + s0.icon.w / 2, arc_x(265 - 247, 120), 1.5), "FOV 120: the ally moves outwards")
	M.compass.set_fov(160)
	-- hidden with the main HUD, removed when switched off
	M.hud_shown = false
	run(150, M)
	check(not W.root.visible, "hidden with the main HUD (inventory, PDA)")
	M.hud_shown = true
	run(150, M)
	check(W.root.visible, "back with the HUD")
	M.compass.set_enabled(false)
	run(100, M)
	check(M.hud[W] == nil and M.compass.get_window() == nil, "switched off: the window goes")
	M.compass.set_enabled(true)
	run(100, M)
	check(M.compass.get_window() ~= nil, "switched on again")
	-- single player: the compass stays (tasks)
	M.active = false
	run(1200, M)
	W = M.compass.get_window()
	local any_task, any_ally = false, false
	for _, s in ipairs(W and W.slots or {}) do
		if s.icon.visible and s.key then
			if s.key:find("task:", 1, true) then any_task = true end
			if s.key:find("ally:", 1, true) then any_ally = true end
		end
	end
	check(W and any_task and not any_ally, "single player: the compass shows tasks, no allies")
	M.active = true
	-- frame time counter for coop_status
	M.hudm.print_status()
	check(count_log(M, "hud v2: frame") >= 1, "coop_status line with the HUD frame time")
end

-- ================================================================ 4. ping
print("== ping")
NET = {}
NOW = 400000
local H = machine(0)
local CL = machine(2)
local roster = {
	{ id = 0, nick = "hosty", avatar_id = 500 },
	{ id = 2, nick = "guest", avatar_id = 502 },
}
local function roster_for(Mx)
	local l = {}
	for _, p in ipairs(roster) do
		l[#l + 1] = { id = p.id, nick = p.nick, avatar_id = (p.id == Mx.peer) and 0 or p.avatar_id, is_self = p.id == Mx.peer }
	end
	return l
end
H.players, CL.players = roster_for(H), roster_for(CL)
H.object(502, vec(5, 0, 5))
CL.object(500, vec(0, 0, 0))
look(0)
CL.binds[MOUSE_5] = CHAT_TEAM
H.binds[MOUSE_5] = CHAT_TEAM
run(200)
-- target point: the hit point, or 300 m along the view when nothing is hit within 300 m
CL.target_dist, CL.target_pos = 50, vec(0, 0, 50)
local tp = CL.ping.target_point and CL.ping.target_point()
check(tp and near(tp.z, 50), "target: what the camera hits")
CL.target_dist = 0
tp = CL.ping.target_point()
check(tp and near(tp.z, 300) and near(tp.y, 1.7), "nothing hit: 300 m along the view")
CL.target_dist, CL.target_pos = 500, vec(0, 0, 500)
tp = CL.ping.target_point()
check(tp and near(tp.z, 300), "hit beyond 300 m: 300 m along the view")
-- the key
CL.target_dist, CL.target_pos = 40, vec(0, 0, 40)
fire(CL, "on_key_press", MOUSE_5)
local req
for _, e in ipairs(CL.sent) do if e.name == "core.ping_req" then req = e end end
check(req and req.target == 0, "ping key: a request to the host")
run(32)
local hp = H.ping.active()
local cp = CL.ping.active()
check(#hp == 1 and hp[1].peer == 2 and near(hp[1].pos.z, 40), "host keeps the client's ping")
check(#cp == 1 and cp[1].peer == 2, "the author gets it back from the host")
check(#CL.sounds >= 1 and #H.sounds >= 1, "a quiet click on arrival")
local relayed = 0
for _, e in ipairs(H.sent_all or {}) do if e.name == "core.ping" and e.target == -1 then relayed = relayed + 1 end end
check(relayed == 1, "host relays to everybody")
-- client limit
local ok, why = CL.ping.request()
check(ok == false and why == "rate", "second ping within 2 s: refused by the client (" .. tostring(why) .. ")")
run(2000)
ok = CL.ping.request()
check(ok == true, "after 2 s: sent")
run(32)
check(#H.ping.active() == 2, "two pings live")
-- host limit (a client without its own limit)
H.handlers["core.ping_req"](H.env.coop_main.encode({ x = 1, y = 0, z = 1, l = "l01_escape" }), 2)
check(#H.ping.active() == 2, "host: a request within 2 s of the last one is dropped")
-- bad requests
local n0 = #H.ping.active()
NOW = NOW + 2100
H.handlers["core.ping_req"](H.env.coop_main.encode({ x = 1e9, y = 0, z = 1, l = "l01_escape" }), 2)
H.handlers["core.ping_req"](H.env.coop_main.encode({ x = 1, y = 0, z = 1, l = "l02_garbage" }), 2)
H.handlers["core.ping_req"](H.env.coop_main.encode({ y = 0, z = 1, l = "l01_escape" }), 2)
check(#H.ping.active() == n0, "bad coordinates / another level / no x: not on the host's screen")
-- split levels: the author stands on a map server's level, the host's process relays what it cannot show
run(2050)
local relays = #(H.sent_all or {})
local cn = #CL.ping.active()
H.handlers["core.ping_req"](H.env.coop_main.encode({ x = 7, y = 0, z = 7, l = "l02_garbage" }), 2)
run(32)
local far_relay
for i = relays + 1, #(H.sent_all or {}) do
	local e = H.sent_all[i]
	if e.name == "core.ping" then far_relay = H.env.coop_main.decode(e.payload) end
end
check(far_relay and far_relay.p == 2 and far_relay.l == "l02_garbage", "a ping of another level goes out with its level")
check(#H.ping.active() == n0, "and stays off the host's screen")
check(#CL.ping.active() == cn, "a player elsewhere does not see it")
CL.level = "l02_garbage"
CL.handlers["core.ping"](CL.env.coop_main.encode({ x = 7, y = 0, z = 7, p = 2, n = far_relay and far_relay.n or 1, l = "l02_garbage" }), 0)
check(#CL.ping.active() == cn + 1, "its author on that level sees it")
CL.level = nil
CL.ping.clear()
H.ping.clear()
run(2050)
CL.ping.request()
run(32)
run(2050)
CL.ping.request()
run(32)
-- a client takes pings only from the host
CL.handlers["core.ping"](CL.env.coop_main.encode({ x = 1, y = 0, z = 1, p = 3, n = 1, l = "l01_escape" }), 3)
check(#CL.ping.active() == 2, "a client ignores a ping that did not come from the host")
-- the host's own ping
H.target_dist, H.target_pos = 10, vec(10, 0, 0)
fire(H, "on_key_press", MOUSE_5)
run(32)
check(#H.ping.active() == 3 and #CL.ping.active() == 3, "host's own ping: kept and sent to everybody")
-- at most 3 pings per author
for _ = 1, 2 do
	run(2050)
	CL.ping.request()
end
run(32)
local mine = 0
for _, p in ipairs(H.ping.active()) do if p.peer == 2 then mine = mine + 1 end end
check(mine == 3, "at most 3 live pings per author (" .. mine .. ")")
-- on the compass with the highest priority
local pm = by_kind(CL.markers.refresh(), "ping", "peer", 2)
check(#pm >= 1 and pm[1].priority == 50 and pm[1].color[1] == select(1, CL.allies.color(2)), "ping marker: priority 50, in the author's colour")
-- in the world: a ring over the point
CL.w2ui = function(p) return { x = 512, y = 300 } end
run(50)
local WW = CL.ping.get_world_window and CL.ping.get_world_window()
local shown = 0
for _, r in ipairs(WW and WW.rings or {}) do if r.visible then shown = shown + 1 end end
check(WW and shown >= 1, "a ring over the pinged point (game.world2ui)")
local r1 = WW and WW.rings[1]
check(r1 and near(r1.x + r1.w / 2, 512, 0.5) and near(r1.y + r1.h / 2, 300, 0.5), "ring centred on the projected point")
check(WW and WW.labels[1].visible and WW.labels[1].text:find(" m", 1, true), "distance under the ring")
CL.w2ui = function() return { x = -9999, y = 0 } end
run(50)
shown = 0
for _, r in ipairs(WW and WW.rings or {}) do if r.visible then shown = shown + 1 end end
check(shown == 0, "off screen: no ring")
-- lifetime
run(21000)
check(#H.ping.active() == 0 and #CL.ping.active() == 0, "20 s later every ping is gone")
-- outside a session
CL.active = false
run(32)
ok, why = CL.ping.request()
check(ok == false and why == "off", "single player: no ping")
CL.active = true

-- ================================================================ 5. team panel (variant B: rows bottom left)
print("== team panel")
NET = {}
NOW = 500000
M = machine(2)
-- the Visor atlas is there: coop_h3_* (test_allies / test_core run without it: the HUD v2 ids)
M.env.getFS = function() return { exist = function(_, root, name) if root == "$game_textures$" and name == "ui\\coop\\ui_coop_hud3.dds" then return 1 end end } end
M.players = {
	{ id = 0, nick = "player_a", avatar_id = 500, is_self = false },
	{ id = 1, nick = "Guest", avatar_id = 501, is_self = false },
	{ id = 2, nick = "me", avatar_id = 0, is_self = true },
	{ id = 3, nick = "p3", avatar_id = 503, is_self = false },
}
look(0)
M.object(500, at(90, 26))
M.object(501, at(180, 71))
M.object(503, at(270, 15))
status(M, 0, "alive", 0.86)
status(M, 1, "alive", 0.18)
status(M, 3, "alive", 1)
run(600, M)
local P
for w in pairs(M.hud) do if w.team_panel then P = w end end
check(P ~= nil, "team panel on the HUD")
local function fill_w(r, part)
	local w = 0
	for _, s in ipairs(r.segs) do if s[part or "fill"].e.visible then w = w + s[part or "fill"].e.w end end
	return w
end
local U = 768 / 1080 -- Visor sizes are px at 1080
local SEG = 38 * U * KX
local PITCH = 58 * U
if P then
	local r1, r2, r3 = P.rows[1], P.rows[2], P.rows[3]
	check(r1.base.e.visible and r2.base.e.visible and r3.base.e.visible and not P.rows[4].base.e.visible, "one row per other player")
	check(r1.name.e.text == "player_a" and r2.name.e.text == "Guest" and r3.name.e.text == "p3", "sorted by peer: host on top")
	check(near(r1.base.e.x, 18 * KX) and near(r1.base.e.y, 20) and near(r2.base.e.y, 20 + PITCH) and near(r3.base.e.y, 20 + 2 * PITCH)
		and near(r2.base.e.x, r1.base.e.x) and near(r3.base.e.x, r1.base.e.x),
		"top left, rows straight under each other 58 px apart (R61: no stair)")
	check(r1.bracket.e.tcolor % 16777216 == M.allies.argb(0) % 16777216 and r1.bracket.e.texture == "coop_h3_bracket_l"
		and near(r1.bracket.e.w, 8 * U * KX) and near(r1.bracket.e.h, 42 * U) and alpha_of(r1.bracket.e.tcolor) == 255,
		"the [ in his colour, full brightness")
	local nr, ng, nb = rgb_of(r1.name.e.color)
	check(nr == 247 and ng == 244 and nb == 236 and alpha_of(r1.name.e.color) == 255 and r1.name_sh.e.text == "player_a"
		and select(1, rgb_of(r1.name_sh.e.color)) == 0, "nick white (#F7F4EC) with a shadow")
	check(r1.host.e.visible and r1.host.e.texture == "coop_h3_host_star" and not r2.host.e.visible, "host star on the host only")
	check(r1.host.e.tcolor and r1.host.e.tcolor % 16777216 == M.allies.argb(0) % 16777216, "the star in the host's colour")
	check(r1.dist.e.text == "26 m" and r1.dist.e.x > r1.host.e.x and r2.dist.e.text == "71 m", "distance after the nick (" .. r1.dist.e.text .. ")")
	check(near(r1.dist.e.x + r1.dist.e.w, 222 * U * KX) and near(r2.dist.e.x + r2.dist.e.w, 222 * U * KX), "the metres end at 222 px")
	check(r1.arrow.e.texture == "coop_h3_needle" and r1.arrow.e.x > r1.dist.e.x, "the needle right of the metres")
	check(near(r1.arrow.e.heading, -math.pi / 2, 0.02) and near(math.abs(r2.arrow.e.heading), math.pi, 0.02) and near(r3.arrow.e.heading, math.pi / 2, 0.02),
		"direction arrow turned relative to the camera (right / behind / left)")
	look(90)
	run(50, M)
	check(near(r1.arrow.e.heading, 0, 0.02), "the arrow follows the camera every frame")
	look(0)
	-- health: 4 segments of 25 %, 38x3, 4 apart, 33 px down
	local s1, s2 = r1.segs[1], r1.segs[2]
	check(near(s1.bg.e.w, SEG) and near(s1.bg.e.h, 3 * U) and near(s2.bg.e.x - s1.bg.e.x, 42 * U * KX) and near(s1.bg.e.y, 33 * U),
		"segments 38x3 px, 4 px apart, under the nick")
	check(alpha_of(s1.bg.e.tcolor) == 46 and select(1, rgb_of(s1.bg.e.tcolor)) == 244, "the empty part white at ~0.18")
	check(near(fill_w(r1), SEG * 4 * 0.86, 0.05) and near(r1.segs[4].fill.e.w, SEG * 0.44, 0.05), "86 %: three full segments and 0.44 of the fourth")
	check(select(1, rgb_of(r1.segs[1].fill.e.tcolor)) == 244, "fill white")
	local r_, g_, b_ = rgb_of(r2.segs[1].fill.e.tcolor)
	check(r_ == 226 and g_ == 58 and b_ == 48 and not r2.segs[2].fill.e.visible, "18 %: red, under one segment")
	check(not r1.icon.e.visible and not r1.timer.e.visible, "a well player: no icon, no words")
	check(not r1.head.e.visible and not r1.pulses[1].e.visible, "a well player: no beats (owner: only a dying row moves)")
	-- healed: the segments just follow (no flash: the owner 2026-11-23)
	status(M, 1, "alive", 0.5)
	run(600, M)
	check(r2.segs[1].flash == nil and near(fill_w(r2), SEG * 2, 0.05), "healed 18 -> 50 %: two segments, no flash")
	-- down: the segments are the bleed-out timer
	status(M, 1, "down", 0.01, 42)
	run(600, M)
	local rows_all = {}
	for _, rr in ipairs(P.rows) do if rr.base.e.visible then flatten(rr.base.e, rr.base.e.x, rr.base.e.y, rows_all) end end
	dump("team", rows_all)
	local w0 = fill_w(r2)
	r_, g_, b_ = rgb_of(r2.segs[1].fill.e.tcolor)
	check(r_ == 226 and near(w0, SEG * 4, 1.5), "down: red full bar at the start of the bleed-out (" .. string.format("%.1f", w0) .. ")")
	check(r2.icon.e.visible and r2.icon.e.texture == "coop_h3_ally_down" and r2.icon.e.tcolor % 16777216 == M.allies.argb(1) % 16777216,
		"the ally_down badge in his colour right of the segments")
	check(r2.timer.e.visible and r2.timer.e.text:match("^0:4[12]$") and r2.timer.e.x < r2.icon.e.x
		and select(1, rgb_of(r2.timer.e.color)) == 226, "0:42 in red before the badge (" .. r2.timer.e.text .. ")")
	local beats, frame_ok = 0, true
	for _, b in ipairs(r2.pulses) do
		if b.e.visible then
			beats = beats + 1
			frame_ok = frame_ok and (b.e.texture or ""):match("^coop_h3_pulse_[0-7]$") ~= nil and select(1, rgb_of(b.e.tcolor)) == 226
		end
	end
	check(beats >= 1 and frame_ok and r2.head.e.visible, "the dying heart beats over the segments (" .. beats .. " beats, coop_h3_pulse_*)")
	local hx = r2.head.e.x
	local ta = alpha_of(r2.timer.e.color)
	run(300, M)
	check(hx ~= r2.head.e.x and ta ~= alpha_of(r2.timer.e.color) and alpha_of(r2.bracket.e.tcolor) == 255,
		"the sweep runs, the timer pulses at 1 Hz, the bracket stays at full brightness")
	run(10000, M)
	status(M, 1, "down", 0.01, 32) -- he keeps reporting (a status older than 15 s is "no signal")
	run(10400, M)
	local w1 = fill_w(r2)
	check(w1 < w0 * 0.55 and w1 > w0 * 0.4 and r2.segs[1].fill.e.visible and not r2.segs[4].fill.e.visible,
		"half the time gone: the red melted right to left to about half (" .. string.format("%.1f of %.1f", w1, w0) .. ")")
	-- part 2 seam: being revived fills the red in the reviver's colour
	M.hudm.set_revive(1, 0.5, 0)
	run(50, M)
	local ov = fill_w(r2, "over")
	r_ = rgb_of(r2.segs[1].over.e.tcolor)
	check(near(ov, w1 * 0.5, 2) and r_ == 217, "set_revive(peer, 0.5, host): half of the red in the host's colour (" .. string.format("%.1f", ov) .. ")")
	check(r2.icon.e.texture == "coop_h3_ally_revive" and not r2.head.e.visible and not r2.pulses[1].e.visible
		and alpha_of(r2.timer.e.color) == 255, "being revived: ally_revive, no beats, the timer steady")
	M.hudm.set_revive(1, nil)
	-- back on his feet: no flash, the beats stop
	status(M, 1, "alive", 0.3)
	run(600, M)
	check(not r2.icon.e.visible and not r2.timer.e.visible and not r2.head.e.visible, "badge, timer and beats gone")
	-- dead / returning
	status(M, 1, "dead", 0)
	run(600, M)
	r_, g_, b_ = rgb_of(r2.segs[1].fill.e.tcolor)
	check(r_ == 120 and g_ == 120 and near(fill_w(r2), SEG * 4, 0.5) and r2.icon.e.texture == "coop_h3_ally_dead"
		and select(1, rgb_of(r2.bracket.e.tcolor)) == 142, "dead: grey segments and bracket, ally_dead")
	check(not r2.timer.e.visible, "no respawn time known: no timer")
	local resp_end = NOW + 21000
	M.env.coop.respawn_left = function(id) return id == 501 and math.max(0, resp_end - NOW) or nil end
	status(M, 1, "respawn", 1)
	run(600, M)
	local o0 = fill_w(r2, "over")
	run(10000, M)
	local o1 = fill_w(r2, "over")
	r_ = rgb_of(r2.segs[1].over.e.tcolor)
	check(o1 > o0 and near(o1, SEG * 4 * 10.6 / 21, 6) and r_ == 244, "the respawn countdown fills the grey back in white (" ..
		string.format("%.1f -> %.1f", o0, o1) .. ")")
	check(r2.timer.e.visible and r2.timer.e.text:match("^0:1%d$"), "returning timer (" .. r2.timer.e.text .. ")")
	M.env.coop.respawn_left = nil
	-- spectating, sleeping, no signal
	status(M, 1, "spec", 1)
	run(600, M)
	check(r2.icon.e.texture == "coop_h3_ally_spectator" and select(1, rgb_of(r2.segs[1].fill.e.tcolor)) == 120, "spectating: eye, grey segments")
	status(M, 1, "alive", 1)
	M.rest[501] = "sleeping"
	run(600, M)
	check(r2.icon.e.visible and r2.icon.e.texture == "coop_h3_sleep", "sleeping: the sleep badge")
	local ba = alpha_of(r2.segs[1].fill.e.tcolor)
	run(750, M)
	local bb = alpha_of(r2.segs[1].fill.e.tcolor)
	check(ba == 255 and bb == 255, "sleeping: the segments stand still at full brightness (" .. ba .. " -> " .. bb .. ")")
	M.rest[501] = nil
	run(16000, M)
	check(r1.icon.e.visible and r1.icon.e.texture == "coop_h3_ally_offline", "status stopped coming: amber ally_offline")
	r_, g_, b_ = rgb_of(r1.icon.e.tcolor)
	check(r_ > 200 and g_ > 120 and g_ < 200 and b_ < 100, "the ! is amber")
	check(alpha_of(r1.name.e.color) <= 130, "the nick dimmed")
	status(M, 0, "alive", 1)
	status(M, 1, "alive", 1)
	status(M, 3, "alive", 1)
	run(600, M)
	-- F3 T13: a tent for 10 s after his checkpoint changed
	local at_cp = NOW
	M.env.coop_checkpoints = { last_update = function(id) return id == 501 and at_cp or nil end }
	run(600, M)
	r_, g_, b_ = rgb_of(r2.icon.e.tcolor)
	check(r2.icon.e.visible and r2.icon.e.texture == "coop_h3_camp" and r_ == 146 and g_ == 190, "checkpoint changed: a sage tent (no words)")
	run(10000, M)
	check(not r2.icon.e.visible, "10 s later it is gone")
	M.env.coop_checkpoints = nil
	-- R61 / R67: the whole panel on coop_hud_depth's near layer, one block, whole pixels; no module: no offset
	local y1, y2 = r1.base.e.y, r2.base.e.y
	check(near(P.root.e.x, 0) and near(P.root.e.y, 0), "no coop_hud_depth: the panel stands still")
	local layers = {}
	M.env.coop_hud_depth = { offset = function(l) layers[l] = true if l == "near" then return 5.3, -2.2 end return 0, 0 end,
		tilt = function() return 0 end, detail = function() return false end }
	run(50, M)
	check(layers.near and near(P.root.e.x, 10 * 1024 / 1920) and near(P.root.e.y, -3 * 768 / 1080),
		"near layer: the root moves (5.3, -2.2) rounded to whole pixels (" .. tostring(P.root.e.x) .. ", " .. tostring(P.root.e.y) .. ")")
	check(r1.base.e.y == y1 and r2.base.e.y == y2 and near(r2.base.e.y - r1.base.e.y, PITCH), "the rows never move against each other")
	M.env.coop_hud_depth = { offset = function() error("boom") end }
	run(50, M)
	check(near(P.root.e.x, 0) and r1.base.e.visible, "a failing depth module: no offset, the panel stays")
	M.env.coop_hud_depth = nil
	run(50, M)
	-- switches and visibility
	M.hudm.set_party_enabled(false)
	run(100, M)
	check(not r1.base.e.visible, "panel switched off")
	M.hudm.set_party_enabled(true)
	run(600, M)
	M.hud_shown = false
	run(40, M)
	check(not r1.base.e.visible, "hidden with the main HUD")
	M.hud_shown = true
	M.active = false
	run(100, M)
	local still = false
	for w in pairs(M.hud) do if w.team_panel then still = true end end
	check(not still, "single player: no team panel")
	M.active = true
	run(600, M)
	for w in pairs(M.hud) do if w.team_panel then P = w end end
	r1, r3 = P.rows[1], P.rows[3]
	-- several resolutions: the same place in units, never stretched
	for _, res in ipairs({ { 1280, 720 }, { 1024, 768 }, { 2560, 1440 }, { 3440, 1440 } }) do
		DEV.width, DEV.height = res[1], res[2]
		run(600, M)
		local kx = 1024 * res[2] / (768 * res[1])
		check(near(r1.base.e.x, 18 * kx) and near(r1.base.e.y, 20) and near(r1.segs[1].bg.e.w, 38 * U * kx),
			("%dx%d: rows at x %.1f units, segments %.1f wide"):format(res[1], res[2], r1.base.e.x, r1.segs[1].bg.e.w))
	end
	DEV.width, DEV.height = 1920, 1080
	-- the owner's next "smaller": one line of [coop_hud_layout] in mod_system_coop.ltx
	check(INI.data.coop_hud_layout and INI.data.coop_hud_layout.team_x == "18" and INI.data.coop_hud_layout.bar_bg_alpha == "0.33",
		"mod_system_coop.ltx has [coop_hud_layout] with the defaults")
	INI.data.coop_hud_layout.team_x = "40"
	INI.data.coop_hud_layout.a_shade = "0.5"
	INI.data.coop_hud_layout.bar_top = "garbage"
	M.env.coop_hud_layout.reload()
	run(600, M)
	local Wc = M.compass.get_window()
	check(near(r1.base.e.x, 40 * KX, 0.01), "team_x = 40 in the ltx: the rows move right")
	INI.data.coop_hud_layout.team_top = "-1"
	M.env.coop_hud_layout.reload()
	run(600, M)
	check(near(r3.base.e.y + 42 * U, 590) and near(r1.base.e.y, 590 - 42 * U - 2 * PITCH),
		"team_top = -1: the old place, hanging from team_bottom (590) upwards")
	check(INI.data.coop_hud_layout.team_bottom == "590", "team_bottom stays in the ltx for that mode")
	INI.data.coop_hud_layout.team_top = "20"
	check(Wc and alpha_of(Wc.bg.tcolor) == 128 and near(Wc.bar_y, 45.5 - 21.5), "compass a_shade = 0.5 applied; a broken line keeps the default")
	INI.data.coop_hud_layout.team_x = "18"
	INI.data.coop_hud_layout.a_shade = "0.25"
	INI.data.coop_hud_layout.bar_top = "20"
	M.env.coop_hud_layout.reload()
end

-- ================================================================ 6. player options, key, Tactical Compass
print("== options")
NET = {}
NOW = 600000
M = machine(2)
local page = M.env.coop_menu_options.build_page()
local opts = {}
for _, gr in ipairs(page.gr) do
	if gr.id == "coop_player" then for _, o in ipairs(gr.gr) do opts[o.id] = o end end
end
check(opts.compass_hud and opts.compass_hud.type == "check" and opts.compass_hud.def == true, "player option: compass on/off (on)")
check(opts.party_hud and opts.party_hud.def == true, "player option: team panel on/off kept")
local fov = opts.compass_fov
local vals = {}
for _, c in ipairs(fov and fov.content or {}) do vals[#vals + 1] = c[1] end
check(fov and fov.type == "list" and fov.def == "160" and table.concat(vals, ",") == "120,160,200", "player option: compass field 120 / 160 / 200 (160)")
check(opts.ping_note and opts.ping_note.type == "desc", "player options: a line about the ping key")
M.options["coop/coop_player/compass_hud"] = false
M.options["coop/coop_player/compass_fov"] = "200"
M.env.coop_menu_options.apply_player_flags()
check(M.compass.is_enabled() == false and M.compass.get_fov() == 200, "options applied to the compass")
M.options["coop/coop_player/compass_hud"] = nil
M.env.coop_menu_options.apply_player_flags()
check(M.compass.is_enabled() == true, "absent option: compass on")
-- the key entry in Options > Controls > Common
local ins, groups = {}, { { kids = {} } }
local xobj = {
	query = function(_, q)
		if q == "group[name=kb_grp_common]" then return groups end
		if q == "command[id=kb_coop_ping]" then return ins end
		return {}
	end,
	insertFromXMLString = function(_, s) ins[#ins + 1] = s end,
}
M.env.modxml_coop_hud.on_xml_read()
fire(M, "on_xml_read", [[ui\ui_keybinding.xml]], xobj)
fire(M, "on_xml_read", [[ui\ui_keybinding.xml]], xobj)
fire(M, "on_xml_read", [[ui\ui_hud.xml]], xobj)
check(#ins == 1 and ins[1]:find('exe="chat_team"', 1, true) and ins[1]:find('id="kb_coop_ping"', 1, true), "Co-op: ping in the key list, once")
-- default binding: mouse 5 (free in GAMMA), once
M.binds = {}
fire(M, "actor_on_first_update")
check(M.console[1] == "bind chat_team kF8", "ping key bound to F8: mouse 5 is GAMMA's Free Zoom")
M.binds = {}
fire(M, "actor_on_first_update")
check(#M.console == 2, "another profile (its own user.ltx, the same axr_options.ltx) gets the key too")
M2 = machine(3)
M2.binds[66] = 55
fire(M2, "actor_on_first_update")
check(#M2.console == 0, "mouse 5 taken by something else: left unbound")
-- Tactical Compass adapter: TC installed and our compass off -> allies and pings go to tc_markers as companions
print("== tactical compass adapter")
NET = {}
NOW = 700000
M = machine(2)
M.players = {
	{ id = 0, nick = "hosty", avatar_id = 500, is_self = false },
	{ id = 2, nick = "me", avatar_id = 0, is_self = true },
}
M.object(500, vec(10, 0, 10))
local tcl = { list = {} }
local tc_m = {}
tc_m.list = tcl.list
function tc_m.add(id, spot, cat)
	tc_m.list[id] = tc_m.list[id] or {}
	tc_m.list[id][spot] = { id = id, spot = spot, category = cat }
end
function tc_m.remove(id, spot)
	if tc_m.list[id] then tc_m.list[id][spot] = nil if next(tc_m.list[id]) == nil then tc_m.list[id] = nil end end
end
function tc_m.drop_stale_spots()
	for id, spots in pairs(tc_m.list) do
		for spot in pairs(spots) do
			if M.env.level.map_has_object_spot(id, spot) == 0 then tc_m.remove(id, spot) end
		end
	end
end
local tc_u = { get_world_coordinates = function(id) return id == 77 and vec(7, 7, 7) or nil end }
M.env.tc_markers, M.env.tc_utils = tc_m, tc_u
run(300, M)
check(next(tc_m.list) == nil, "our compass on: nothing goes to Tactical Compass")
M.compass.set_enabled(false)
run(600, M)
check(tc_m.list[500] and tc_m.list[500].coop_hud_ally and tc_m.list[500].coop_hud_ally.category == "companion", "ally -> tc_markers.add(avatar, spot, 'companion')")
tc_m.drop_stale_spots()
check(tc_m.list[500] ~= nil, "Tactical Compass's stale-spot sweep keeps our entries")
M.target_dist, M.target_pos = 20, vec(0, 0, 20)
M.binds[MOUSE_5] = CHAT_TEAM
-- the session's host relays: here a ping comes from the host directly
M.handlers["core.ping"](M.env.coop_main.encode({ x = 0, y = 0, z = 20, p = 0, n = 1, l = "l01_escape" }), 0)
run(600, M)
local fake
for id, spots in pairs(tc_m.list) do if spots.coop_hud_ping then fake = id end end
check(fake and fake > 65535 and fake % 65536 == 65535, "ping -> a fake id the engine reads as 'no object' (" .. tostring(fake) .. ")")
local wp = fake and tc_u.get_world_coordinates(fake)
check(wp and near(wp.z, 20), "Tactical Compass gets the ping's position for the fake id")
check(near(tc_u.get_world_coordinates(77).x, 7), "other ids go to Tactical Compass's own lookup")
tc_m.drop_stale_spots()
check(fake and tc_m.list[fake] ~= nil, "the ping survives the stale sweep")
run(21000, M)
check(fake and tc_m.list[fake] == nil, "the ping leaves Tactical Compass when it expires")
M.compass.set_enabled(true)
run(300, M)
check(next(tc_m.list) == nil, "our compass back on: our entries leave Tactical Compass")
M.compass.set_enabled(false)
M.active = false
run(600, M)
check(next(tc_m.list) == nil, "single player: no allies in Tactical Compass")

-- ================================================================ 6b. v2.1 (owner 2026-10-23 19:40: "the bar shows almost nothing,
-- no intensity by distance"): PDA marks like Tactical Compass, the player's own waypoint, tasks of a client, the fade
local function slot_of(W, part)
	for _, s in ipairs(W and W.slots or {}) do
		if s.key and s.key:find(part, 1, true) and s.icon.visible then return s end
	end
end

print("== v2.1 layout and the fade curve")
NET = {}
NOW = 750000
M = machine(2)
local LAY = M.env.coop_hud_layout
local Ld = LAY.DEFAULTS
check(Ld.fade_near_pct == 25 and Ld.fade_far_alpha == 0.35 and Ld.fade_far_scale == 0.8 and Ld.fade_ref_m == 300,
	"fade defaults: full up to 25 % of a range, 0.35 and x0.8 at it, kinds without a range measured against 300 m")
local want_ranges = { ally = 0, ping = 0, waypoint = 0, task_active = 0, task = 400, death = 400, camp = 300, pin = 500,
	stash = 100, npc = 60, sleep = 50, transition = 300, default = 300 }
local rng_bad = {}
for k, v in pairs(want_ranges) do if Ld["range_" .. k] ~= v then rng_bad[#rng_bad + 1] = k end end
table.sort(rng_bad)
check(#rng_bad == 0, "ranges by kind in the defaults (wrong: " .. table.concat(rng_bad, ",") .. ")")
local ltx_bad = {}
for k, v in pairs(Ld) do
	if k:match("^fade_") or k:match("^range_") or k:match("^pda_") then
		local line = INI.data.coop_hud_layout and INI.data.coop_hud_layout[k]
		if tonumber(line) ~= v then ltx_bad[#ltx_bad + 1] = k end
	end
end
table.sort(ltx_bad)
check(#ltx_bad == 0, "the v2.1 values are lines of [coop_hud_layout] with the same numbers (" .. table.concat(ltx_bad, ", ") .. ")")
-- the engine's name tag (xrCoop/coop_nametag.h, read by coop_presence.cpp): its tag_* lines carry the header's defaults
local hdr = readfile("engine/src/xrCoop/coop_nametag.h") or ""
local field_default = {}
for field, v in (hdr:match("struct Params%s*{(.-)};") or ""):gmatch("float ([%w_]+) = ([%-%d%.]+)f;") do field_default[field] = tonumber(v) end
local tag_bad, tag_n = {}, 0
for key, field in hdr:gmatch('{"(tag_[%w_]+)", &Params::([%w_]+),') do
	tag_n = tag_n + 1
	local line = INI.data.coop_hud_layout and tonumber(INI.data.coop_hud_layout[key])
	if line == nil or field_default[field] == nil or math.abs(line - field_default[field]) > 1e-6 then tag_bad[#tag_bad + 1] = key end
end
check(tag_n >= 10 and #tag_bad == 0, "name tag: every tag_* key of coop_nametag.h has its line here with the header's default ("
	.. tag_n .. " keys; wrong: " .. table.concat(tag_bad, ", ") .. ")")
local C2 = M.compass
local L2 = LAY.get()
local function fo(d, r) if C2.fade_of then return C2.fade_of(d, r, L2) end end
local fa, fs = fo(10, 100)
check(fa and near(fa, 1) and near(fs, 1), "10 of 100 m: full alpha, full size")
fa, fs = fo(25, 100)
check(fa and near(fa, 1) and near(fs, 1), "up to 25 % of the range: full")
fa, fs = fo(100, 100)
check(fa and near(fa, 0.35) and near(fs, 0.8), "at the range: 0.35, the icon x0.8")
fa = fo(62, 100)
check(fa and fa < 0.9 and fa > 0.4, "between: smooth (" .. tostring(fa) .. ")")
check(fo(101, 100) == 0, "beyond the range: not shown (0)")
fa, fs = fo(5000, 0)
check(fa and near(fa, 0.35) and near(fs, 0.8), "no range (allies, pings): 0.35 far away, never hidden")
check(near(fo(70, 0), 1), "no range: full up to 25 % of 300 m")
local mono, prev = C2.fade_of ~= nil, 2
for d = 0, 100, 2 do
	local x = fo(d, 100) or 0
	if x > prev + 1e-9 then mono = false end
	prev = x
end
check(mono, "the curve only goes down")
local ro = C2.range_of
check(ro and ro({ kind = "stash" }, L2) == 100 and ro({ kind = "task", state = "active" }, L2) == 0 and ro({ kind = "task", state = "other" }, L2) == 400
	and ro({ kind = "ally", state = "down" }, L2) == 0 and ro({ kind = "poi" }, L2) == 300 and ro({ kind = "stash", range = 30 }, L2) == 30,
	"the range of a marker: by its kind (a task: active / other), a mod's kind -> range_default, its own range wins")

print("== v2.1 tasks: a client's stubs, the PDA spot, the waypoint")
NET = {}
NOW = 760000
M = machine(2)
M.env.task_manager = { get_task_manager = function() return M.tm end }
local function stub(status) return setmetatable({}, { __index = { stage = 0, status = status } }) end
-- a client: coop_tasks keeps stubs (stage / status) in task_info; the engine task has the PDA spot
M.tm = { task_info = { c_active = stub("selected"), c_other = stub("normal"), c_nospot = stub("normal"), c_done = stub("completed") } }
M.etask("c_active", { _active = true, _spot = "storyline_task_location", _obj = 910 })
M.etask("c_other", { _active = false, _spot = "secondary_task_location", _obj = 911 })
M.etask("c_nospot", { _active = false, _spot = "", _obj = 65535 })
M.etask("c_done", { _active = false, _spot = "secondary_task_location", _obj = 912 })
M.object(910, vec(50, 0, 0))
M.object(911, vec(0, 0, 80))
M.object(912, vec(0, 0, 90))
run(300, M)
local tl = by_kind(M.markers.list(), "task")
check(#tl == 2, "client: tasks at their engine task's PDA spot, without a spot or done - not shown (" .. #tl .. ")")
local tca = by_kind(tl, "task", "state", "active")[1]
check(tca and near(tca.pos.x, 50) and tca.priority == 20, "client: the active task is the one the engine says")
-- the host: current_target first when it is on this level, else the task's PDA spot, else nothing
M.tm = { task_info = {
	h1 = { t = M.etask("h1", { _active = true, _spot = "storyline_task_location", _obj = 920 }), current_target = 930, status = "selected" },
	h2 = { t = M.etask("h2", { _active = false, _spot = "secondary_task_location", _obj = 921 }), status = "normal" },
	h3 = { t = M.etask("h3", { _active = false, _spot = "", _obj = 65535 }), current_target = 932, status = "normal" },
	h4 = { t = M.etask("h4", { _active = false, _spot = "secondary_task_location", _obj = 923 }), current_target = 922, status = "normal" },
} }
M.object(920, vec(-40, 0, 0))
M.object(921, vec(0, 0, -60))
M.object(922, vec(70, 0, 70))
M.object(923, vec(-70, 0, -70))
run(300, M)
tl = by_kind(M.markers.list(), "task")
local function task_at(x, z) for _, m in ipairs(tl) do if near(m.pos.x, x) and near(m.pos.z, z) then return m end end end
check(task_at(-40, 0) and task_at(-40, 0).state == "active", "current_target not on this level: the task's PDA spot")
check(task_at(0, -60) ~= nil, "no current_target: the PDA spot")
check(task_at(70, 70) and not task_at(-70, -70), "both here: current_target wins")
check(#tl == 3, "a task with neither a target here nor a spot: not shown (" .. #tl .. ")")
-- Personal Adjustable Waypoint: its task is the player's own waypoint
M.tm.task_info.task_placeable_waypoint = { t = M.etask("task_placeable_waypoint", { _active = false, _spot = "paw_task_default", _obj = 940 }),
	current_target = 940, status = "normal" }
M.object(940, vec(-30, 0, 5))
run(200, M)
local wpm = by_kind(M.markers.list(), "waypoint")[1]
check(wpm and near(wpm.pos.x, -30) and same_rgb(wpm.color, 244, 245, 246) and wpm.priority == 22,
	"PAW's task: kind waypoint, white, priority 22 (between an ally and the active task)")
check(#by_kind(M.markers.list(), "task") == 3, "the waypoint is not a task marker too")

print("== v2.1 PDA marks (Tactical Compass's spot types)")
NET = {}
NOW = 770000
M = machine(2)
local function spot(id, typ, hint, p)
	if p then M.object(id, p) end
	M.spots[typ .. "@" .. id] = hint or ""
end
spot(1001, "ui_pda2_trader_location", "%c[255,238,155,23]Sidorovich\\nTrader", vec(10, 0, 10))
spot(1002, "treasure_unique", "Rare stash", vec(20, 0, 0))
spot(1003, "level_changer_up", "st_no_such_string_id", vec(0, 0, 100))
spot(1004, "paw_pin_redpush32", "My hut", vec(-15, 0, 0))
spot(1005, "ui_pda2_actor_sleep_location", "", vec(5, 0, -5))
spot(1006, "red_location", "squad", vec(5, 0, 5)) -- a squad of the warfare map: not a mark of the compass
spot(1007, "ui_pda2_medic_location", "Medic", vec(-5, 0, 5))
spot(1008, "ui_pda2_mechanic_location", "Mechanic", vec(-6, 0, 5))
spot(1009, "coop_ally_1", "", vec(1, 0, 1)) -- the co-op's own local spot
spot(1010, "storyline_task_location", "", vec(2, 0, 2)) -- tasks come from task_manager
spot(1011, "paw_task_default", "", vec(3, 0, 3)) -- PAW's waypoint spot: the waypoint comes from its task
spot(1012, "treasure", "") -- no object here: another level
spot(1013, "treasure_player", "", vec(30, 0, 30))
spot(1014, "treasure_searched", "", vec(31, 0, 30))
run(700, M) -- the first sweep after a load: 2048 ids a frame, all ids in ~32 frames
local pl = M.markers.list()
local function pda(id) for _, m in ipairs(pl) do if m.key == "pda/pda:" .. id then return m end end end
local tr_ = pda(1001)
check(tr_ and tr_.kind == "npc" and tr_.state == "trader" and tr_.label == "Sidorovich" and same_rgb(tr_.color, 230, 225, 208),
	"trader: kind npc / trader, cream, the spot's hint without colour codes and the second line (" .. tostring(tr_ and tr_.label) .. ")")
local st1 = pda(1002)
check(st1 and st1.kind == "stash" and st1.state == "unique" and same_rgb(st1.color, 185, 154, 224) and st1.label == "Rare stash",
	"stash (unique): lavender, its hint")
check(pda(1013) and pda(1013).state == "player" and same_rgb(pda(1013).color, 127, 178, 229), "own stash: blue")
check(pda(1014) and pda(1014).state == "searched", "searched stash")
local lc = pda(1003)
check(lc and lc.kind == "transition" and lc.label == nil, "level changer: transition; an untranslated string id is no label")
local pin = pda(1004)
check(pin and pin.kind == "pin" and pin.label == "My hut", "PAW pin (paw_*): pin with its name")
check(pda(1005) and pda(1005).kind == "sleep", "sleeping place")
check(pda(1007) and pda(1007).state == "medic" and pda(1008) and pda(1008).state == "mechanic", "medic, mechanic")
check(not pda(1006) and not pda(1009) and not pda(1010) and not pda(1011), "not shown: warfare squads, our own spots, task spots, PAW's waypoint spot")
check(not pda(1012), "a spot whose object is not on this level: no marker")
-- after the first sweep: a small budget per frame
M.spot_calls = 0
run(16, M)
check(M.spot_calls > 0 and M.spot_calls <= LAY.get().pda_scan_frame, "after the first sweep: at most pda_scan_frame ids a frame (" .. M.spot_calls .. ")")
-- a spot removed: the marker goes at the next refresh of the source
M.spots["ui_pda2_trader_location@1001"] = nil
run(600, M)
pl = M.markers.list()
check(not pda(1001), "trader's spot removed: the marker goes")
-- a new stash found later: the slow sweep finds it within one round (65534 / pda_scan_frame frames)
spot(1020, "treasure", "Fresh", vec(40, 0, 0))
run(math.ceil(65534 / LAY.get().pda_scan_frame) * 16 + 700, M)
pl = M.markers.list()
check(pda(1020) and pda(1020).label == "Fresh", "a new spot is found by the round sweep")
-- PAW pins come at once from its table (no sweep needed)
M.env.tasks_placeable_waypoints = { pins = { [1030] = { name = "Camp B", icon = "paw_flag_friendly" } } }
spot(1030, "paw_flag_friendly", "", vec(-40, 0, 10))
run(700, M)
pl = M.markers.list()
check(pda(1030) and pda(1030).kind == "pin" and pda(1030).label == "Camp B", "a new PAW pin: at once, with its name")
M.env.tasks_placeable_waypoints.pins[1030] = nil
M.spots["paw_flag_friendly@1030"] = nil
run(700, M)
pl = M.markers.list()
check(not pda(1030), "the pin removed: gone")
-- Tactical Compass installed: it holds the engine's map_location_added and forwards it; we listen there
NET = {}
NOW = 775000
M = machine(2)
M.env.tc_binder = {}
run(700, M)
spot(1040, "treasure_all", "", vec(12, 0, 12))
fire(M, "actor_map_location_added", nil, "treasure_all", 1040)
run(700, M)
pl = M.markers.list()
check(pda(1040) and pda(1040).kind == "stash", "Tactical Compass's forwarded map_location_added: a new spot at once")
-- hint cleaning (pure)
local ch = M.markers.clean_hint
check(ch and ch("%c[255,1,2,3]Name%c[default]\\nmore") == "Name" and ch("  Two words  ") == "Two words" and ch("") == nil
	and ch("st_coop_hud_heading") ~= "st_coop_hud_heading" and ch("plain_id_without_string") == nil,
	"hints: colour codes and the second line dropped, string ids translated, unknown ids dropped")

print("== v2.1 the bar: fade by distance, ranges, crowding")
NET = {}
NOW = 780000
M = machine(2)
look(0)
spot(1101, "treasure", "", at(5, 10)) -- 10 m: full
spot(1102, "treasure", "", at(-10, 62)) -- 62 m: dimmer, smaller (Visor: within the +-20 deg look window)
spot(1103, "treasure", "", at(20, 150)) -- 150 m > 100: not drawn
spot(1104, "treasure", "", at(180, 30)) -- behind: not pinned
spot(1105, "ui_pda2_trader_location", "Trader", at(14, 18))
spot(1106, "treasure", "", at(35, 15)) -- Visor: 35 deg off, out of the look window
-- the icons of the new kinds (12 m ahead)
spot(1110, "ui_pda2_mechanic_location", "", at(3, 12))
spot(1111, "ui_pda2_medic_location", "", at(-3, 12))
spot(1112, "ui_pda2_barman_location", "", at(6, 12))
spot(1113, "ui_pda2_actor_sleep_location", "", at(-6, 12))
spot(1114, "level_changer_left", "", at(9, 12))
spot(1115, "paw_pin_redpush32", "", at(-9, 12))
M.players = { { id = 0, nick = "far", avatar_id = 500, is_self = false }, { id = 2, nick = "me", avatar_id = 0, is_self = true } }
M.object(500, at(10, 600))
status(M, 0, "alive", 1)
run(800, M)
W = M.compass.get_window()
local b1, b2, b3, b4, b5, ba = slot_of(W, "pda:1101"), slot_of(W, "pda:1102"), slot_of(W, "pda:1103"), slot_of(W, "pda:1104"),
	slot_of(W, "pda:1105"), slot_of(W, "ally:0")
local LB = M.env.coop_hud_layout.get()
check(b1 and b1.icon.texture == "coop_hud_stash" and alpha_of(b1.icon.tcolor) >= 250 and near(b1.icon.h, LB.arc_icon_mark * (0.64 + 0.36 * math.cos(math.rad(5 * 82 / 80))), 0.01),
	"stash 10 m (no Visor atlas: the old icon): full alpha in the focus, 19 px at 1080 (" .. tostring(b1 and alpha_of(b1.icon.tcolor)) .. ")")
check(b2 and alpha_of(b2.icon.tcolor) < 230 and alpha_of(b2.icon.tcolor) > 100 and b2.icon.h < LB.arc_icon_mark * 0.95 and b2.icon.h > LB.arc_icon_mark * 0.8,
	"stash 62 m: dimmer and smaller (" .. tostring(b2 and alpha_of(b2.icon.tcolor)) .. ", " .. tostring(b2 and b2.icon.h) .. ")")
check(not b3, "stash 150 m (range 100): not on the bar")
check(not b4, "a stash behind: not pinned to an end (only allies, pings, the waypoint, the active task are)")
check(not slot_of(W, "pda:1106"), "Visor level 2: a stash 35 deg off (out of the +-20 deg look window) is not shown")
check(b5 and b5.icon.texture == "coop_hud_trader", "trader: coins")
check(ba and alpha_of(ba.icon.tcolor) >= 254, "Visor: an ally 600 m away keeps full alpha ("
	.. tostring(ba and alpha_of(ba.icon.tcolor)) .. ")")
check(ba and ba.info.visible and ba.info.text:find("600", 1, true), "far ally in the focus: distance (" .. tostring(ba and ba.info.text) .. ")")
-- styles of the new kinds
local function tex_of(id)
	local s = slot_of(W, "pda:" .. id)
	return s and s.icon.texture
end
check(tex_of(1110) == "coop_hud_mechanic" and tex_of(1111) == "coop_hud_medic" and tex_of(1112) == "coop_hud_npc"
	and tex_of(1113) == "coop_hud_sleep" and tex_of(1114) == "coop_hud_transition" and tex_of(1115) == "coop_hud_flag",
	"icons: wrench, plus, person, moon, gate, flag")
-- a marker moving past its range (a mod's marker with its own range) fades out, not cut
local poi = { key = "p", kind = "poi", pos = at(-8, 40), range = 50 }
M.markers.add_source("t21", function() return { poi } end)
run(300, M)
local bp = slot_of(W, "t21/p")
check(bp and bp.icon.visible, "a mod's marker within its own range (40 of 50 m): drawn")
poi.pos = at(-8, 60)
run(112, M)
check(bp.icon.visible and bp.key == "t21/p", "past its range: it fades out ...")
run(300, M)
check(not slot_of(W, "t21/p"), "... and is gone after ~150 ms")
M.markers.remove_source("t21")
-- crowded: 40 stashes in range and a far ally: the ally is drawn, the nearest stashes keep the slots
for i = 1, 40 do spot(1200 + i, "treasure", "", at(-60 + i * 3, 20 + i)) end
M.env.coop_hud_depth = { detail = function() return true end } -- Visor: all of the field while detail is held
run(math.ceil(65534 / LAY.get().pda_scan_frame) * 16 + 700, M)
local drawn, near_in, far_in = 0, slot_of(W, "pda:1201") ~= nil, slot_of(W, "pda:1240") ~= nil
for _, s in ipairs(W.slots) do if s.icon.visible then drawn = drawn + 1 end end
check(slot_of(W, "ally:0") ~= nil and near_in and not far_in and drawn == #W.slots,
	"crowded bar: the ally stays, the nearest stashes keep the slots (" .. drawn .. " drawn)")
M.env.coop_hud_depth = nil

-- ================================================================ 7. performance (Lua side, stubs): 8 players, 20 markers
print("== frame cost")
NET = {}
NOW = 800000
M = machine(7)
M.players = {}
for p = 0, 7 do
	M.players[#M.players + 1] = { id = p, nick = "p" .. p, avatar_id = p == 7 and 0 or 500 + p, is_self = p == 7 }
	if p ~= 7 then
		M.object(500 + p, at(p * 45, 20 + p * 10))
	end
end
for p = 0, 6 do status(M, p, p == 3 and "down" or "alive", 0.8, p == 3 and 60 or nil) end
M.env.task_manager = { get_task_manager = function() return M.tm end }
M.tm = { task_info = {} }
for i = 1, 13 do
	M.tm.task_info["t" .. i] = { t = task(i == 1), current_target = 900 + i, status = "normal" }
	M.object(900 + i, at(i * 27, 100 + i * 20))
end
run(500, M)
local n_markers = #M.markers.list()
local t0 = os.clock()
local frames = 300
for _ = 1, frames do
	look((NOW / 20) % 360)
	fire(M, "actor_on_update")
	for w in pairs(M.hud) do w:Update() end
	NOW = NOW + 16
end
local per_frame_ms = (os.clock() - t0) * 1000 / frames
print(("  info %d markers, %.3f ms per frame in the stubs (the engine adds luabind calls)"):format(n_markers, per_frame_ms))
check(n_markers >= 20, "20 markers on the bar (" .. n_markers .. ")")
check(per_frame_ms < 1.0, "Lua side of a frame well under a millisecond in the stubs (" .. string.format("%.3f", per_frame_ms) .. " ms)")

-- Live 2026-10-24: after a resolution change the minimap is back although video/hud/show_minimap is off. The engine
-- rebuilds the game UI (CHUDManager::OnScreenResolutionChanged: UnLoad + Load) and the new main window shows the
-- minimap; the game applies the option on the first update only (actor_effects).
print("== the minimap option holds after a resolution change")
local motion = { shown = true, Show = function(self, b) self.shown = b end }
local main = { UIZoneMap = { disabled = false }, UIMotionIcon = motion }
M.env.ActorMenu = { get_maingame = function() return main end }
local minimap_on = false
M.env.ui_options = { get = function(key) if key == "video/hud/show_minimap" then return minimap_on end end }
fire(M, "on_screen_resolution_changed")
check(main.UIZoneMap.disabled == true and motion.shown == false, "minimap off: the rebuilt main window hides it again")
minimap_on = true
fire(M, "on_screen_resolution_changed")
check(main.UIZoneMap.disabled == false and motion.shown == true, "minimap on: it stays")
M.env.ActorMenu = { get_maingame = function() return nil end }
fire(M, "on_screen_resolution_changed")
check(true, "no main window (menu): nothing to do, no error")
M.env.ui_options, M.env.ActorMenu = nil, nil

-- Testers on vanilla Anomaly: the team panel stood over the minimap (both top left). The panel reads the minimap's rect
-- from the running HUD (the main window's zone map) and stands under it; hidden or off, there is nothing to avoid.
print("== the team panel never covers the minimap")
do
	local PP
	for w in pairs(M.hud) do if w.team_panel then PP = w end end
	local function rect_win(l, t, r, b)
		return { GetAbsoluteRect = function(_, out) out.x1, out.y1, out.x2, out.y2 = l, t, r, b end }
	end
	local reads = 0
	local zm = { disabled = false }
	function zm:Background() reads = reads + 1 return rect_win(4, 4, 4 + 292 * KX, 196) end
	function zm:MapFrame() return rect_win(40, 40, 40 + 118 * KX, 158) end
	local mainw = { UIZoneMap = zm }
	M.env.Frect = function()
		return { set = function(self, a, b, c, d) self.x1, self.y1, self.x2, self.y2 = a, b, c, d return self end }
	end
	M.env.ActorMenu = { get_maingame = function() return mainw end }
	M.env.ui_options = { get = function() return true end }
	local function first_row()
		local top, r1
		for _, r in ipairs(PP.shown) do if not top or r.top < top then top, r1 = r.top, r end end
		return r1, #PP.shown
	end
	local gap = M.env.coop_hud_layout.get().team_minimap_gap or 8
	fire(M, "on_screen_resolution_changed")
	run(600, M)
	local r1, n = first_row()
	check(PP and n == 7 and r1 and near(r1.base.e.y, 196 + gap) and near(r1.base.e.x, 18 * KX),
		("vanilla minimap top left: the panel's %d rows start under it (y %.1f)"):format(n, r1 and r1.base.e.y or -1))
	local B = PP.bounds
	check(B and (B.t >= 196 or B.l >= 4 + 292 * KX), "the panel's bounds are off the minimap")
	local before = reads
	run(2000, M)
	check(reads == before, "the rect is not read again while nothing changed (" .. (reads - before) .. " reads)")
	zm.disabled = true -- the option off, or a mod's key
	run(600, M)
	r1 = first_row()
	check(r1 and near(r1.base.e.y, 20), "the minimap off: the panel back at the top")
	zm.disabled = false
	run(600, M)
	r1 = first_row()
	check(r1 and near(r1.base.e.y, 196 + gap), "on again: under it again")
	-- a build of mods with the minimap bottom right (G.A.M.M.A.): nothing to avoid
	function zm:Background() reads = reads + 1 return rect_win(1024 - 210 * KX, 520, 1024, 764) end
	function zm:MapFrame() return rect_win(1024 - 180 * KX, 560, 1024 - 30 * KX, 740) end
	fire(M, "on_option_change")
	run(600, M)
	r1 = first_row()
	check(r1 and near(r1.base.e.y, 20) and near(r1.base.e.x, 18 * KX), "minimap bottom right: the panel stays top left")
	M.env.ActorMenu, M.env.Frect, M.env.ui_options = nil, nil, nil
	run(600, M)
end

-- ================================================================
local unk = {}
for k in pairs(UNKNOWN or {}) do unk[#unk + 1] = tostring(k) end
table.sort(unk)
-- getFS: coop_util.module looks for a game script's file before it loads it
local allowed = { axr_companions = true, profile_timer = true, task_manager = true, coop_checkpoints = true, tc_markers = true, tc_utils = true,
	tasks_placeable_waypoints = true, tc_binder = true, getFS = true }
local bad = {}
for _, k in ipairs(unk) do if not allowed[k] then bad[#bad + 1] = k end end
check(#bad == 0, "no reads of undefined globals (" .. table.concat(bad, ", ") .. ")")
-- split levels: a player on another map says so, and has no marker here
do
	local H = machine(2)
	H.players = {
		{ id = 1, nick = "far", avatar_id = 501, is_self = false, level = 2, elsewhere = true },
		{ id = 3, nick = "near", avatar_id = 503, is_self = false, level = 1, elsewhere = false },
		{ id = 2, nick = "me", avatar_id = 0, is_self = true, level = 1 },
	}
	H.object(503, vec(1, 0, 0))
	local E = H.env
	E.coop.levels = { split = function() return true end }
	E.coop_srv_levels = { elsewhere_text = function(id) return id == 1 and "on another map: Garbage" or "" end }
	local list = E.coop_core_hud.views(NOW)
	local far, near
	for _, v in ipairs(list) do
		if v.peer == 1 then far = v end
		if v.peer == 3 then near = v end
	end
	check(far and far.elsewhere == "on another map: Garbage" and far.pos == nil, "a player on another map says so, no position")
	check(near and near.elsewhere == nil and near.pos ~= nil, "one who stands here as ever")

	-- his marker stands on his server object: the PDA map shows it on his level
	E.alife_object = function(id) return id == 501 and {} or nil end
	local _, by_avatar = E.coop_core_hud.views(NOW)
	check(by_avatar[501] and by_avatar[501].far == true, "a player on another map has a marker")
	check(by_avatar[503] and not by_avatar[503].far, "one who stands here is no far marker")
	E.alife_object = function() return nil end
	_, by_avatar = E.coop_core_hud.views(NOW)
	check(by_avatar[501] == nil, "no record of him in this world: no marker")

	-- a mirror's record of a player elsewhere stands still: his own status says where he is
	local placed = {}
	E.coop.levels.far_place = function(...) placed[#placed + 1] = { ... } end
	E.alife_object = function(id) return id == 501 and {} or nil end
	status(H, 1, "alive", 1)
	E.coop_core_hud.place_far(E.coop_core_hud.views(NOW))
	check(#placed == 0, "a status with no place moves nothing")
	H.handlers["core.status"](E.coop_main.encode({ h = 1, s = "alive", x = 10, y = 2, z = -30, l = 777, g = 42 }), 1)
	E.coop_core_hud.place_far(E.coop_core_hud.views(NOW))
	check(#placed == 1 and placed[1][1] == 501 and placed[1][2] == 10 and placed[1][4] == -30 and placed[1][5] == 777 and placed[1][6] == 42,
		"the record follows his status")
	E.coop_core_hud.place_far(E.coop_core_hud.views(NOW))
	check(#placed == 1, "the same status is not placed twice")
	H.handlers["core.status"](E.coop_main.encode({ h = 1, s = "alive", x = 10, y = 2, z = -30, l = 777, g = 70000 }), 1)
	E.coop_core_hud.place_far(E.coop_core_hud.views(NOW))
	check(#placed == 1, "a place that is no vertex is not taken")
end

print("== the hint of a marker on another map names the map")
do
	local M = machine(2)
	M.env.coop_allies = M.env.coop_allies or {}
	local text = M.env.coop_allies_map.hint_of({ peer = 1, nick = "far", state = "alive", far = true, elsewhere = "on another map: Garbage" })
	check(text:find("on another map: Garbage", 1, true) ~= nil, "hint: " .. tostring(text))
end

print(("== %d passed, %d failed"):format(PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
