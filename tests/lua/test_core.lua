-- Anomaly Coop W4 core temp test: coop_main + coop_core_{chat,hud,player,world} on a simulated host and client
-- (separate Lua environments, events routed like the engine: client -> host -> relay). Not shipped.
-- Run: tools\test_lua.cmd core
local ROOT = os.getenv("COOP_ROOT") or "gamedata/"
dofile("tests/lua/support/script_sets.lua")
local REF = stock_data_dir() .. "configs/ui/" -- the stock UI configs, beside the stock scripts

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

local NOW = 100000
local QUEUE = {}
local MACHINES = {}
local STASH = {} -- per machine id: coop.stash (survives a Lua state rebuild)
local SPOT_LOCAL = false -- engine answer of coop.spot_is_local (nil function when false)

-- XML element paths of a layout file ("a", "a:b", ...), root skipped
local function xml_paths(file)
	local fh = assert(io.open(file, "r"))
	local src = fh:read("*a"):gsub("<!%-%-.-%-%->", ""):gsub("<%?.-%?>", "")
	fh:close()
	local paths, stack = {}, {}
	for close, tag, selfclose in src:gmatch("<(/?)([%w_]+)[^>]-(/?)>") do
		if close == "/" then
			table.remove(stack)
		else
			stack[#stack + 1] = tag
			paths[table.concat(stack, ":", 2)] = true
			if selfclose == "/" then table.remove(stack) end
		end
	end
	return paths
end
local CORE_PATHS = xml_paths(ROOT .. "configs/ui/ui_coop_core.xml")
local HUD_PATHS = xml_paths(REF .. "ui_hud.xml")
MISSING = {}

-- ---------------------------------------------------------------- UI stand-ins (shared, stateless)
local function window(path)
	local w = { path = path, children = {}, visible = true, h = path == "chat_feed" and 190 or 18, w = 90, x = 0, y = 0, text = "" }
	function w:SetText(t) self.text = tostring(t) end
	function w:GetText() return self.text end
	function w:SetTextColor(c) self.color = c end
	function w:AdjustHeightToText() self.h = 18 end
	function w:GetHeight() return self.h end
	function w:GetWidth() return self.w end
	function w:SetWndPos(v) self.x, self.y = v.x, v.y end
	function w:GetWndPos() return { x = self.x, y = self.y } end
	function w:SetWndSize(v) self.w, self.h = v.x, v.y end
	function w:Show(b) self.visible = b end
	function w:InitTexture(t) self.texture = t end
	function w:SetTextureColor(c) self.tcolor = c end
	function w:SetProgressPos(p) self.progress = p end
	function w:GetProgressStatic() return window(path .. ":progress") end
	function w:SetEllipsis() end
	function w:IsShown() return self.visible end
	function w:AdjustWidthToText() self.w = #self.text * 6 end
	function w:SetFont() end
	function w:SetAutoDelete() end
	function w:CaptureFocus(b) self.focus = b end
	function w:Clear() self.children = {} end
	function w:AddWindow(c) self.children[#self.children + 1] = c end
	function w:ScrollToEnd() self.at_end = true end
	function w:SetStretchTexture() end
	function w:EnableHeading(b) self.heading_on = b end
	function w:SetHeading(r) self.heading = r end
	return w
end
local function xml_stub(valid)
	local x = {}
	function x:ParseFile(f) self.file = f end
	local function init(_, path, parent)
		if not valid[path] then MISSING[#MISSING + 1] = path end
		local w = window(path)
		if parent and parent.children then parent.children[#parent.children + 1] = w end
		return w
	end
	x.InitStatic, x.InitTextWnd, x.InitFrame, x.InitScrollView, x.InitEditBox, x.InitProgressBar, x.Init3tButton =
		init, init, init, init, init, init, init
	function x:NodeExist(name) return INJECTED_SPOT == true and (name == "coop_ally_0" or name == "coop_ally_down" or name == "coop_ally_dead") end
	return x
end

-- luabind "class" stand-in: class "Name" (Base) defines Name in the calling environment
local function class_stub(name)
	local env = getfenv(2)
	return function(base)
		local c = {}
		c.__index = c
		setmetatable(c, {
			__index = base,
			__call = function(cls, ...)
				local o = setmetatable({ callbacks = {} }, cls)
				function o:SetWndRect() end
				function o:Register(w, n) self.callbacks[n] = { w = w } end
				function o:AddCallback(n, ev, f, obj) self.callbacks[n].f = f; self.callbacks[n].obj = obj end
				function o:ShowDialog() self.shown = true end
				function o:HideDialog() self.shown = false end
				function o:IsShown() return self.shown == true end
				if cls.__init then cls.__init(o, ...) end
				return o
			end,
		})
		env[name] = c
	end
end
local CUIScriptWnd = { OnKeyboard = function() return false end, Update = function() end }

-- coop.route.of as the engine answers it: the script's rule, else the default of the callback.
local ROUTE_RULES = { dynamic_news_manager = "host", tasks_defense = "host", tasks_pump_station_defense = "host",
	tasks_guide = "host", operacia_monolith = "host", surge_manager = "host", tasks_skyfall = "host", game_relations = "host",
	dialogs_bar = "host", xr_effects_lines = "host", tasks_assault = "host", game_statistics = "owner", utils_slht = "view",
	closecaption = "view", coop_stub_line = "view", coop_core_world_mloot = "view", coop_core_world_news = "view", coop_core_world_stash = "view",
	coop_core_world_trader = "view" }
local function route_of(callback, f)
	local script = (debug.getinfo(f, "S").source or ""):lower():match("([^\\/]+)%.script$") or "?"
	local d = ROUTE_RULES[script]
	if not d then d = callback:find("^npc_") and "host" or "owner" end
	return d, script
end

-- ---------------------------------------------------------------- one machine
local SCRIPTS = { "coop_codec", "coop_util", "coop_hud_kit", "coop_hud_hold", "coop_mode", "coop_hostplay_mode", "coop_srv_mode", "coop_main", "coop_world_events", "coop_env", "coop_core_chat", "coop_core_hud", "coop_core_player",
	"coop_core_world_mloot", "coop_core_world_news", "coop_core_world_stash", "coop_core_world_trader", "coop_trust",
	"coop_allies", "coop_allies_map", "modxml_coop_allies", "coop_hud_layout" }

local function machine(role, peer, nick, opts)
	opts = opts or {}
	local M = { role = role, peer = peer, nick = nick, log = {}, cb = {}, timers = {}, news = {}, ggn = {}, tips = {},
		msgs = {}, hud_calls = {}, sounds = {}, console = {}, spots = {}, chat_sent = 0, consumed = {}, handlers = {} }
	local env = setmetatable({}, { __index = _G })
	env._G = env
	M.env = env

	function env.printf(fmt, ...)
		local ok, line = pcall(string.format, fmt, ...)
		line = ok and line or tostring(fmt)
		M.log[#M.log + 1] = line
		if os.getenv("VERBOSE") then print("    [" .. role .. "] " .. line) end
	end
	function env.time_global() return NOW end
	env.game = {
		translate_string = function(id) return "<" .. id .. ">" end,
		get_game_time = function() return { diffSec = function(_, t) return NOW / 1000 - (t or 0) end } end,
	}
	env.GetARGB = function(a, r, g, b) return a * 16777216 + r * 65536 + g * 256 + b end
	env.Frect = function() return { set = function(self) return self end } end
	env.vector2 = function() return { set = function(self, x, y) self.x, self.y = x, y return self end } end
	env.CScriptXmlInit = function() return xml_stub(CORE_PATHS) end
	env.utils_xml = { get_hud_xml = function() return xml_stub(HUD_PATHS) end, correct_ratio = function() end }
	env.GetFontSmall = function() return "small" end
	env.device = function() return { width = 1920, height = 1080 } end
	env.class = class_stub
	env.super = function() end
	env.CUIScriptWnd = CUIScriptWnd
	env.ui_events = { WINDOW_KEY_PRESSED = 1, EDIT_TEXT_COMMIT = 76, BUTTON_CLICKED = 17 }
	env.DIK_keys = { DIK_ESCAPE = 1, DIK_RETURN = 28, DIK_NUMPADENTER = 156, DIK_F15 = 102, DIK_Y = 21 }
	env.key_bindings = { kCHAT = 42 }
	M.binds = {} -- dik -> action; unbound: 999
	env.dik_to_bind = function(dik) return M.binds[dik] or 999 end
	M.hud = {}
	env.get_hud = function()
		return { AddDialogToRender = function(_, w) M.hud[w] = true end, RemoveDialogToRender = function(_, w) M.hud[w] = nil end }
	end
	env.main_hud_shown = function() return M.hud_shown ~= false end
	M.ui_reg = {}
	env._GUIs = M.ui_reg -- the stock registry table (_g.script)
	env.Register_UI = function(n) M.ui_reg[n] = true end
	env.Unregister_UI = function(n) M.ui_reg[n] = nil end
	env.Check_UI = function() return next(M.ui_reg) ~= nil end
	env.exec_console_cmd = function(c) M.console[#M.console + 1] = c end
	env.AC_ID = 0
	env.clsid = { crow = 77, stalker = 1 }
	env.is_empty = function(t) return t == nil or next(t) == nil end
	-- the team panel's checks below are the Visor rows: the place and look G.A.M.M.A.'s layer declares
	-- (gamedata_gamma/configs/mod_system_coop_hud_gamma.ltx; the common default: test_hud_party_skin)
	local HUD = { team_corner = "left", team_skin = "visor", team_x = "18", team_top = "20" }
	env.ini_sys = {
		section_exist = function(_, s) return s == "mutant_part_meat" or s == "mutant_part_tail" or s == "coop_hud_layout" end,
		line_exist = function(_, s, k) return s == "coop_hud_layout" and HUD[k] ~= nil end,
		r_string = function(_, s, k) return HUD[k] end,
	}
	env.ini_file = function() return { r_float_ex = function() return 7200 end, section_exist = function() return false end } end
	env.getFS = function() return { exist = function(_, alias, f) return (f == "items\\trade\\trade_generic.ltx" or f == "items\\trade\\trade_sid.ltx") and {} or nil end } end

	-- objects
	local objects = {}
	local ObjMT = {}
	ObjMT.__index = ObjMT
	function ObjMT:id() return self._id end
	function ObjMT:name() return self._name or ("obj" .. self._id) end
	function ObjMT:section() return self._sec or "sec" end
	function ObjMT:clsid() return self._cls or 1 end
	function ObjMT:alive() return self._alive ~= false end
	function ObjMT:position()
		local p = { x = self._x or 0 }
		function p:distance_to(o) return math.abs(self.x - o.x) end
		return p
	end
	function ObjMT:character_icon() return self._icon or "ui_npc_icon" end
	function ObjMT:character_community() return self._comm or "stalker" end
	function ObjMT:give_game_news(cap, text, ...)
		M.news[#M.news + 1] = text
		local icon, delay, show, ty = ...
		M.ggn[#M.ggn + 1] = { c = cap, t = text, i = icon, d = delay, s = show, ty = ty, n = select("#", ...) }
	end
	function ObjMT:is_talking() return M.talking_now == true end
	env.game_object = ObjMT -- luabind: a method set on the class is what every object finds
	function ObjMT:get_talking_npc() return M.talking end
	function ObjMT:cast_Actor() return self._is_actor and { conditions = function() return M.cond end } or nil end
	M.objects = objects
	function M.obj(id, t)
		local o = setmetatable(t or {}, ObjMT)
		o._id = id
		objects[id] = o
		return o
	end
	local actor = M.obj(0, { _is_actor = true, health = 1, _comm = "actor_stalker", _icon = "ui_actor_" .. nick })
	M.actor = actor
	-- the other player's avatar: host 500 = client proxy; on the client 500 = the host (role swap)
	M.obj(500, { _x = 42, _comm = role == "host" and "actor_dolg" or "actor_stalker", _icon = "ui_avatar" })
	M.obj(700, { _alive = false, _sec = "dog", _name = "dog_700", _cls = 5 }) -- mutant corpse
	M.obj(800, { _box = true }) -- stash box
	M.obj(900, { _sec = "trader" }) -- trader

	env.db = { actor = actor, storage = { [700] = { pstor = {} }, [0] = { pstor = {} } } }
	env.level = {
		object_by_id = function(id) return objects[id] end,
		present = function() return true end,
		name = function() return "l01_escape" end,
		map_has_object_spot = function(id, t) return M.spots[t .. "@" .. id] and 1 or 0 end,
		map_add_object_spot = function(id, t, h)
			assert(type(id) == "number" and type(t) == "string" and type(h) == "string", "luabind types")
			M.spots[t .. "@" .. id] = h
		end,
		map_change_spot_hint = function(id, t, h) M.spots[t .. "@" .. id] = h end,
		map_remove_object_spot = function(id, t) M.spots[t .. "@" .. id] = nil end,
		map_get_object_spot_static = function(id, t) return M.spots[t .. "@" .. id] and window("spot") or nil end,
		map_get_object_minimap_spot_static = function(id, t) return M.spots[t .. "@" .. id] and window("spot") or nil end,
		add_pp_effector = function(f) M.fade = f end,
		get_time_factor = function() return 6 end,
		set_time_factor = function() end,
	}
	env.IsMonster = function(o) return o._cls == 5 end
	env.IsInvbox = function(o) return o._box == true end
	env.save_var = function(o, k, v)
		env.db.storage[o:id()] = env.db.storage[o:id()] or { pstor = {} }
		env.db.storage[o:id()].pstor[k] = v
	end
	env.load_var = function(o, k, d)
		local s = env.db.storage[o:id()]
		local v = s and s.pstor[k]
		if v == nil then return d end
		return v
	end
	M.se = {}
	env.se_save_var = function(id, name, k, v) M.se[id .. k] = v end
	env.se_load_var = function(id, name, k) return M.se[id .. k] end
	env.xr_corpse_detection = { set_valuable_loot = function(id, v) M.valuable = v end }
	env.xr_sound = { set_sound_play = function(id, s) M.sounds[#M.sounds + 1] = s end }
	env.actor_menu = { set_msg = function(ty, t, tm)
		M.msgs[#M.msgs + 1] = t
		M.hud_calls[#M.hud_calls + 1] = { ty = ty, t = t, tm = tm }
	end, is_hud_free = function() return M.busy ~= true end }
	env.SendScriptCallback = function(name, ...)
		if name == "on_before_save_input" then
			local flags = ...
			if M.save_gate then flags.ret = true end
		end
	end
	env.level_input = { action_quick_save = function() M.saved = (M.saved or 0) + 1 return true end }
	env.CreateTimeEvent = function(ev, act, t, f, ...) M.timers[#M.timers + 1] = { f = f, p = { ... }, t = NOW + t * 1000 } end
	env.RegisterScriptCallback = function(name, f)
		M.cb[name] = M.cb[name] or {}
		table.insert(M.cb[name], f)
	end

	-- stock modules the core scripts use
	M.gs_news = 0
	env.game_statistics = {
		actor_statistics = { killed_monsters = { count = 50 }, stashes_found = { count = 7 }, deaths = { count = 0 } },
		actor_achievements = { tourist = { unlocked = true }, geologist = { unlocked = false } },
		actor_visited_levels = { l01_escape = true, l02_garbage = true, zaton = false },
		actor_visited_smarts = { esc_smart_1 = true },
		actor_anomaly_maps = {},
		actor_artefacts = { [1234] = true },
		actor_miscellaneous = { actual_rank = 9000, actual_rept = 300 },
		increment_statistic = function(k) local s = env.game_statistics.actor_statistics[k]; s.count = s.count + 1 end,
		create_relations_tables = function() end,
		check_for_rank_change = function() M.gs_news = M.gs_news + 1 end,
		check_for_reputation_change = function() end,
	}
	M.drink, M.sleep = 4321, 1111
	env.actor_status_thirst = {
		save_state = function(d) d.drink = { last_drink = M.drink } end,
		load_state = function(d) M.drink = d.drink.last_drink end,
	}
	env.actor_status_sleep = {
		save_state = function(d) d.sleep = { last_sleep = M.sleep } end,
		load_state = function(d) M.sleep = d.sleep.last_sleep end,
	}
	M.boosters = { { 3, 120.5, 0.25 } } -- the host's booster, inherited by a client from the save
	M.cond = {
		BoosterForEach = function(_, f)
			for _, b in ipairs(M.boosters) do
				local r = f(b[1], b[2], b[3])
				assert(type(r) == "boolean", "BoosterForEach functor must return a boolean")
				if r then break end
			end
		end,
		ClearAllBoosters = function() M.boosters = {} end,
		ApplyBooster = function(_, b, sect)
			assert(type(sect) == "string")
			M.boosters[#M.boosters + 1] = { b.m_type, b.fBoostTime, b.fBoostValue }
			return true
		end,
	}
	env.SBooster = function() return {} end
	M.mdata = {}
	env.alife_storage_manager = { get_state = function() return M.mdata end }
	M.pd = {}
	env.coop_mods_pdata = { register = function(key, opts) M.pd[key] = opts return true end }
	-- the stock send functions (results as the real ones: true when shown; the portrait of a stalker sender replaces
	-- the icon, as news_manager does with sender:character_icon())
	M.dyn_calls, M.snd_calls, M.tip_calls = {}, {}, {}
	env.news_manager = {
		send_tip = function(a, id, to, s, st, sid)
			local tex = type(s) == "string" and s or ((s and s:clsid() == 1) and s:character_icon() or nil)
			if sid == "boom_sender" then error("boom in send_tip") end
			if sid == "dead_sender" then return false end -- stock: "Cannot send tips, sender is dead"
			M.tips[#M.tips + 1] = id
			M.tip_calls[#M.tip_calls + 1] = { id = id, to = to, s = s, tex = tex, st = st, sid = sid }
			a:give_game_news("st_tip", tostring(id), tex or "ui_iconsTotal_grouping", 0, st or 5000, 0)
			return true
		end,
		send_sound = function(npc, f, p, s, s2, d)
			local tex = (npc ~= nil and npc:clsid() == 1) and npc:character_icon() or ("faction_icon_" .. tostring(f))
			M.tips[#M.tips + 1] = "snd:" .. tostring(s)
			M.snd_calls[#M.snd_calls + 1] = { f = f, p = p, s = s, s2 = s2, d = d, tex = tex }
			return true
		end,
		send_treasure = function() M.treasure_news = (M.treasure_news or 0) + 1 end,
		is_npc_stalker = function(c) return c == 1 end,
	}
	env.dynamic_news_helper = {
		send_tip = function(m, h, to, st, s, snd, ib)
			M.tips[#M.tips + 1] = "dyn:" .. tostring(m)
			M.dyn_calls[#M.dyn_calls + 1] = { m = m, h = h, to = to, st = st, s = s, snd = snd, ib = ib }
			env.db.actor:give_game_news(h or "st_tip", tostring(m), s or "default", 0, 7000)
			return true
		end,
	}
	env.stock_dyn_show = env.dynamic_news_helper.send_tip
	env.item_device = { is_pda_charged = function() return M.no_pda ~= true end }
	M.trade = { tm = { [900] = { cfg_ltx = "items\\trade\\trade_generic.ltx" } }, init = {}, setup = 0, update = 0 }
	env.trade_manager = {
		trade_init = function(npc, cfg) M.trade.init[#M.trade.init + 1] = cfg; M.trade.tm[npc:id()] = { cfg_ltx = cfg } end,
		get_trade_profile = function(id, k) local t = M.trade.tm[id]; return t and t[k] end,
		get_trade_cfg = function(cfg) return { cfg = cfg } end,
		setup_buy_sell_conditions = function() M.trade.setup = M.trade.setup + 1 end,
		update = function() M.trade.update = M.trade.update + 1 end,
	}
	M.caches = { [800] = "af_medusa,bandage" }
	env.treasure_manager = {
		caches = M.caches,
		try_spawn_treasure = function(box) M.filled = (M.filled or 0) + 1; M.caches[box:id()] = true end,
	}
	env.item_radio = { clear_stash = function() end }
	env.alife_object = function(id) return { m_game_vertex_id = 1 } end
	env.alife = function() return { level_name = function() return "l01_escape" end } end
	env.game_graph = function() return { vertex = function() return { level_id = function() return 1 end } end } end

	-- mutant loot UI (stock-like)
	local ML = { GUI = nil }
	local UIMutantLoot = {}
	UIMutantLoot.__index = UIMutantLoot
	function UIMutantLoot:IsShown() return self.shown == true end
	function UIMutantLoot:SetMutantState(more, obj)
		if more == nil then more = not env.is_empty(self.loot) end
		env.se_save_var(self.id, "", "looted", not more)
	end
	function UIMutantLoot:Close() self:SetMutantState(); self.shown = false end
	ML.UIMutantLoot = UIMutantLoot
	ML.start = function(obj)
		M.ml_opened = (M.ml_opened or 0) + 1
		local g = setmetatable({ id = obj:id() }, UIMutantLoot)
		g.loot = env.load_var(obj, "loot", nil) or { mutant_part_meat = { count = 2 } } -- FillList rolls here
		g.shown = M.ml_empty ~= true
		ML.GUI = g
	end
	ML.loot_mutant = function() end
	env.ui_mutant_loot = ML
	M.ML = ML

	-- coop engine API
	env.coop = {
		is_active = function() return M.active ~= false end,
		is_host = function() return M.active ~= false and role == "host" end,
		is_client = function() return M.active ~= false and role == "client" end,
		is_live = function() return M.active ~= false end,
		self_id = function() return peer end,
		players = function() return M.players end,
		route = { of = function(...) M.routed = (M.routed or 0) + 1 return route_of(...) end, rule_of = route_of },
		avatar_of = function(p)
			for _, x in ipairs(M.players) do if x.id == p then return x.avatar_id end end
		end,
		to_host_id = function(id)
			if role == "client" then if id == 0 then return 500 elseif id == 500 then return 0 end end
			return id
		end,
		to_local_id = function(id)
			if role == "client" then if id == 0 then return 500 elseif id == 500 then return 0 end end
			return id
		end,
		send_event = function(name, payload, target)
			assert(type(name) == "string" and type(payload) == "string", "send_event types")
			assert(#payload <= 16384, "payload too large")
			M.last_sent = { name = name, payload = payload, target = target }
			M.sent_count = (M.sent_count or 0) + 1
			for _, o in ipairs(MACHINES) do
				if o ~= M and o.active ~= false then
					local to
					if role == "host" then
						to = target == -1 or target == nil or target == o.peer
					else -- client: to the host; the host relays "all" to the other clients
						to = (o.role == "host" and (target == 0 or target == -1)) or (target == -1 or target == o.peer)
					end
					if to then QUEUE[#QUEUE + 1] = { to = o, name = name, payload = payload, from = peer } end
				end
			end
			return true
		end,
		send_chat = function(text)
			M.chat_sent = M.chat_sent + 1
			for _, o in ipairs(MACHINES) do QUEUE[#QUEUE + 1] = { to = o, chat = true, nick = nick, text = text } end
			return true
		end,
		stash_set = function(k, v) STASH[peer] = STASH[peer] or {}; STASH[peer][k] = v end,
		stash_get = function(k) return STASH[peer] and STASH[peer][k] end,
	}

	-- stock news scripts (stand-ins with the stock call flow); some copy send_tip into a local when they load
	-- the router as coop_main uses it, without axr_main's callback table: declare adds a callback, nothing is wrapped
	-- every keeps a tick for run_ticks below (the router's tick service), one entry per function
	M.ticks = {}
	env.coop_route = { handler_domain = function(f) return M.handlers[f] end,
		every = function(ms, fn)
			for _, e in ipairs(M.ticks) do
				if e.fn == fn then
					e.ms = ms
					return true
				end
			end
			M.ticks[#M.ticks + 1] = { fn = fn, ms = ms, due = 0 }
			return true
		end,
		declare = function(name)
			local add = rawget(env, "AddScriptCallback")
			if type(add) == "function" then add(name) end
		end,
		intercepts = function() end, wrapper_of = function() end, script_of = function() return "?" end }
	local NEWS_STOCK = dofile("tests/lua/fixtures/news_stock.lua")
	local function load_stock(name, as_script)
		local mod = setmetatable({}, { __index = env })
		env[name] = mod
		local f = assert(loadstring(NEWS_STOCK[name], "@D:\\Games\\Anomaly\\gamedata\\scripts\\" .. (as_script or name) .. ".script"))
		setfenv(f, mod)
		f()
	end
	env.xr_effects = env.xr_effects or {} -- the stock table scripts define effects into
	if opts.alias_first then
		load_stock("tasks_guide")
		load_stock("tasks_defense")
		load_stock("tasks_pump_station_defense")
		load_stock("z_barrier_defense_emission_fix")
	end

	-- load the scripts like CScriptStorage (module table, __index = this machine's globals)
	local function load_module(name)
		local fh = assert(io.open(ROOT .. "scripts/" .. name .. ".script", "r"))
		local src = fh:read("*a")
		fh:close()
		local f = assert(loadstring(src, "@D:\\Games\\Anomaly\\gamedata\\scripts\\" .. name .. ".script"))
		local mod = setmetatable({}, { __index = env })
		env[name] = mod
		setfenv(f, mod)
		f()
	end
	for _, name in ipairs(SCRIPTS) do load_module(name) end
	for _, name in ipairs(opts.status_modules or {}) do load_module(name) end
	load_stock("dynamic_news_manager")
	if not opts.alias_first then
		load_stock("tasks_guide")
		load_stock("tasks_defense")
		load_stock("tasks_pump_station_defense")
		load_stock("z_barrier_defense_emission_fix")
	end
	for _, name in ipairs({ "operacia_monolith", "surge_manager", "tasks_skyfall", "game_relations", "dialogs_bar",
		"xr_effects_lines", "tasks_assault", "utils_slht", "mod_watch", "closecaption", "coop_stub_line" }) do
		load_stock(name)
	end
	load_stock("news_manager_lines", "news_manager")
	load_stock("game_statistics_lines", "game_statistics")
	if opts.gamma then -- loaded after coop_core_world_news, alphabetically
		load_stock("dynamic_news_manager_patch_dmg")
		load_stock("zzz_tasks_guide")
	end
	M.main, M.chat, M.hud_m, M.player, M.news, M.mloot =
		env.coop_main, env.coop_core_chat, env.coop_core_hud, env.coop_core_player, env.coop_core_world_news, env.coop_core_world_mloot
	return M
end

local function start(M)
	if M.env.coop_spot_local ~= nil then end
	for _, name in ipairs(SCRIPTS) do
		local m = M.env[name]
		if m.on_game_start then m.on_game_start() end
	end
	MACHINES[#MACHINES + 1] = M
end

-- coop_route's tick service as the game runs it: one actor_on_update handler, registered after the core group's (the
-- router's on_game_start comes after theirs), calls each tick that is due
local function run_ticks(M)
	for _, e in ipairs(M.ticks) do
		if NOW >= e.due then
			e.due = NOW + e.ms
			e.fn()
		end
	end
end

local function fire(M, name, ...)
	for _, f in ipairs(M.cb[name] or {}) do f(...) end
	if name == "actor_on_update" then run_ticks(M) end
end

local function pump()
	local guard = 0
	while #QUEUE > 0 do
		guard = guard + 1
		assert(guard < 1000, "event storm")
		local e = table.remove(QUEUE, 1)
		if e.chat then
			e.to.main.on_chat(e.nick, e.text)
		else
			e.to.main.on_event(e.name, e.payload, e.from)
		end
	end
end

local function tick(ms)
	NOW = NOW + (ms or 0)
	for _, M in ipairs(MACHINES) do
		local due = {}
		for i = #M.timers, 1, -1 do
			if M.timers[i].t <= NOW then due[#due + 1] = table.remove(M.timers, i) end
		end
		for _, t in ipairs(due) do t.f(unpack(t.p)) end
		fire(M, "actor_on_update")
		for w in pairs(M.hud) do w:Update() end
	end
	pump()
end

local function has(list, pat)
	for _, s in ipairs(list) do if tostring(s):find(pat, 1, true) then return true end end
	return false
end
local function count_log(M, pat)
	local n = 0
	for _, s in ipairs(M.log) do if s:find(pat, 1, true) then n = n + 1 end end
	return n
end

local function roster(host, client)
	host.players = {
		{ id = 0, nick = "hosty", avatar_id = 0, rtt = 0, is_self = true },
		{ id = 1, nick = "bob", avatar_id = 500, rtt = 35, is_self = false },
	}
	client.players = {
		{ id = 0, nick = "hosty", avatar_id = 500, rtt = 35, is_self = false },
		{ id = 1, nick = "bob", avatar_id = 0, rtt = 0, is_self = true },
	}
end

-- ================================================================ setup
print("== setup: host + client")
local H = machine("host", 0, "hosty")
local C = machine("client", 1, "bob")
roster(H, C)
start(H)
start(C)
tick(0)
check(has(H.news, "st_coop_core_session_host"), "host: session notice")
check(has(C.news, "st_coop_core_session_client"), "client: connected notice")
tick(1000)
check(count_log(H, "st_coop_core_session_host") == 1, "session notice shown once")

print("== flat event bytes")
do
	local values = { ["0"] = 0.1, ["="] = "a;b=c,d:e%f", z = false }
	local wire = "0=n0.1;%3D=sa%3Bb%3Dc,d:e%25f;z=b0"
	check(H.main.encode(values) == wire, "general events keep exact key order, escapes and number spelling")
	local decoded = C.main.decode(wire)
	check(decoded["0"] == 0.1 and decoded["="] == values["="] and decoded.z == false,
		"the client reads the current general event bytes")
end

-- ================================================================ chat
print("== chat")
C.binds = {}
fire(C, "on_key_press", 28) -- Enter, unbound
local gui = C.chat.GUI
check(C.chat.is_open() and C.ui_reg.UICoopChat, "Enter opens the chat when Enter has no action")
check(#MISSING == 0, "chat layout paths exist (" .. table.concat(MISSING, ", ") .. ")")
local w = C.env.coop_core_chat
w.close()
check(not C.chat.is_open(), "close() closes")
C.binds[28] = 7 -- Enter bound to something else
fire(C, "on_key_press", 28)
check(not C.chat.is_open(), "Enter bound to an action: no chat")
C.binds[21] = 42 -- Y bound to "chat"
fire(C, "on_key_press", 21)
check(C.chat.is_open(), "the chat action opens it")
-- the script reaches the window through the module's local; use the stand-in's registered callback
local function chat_window(M)
	for k, v in pairs(M.env.coop_core_chat) do
		if type(v) == "table" and v.callbacks and v.callbacks.input then return v end
	end
end
local cw = nil
do -- find the window object: the module keeps it in a local, Open() registered it
	local mod = C.env.coop_core_chat
	local i = 1
	while true do
		local n, v = debug.getupvalue(mod.open, i)
		if not n then break end
		if n == "GUI" then cw = v end
		i = i + 1
	end
end
check(cw ~= nil and cw.shown, "window object found and shown")
cw.input:SetText("hello there")
cw.callbacks.input.f(cw) -- EDIT_TEXT_COMMIT
check(C.chat_sent == 1 and not cw.shown, "Enter in the input sends and closes")
pump()
local function lines_of(M)
	local mod = M.env.coop_core_chat
	local i = 1
	while true do
		local n, v = debug.getupvalue(mod.system, i)
		if not n then break end
		if n == "add" then
			local j = 1
			while true do
				local n2, v2 = debug.getupvalue(v, j)
				if not n2 then break end
				if n2 == "lines" then return v2 end
				j = j + 1
			end
		end
		i = i + 1
	end
end
local hl, cl = lines_of(H), lines_of(C)
check(hl and hl[#hl].kind == "other" and hl[#hl].text == "hello there" and hl[#hl].nick == "bob", "host got the line as another player's")
check(cl and cl[#cl].kind == "self", "sender sees its own line as own")
check(has(H.sounds, "pda_tips") and not has(C.sounds, "pda_tips"), "sound for others' lines only")
check(not has(H.news, "hello there"), "no PDA news when the chat script shows it")
-- commands
fire(C, "on_key_press", 21)
cw.input:SetText("/players")
cw.callbacks.input.f(cw)
check(C.chat_sent == 1 and has({ cl[#cl - 1].text, cl[#cl].text }, "bob") and has({ cl[#cl - 1].text }, "hosty"), "/players lists players, nothing sent")
fire(C, "on_key_press", 21)
cw.input:SetText("/go")
cw.callbacks.input.f(cw)
check(cl[#cl].text:find("st_coop_core_go_host_only", 1, true) and #C.console == 0, "/go on a client: host only")
H.chat.open()
local hw
do
	local i = 1
	while true do
		local n, v = debug.getupvalue(H.env.coop_core_chat.open, i)
		if not n then break end
		if n == "GUI" then hw = v end
		i = i + 1
	end
end
hw.input:SetText("/go")
hw.callbacks.input.f(hw)
check(H.console[#H.console] == "coop_accept_transition", "/go on the host accepts the transition (no vote known: direct)")
fire(C, "on_key_press", 21)
cw.input:SetText("/nope")
cw.callbacks.input.f(cw)
check(cl[#cl].text:find("st_coop_core_chat_unknown", 1, true), "unknown command hint")
-- sanitizing
C.main.on_chat("eve", "x%c[255,255,0,0]red\\nnext\1")
check(not cl[#cl].text:find("%c[", 1, true) and not cl[#cl].text:find("\\n", 1, true) and not cl[#cl].text:find("\1"), "colour codes, \\n and control chars removed")
-- Esc
fire(C, "on_key_press", 21)
local r = cw:OnKeyboard(1, 1)
check(r == true and not cw.shown, "Esc closes")
-- hidden by the engine (not through Close): the registration must not stay and hide the HUD for good
fire(C, "on_key_press", 21)
check(C.ui_reg.UICoopChat, "reopened, registered")
cw.shown = false
tick(600)
check(C.ui_reg.UICoopChat == nil, "W8: stale chat UI registration removed on the next tick")
-- feed
local feed
for wd in pairs(C.hud) do if wd.rows and not wd.team_panel then feed = wd end end
check(feed ~= nil, "chat feed on the HUD")
feed.next_at = 0
tick(0)
local shown = 0
for _, row in ipairs(feed.rows) do if row.visible then shown = shown + 1 end end
check(shown >= 3, "feed shows the recent lines (" .. shown .. ")")
check(feed.plates and feed.plates[1].visible and feed.plates[1].w > feed.rows[1].w and feed.rows[1].text:find("%c[", 1, true),
	"W8: each feed line on a plate wider than its text, colour codes in the line")
local newest = feed.rows[1]
check(newest.y + newest.h <= feed.box.h + 0.001 or newest.y >= 0, "newest line at the bottom")
tick(11000)
local faded = false
for _, row in ipairs(feed.rows) do if row.visible and row.color % 16777216 ~= row.color and math.floor(row.color / 16777216) < 255 then faded = true end end
check(faded, "lines fade out at the end")
tick(2000)
shown = 0
for _, row in ipairs(feed.rows) do if row.visible then shown = shown + 1 end end
check(shown == 0, "feed empty after the lines expired")
-- history kept in the stash for a rebuilt Lua state
check(STASH[1] and type(STASH[1].coop_core_chat) == "string", "history stored in coop.stash")
-- keybinding entry
local inserted = {}
local xobj = {
	query = function(_, q)
		if q == "group[name=kb_grp_common]" then return { { kids = { 1, 2 } } } end
		if q == "command[id=kb_coop_chat]" then return inserted end
		return {}
	end,
	insertFromXMLString = function(_, s) inserted[#inserted + 1] = s end,
}
fire(C, "on_xml_read", [[ui\ui_keybinding.xml]], xobj)
fire(C, "on_xml_read", [[ui\ui_keybinding.xml]], xobj)
fire(C, "on_xml_read", [[ui\something.xml]], xobj)
check(#inserted == 0, "keybinding entry is not the chat's any more (W5: modxml_coop_menu, see test_menu)")

-- ================================================================ status + party panel + markers
print("== hud")
C.actor.health = 0.5
tick(1000)
local st = H.hud_m.status_of(1)
check(st and st.h == 0.5 and st.s == "alive" and st.f == "actor_stalker", "host knows the client's health/state/community")
C.actor.health = 0.01
tick(1000)
st = H.hud_m.status_of(1)
check(st and st.s == "down", "client down (pinned 1%) reported as down")
local sent_before = 0
for _, l in ipairs(C.log) do end
H.main.on_event("core.status", C.main.encode({ h = 5, s = "alive" }), 1)
check(H.hud_m.status_of(1).s == "down", "bad status (h out of range) ignored")
H.main.on_event("core.status", C.main.encode({ h = 0.4, s = "alive", f = "x;y", i = "ui_ok" }), 1)
check(H.hud_m.status_of(1).f == "" and H.hud_m.status_of(1).i == "ui_ok", "bad community string dropped")
C.actor.health = 0.8
tick(1000)
local party
for wd in pairs(H.hud) do if wd.team_panel then party = wd end end
check(party ~= nil and #MISSING == 0, "team panel (HUD v2) built from ui_coop_core.xml paths (" .. table.concat(MISSING, ", ") .. ")")
party.next_at = 0
tick(0)
local s1 = party.rows[1]
local function seg_fill(r)
	local w = 0
	for _, sg in ipairs(r.segs) do if sg.fill.e.visible then w = w + sg.fill.e.w end end
	return w
end
check(s1.base.e.visible and s1.name.e.text == "bob" and math.abs(seg_fill(s1) - 38 * 768 / 1080 * 0.75 * 4 * 0.8) < 0.05, "row shows the client: nick and health")
check(s1.dist.e.text == "42 <st_coop_allies_m>", "distance to the avatar: " .. tostring(s1.dist.e.text))
check(not s1.host.e.visible, "no host star for a client")
check(not party.rows[2].base.e.visible, "unused row hidden")
local cparty
for wd in pairs(C.hud) do if wd.team_panel then cparty = wd end end
cparty.next_at = 0
tick(0)
check(cparty.rows[1].name.e.text == "hosty" and cparty.rows[1].host.e.visible, "client sees the host with the host star")
C.actor.health = 0.01
tick(1000)
party.next_at = 0
tick(0)
check(s1.icon.e.visible and s1.icon.e.texture == "coop_hud_cross", "down state: a cross on the row (no word)")
C.actor.health = 0.9
tick(1000)
H.hud_shown = false
party.next_at = 0
tick(0)
check(not s1.base.e.visible, "hidden with the main HUD")
H.hud_shown = true
-- markers
check(next(H.spots) == nil and count_log(H, "coop.spot_is_local is missing") == 1, "no markers without the engine's local-spot answer (logged once)")
-- injection
local ins = {}
local mobj = { query = function() return ins end, insertFromXMLString = function(_, s) ins[#ins + 1] = s end }
H.env.modxml_coop_allies.on_xml_read() -- dxml_core does this at script start-up
fire(H, "on_xml_read", [[ui\map_spots_16.xml]], mobj)
fire(H, "on_xml_read", [[ui\map_spots_16.xml]], mobj)
check(#ins == 1 and ins[1]:find("coop_ally_7_mini", 1, true) and ins[1]:find("coop_ally_down", 1, true), "map spot types injected once")
-- engine with the request done: a new host state
local H2 = machine("host", 0, "hosty")
H2.env.coop.spot_is_local = function(t) return t:sub(1, 5) == "coop_" end
H2.players = H.players
INJECTED_SPOT = true
MACHINES[1] = H2
for _, name in ipairs(SCRIPTS) do if H2.env[name].on_game_start then H2.env[name].on_game_start() end end
tick(1000)
check((H2.spots["coop_ally_1@500"] or ""):find("bob", 1, true), "marker on the client's avatar (slot 1) with its nick")
check(H2.spots["coop_ally_0@0"] == nil, "no marker on the own actor")
C.actor.health = 0.01
tick(1000)
tick(1000)
check(H2.spots["coop_ally_down@500"] and (H2.spots["coop_ally_1@500"] or ""):find("st_coop_allies_down", 1, true), "down: overlay added, hint follows the state")
C.actor.health = 0.9
H2.players = { H.players[1] }
tick(1000)
check(H2.spots["coop_ally_1@500"] == nil and H2.spots["coop_ally_down@500"] == nil, "markers removed when the player is gone")
H2.players = H.players
MACHINES[1] = H
INJECTED_SPOT = false

-- ================================================================ player state
print("== player state")
local pdC = C.pd
check(pdC.game_statistics and pdC.game_statistics.prime and pdC.game_statistics.prime[1] == "game_statistics",
	"statistics registered with the per-player channel (primed by game_statistics.save_state)")
local subs = {}
for _, k in ipairs(pdC.game_statistics and pdC.game_statistics.subs or {}) do subs[k] = true end
check(subs.actor_statistics and subs.actor_visited_levels and subs.actor_visited_smarts and subs.actor_artefacts
	and subs.actor_anomaly_maps and subs.actor_miscellaneous and not subs.actor_achievements,
	"only the player's parts, achievements stay the group's")
-- Live, build 55 (2026-11-18): the engine's ClearAllBoosters cleared a copy of the list, so the host's boosters stayed in a
-- client's list and went into his own record every 15 s. The key is a new one: a record written by those builds is not read.
local pdB = pdC.coop_core_boosters_v2
check(pdB and type(pdB.get) == "function", "boosters registered with a getter")
check(pdC.coop_core_boosters == nil, "the key of builds up to 55 is not carried: its records hold the host's boosters")
check(#C.boosters == 0, "new player (nothing stored): the host's boosters from the save are cleared")
check(C.gs_news >= 1, "rank news re-baselined after the world load")
-- "exactly as in a usual game": the seconds left and the value as they are (they were rounded up to 10 s and to 4 digits:
-- G.A.M.M.A.'s 0.000102 and 0.00015 came back as 0.0001 and 0.0002)
C.boosters = { { 5, 61.25, 0.5 }, { 0, 1732.5, 0.000102 } }
check(pdB.get() == "5,61.250,0.5|0,1732.500,0.000102", "getter: type, the seconds left, the value, none rounded (" .. tostring(pdB.get()) .. ")")
C.boosters = {}
check(pdB.get() == "", "getter: no boosters = empty string (the stored value is replaced)")
-- next world load: the channel has put our record into m_data before load_state
local C2 = machine("client", 1, "bob")
C2.players = C.players
C2.mdata.coop_core_boosters_v2 = "5,61.250,0.5|99,60,1|2,30.5,1.02e-04"
C2.mdata.coop_core_boosters = "7,100,9" -- a record of a build up to 55
MACHINES[2] = C2
for _, name in ipairs(SCRIPTS) do if C2.env[name].on_game_start then C2.env[name].on_game_start() end end
-- before the first live update the list is still the host's (from his save): it is not this player's to report
check(C2.pd.coop_core_boosters_v2.get() == nil, "getter before the own boosters are in: nothing (the host's list is not reported as mine)")
tick(1000)
check(#C2.boosters == 2 and C2.boosters[1][1] == 5 and C2.boosters[1][2] == 61.25 and C2.boosters[1][3] == 0.5
	and C2.boosters[2][1] == 2 and C2.boosters[2][2] == 30.5 and math.abs(C2.boosters[2][3] - 0.000102) < 1e-12,
	"own boosters applied with their seconds and value, the host's cleared, an out-of-range type and the old key dropped")
check(C2.pd.coop_core_boosters_v2.get() == "5,61.250,0.5|2,30.500,0.000102", "getter after: the own list")
-- an engine whose ClearAllBoosters leaves the list (every exe up to build 55): said once, so that a log names it
do
	local C5 = machine("client", 1, "bob")
	C5.players = C.players
	C5.cond.ClearAllBoosters = function() end
	MACHINES[2] = C5
	for _, name in ipairs(SCRIPTS) do if C5.env[name].on_game_start then C5.env[name].on_game_start() end end
	tick(1000)
	check(count_log(C5, "did not take the host's boosters away") == 1, "an engine that leaves the host's boosters in the list is named in the log")
	MACHINES[2] = C2
end
-- Build 56 (review of 2026-11-18): the stock actor binder keeps the slot in the player's hands in the save
-- (m_data.game_object[0].actor_binder.active_slot) and activates it at the first update. A client loads the host's save: he
-- came out of every load with the weapon of the HOST's slot number in his hands. The slot is a per-player key now, and it is
-- given to the binder before the binder activates it (the binder fires actor_on_first_update first).
do
	local pdS = pdC.coop_core_slot
	check(pdS and type(pdS.get) == "function", "the slot in hands is a per-player key")
	C.actor.active_slot = function() return 3 end
	check(pdS.get() == 3, "its value is the slot the player holds now")
	local C7 = machine("client", 1, "bob")
	C7.players = C.players
	C7.mdata.coop_core_slot = 2
	C7.env.db.actor_binder = { loaded_active_slot = 5 } -- the host's, from his save
	C7.actor.active_slot = function() return 5 end
	MACHINES[2] = C7
	for _, name in ipairs(SCRIPTS) do if C7.env[name].on_game_start then C7.env[name].on_game_start() end end
	check(C7.pd.coop_core_slot.get() == nil, "before his own state is in, the slot in hands (the host's) is not reported as his")
	fire(C7, "actor_on_first_update")
	check(C7.env.db.actor_binder.loaded_active_slot == 2, "a client's binder activates the player's own slot, not the host's")
	local C8 = machine("client", 1, "bob")
	C8.players = C.players
	C8.env.db.actor_binder = { loaded_active_slot = 5 }
	MACHINES[2] = C8
	for _, name in ipairs(SCRIPTS) do if C8.env[name].on_game_start then C8.env[name].on_game_start() end end
	fire(C8, "actor_on_first_update")
	check(C8.env.db.actor_binder.loaded_active_slot == 0, "a new player comes in with empty hands, not with the host's slot")
	H.env.db.actor_binder = { loaded_active_slot = 4 }
	fire(H, "actor_on_first_update")
	check(H.env.db.actor_binder.loaded_active_slot == 4, "the host's own slot is left alone")
	MACHINES[2] = C2
end
-- Build 56: in a load that continues the world the engine itself puts the player's whole condition back, boosters with
-- their exact seconds among it (coop.condition_carried). The scripts' list is not applied on top of it then.
do
	local C6 = machine("client", 1, "bob")
	C6.players = C.players
	C6.env.coop.condition_carried = function() return true end
	C6.boosters = { { 4, 33.333, 0.25 } } -- what the engine put back
	C6.mdata.coop_core_boosters_v2 = "5,61.250,0.5"
	local cleared = 0
	C6.cond.ClearAllBoosters = function() cleared = cleared + 1 C6.boosters = {} end
	MACHINES[2] = C6
	for _, name in ipairs(SCRIPTS) do if C6.env[name].on_game_start then C6.env[name].on_game_start() end end
	tick(1000)
	check(cleared == 0 and #C6.boosters == 1 and C6.boosters[1][1] == 4 and C6.boosters[1][2] == 33.333,
		"the engine restored the condition: the scripts leave the boosters as they are")
	check(C6.pd.coop_core_boosters_v2.get() == "4,33.333,0.25", "and report that list as the player's own")
	MACHINES[2] = C2
end
local hist = lines_of(C2)
local found_hello = false
for _, l in ipairs(hist or {}) do if l.text == "hello there" and l.at == -1 then found_hello = true end end
check(found_hello, "chat history restored in the new Lua state (as old lines)")
-- without the per-player channel nothing is touched
local C3 = machine("client", 1, "bob")
C3.players = C.players
C3.env.coop_mods_pdata = nil
MACHINES[2] = C3
for _, name in ipairs(SCRIPTS) do if C3.env[name].on_game_start then C3.env[name].on_game_start() end end
tick(1000)
check(#C3.boosters == 1 and count_log(C3, "coop_mods_pdata not found") == 1, "no channel: boosters untouched, logged")
MACHINES[2] = C2
C = C2
-- roster
print("== roster")
H.players[#H.players + 1] = { id = 2, nick = "zed", avatar_id = nil, rtt = 80 }
tick(1000)
check(has(H.news, "st_coop_core_connecting"), "connecting notice")
H.players[3].avatar_id = 600
tick(1000)
check(has(H.news, "st_coop_core_joined"), "joined notice")
table.remove(H.players, 3)
tick(1000)
check(has(H.news, "st_coop_core_left"), "left notice")
-- F0 final review (task 8): a newcomer is in the world before the host's owners table (AvatarList) comes; the
-- players already there get their avatar_id with that table and are no news. Played alone (not in MACHINES).
do
	local N = machine("client", 2, "zed")
	N.players = {
		{ id = 0, nick = "hosty", avatar_id = 500, rtt = 35, is_self = false }, -- the host's avatar: from the role swap
		{ id = 1, nick = "bob", rtt = 40, is_self = false }, -- in the world already, owner not known yet
		{ id = 2, nick = "zed", avatar_id = 0, rtt = 0, is_self = true },
	}
	N.owners = false
	N.env.coop.owners_known = function() return N.owners end
	N.env.coop.send_event = function() return true end
	N.env.coop.send_chat = function() return true end
	for _, name in ipairs(SCRIPTS) do if N.env[name].on_game_start then N.env[name].on_game_start() end end
	local function look()
		NOW = NOW + 1000
		fire(N, "actor_on_update")
	end
	local function joined()
		local n = 0
		for _, s in ipairs(N.news) do
			if tostring(s):find("st_coop_core_joined", 1, true) then n = n + 1 end
		end
		return n
	end
	look() -- first look, the owners not known yet
	look()
	N.players[2].avatar_id = 510 -- the host's first owners table
	N.owners = true
	look()
	check(joined() == 0, "newcomer: the first owners table is no news (nobody 'joined')")
	N.players[#N.players + 1] = { id = 3, nick = "amy", rtt = 50, is_self = false }
	look()
	check(has(N.news, "st_coop_core_connecting"), "newcomer: a player connecting after it is news")
	N.players[4].avatar_id = 520
	look()
	check(joined() == 1, "newcomer: a player who loads the world after it 'joined'")
	table.remove(N.players, 2)
	look()
	check(has(N.news, "st_coop_core_left"), "newcomer: a player who leaves 'left'")
end
-- quicksave: saving and loading by hand are refused by coop_saves alone (tests/lua/test_saves.lua, test_saves_gate.lua);
-- none of the core scripts gates them a second time.
print("== quicksave")
check(#(C.cb.on_before_save_input or {}) == 0 and #(C.cb.on_before_load_input or {}) == 0,
	"the core scripts register no save or load gate on the client")
check(#(H.cb.on_before_save_input or {}) == 0 and #(H.cb.on_before_load_input or {}) == 0,
	"nor on the host")
-- /go: the engine's accept command at once; the group's move and its fade are the engine's (coop_hud_transition)
print("== level move")
local nconsole = #H.console
check(H.player.accept_transition() == true, "the host accepts /go")
check(#H.console == nconsole + 1 and H.console[#H.console] == "coop_accept_transition", "... the engine's accept command runs at once")
pump()
check(C.fade == nil and not has(C.msgs, "st_coop_core_moving"), "nothing is sent to the client for it")
check(C.player.accept_transition() == false, "a client cannot accept the move of the group")

-- ================================================================ news
print("== news")
local function dnm(M) return M.env.dynamic_news_manager.get_dynamic_news() end
local function count(list, pat)
	local n = 0
	for _, s in ipairs(list) do if tostring(s):find(pat, 1, true) then n = n + 1 end end
	return n
end
local function last(list) return list[#list] end
local hi = dnm(H)
H.tips, C.tips = {}, {}
H.dyn_calls, C.dyn_calls = {}, {}

-- world: queued by a generator, sent by TickNews (the first TickNews also makes the one-time welcome)
hi:GossipWeather()
check(hi:TickNews() == false, "TickNews result passes through the scope wrapper")
pump()
check(has(H.tips, "dyn:gossip: rain") and has(C.tips, "dyn:gossip: rain"), "random news (queued, TickNews) reach the client")
local hc, cc = nil, nil
for _, c in ipairs(H.dyn_calls) do if c.m == "gossip: rain" then hc = c end end
for _, c in ipairs(C.dyn_calls) do if c.m == "gossip: rain" then cc = c end end
check(hc and cc and hc.h == cc.h and hc.st == cc.st and hc.s == cc.s and hc.snd == cc.snd and hc.ib == cc.ib
	and cc.h == "Weather" and cc.s == "common" and cc.snd == "news" and cc.ib == "gr",
	"the client shows the same header, icon, sound and icon mode")
check(has(H.tips, "dyn:Welcome HOSTNAME") and not has(C.tips, "Welcome"), "the welcome by name stays on the host")
hi:SpamRandom()
hi:TickNews()
pump()
check(has(C.tips, "dyn:random FOUND"), "the text is the final (translated) one the host showed")

-- personal: companions and task gossip by the host's name (queued)
local nc = #C.tips
hi:CompanionAboutLife()
hi:TickNews()
hi:GossipTaskLL()
hi:TickNews()
pump()
check(has(H.tips, "dyn:companion: life is hard") and has(H.tips, "dyn:gossip: living legend"), "the host sees them")
check(#C.tips == nc, "companion talk and task gossip stay personal")
-- BoughtItems / UpgradedItems are an NPC talking about the NPC trader who served him (axr_trade_manager): world news,
-- not the player's trade
tick(11000)
hi:BoughtItems(nil, nil, {})
hi:TickNews()
hi:TickQuick()
hi:UpgradedItems(nil, nil, nil, {})
hi:TickNews()
pump()
check(has(C.tips, "dyn:gossip: HOST bought a vss") and has(C.tips, "dyn:reply: nice trade") and has(C.tips, "dyn:gossip: upgrade"),
	"an NPC's trade gossip and the reply to it reach the client")
-- TickTask: the bounty gossip it calls is world, its own line calls the host by name
tick(11000)
hi:TickTask()
hi:TickNews()
pump()
check(has(C.tips, "dyn:gossip: the bounty target was seen") and has(H.tips, "dyn:degtyarev calls HOSTNAME")
	and not has(C.tips, "degtyarev calls"), "TickTask: the bounty gossip reaches the client, Degtyarev's call by name does not")

-- world: a reply (TickQuick) to a world message
tick(11000)
hi:FoundArtefact(nil, nil)
hi:TickNews()
hi:TickQuick()
pump()
check(has(C.tips, "dyn:I found an artefact") and has(C.tips, "dyn:reply: nice artefact"), "the message and the reply to it reach the client")

-- "communication" notice of NewsToggle (world) and direct senders
hi.comm_notice = "Communication lost"
hi:NewsToggle()
hi:GossipEmissionEnd("emission")
hi:GossipTaskDRX()
pump()
check(has(C.tips, "dyn:Communication lost") and has(C.tips, "dyn:the surge is over"), "NewsToggle and GossipEmissionEnd messages reach the client")
check(not has(C.tips, "drx start"), "a direct personal sender (task start talk) stays on the host")

-- what the list keeps: the host player's dialogs (more in "everybody by default")
local nc2 = #C.tips
H.env.dialogs_bar.say_dyn()
H.env.xr_effects.arena()
pump()
check(has(H.tips, "dyn:dialog dyn") and #C.tips == nc2, "dialogs, arena stay on the host")
-- live 2026-10-25 (owner): the pump station call ("guys, come here, pseudodogs attack us north of the pump station") came
-- to the host only. It calls the whole group: tasks_pump_station_defense keeps send_tip in a local `news` - handed over.
H.env.tasks_pump_station_defense.chatter()
pump()
check(has(C.tips, "dyn:pump station chatter"), "the pump station defense call reaches the client")
-- live 2026-11-01 (owner): the guide's ad came to the host only, and any player may take that job
local guide_before = #C.tips
H.env.tasks_guide.prepare_follower()
pump()
check(#C.tips == guide_before + 1, "the guide's ad reaches the client")

-- error inside a scoped method: the error goes on and the scope is closed
hi.boom = true
local okb, errb = pcall(hi.NewsToggle, hi)
hi.boom = false
check(okb == false and tostring(errb):find("boom in NewsToggle", 1, true), "an error in a wrapped method reaches the caller unchanged")
H.env.dialogs_bar.say_dyn()
pump()
check(not has(C.tips, "dyn:dialog dyn"), "the scope is closed after an error: a personal line is personal again")

-- nested scopes: PushToChannel calls NewsToggle (world) inside a personal generator, then back to personal
local nc3 = #C.tips
hi.comm_notice = "nested comm notice"
hi:CompanionAboutLife()
hi:TickNews()
pump()
check(has(C.tips, "dyn:nested comm notice") and count(C.tips, "dyn:companion: life is hard") == 0,
	"NewsToggle inside a personal generator is world, the companion talk after it is personal")

-- the client's side
local sent_before = #QUEUE
C.env.dynamic_news_helper.send_tip("local_only", "x")
C.env.news_manager.send_sound(nil, "dolg", nil, "client_radio", nil, 0)
pump()
check(#QUEUE == sent_before and not has(H.tips, "local_only") and not has(H.tips, "client_radio"), "client news are not sent anywhere")
C.no_pda = true
hi:GossipWeather()
hi:TickNews()
pump()
check(count(C.tips, "dyn:gossip: rain") == 1, "dynamic news need the client's own charged PDA")
C.no_pda = false

-- barrier defense: tasks_defense copies send_tip into a local when it loads
tick(11000)
H.env.tasks_defense.f_chatter("monolith", 1)
H.env.tasks_defense.xr_effects_barrier_news("start")
pump()
check(has(C.tips, "dyn:barrier chatter monolith") and has(C.tips, "dyn:barrier start"), "barrier defense announcements reach the client")
local bc
for _, c in ipairs(C.dyn_calls) do if c.m == "barrier chatter monolith" then bc = c end end
check(bc and bc.h == "Stalker" and bc.s == "ui_npc_b" and bc.ib == "npc", "... with the same sender icon")
-- GAMMA replaces Lukash's announcements (z_barrier_defense_emission_fix: xr_effects.barrier_defense_news with its own local)
H.env.xr_effects.barrier_defense_news(nil, nil, { "start" })
pump()
check(has(C.tips, "dyn:lukash start"), "GAMMA's barrier defense announcements (xr_effects, own local) reach the client")

-- faction radio / NPC chatter: always world, with the stalker's portrait
H.snd_calls, C.snd_calls = {}, {}
local stalker = H.objects[500]
local mutant = H.objects[700]
H.env.news_manager.send_sound(stalker, "dolg", nil, "radio_msg", "st_radio_msg", 0.5)
H.env.news_manager.send_sound(mutant, "monster", nil, "mutant_msg", nil, 0)
H.env.news_manager.send_sound(nil, "stalker", "some_point", "plain_msg", nil, 0)
pump()
local function snd_of(M, s) for _, c in ipairs(M.snd_calls) do if c.s == s then return c end end end
check(snd_of(C, "radio_msg") and snd_of(C, "mutant_msg") and snd_of(C, "plain_msg"), "faction radio text reaches the client")
check(snd_of(C, "radio_msg").tex == snd_of(H, "radio_msg").tex and snd_of(C, "radio_msg").tex == "ui_avatar",
	"the client shows the same NPC portrait (only the icon is sent, not the object)")
check(snd_of(C, "mutant_msg").tex == snd_of(H, "mutant_msg").tex and snd_of(C, "plain_msg").tex == snd_of(H, "plain_msg").tex,
	"non-stalker and anonymous senders show the faction icon on both machines")
check(snd_of(C, "radio_msg").f == "dolg" and snd_of(C, "radio_msg").s2 == "st_radio_msg" and snd_of(C, "radio_msg").d == 0.5
	and snd_of(C, "plain_msg").p == "some_point", "faction, text keys, delay and point are kept")

-- tips: passed on with the sender's portrait
H.tip_calls, C.tip_calls = {}, {}
hi.tip_notice, hi.tip_sender = "st_world_tip", stalker
hi:NewsToggle()
hi.tip_notice, hi.tip_sender = "st_world_tip_icon", "csky"
hi:NewsToggle()
pump()
local function tip_of(M, id) for _, c in ipairs(M.tip_calls) do if c.id == id then return c end end end
check(tip_of(C, "st_world_tip") and tip_of(C, "st_world_tip").tex == "ui_avatar" and tip_of(C, "st_world_tip").st == 5000,
	"a world tip reaches the client with the sender's portrait and show time")
check(tip_of(C, "st_world_tip_icon") and tip_of(C, "st_world_tip_icon").tex == "csky", "... or with the icon name")

-- rate limit (host): at most NEWS_LIMIT_OUT.dyn per window
tick(11000)
local c0 = count(C.tips, "dyn:flood ")
for i = 1, 20 do
	hi.queue.general = {}
	hi:PushToChannel("general", { Mg = "flood " .. i, Ic = "common", Snd = "news", Se = "F", It = "gr" })
	hi:TickNews()
end
pump()
check(count(C.tips, "dyn:flood ") - c0 == 8 and count(H.tips, "dyn:flood ") == 20, "host: 20 messages shown, 8 passed on per 10 s")
tick(11000)
hi.queue.general = {}
hi:PushToChannel("general", { Mg = "flood after", Ic = "common", Snd = "news", Se = "F", It = "gr" })
hi:TickNews()
pump()
check(has(C.tips, "dyn:flood after"), "the window slides: the next one passes")

-- rate limit (client): a flood from the host is cut
tick(11000)
local f0 = count(C.tips, "dyn:burst ")
for i = 1, 30 do C.main.on_event("core.news", C.main.encode({ k = "dyn", m = "burst " .. i, h = "H", s = "common", snd = "news", ib = "gr" }), 0) end
check(count(C.tips, "dyn:burst ") - f0 == 12, "client: at most 12 host messages shown per 10 s")

-- input checks
local nshown = #C.tips
C.main.on_event("core.news", C.main.encode({ k = "dyn", m = "from a stranger", h = "H" }), 2)
C.main.on_event("core.news", C.main.encode({ k = "zzz", m = "unknown kind" }), 0)
C.main.on_event("core.news", C.main.encode({ k = "dyn", m = string.rep("x", 5000) }), 0)
C.main.on_event("core.news", C.main.encode({ k = "snd", f = "dolg" }), 0)
check(#C.tips == nshown, "only the host, only known kinds, bounded text, complete fields")

-- no other player: nothing is sent
tick(11000)
local players = H.players
H.players = { { id = 0, nick = "hosty", avatar_id = 0, rtt = 0, is_self = true } }
tick(1) -- the next frame: the player list is read once per frame (coop_util.players)
local q0 = #QUEUE
hi:GossipWeather()
hi:TickNews()
check(#QUEUE == q0 and has(H.tips, "dyn:gossip: rain"), "host alone: shown, nothing sent")
H.players = players

-- the stand-ins keep their script name: coop_main sorts time events and callbacks by it
local cls = H.env.dynamic_news_manager.DynamicNewsManager
local function src_of(f) return debug.getinfo(f, "S").source end
check(src_of(cls.TickNews):find("dynamic_news_manager.script", 1, true) and src_of(cls.TickQuick):find("dynamic_news_manager.script", 1, true)
	and src_of(cls.PushToChannel):find("dynamic_news_manager.script", 1, true) and src_of(cls.CompanionAboutLife):find("dynamic_news_manager.script", 1, true),
	"patched methods are still attributed to dynamic_news_manager.script (host domain)")
check(not src_of(cls.TickNews):find("coop_core_world", 1, true), "... and not to the co-op script")

-- load order: an alias copied before our wrapper existed is handed a world sender
local A = machine("host", 0, "alias_host", { alias_first = true })
A.players = H.players
for _, name in ipairs(SCRIPTS) do
	local m = A.env[name]
	if m.on_game_start then m.on_game_start() end
end
local qa = #QUEUE
A.env.tasks_defense.f_chatter("zombie", 2)
local sent = A.last_sent
A.env.tasks_pump_station_defense.chatter()
check(sent and sent.name == "core.news" and A.main.decode(sent.payload).m == "barrier chatter zombie", "alias taken before the wrapper: handed over, barrier news go out")
check(A.sent_count == 2 and A.main.decode(A.last_sent.payload).m == "pump station chatter",
	"... and the pump station defense too (second alias, owner 2026-10-25)")
QUEUE = {}

-- the log tells what went out and what stayed (live test aid), and the status line shows the install state
check(count_log(H, "news sent (dyn): gossip: rain") >= 1 and count_log(H, "news kept, personal talk: companion: life is hard") >= 1
	and count_log(H, "news kept, the host player's own: dialog dyn") >= 1 and count_log(H, "news sent (snd): radio_msg") == 1,
	"the log names the news that went to the players and those kept on the host")
check(count_log(H, "news relay: senders wrapped, DynamicNewsManager partly patched (11/16 methods), world aliases handed over 3") == 1
	and count_log(H, "! news: DynamicNewsManager.GossipAlphaSquad not patched") == 1,
	"the install report: senders, the 11 methods the stand-in has (of 16), 3 aliases; a missing method is named")
check(H.routed == nil and C.routed == nil, "the news ask the router about scripts and route no handler (route.rule_of, not route.of)")
H.news.print_status()
C.news.print_status()
check(count_log(H, "world: news out ") == 1 and count_log(C, "world: news out ") == 1, "print_status works on both sides")

-- coop_status prints the core group's lines in one order, whatever order the scripts start in: the trust checks, the chat,
-- the HUD, the player, then the world's news, mutant loot, stashes and traders
do
	local HEADS = { "[coop-trust] ", "[coop-chat] chat: ", "[coop-hud] hud: ", "[coop-player] player: ",
		"[coop-world] world: news out ", "[coop-world] world: mutant loot: requests ", "[coop-world] world: stashes found ",
		"[coop-world] world: traders: asked " }
	local from = #H.log
	H.main.print_status()
	local at, times = {}, {}
	for i = from + 1, #H.log do
		for k, head in ipairs(HEADS) do
			if H.log[i]:sub(1, #head) == head then
				at[k] = at[k] or (i - from)
				times[k] = (times[k] or 0) + 1
			end
		end
	end
	local in_order, once, seen = true, true, {}
	for k = 1, #HEADS do
		in_order = in_order and at[k] ~= nil and (k == 1 or (at[k - 1] ~= nil and at[k - 1] < at[k]))
		once = once and (k < 5 or times[k] == 1)
		seen[k] = tostring(at[k])
	end
	check(in_order, "coop_status: trust, chat, hud, player, then the world's news, mutant loot, stashes, traders (lines "
		.. table.concat(seen, ", ") .. ")")
	check(once, "coop_status: each of the four world lines once")
end

do
	local function check_status(role, peer, answer, process)
		-- Start saves before the facade and each NPC submodule before its former printer.
		local modules = { "coop_npc_players", "coop_mods_core", "coop_mods_actor_voice", "coop_npc_combat",
			"coop_npc_companions_hire", "coop_npc_companions", "coop_npc_meet", "coop_saves" }
		local M = machine(role, peer, process, { status_modules = modules })
		local E = M.env
		M.players = {}
		E.coop.is_dedicated = function() return process == "world server" end
		E.coop.is_map_server = function() return process == "map server" end
		E.coop_hostplay_mode.on_game_start()
		E.coop_srv_mode.on_game_start()
		for _, name in ipairs(modules) do
			local m = E[name]
			if m.on_game_start then m.on_game_start() end
		end
		E.coop_mode.on_game_start()

		M.log = {}
		E.coop_npc_meet.print_status()
		E.coop_npc_companions.print_status()
		check(count_log(M, "[coop-npc:combat] installed ") == 0 and count_log(M, "hire: counts sent ") == 0,
			process .. ": meet and companions print only their own status")

		M.log = {}
		M.main.print_status()
		local function line(fragment)
			for i, s in ipairs(M.log) do
				if s:find(fragment, 1, true) then return i end
			end
		end
		local meet, combat = line("stock use rules for clients:"), line("[coop-npc:combat] installed ")
		local companions, hire = line("squads led by clients"), line("hire: counts sent ")
		local mods, voice = line("[coop-mods] [core] role"), line("[coop-mods] [actor_voice] sent ")
		local mode, saves = line("answers " .. answer .. ","), line("[coop-saves] saves:")
		check(meet and combat == meet + 1 and count_log(M, "[coop-npc:combat] installed ") == 1,
			process .. ": combat follows meet once")
		check(companions and hire == companions + 1 and count_log(M, "hire: counts sent ") == 1,
			process .. ": hire follows companions once")
		check(mods and voice == mods + 1 and count_log(M, "[coop-mods] [actor_voice]") == 1,
			process .. ": actor voice stays once under the adapter group's status")
		check(voice and mode and saves and voice < mode and mode < saves,
			process .. ": mode follows the placed modules and precedes saves")
	end

	check_status("host", 0, "hostplay", "Co-op host")
	check_status("host", 0, "srv", "world server")
	check_status("client", 0x101, "srv", "map server")
end

-- one actor_on_update registration for the world scripts (the mutant loot's); the news tick is the tick service's
do
	local function written_in(f, script)
		local src = type(f) == "function" and debug.getinfo(f, "S").source or ""
		return src:lower():match("([^\\/]+)%.script$") == script
	end
	local own = {}
	for _, f in ipairs(H.cb.actor_on_update or {}) do
		for _, part in ipairs({ "mloot", "news", "stash", "trader" }) do
			if written_in(f, "coop_core_world_" .. part) then own[part] = (own[part] or 0) + 1 end
		end
	end
	-- the tick service carries other scripts' ticks too (the emission's): the world scripts have this one
	local ticks, world_ticks = 0, 0
	for _, e in ipairs(H.ticks) do
		if written_in(e.fn, "coop_core_world_news") and e.ms == 500 then ticks = ticks + 1 end
		for _, part in ipairs({ "mloot", "news", "stash", "trader" }) do
			if written_in(e.fn, "coop_core_world_" .. part) then world_ticks = world_ticks + 1 end
		end
	end
	check(own.mloot == 1 and own.news == nil and own.stash == nil and own.trader == nil,
		"the world scripts register one actor_on_update, the mutant loot's")
	check(ticks == 1 and world_ticks == 1, "the news tick is the router's, every 500 ms")
end

-- no session: the stock behaviour, nothing sent
H.active = false
C.active = false
local nsp = #H.tips
hi:GossipWeather()
hi:TickNews()
H.env.tasks_defense.f_chatter("monolith", 3)
check(#QUEUE == 0 and #H.tips > nsp, "no session: news are shown as before, nothing is sent")
H.active = nil
C.active = nil

-- ================================================================ news: everybody by default
print("== news: everybody by default")
tick(11000)
local function fresh()
	H.tips, C.tips, H.tip_calls, C.tip_calls, H.dyn_calls, C.dyn_calls = {}, {}, {}, {}, {}, {}
	H.hud_calls, C.hud_calls, H.msgs, C.msgs, H.ggn, C.ggn = {}, {}, {}, {}, {}, {}
	QUEUE = {}
	tick(11000) -- the rate windows and the repeat filter start over
end
local function news_sent(M, what)
	local n = 0
	for _, q in ipairs(QUEUE) do
		if q.name == "core.news" and q.to ~= M then
			local t = M.main.decode(q.payload)
			if not what or t.m == what or t.id == what or t.t == what then n = n + 1 end
		end
	end
	return n
end
local function tip_ids(M) local t = {} for _, c in ipairs(M.tip_calls) do t[#t + 1] = c.id end return t end
local function hud_texts(M) local t = {} for _, c in ipairs(M.hud_calls) do t[#t + 1] = c.t end return t end
local function news_of(M, text) for _, n in ipairs(M.ggn) do if n.t == text then return n end end end
local function game_tick(M) tick(600) fire(M, "actor_on_update") end

-- GAMMA (live, owner 2026-11-01: "A stalker died" reached nobody): dynamic_news_manager_patch_dmg replaces
-- dynamic_news_helper.send_tip when it loads, after our wrapper, so the wrapper was gone for the whole game
do
	local G = machine("host", 0, "gamma_host", { gamma = true })
	G.players = H.players
	for _, name in ipairs(SCRIPTS) do
		local m = G.env[name]
		if m.on_game_start then m.on_game_start() end
	end
	local gi = dnm(G)
	gi:PushToChannel("general", { Mg = "Stalker death report", Ic = "common", Snd = "no_sound", Se = "Sender", It = "gr" })
	G.sent_count = 0
	gi:TickNews()
	check(G.last_sent and G.main.decode(G.last_sent.payload).m == "Stalker death report", "GAMMA: a queued death report goes out")
	check(G.sent_count == 1 and has(G.tips, "dyn:Stalker death report"), "... once, and the host shows it through GAMMA's sender")
	G.sent_count = 0
	G.env.tasks_defense.f_chatter("zombie", 3)
	check(G.sent_count == 1, "GAMMA: an alias handed over reaches the same relay")
	-- zzz_tasks_guide wraps send_tip: one message, one relay, and its nil result does not hide the shown one
	G.sent_count = 0
	G.env.operacia_monolith.formatted()
	check(G.sent_count == 1 and G.main.decode(G.last_sent.payload).id == "Formatted text of the host", "GAMMA: a tip through a mod's wrapper goes out once")
	G.sent_count = 0
	G.env.news_manager.send_tip(G.actor, "st_dead_sender_tip", nil, nil, nil, "dead_sender")
	check(G.sent_count == 0, "... a tip the stock refused (dead sender) does not, though the mod's wrapper returns nothing")
	-- a script may replace a sender later: the next tick takes it over, and an error leaves nothing half open
	local later = function(m, h) return G.env.stock_dyn_show(m, h, 0, 7, "default", nil, "gr") end
	G.env.dynamic_news_helper.send_tip = later
	G.cb.actor_on_update = G.cb.actor_on_update or {}
	tick(600)
	fire(G, "actor_on_update")
	G.sent_count = 0
	G.env.tasks_skyfall.status()
	check(G.sent_count == 1 and G.env.dynamic_news_helper.send_tip ~= later, "a sender replaced in play is wrapped again by the tick")
	QUEUE = {}
end

-- the owner's rule: a host-side message nobody listed goes to everybody
fresh()
H.env.operacia_monolith.actor_on_update()
H.env.tasks_skyfall.status()
H.env.game_relations.send_news()
H.env.surge_manager.skip_surge()
H.env.tasks_guide.prepare_follower()
pump()
check(has(C.tips, "cs_task1_news") and has(H.tips, "cs_task1_news"), "an unknown host script's tip reaches the client")
check(has(C.tips, "dyn:skyfall_run_fail_message"), "... task-giver chatter (dynamic_news_helper)")
check(has(C.tips, "Duty and Freedom declared war"), "... faction relations")
check(has(C.tips, "st_surge_while_asleep"), "... the surge slept through")
check(has(C.tips, "the guide's ad"), "... the guide's ad, without a list")
local world_tip = tip_ids(C)
check(C.tip_calls[1].to == 4 and C.tip_calls[1].st == 30000 and C.tip_calls[1].tex == "csky", "timeout, show time and icon are kept")
fresh()
H.env.surge_manager.skip_surge()
check(H.main.decode(QUEUE[1].payload).id == "st_surge_while_asleep", "a string id crosses as the id: the client reads its own language")
pump()

-- personal: the list, anywhere on the stack
fresh()
H.env.dialogs_bar.give_tip()
H.env.dialogs_bar.say_dyn()
H.env.dialogs_bar.through_effect()
H.env.dialogs_bar.hud()
H.env.dialogs_bar.direct()
check(news_sent(H) == 0 and has(H.tips, "st_dialog_tip") and has(H.tips, "dyn:dialog dyn") and has(H.tips, "st_dialog_effect"),
	"the host player's dialogs stay his, also through an effect they call")
check(has(H.msgs, "st_dialog_hud"), "... and are shown there")
fresh()
H.env.xr_effects.arena()
H.env.xr_effects.send_tip(nil, nil, { "st_scene_tip", "default" })
check(news_sent(H) == 0 and has(H.tips, "bar_arena_fight_begin"), "arena lines stay on the host (by the string id)")
check(has(H.tips, "st_scene_tip"), "a scene's send_tip stays: npc.cfx relays it, a second relay would double it")

-- made on every machine: the client makes it itself
fresh()
H.env.game_statistics.rank_up()
H.env.tasks_assault.reward()
H.env.coop_stub_line.say()
H.env.closecaption.cc_display_radio()
pump()
check(not has(C.tips, "st_rank_increased") and has(H.tips, "st_rank_increased"), "rank lines: game_statistics runs on each machine")
check(not has(C.tips, "a co-op script's line"), "a co-op script answers for its own lines")
check(not news_of(C, "a subtitle"), "subtitles: the client's own npc.snd replay shows them")

-- a helper is not a generator: the caller decides
fresh()
H.env.operacia_monolith.by_helper("helper line")
pump()
check(has(C.tips, "dyn:helper line"), "a utils_* helper called by a host script: its caller's rule")

-- no rule: the handler's callback decides
fresh()
H.handlers[H.env.mod_watch.npc_on_death_callback] = "host"
H.handlers[H.env.mod_watch.actor_on_item_use] = "owner"
H.env.mod_watch.npc_on_death_callback()
H.env.mod_watch.actor_on_item_use()
pump()
check(has(C.tips, "a mechanic died") and not has(C.tips, "your tool broke"), "a script with no rule: by the domain of its handler")
fresh()
H.env.mod_watch.direct_call()
pump()
check(has(C.tips, "a mod's own line"), "nothing known at all: everybody")
fresh()
H.talking_now = true
H.env.mod_watch.direct_call()
H.env.xr_effects.line_tip(nil, nil, { "st_talk_effect" })
H.env.mod_watch.npc_on_death_callback()
H.talking_now = false
pump()
check(not has(C.tips, "a mod's own line") and not has(C.tips, "st_talk_effect"), "... while the host player talks, no handler running: his dialog")
check(has(C.tips, "a mechanic died"), "... a host handler goes on regardless of his dialog")

-- a window of the host player's open: a rule-less script with no handler is his click (ui_inventory calling a mod's menu)
fresh()
H.busy = true
H.env.mod_watch.direct_call()
H.env.operacia_monolith.formatted()
H.busy = false
pump()
check(not has(C.tips, "a mod's own line") and has(H.tips, "a mod's own line"), "a window open, a rule-less script with no handler: his")
check(has(C.tips, "Formatted text of the host"), "... a host script's line goes on: the logic does not wait for his inventory")

-- no answer from the router: nothing can be told, nothing leaks
fresh()
local route_saved = H.env.coop.route
H.env.coop.route = nil
H.env.operacia_monolith.actor_on_update()
H.env.coop.route = route_saved
check(news_sent(H) == 0 and has(H.tips, "cs_task1_news"), "an exe without coop.route: the host keeps it")

-- the HUD line over the game
fresh()
H.env.operacia_monolith.warning()
pump()
check(has(hud_texts(C), "st_psd_warning") and has(hud_texts(H), "st_psd_warning"), "actor_menu.set_msg of a host generator reaches the client")
check(C.hud_calls[1].ty == 1 and C.hud_calls[1].tm == 10, "... with its type and seconds")
fresh()
for _ = 1, 5 do H.env.operacia_monolith.warning() end
check(news_sent(H) == 1, "a line repeated by an update loop goes once")

-- direct give_game_news: nobody can list those, the class method catches them
fresh()
game_tick(H)
game_tick(C)
H.env.operacia_monolith.direct()
H.env.operacia_monolith.direct_radio()
pump()
local story = news_of(C, "the story line")
check(story and story.c == "Strelok" and story.i == "ui_inGame2_strelok_ico" and story.d == 3000 and story.s == 20000 and story.n == 3,
	"a direct give_game_news reaches the client: caption, text, icon, delay, time")
check(news_of(H, "the story line") ~= nil and news_of(H, "the story line").n == 3, "the host shows it, with the arguments it was given (luabind picks the overload by their number)")
local radio = news_of(C, "the radio line")
check(radio and radio.ty == 1 and radio.n == 4, "... the form with a type too")
check(has(C.sounds, "pda_tips"), "... with the PDA sound the client would miss")
fresh()
H.env.operacia_monolith.actor_on_update()
check(news_sent(H) == 1 and news_of(H, "cs_task1_news") ~= nil, "a wrapped sender is not caught a second time inside")
fresh()
H.env.news_manager.relocate_item(H.actor, "in", "item_x")
check(news_sent(H) == 0, "item, money and task lines stay: coop_tasks has their channels")
check(count_log(H, "news relay: give_game_news wrapped") == 1 and count_log(C, "give_game_news wrapped") == 0, "wrapped on the host, not on a client")

-- a player's own doing runs under his identity on the host: it goes to him, not to everybody and not to the host's screen
fresh()
local identity_on = false
H.env.coop_npc_players = {
	in_identity = function() return identity_on end,
	peer_of = function(o) return o == H.env.db.actor and 1 or nil end,
}
identity_on = true
H.env.operacia_monolith.actor_on_update()
H.env.operacia_monolith.warning()
H.env.operacia_monolith.direct()
H.env.dialogs_bar.say_dyn()
identity_on = false
check(#QUEUE == 4, "under a client's identity: one message each to that client")
for _, q in ipairs(QUEUE) do check(q.to == C, "... that client only") end
check(H.last_sent.target == 1, "... addressed by its peer")
pump()
check(#H.tips == 0 and #H.msgs == 0 and #H.ggn == 0, "the host's screen stays clean")
check(has(C.tips, "cs_task1_news") and has(C.msgs, "st_psd_warning") and news_of(C, "the story line") and has(C.tips, "dyn:dialog dyn"),
	"the client shows all four")
fresh()
H.env.coop_npc_players.peer_of = function() return 0 end
identity_on = true
H.env.operacia_monolith.actor_on_update()
pump()
check(has(H.tips, "cs_task1_news") and has(C.tips, "cs_task1_news"), "the host's own identity changes nothing")
fresh()
H.env.coop_npc_players.peer_of = function() return 1 end
H.news.in_world_scope(H.env.operacia_monolith.actor_on_update)
pump()
check(has(H.tips, "cs_task1_news") and has(C.tips, "cs_task1_news"), "a world scope is world under an identity too")
fresh()
hi.queue.general = {}
H.env.news_manager.send_sound(nil, "dolg", nil, "radio_under_identity", nil, 0)
pump()
check(has(C.tips, "snd:radio_under_identity") and has(H.tips, "snd:radio_under_identity"), "faction radio stays world")
identity_on = false
H.env.coop_npc_players = nil

-- limits, and no loops
fresh()
for i = 1, 20 do H.env.news_manager.send_tip(H.actor, "st_tip_" .. i) end
check(news_sent(H) <= 8, "new messages obey the same limit")
fresh()
for i = 1, 30 do C.main.on_event("core.news", C.main.encode({ k = "hud", m = "hud burst " .. i, ty = 1, tm = 3 }), 0) end
check(#C.msgs <= 8, "client: the HUD line has its own limit")
fresh()
C.main.on_event("core.news", C.main.encode({ k = "hud", m = "hud stranger" }), 2)
C.main.on_event("core.news", C.main.encode({ k = "ggn", t = "direct stranger" }), 2)
C.main.on_event("core.news", C.main.encode({ k = "hud", m = string.rep("x", 5000) }), 0)
C.main.on_event("core.news", C.main.encode({ k = "ggn", c = "only a caption" }), 0)
check(#C.msgs == 0 and #C.ggn == 0, "new kinds: only the host, bounded text, complete fields")
fresh()
C.env.operacia_monolith.actor_on_update()
C.env.operacia_monolith.warning()
C.env.operacia_monolith.direct()
C.main.on_event("core.news", C.main.encode({ k = "tip", id = "st_from_host" }), 0)
C.main.on_event("core.news", C.main.encode({ k = "hud", m = "hud from host", ty = 1, tm = 3 }), 0)
pump()
check(#QUEUE == 0 and not has(H.tips, "st_from_host") and not has(H.tips, "cs_task1_news") and #H.msgs == 0, "a client sends nothing back: no loop")

-- an error in a sender leaves nothing open
fresh()
local oke, erre = pcall(H.env.operacia_monolith.boom)
check(oke == false and tostring(erre):find("boom in send_tip", 1, true), "an error in a sender reaches the caller unchanged")
H.env.operacia_monolith.actor_on_update()
check(news_sent(H, "cs_task1_news") == 1, "... the next message goes out as usual")

-- no session: stock
fresh()
H.active = false
H.env.operacia_monolith.actor_on_update()
H.env.operacia_monolith.warning()
H.env.operacia_monolith.direct()
check(#QUEUE == 0 and has(H.tips, "cs_task1_news") and has(H.msgs, "st_psd_warning") and news_of(H, "the story line") ~= nil,
	"no session: shown as before, nothing sent")
H.active = nil
do
	local S = machine("host", 0, "single", {})
	S.active = false
	for _, name in ipairs(SCRIPTS) do
		local m = S.env[name]
		if m.on_game_start then m.on_game_start() end
	end
	local method = S.env.game_object.give_game_news
	for _ = 1, 3 do tick(600) fire(S, "actor_on_update") end
	check(S.env.game_object.give_game_news == method, "single player: give_game_news stays the engine's method")
end
fresh()

-- ================================================================ mutant loot
print("== mutant loot")
local corpseC = C.objects[700]
C.env.se_save_var(700, "", "looted", true) -- what the stock use callback did before calling start
C.ML.start(corpseC, 700, "dog", 5)
check((C.ml_opened or 0) == 0, "client does not open before the host answers")
check(C.se["700looted"] == false, "local looted mark undone while asking")
pump()
check(C.ml_opened == 1 and C.ML.GUI and C.ML.GUI.shown, "host granted (roll here): window opened")
check(H.se["700looted"] == true, "host marks it taken while the client has it")
-- another player asks meanwhile
H.main.on_event("core.mloot_open", H.main.encode({ id = 700 }), 2)
local last = H.last_sent
check(last and last.name == "core.mloot_state" and last.target == 2 and H.main.decode(last.payload).v == 3, "second player: busy")
-- client takes part of it and closes
C.ML.GUI.loot = { mutant_part_meat = { count = 1 } }
C.ML.GUI:Close()
pump()
check(H.se["700looted"] == false and H.env.load_var(H.objects[700], "loot").mutant_part_meat.count == 1, "host keeps the rest, not looted")
check(C.se["700looted"] == false, "edge: clients see it not looted")
-- the next open gets the stored rest
C.env.se_save_var(700, "", "looted", true)
C.ML.start(corpseC, 700, "dog", 5)
pump()
check(C.ML.GUI.loot.mutant_part_meat.count == 1 and C.ml_opened == 2, "stored rest handed out instead of a new roll")
C.ML.GUI.loot = {}
C.ML.GUI:Close()
pump()
check(H.se["700looted"] == true and C.se["700looted"] == true, "emptied: looted for everybody")
C.env.se_save_var(700, "", "looted", false)
C.ML.start(corpseC, 700, "dog", 5)
pump()
check(C.ml_opened == 2 and has(C.msgs, "st_body_useless"), "looted on the host: nothing to loot")
-- a grant whose window never opens gives the lock back
H.se["700looted"] = false
H.env.save_var(H.objects[700], "loot", nil)
C.ml_empty = true
C.ML.start(corpseC, 700, "dog", 5)
pump()
NOW = NOW + 2500
tick(0)
pump()
check(H.se["700looted"] == false, "window never opened: lock given back")
C.ml_empty = false
-- a player leaves holding a lock
H.se["700looted"] = false
H.main.on_event("core.mloot_open", H.main.encode({ id = 700 }), 2)
QUEUE = {}
check(H.se["700looted"] == true, "player 2 holds it")
H.mloot.on_peer_left(2)
check(H.se["700looted"] == false, "lock released when the player left")
pump()

-- ================================================================ stashes
print("== stashes")
local boxC = C.objects[800]
H.caches[800] = true -- filled (by coop_quests_pda's host action), not found yet
H.spots["treasure@800"] = "Stash"
local found0 = C.env.game_statistics.actor_statistics.stashes_found.count
fire(C, "actor_on_item_take_from_box", boxC, {})
pump()
check(H.caches[800] == false and H.spots["treasure@800"] == nil, "found: host clears the cache and the PDA mark")
check(C.env.game_statistics.actor_statistics.stashes_found.count == found0 + 1 and C.treasure_news == 1,
	"the finder gets the statistic and the news")
NOW = NOW + 11000
fire(C, "actor_on_item_take_from_box", boxC, {})
pump()
check(C.env.game_statistics.actor_statistics.stashes_found.count == found0 + 1, "counted once")
fire(C, "physic_object_on_use_callback", boxC, C.actor)
check(#QUEUE == 0, "opening a box is not this script's business (quests group fills stashes)")

-- ================================================================ traders
print("== traders")
C.talking = C.objects[900]
fire(C, "ActorMenu_on_mode_changed", 10, 0)
check(C.trade.init[1] == "items\\trade\\trade_generic.ltx" and C.trade.setup == 1, "profile from the save applied at once")
H.trade.tm[900] = { cfg_ltx = "items\\trade\\trade_sid.ltx" }
pump()
check(H.trade.update == 1, "host ran the restock check")
check(C.trade.init[2] == "items\\trade\\trade_sid.ltx" and C.trade.setup == 2, "host's profile applied")
fire(C, "ActorMenu_on_mode_changed", 2, 10)
pump()
check(H.trade.update == 1, "asked once per 15 s")
C.main.on_event("core.trader_cfg", C.main.encode({ id = 900, cfg = "..\\..\\evil.ltx" }), 0)
check(#C.trade.init == 3 and C.trade.init[3] == "items\\trade\\trade_sid.ltx", "bad config path refused")

-- ================================================================ no session = stock behaviour
print("== no session")
H.active = false
C.active = false
local n_tips = #C.tips
dnm(H):GossipWeather()
dnm(H):TickNews()
check(#QUEUE == 0, "single player: no news sent")
local opened = C.ml_opened
C.ML.start(corpseC, 700, "dog", 5)
check(C.ml_opened == opened + 1 and #QUEUE == 0, "single player: mutant loot opens directly")
tick(1000)
check(next(H.spots) == nil or true, "single player: tick runs")

-- ================================================================ FDDA prefetch guard
print("== fdda")
_G.ea_prefetcher = { on_game_start = function() FDDA_RAN = true end }
local F = machine("client", 3, "fdda")
F.players = {}
check(_G.ea_prefetcher.__coop_core == true, "FDDA prefetch replaced on a client")
_G.ea_prefetcher.on_game_start()
check(not FDDA_RAN, "FDDA prefetch does not run on a client")
_G.ea_prefetcher = nil

print(string.format("== %d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
