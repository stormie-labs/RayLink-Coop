-- Anomaly Coop test support (economy, "give how many"): the worlds, stubs and helpers of test_economy_give.lua and
-- test_economy_give_recovery.lua. A file of tests loads harness_economy.lua first, then this file, and takes the helpers
-- it uses from the returned table. Not shipped.
local modes = dofile("tests/lua/support/modes.lua")

local NAMES = { ammo_9x19_fmj = "9x19 FMJ", ammo_545x39_bp = "5.45 BP", bandage = "Bandage", medkit = "Medkit",
	vodka = "Vodka", cigarettes = "Cigarettes" }
local BOX = { ammo_9x19_fmj = 50, ammo_545x39_bp = 60 }

local DIK = { DIK_ESCAPE = 1, DIK_RETURN = 28, DIK_NUMPADENTER = 156, DIK_LEFT = 203, DIK_RIGHT = 205, MOUSE_1 = 337,
	MOUSE_2 = 338 }
local UIE = { BUTTON_CLICKED = 17, WINDOW_KEY_PRESSED = 6 }

local function readfile(p)
	local fh = assert(io.open(p, "rb"))
	local s = fh:read("*a")
	fh:close()
	return s
end

-------------------------------------------------------------------------------
-- stand-ins: the inventory menu, the window controls, the host's alife
-------------------------------------------------------------------------------
local function ui_stubs(W)
	W.UI = { callbacks = {}, ctl = {}, cursor_over = true, shows = 0 }
	local function control(path)
		local c = { path = path, shown = true }
		function c:SetText(t) self.text = t end
		function c:GetText() return self.text end
		function c:TextControl() return self end
		function c:InitTexture(t) self.texture = t end
		function c:SetTextureRect(r) self.rect = r end
		function c:SetStretchTexture() end
		function c:SetWndSize(v) self.size = v end
		function c:SetWndPos(v) self.pos = v end
		function c:GetWndPos() return { x = 0, y = 0 } end
		function c:GetWidth() return 100 end
		function c:GetHeight() return 70 end
		function c:Show(b) self.shown = b end
		function c:Enable(b) self.enabled = b end
		function c:IsCursorOverWindow() return W.UI.cursor_over == true end
		function c:SetOptFBounds(a, b) self.lo, self.hi = a, b end
		function c:SetOptIBounds(a, b) self.lo, self.hi = a, b end
		function c:SetStep(s) self.step = s end
		function c:SetFValue(v) self.value = v end
		function c:SetIValue(v) self.value = v end
		function c:GetFValue() return self.value end
		function c:GetIValue() return math.floor(self.value) end
		function c:SetCurrentValue() end
		W.UI.ctl[path] = c
		return c
	end
	W.CScriptXmlInit = function()
		local x = {}
		function x:ParseFile(f) W.UI.xml = f end
		function x:InitStatic(p) return control(p) end
		function x:InitFrame(p) return control(p) end
		function x:InitTextWnd(p) return control(p) end
		function x:Init3tButton(p) W.UI.buttons = (W.UI.buttons or 0) + 1 return control(p) end
		function x:InitTrackBar(p) return control(p) end
		return x
	end
	W.class = function(name)
		local env = getfenv(2)
		return function(base)
			local c = {}
			c.__index = c
			setmetatable(c, { __index = base, __call = function(cls, ...)
				local o = setmetatable({}, cls)
				if cls.__init then cls.__init(o, ...) end
				return o
			end })
			env[name] = c
		end
	end
	W.super = function() end
	W.CUIScriptWnd = {
		SetWndRect = function() end, Enable = function() end, SetAutoDelete = function() end,
		Register = function(self, ctl, name) end,
		AddCallback = function(self, name, ev, f, obj) W.UI.callbacks[name] = function() f(obj) end end,
		ShowDialog = function(self) self._shown = true W.UI.shows = W.UI.shows + 1 end,
		HideDialog = function(self) self._shown = false end,
		IsShown = function(self) return self._shown == true end,
		OnKeyboard = function() return false end,
		Update = function() end,
	}
	W.Frect = function() return { set = function(self, a, b, c, d) self.x1, self.y1, self.x2, self.y2 = a, b, c, d return self end } end
	W.vector2 = function() return { set = function(self, x, y) self.x, self.y = x, y return self end } end
	W.DIK_keys = DIK
	W.ui_events = UIE
	W.utils_xml = {
		get_item_axis = function(sec) return { x1 = 50, y1 = 100, x2 = 150, y2 = 150, w = 100, h = 50 } end,
		get_icons_texture = function(sec) return "ui\\ui_icon_equipment" end,
	}
	W.ini_sys = {
		line_exist = function(_, s, k) return k == "box_size" and BOX[s] ~= nil end,
		r_u32 = function(_, s, k) return BOX[s] end,
	}
end

local function stubs(W)
	W.coop.reserved_units = function() return 0 end
	W.coop.give_plan = function(to, id, n, whole)
		W.PLAN = { to = to, id = id, n = n, whole = whole }
		return true
	end
	local inv = {}
	function inv.InitProperties(self, obj, bag) end
	function inv:RMode_UpgradeYes()
		self.checked = true
		self.effects = self.effects + 1
		self.installed = true
		return "installed"
	end
	function inv.UpdateCharacter(self) end
	W.ui_inventory = { UIInventory = inv }
	W.GetCursorPosition = function() return { x = 0, y = 0 } end
	W.ui_item = { get_sec_name = function(sec) return NAMES[sec] end }
	local is_item = W.IsItem
	W.IsItem = function(kind, sec)
		if kind == "multiuse" then return sec == "cigarettes" and 5 or nil end
		return is_item(kind, sec)
	end
	W.TIP_LOG = {}
	W.news_manager = { send_tip = function(actor, text)
		W.TIPS[#W.TIPS + 1] = text
		W.TIP_LOG[#W.TIP_LOG + 1] = { text = text, at = W.NOW, actor = actor }
	end }
	W.STACK = {} -- cell id -> the other ids of that cell (ui_inventory cell childs)
	W.CREATED = {} -- alife_create_item calls here (the giver's own leftover box)
	W.coop.lease_waiting = function(id) return W.WAIT_ID == id end
	W.alife_create_item = function(sec, owner, t)
		if W.REFUND_ERROR then error("create failed") end
		if W.REFUND_NIL then return nil end
		if W.NO_LEASE then if not W.CREATING then W.FORWARDED = true end return {} end
		W.CREATED[#W.CREATED + 1] = { sec = sec, owner = owner == W.db.actor and 0 or owner, ammo = t and t.ammo }
		local id = 3000 + #W.CREATED
		local obj = add_item(W, id, sec, 0)
		obj.ammo = t.ammo
		local made = { W.SE[id] }
		if W.MULTI then
			obj.ammo = t.ammo - 2
			add_item(W, id + 100, sec, 0).ammo = 2
			made[2] = W.SE[id + 100]
		end
		return made
	end
	W.db.actor.iterate_inventory = function(_, f, obj)
		local ids = {}
		for id, o in pairs(W.OBJ) do if o._parent == 0 then ids[#ids + 1] = id end end
		table.sort(ids)
		for _, id in ipairs(ids) do f(obj, W.OBJ[id]) end
	end
	ui_stubs(W)
end

local function avatar_in(W, q)
	if q == W.PEER then return 0 end
	return W.coop.avatar_of(q)
end

local function peer_of_hid(hid)
	if hid == 0 then return 0 end
	for p, info in pairs(PLAYERS) do if info.proxy == hid then return p end end
end

local BOXES_MADE = 0
local function host_alife(H)
	H.MADE = {}
	local base = H.alife
	H.alife = function()
		local sim = base()
		function sim.create_ammo(_, sec, pos, lv, gv, pid, num)
			if H.CREATE_FAILS then error("create_ammo failed") end
			BOXES_MADE = BOXES_MADE + 1
			local id = 4000 + BOXES_MADE
			local owner = peer_of_hid(pid)
			for _, W in pairs(WORLDS) do
				local o = add_item(W, id, sec, avatar_in(W, owner))
				o.ammo = num
			end
			H.MADE[#H.MADE + 1] = { id = id, sec = sec, parent = pid, n = num, owner = owner }
			return H.SE[id]
		end
		return sim
	end
end

local function map_install(facade, route, overrides)
	overrides = overrides or {}
	overrides.op_done = overrides.op_done or function() return true end
	overrides.op_state = overrides.op_state or function() return "ok" end
	return modes.install(facade, route, overrides)
end

local function setup(nclients)
	PLAYERS = { [0] = { nick = "host", proxy = 0 } }
	local nicks = { "anna", "boris" }
	for i = 1, nclients do PLAYERS[i] = { nick = nicks[i], proxy = 500 + i } end
	POS = {}
	for p in pairs(PLAYERS) do POS[p] = { x = p * 2, y = 0, z = 0 } end -- everybody within give_radius (5 m)
	QUEUE, WORLDS = {}, {}
	for p in pairs(PLAYERS) do
		local W = make_world(p)
		stubs(W)
		for q, info in pairs(PLAYERS) do
			local lid = (p == 0) and info.proxy or (info.proxy == 0 and PLAYERS[p].proxy or (info.proxy == PLAYERS[p].proxy and 0 or info.proxy))
			add_entity(W, lid, "coop_player_avatar", nil, POS[q])
		end
	end
	host_alife(WORLDS[0])
	for _, W in pairs(WORLDS) do
		modes.live(load_script(W, "coop_mode"), function(name) return load_script(W, name) end)
		load_script(W, "coop_mods_core")
		W.pairs = function(t)
			if not W.count_visit then return pairs(t) end
			return function(_, k)
				local key, v = next(t, k)
				if type(v) == "table" and (v.req or v.q) then W.count_visit() end
				return key, v
			end
		end
		for _, n in ipairs({ "coop_economy_core", "coop_economy_money", "coop_economy_give", "coop_ops_done" }) do load_script(W, n) end
		for _, n in ipairs({ "coop_ops_done", "coop_economy_core", "coop_economy_money", "coop_economy_give" }) do
			if W[n].on_game_start then W[n].on_game_start() end
		end
		W.coop_route.on_game_start() -- the tick service (coop_route.every), as axr_main starts it in the game
	end
	return WORLDS[0], WORLDS[1], WORLDS[2]
end

-- an item (same id everywhere) in the inventory of player `owner`; ammo boxes get `count` rounds in every copy
local function put(id, section, owner, count)
	for _, W in pairs(WORLDS) do
		local o = add_item(W, id, section, avatar_in(W, owner))
		o.ammo = count or (BOX[section] and BOX[section]) or 0
		function o:get_remaining_uses() return section == "cigarettes" and self.uses or 0 end
		function o:ammo_get_count() return self.ammo end
		function o:ammo_box_size() return BOX[self._section] or 1 end
	end
end

-- the host applied a transfer: every world sees the item under the receiver's character
local function move(id, to, take)
	for _, W in pairs(WORLDS) do
		local parent = avatar_in(W, to)
		W.SE[id].parent_id = parent
		W.OBJ[id]._parent = parent
	end
	if take then fire(WORLDS[to], "actor_on_item_take", WORLDS[to].OBJ[id]) end
end

-- a box of the receiver's that the host made reaches his inventory
local function take_made(H, to)
	for _, m in ipairs(H.MADE) do fire(WORLDS[to], "actor_on_item_take", WORLDS[to].OBJ[m.id]) end
end

-- "Give to <nick>" in the inventory menu of W on item `id`; the window (if any) opens on the next update
local function menu(W, id, to)
	local inv = setmetatable({ properties = {}, item_props = { Reset = function() end }, CC = {
		actor_bag = { GetCell_ID = function(_, cid)
			local ch = {}
			for _, c in ipairs(W.STACK[cid] or {}) do ch[c] = true end
			return { ID = cid, childs = ch, HasChild = function() return next(ch) ~= nil end }
		end },
	} }, { __index = W.ui_inventory.UIInventory })
	inv:InitProperties(W.OBJ[id], "actor_bag")
	for i = 1, 8 do
		if inv:coop_eco_NameGive(id, "actor_bag", "", i) == "Give to " .. PLAYERS[to].nick then
			inv:coop_eco_ActionGive(id, "actor_bag", "coop_eco_ActionGive", i)
			run_time_events(W)
			return true
		end
	end
	return false
end

local function win(W) return W.coop_economy_give.window() end
local function track(W) return W.UI.ctl["coop_give:track"] end
local function number(W) return W.UI.ctl["coop_give:num"].text end
local function slide(W, v) track(W).value = v win(W):Update() end
local function key(W, dik) return win(W):OnKeyboard(dik, UIE.WINDOW_KEY_PRESSED) end
local function press_give(W) W.UI.callbacks.btn_give() end

-- menu, slider to n, Give
local function give_amount(W, id, to, n)
	if not menu(W, id, to) then return false end
	local w = win(W)
	if not w then return false end
	slide(W, n)
	press_give(W)
	return true
end

-- the events W sent; a giver's one question for the decisions held for him (sync) only when `sync` is true
local function events(W, name, sync)
	local out = {}
	for _, e in ipairs(W.SENT) do
		if e.name == "economy." .. name then
			local t = CM_DECODE(e.payload)
			if (t.sync == 1) == (sync == true) then out[#out + 1] = { target = e.target, t = t } end
		end
	end
	return out
end

local function told(W)
	local out = {}
	for _, l in ipairs(W.TIP_LOG) do
		if l.text:find(" gave you: ", 1, true) then out[#out + 1] = l.text end
	end
	return out
end

local function wait(W, ms)
	local done = 0
	while done < ms do
		tick(W, 250)
		done = done + 250
	end
end

local function rounds_of(W, peer, section)
	local n = 0
	local av = avatar_in(W, peer)
	for _, o in pairs(W.OBJ) do
		if o._parent == av and o._section == section then n = n + (o.ammo or 0) end
	end
	return n
end

local function last_tip(W) return W.TIPS[#W.TIPS] end

-------------------------------------------------------------------------------

local function refused(W, why_text)
	for _, t in ipairs(W.TIPS) do
		if t:find("did not reach", 1, true) and t:find(why_text, 1, true) then return true end
	end
	return false
end


return {
	NAMES = NAMES, BOX = BOX, DIK = DIK, UIE = UIE, readfile = readfile, avatar_in = avatar_in,
	map_install = map_install, setup = setup, put = put, move = move, take_made = take_made, menu = menu, win = win,
	track = track, number = number, slide = slide, key = key, press_give = press_give, give_amount = give_amount,
	events = events, told = told, wait = wait, rounds_of = rounds_of, last_tip = last_tip, refused = refused,
	modes = modes
}
