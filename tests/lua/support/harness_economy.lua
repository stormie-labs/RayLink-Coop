-- Anomaly Coop economy test harness.
-- Several machines ("worlds") in one LuaJIT state: each has its own globals (engine/Anomaly stand-ins), its own
-- copies of the coop_economy_* modules and a shared network bus that behaves like coop_script.cpp
-- (client -> host relay rules, `from` = original sender).
ROOT = os.getenv("ECO_ROOT") or "gamedata/"
VERBOSE = os.getenv("VERBOSE") ~= nil
dofile("tests/lua/support/stubs.d/money.lua") -- install_money_stubs provides coop.money_* for the host ledger
setfenv(assert(loadfile("tests/lua/support/stubs.lua")), getfenv(1))("shared") -- our_file

-- ECO_ROOT, when set, is the only root of the scripts; otherwise they are ours, found by their script sets
local function script_file(name)
	if os.getenv("ECO_ROOT") then return ROOT .. "scripts/" .. name .. ".script" end
	return assert(our_file("scripts", name .. ".script"), name)
end

-- real coop_main encode/decode (loaded once, outside the worlds)
do
	local fh = assert(io.open(script_file("coop_main"), "r"))
	local src = fh:read("*a")
	fh:close()
	local env = setmetatable({ printf = function() end }, { __index = _G })
	-- coop_main uses the common codec, logger and callback router at load time.
	for _, name in ipairs({ "coop_codec", "coop_util", "coop_route" }) do
		local mh = assert(io.open(script_file(name), "r"))
		local module = setmetatable({}, { __index = env })
		setfenv(assert(loadstring(mh:read("*a"), "@" .. name .. ".script")), module)()
		mh:close()
		env[name] = module
	end
	local f = assert(loadstring(src, "@coop_main.script"))
	setfenv(f, env)
	f()
	CM_ENCODE, CM_DECODE = env.encode, env.decode
end

FAILS, CHECKS = 0, 0
function check(cond, what)
	CHECKS = CHECKS + 1
	if cond then
		if VERBOSE then print("  ok   " .. what) end
	else
		print("  FAIL " .. what)
		FAILS = FAILS + 1
	end
end
function section(name) print("== " .. name) end

-------------------------------------------------------------------------------
-- vectors
-------------------------------------------------------------------------------
local V = {}
V.__index = V
function vec(x, y, z) return setmetatable({ x = x or 0, y = y or 0, z = z or 0 }, V) end
function V:set(x, y, z)
	if type(x) == "table" then self.x, self.y, self.z = x.x, x.y, x.z else self.x, self.y, self.z = x, y, z end
	return self
end
function V:sub(o) self.x, self.y, self.z = self.x - o.x, self.y - o.y, self.z - o.z return self end
function V:getH() return math.atan2(-self.x, self.z) end
function V:distance_to(o) local dx, dy, dz = self.x - o.x, self.y - o.y, self.z - o.z return math.sqrt(dx * dx + dy * dy + dz * dz) end
function V:distance_to_sqr(o) local d = self:distance_to(o) return d * d end
function V.__unm(a) return vec(-a.x, -a.y, -a.z) end

-------------------------------------------------------------------------------
-- the session: players, positions, ids
-------------------------------------------------------------------------------
-- PLAYERS[peer] = { nick, proxy (host id of the character; 0 for the host) }
PLAYERS = {}
POS = {} -- peer -> {x,y,z}
LEVEL = "l01"
WORLDS = {} -- peer -> world
QUEUE = {}
-- Map servers of split levels (coop_mapserver): bridge peer (>= 0x100, as the world server sees it) -> { nick, players = {peer, ...} }.
-- A map server is a world of its own (WORLDS[bridge]), not a player: it is in no coop.players() list of the world server.
BRIDGES = {}

local function to_local(W, hid)
	if W.PEER == 0 or BRIDGES[W.PEER] then return hid end -- a map server keeps the world server's numbering (it has no proxy)
	local p = PLAYERS[W.PEER].proxy
	if hid == 0 then return p elseif hid == p then return 0 end
	return hid
end

local function peer_of_host_id(hid)
	for peer, p in pairs(PLAYERS) do
		if p.proxy == hid then return peer end
	end
end

function deliver_all(max)
	local n = 0
	while #QUEUE > 0 and n < (max or 1000) do
		local m = table.remove(QUEUE, 1)
		n = n + 1
		local W = WORLDS[m.to]
		if W and W.coop_main then W.coop_main.on_event(m.name, m.payload, m.from) end
	end
	return n
end

local function push(to, from, name, payload)
	QUEUE[#QUEUE + 1] = { to = to, from = from, name = name, payload = payload }
end

-- coop_script.cpp semantics
local function net_send(W, name, payload, target)
	if W.ACTIVE == false then return false, "not in a co-op world" end
	target = target or -1
	if target ~= -1 and target == W.PEER then return false, "target is this machine" end
	local bridge = BRIDGES[W.PEER]
	if bridge then
		-- a map server (flush_outbox / server_on_script_event): 0 is the world server; a player of its level, or each of them for
		-- -1, through the world server, which says the event comes from 0 ("what a map server tells a player, the world tells him")
		if target ~= -1 and target ~= 0 and not PLAYERS[target] then return false, "no such player" end
		W.SENT[#W.SENT + 1] = { name = name, payload = payload, target = target }
		if target == 0 then
			push(0, W.PEER, name, payload)
		elseif target == -1 then
			for _, p in ipairs(bridge.players) do push(p, 0, name, payload) end
		else
			push(target, 0, name, payload)
		end
		return true
	end
	if target ~= -1 and not PLAYERS[target] and not (W.PEER == 0 and BRIDGES[target]) then return false, "no such player" end
	W.SENT[#W.SENT + 1] = { name = name, payload = payload, target = target }
	if W.PEER == 0 and BRIDGES[target] then
		push(target, 0, name, payload) -- the world server to a map server (host_send to its bridge)
	elseif W.PEER == 0 then
		for peer in pairs(PLAYERS) do
			if peer ~= 0 and (target == -1 or target == peer) then push(peer, 0, name, payload) end
		end
	else
		if target == -1 then
			push(0, W.PEER, name, payload)
			for peer in pairs(PLAYERS) do
				if peer ~= 0 and peer ~= W.PEER then push(peer, W.PEER, name, payload) end
			end
		elseif target == 0 then
			push(0, W.PEER, name, payload)
		else
			push(target, W.PEER, name, payload) -- relayed blindly, the host's Lua never sees it
		end
	end
	return true
end

-------------------------------------------------------------------------------
-- a game object of a player's character
-------------------------------------------------------------------------------
local function char_obj(W, peer, local_id)
	local o = { _peer = peer }
	function o:id() return local_id end
	function o:position() local p = POS[peer] return vec(p.x, p.y, p.z) end
	function o:name() return "char_" .. tostring(peer) end
	function o:section() return "coop_player_avatar" end
	function o:give_money(n) PLAYERS[peer].money_on_char = (PLAYERS[peer].money_on_char or 0) + n end
	function o:alive() return true end
	function o:level_vertex_id() return 7 end
	function o:game_vertex_id() return 8 end
	return o
end

-------------------------------------------------------------------------------
-- a machine
-------------------------------------------------------------------------------
function make_world(peer)
	local W
	-- the engine loads a script on the first use of its name: the Core's helper modules come that way here, into this world
	-- (coop_debug_client: the player's own debug flags an adapter asks at a shot)
	W = setmetatable({}, { __index = function(_, k)
		if k == "coop_util" or k == "coop_codec" or k == "coop_route" or k == "coop_debug_client" then return load_script(W, k) end
		return _G[k]
	end })
	W._G = W
	W.PEER = peer
	W.ACTIVE = true
	W.NOW = 100000
	W.LOG, W.SENT, W.TIPS, W.HUD, W.PPE, W.CB, W.TE, W.STASH = {}, {}, {}, {}, {}, {}, {}, {}
	W.CLOCK, W.REFUSED_CGT = 0, 0
	W.MONEY = 10000
	W.EVENTS = {}
	W.SE = {} -- local id -> server entity
	W.OBJ = {} -- local id -> game object (items etc.)
	W.MDATA = { se_object = {}, game_object = {} }
	WORLDS[peer] = W

	W.printf = function(fmt, ...)
		local ok, s = pcall(string.format, fmt, ...)
		s = ok and s or tostring(fmt)
		W.LOG[#W.LOG + 1] = s
		if VERBOSE then print("   [" .. tostring((PLAYERS[peer] or BRIDGES[peer] or {}).nick or peer) .. "] " .. s) end
	end
	W.time_global = function() return W.NOW end

	W.HOOKS = {}
	W.coop = {
		can_give_item = function() return true end,
		bind_hook = function(point, path) W.HOOKS[point] = path; return true end,
		is_active = function() return W.ACTIVE end,
		is_host = function() return W.ACTIVE and W.PEER == 0 end,
		is_client = function() return W.ACTIVE and W.PEER ~= 0 end,
		is_live = function() return W.ACTIVE end,
		self_id = function() return W.ACTIVE and W.PEER or -1 end,
		players = function()
			local out = {}
			if not W.ACTIVE then return out end
			local peers = {}
			for p in pairs(PLAYERS) do peers[#peers + 1] = p end
			table.sort(peers)
			for _, p in ipairs(peers) do
				local e = { id = p, nick = PLAYERS[p].nick, rtt = 0, is_self = (p == W.PEER) }
				if p ~= W.PEER then e.avatar_id = to_local(W, PLAYERS[p].proxy) end
				out[#out + 1] = e
			end
			return out
		end,
		send_event = function(name, payload, target) return net_send(W, name, payload, target) end,
		to_host_id = function(id) return to_local(W, id) end,
		to_local_id = function(id) return to_local(W, id) end,
		peer_of_avatar = function(id)
			if id == 0 then return W.PEER end
			local hid = to_local(W, id)
			return peer_of_host_id(hid)
		end,
		avatar_of = function(p) if p == W.PEER then return 0 end return PLAYERS[p] and to_local(W, PLAYERS[p].proxy) end,
		stash_set = function(k, v) W.STASH[k] = v return true end,
		stash_get = function(k) return W.STASH[k] end,
	}
	-- The host ledger: coop.money_give lowers the giver at once and the host credits the receiver.
	-- W.MONEY_REFUSE = "reason" makes the next calls fail.
	W.MONEY_CALLS, W.RULE_CALLS = {}, {}
	install_money_stubs(W.coop, {
		calls = W.MONEY_CALLS,
		rule_calls = W.RULE_CALLS,
		is_host = function() return W.ACTIVE and W.PEER == 0 end,
		refuse = function() return W.MONEY_REFUSE end,
		money = function() return W.MONEY end,
		on_call = function(fn, peer, n)
			if fn ~= "money_give" then return end
			W.MONEY = W.MONEY - n
			if WORLDS[peer] then WORLDS[peer].MONEY = WORLDS[peer].MONEY + n end
		end,
	})

	-- coop_main stand-in: handler registry + real encode/decode
	local handlers = {}
	W.coop_main = {
		encode = CM_ENCODE, decode = CM_DECODE,
		add_event_handler = function(name, f) handlers[name] = handlers[name] or {} handlers[name][f] = true return true end,
		on_event = function(name, payload, from)
			for f in pairs(handlers[name] or {}) do
				local ok, err = pcall(f, payload, from, name)
				if not ok then
					W.HANDLER_ERRORS = (W.HANDLER_ERRORS or 0) + 1
					print("   handler error on " .. tostring((PLAYERS[peer] or BRIDGES[peer] or {}).nick or peer) .. " (" .. name .. "): " .. tostring(err))
				end
			end
		end,
	}

	-- callbacks, time events
	W.AddScriptCallback = function(name) W.CB_ADDED = W.CB_ADDED or {} W.CB_ADDED[name] = true end
	W.RegisterScriptCallback = function(name, f) W.CB[name] = W.CB[name] or {} table.insert(W.CB[name], f) end
	W.UnregisterScriptCallback = function() end
	W.CreateTimeEvent = function(ev, act, delay, f, ...) W.TE[tostring(ev) .. "/" .. tostring(act)] = { f = f, args = { ... } } end
	W.ResetTimeEvent = function() end
	W.GetEvent = function(k) return W.EVENTS[k] end

	-- engine stand-ins
	W.level = {
		name = function() return LEVEL end,
		object_by_id = function(id)
			if W.OBJ[id] then return W.OBJ[id] end
			for p, info in pairs(PLAYERS) do
				if p ~= W.PEER and to_local(W, info.proxy) == id and info.online ~= false then return char_obj(W, p, id) end
			end
		end,
		change_game_time = function(d, h, m)
			if W.PEER ~= 0 and W.ACTIVE then
				W.REFUSED_CGT = W.REFUSED_CGT + 1 -- the engine refuses a client's jump (coop_worldstate)
				return
			end
			W.CLOCK = W.CLOCK + ((d or 0) * 24 + (h or 0)) * 60 + (m or 0)
		end,
		add_pp_effector = function(name, id) W.PPE[#W.PPE + 1] = name end,
		map_remove_object_spot = function() end,
	}
	W.vector = function() return vec() end
	-- The default test world has no configured route spots; route tests supply their own sections.
	W.ini_file = function(name)
		assert(name == "sr_teleport_sections.ltx", "unexpected economy INI: " .. tostring(name))
		return { section_for_each = function() end }
	end
	W.alife = function()
		return {
			object = function(_, id) return W.SE[id] end,
			actor = function() return { position = POS[W.PEER] } end,
			iterate_objects = function(_, f)
				for _, se in pairs(W.SE) do
					if f(se) then break end
				end
			end,
		}
	end
	W.alife_object = function(id) return W.SE[id] end
	W.game = {
		translate_string = function(id)
			local t = { st_pda_fast_travel_to = "Travel to", bp_to = "Backpack travel" }
			return t[id] or id
		end,
		get_game_time = function() return { ms = W.CLOCK } end,
	}
	W.news_manager = { send_tip = function(actor, text) W.TIPS[#W.TIPS + 1] = text end }
	W.actor_menu = { set_msg = function(_, text) W.HUD[#W.HUD + 1] = text end }
	W.ui_dyn_msg_box = {
		msg_box_ui = function(typ, show, txt, ok, cancel)
			local b = { typ = typ, txt = txt, ok = ok, cancel = cancel, message_box = { HideDialog = function() W.BOX_HIDDEN = true end } }
			W.BOX = b
			return b
		end,
	}
	W.utils_data = {
		CTime_to_table = function(t) return { ms = t.ms } end,
		CTime_from_table = function(t) return { ms = t.ms, restored = true } end,
	}
	W.IsItem = function(kind, section) return kind == "ammo" and section:find("^ammo") ~= nil end
	W.utils_item = { is_degradable = function(_, section) return section:find("^wpn") ~= nil end }
	W.IsInvbox = function() return true end

	-- the local actor
	W.INV = {} -- local item ids in the actor's inventory
	W.db = {
		actor = {
			id = function() return 0 end,
			position = function() local p = POS[W.PEER] return vec(p.x, p.y, p.z) end,
			set_actor_position = function(_, v) POS[W.PEER] = { x = v.x, y = v.y, z = v.z } end,
			set_actor_direction = function(_, h) W.HEADING = h end,
			money = function() return W.MONEY end,
			give_money = function(_, n) W.MONEY = W.MONEY + n end,
			iterate_inventory = function(_, f, obj)
				for _, id in ipairs(W.INV) do f(obj, W.OBJ[id]) end
			end,
			transfer_item = function(_, item, who) W.TRANSFERS = W.TRANSFERS or {} table.insert(W.TRANSFERS, { item:id(), who:id() }) end,
		},
	}

	W.coop.current_entity_name = function(id)
		local se = W.SE[id]
		return se and se:name()
	end
	W.coop.inventory_item_names = function(actor_id, ids, names)
		if actor_id ~= 0 or ids == names then return false end
		for i, id in ipairs(W.INV) do
			ids[i] = id
			local se = W.SE[id]
			names[i] = se and se:name() or false
		end
		for i = #ids, #W.INV + 1, -1 do ids[i], names[i] = nil, nil end
		return true
	end
	-- coop.name_generation (engine coop_entity_names.h) in its weakest form: it moves when a name by id differs from the
	-- one seen at the previous read (a rename, an entity gone, one that appeared). The engine moves it at least as often.
	local generation, named = 0, {}
	W.coop.name_generation = function()
		local moved = false
		for id, se in pairs(W.SE) do
			local name = type(se) == "table" and type(se.name) == "function" and se:name() or false
			if named[id] ~= name then named[id], moved = name, true end
		end
		for id in pairs(named) do
			if W.SE[id] == nil then named[id], moved = nil, true end
		end
		if moved then generation = generation + 1 end
		return generation
	end

	-- stock _g: se_save_var / se_load_var
	W.alife_storage_manager = {
		get_state = function() return W.MDATA end,
		on_before_load_state = function() W.BEFORE_LOAD = (W.BEFORE_LOAD or 0) + 1 end,
	}
	W.se_save_var = function(id, name, varname, val)
		local m = W.MDATA
		if not m.se_object[id] then
			if not val then return end
			local se = W.SE[id]
			if not se then return end
			m.se_object[id] = { name = se:name() }
		end
		m.se_object[id][varname] = val
	end
	W.se_load_var = function(id, name, varname)
		local e = W.MDATA.se_object[id]
		return e and e[varname]
	end
	return W
end

function fire(W, name, ...)
	for _, f in ipairs(W.CB[name] or {}) do f(...) end
end

function run_time_events(W)
	for k, te in pairs(W.TE) do
		if te.f(unpack(te.args)) then W.TE[k] = nil end
	end
end

-- server entity / item in a world
function add_entity(W, id, section, parent, pos)
	local se = { id = id, parent_id = parent or 65535, position = pos or { x = 0, y = 0, z = 0 }, online = true }
	function se:name() return section .. id end
	function se:section_name() return section end
	function se:clsid() return 1 end
	W.SE[id] = se
	return se
end

function add_item(W, id, section, parent_local)
	add_entity(W, id, section, parent_local)
	local o = { _id = id, _section = section, cond = 1, uses = 3, ammo = 30, _parent = parent_local }
	function o:id() return self._id end
	function o:section() return self._section end
	function o:name() return self._section .. self._id end
	function o:parent()
		if self._parent == nil or self._parent == 65535 then return nil end
		local pid = self._parent
		return { id = function() return pid end }
	end
	function o:set_condition(c) self.cond = c end
	function o:set_remaining_uses(n) self.uses = n end
	function o:ammo_set_count(n) self.ammo = n end
	W.OBJ[id] = o
	return o
end

-- loads scripts\<name>.script (script_file) into a world like CScriptStorage (module table, __index = _G)
function load_script(W, name)
	local fh = assert(io.open(script_file(name), "r"))
	local src = fh:read("*a")
	fh:close()
	local f = assert(loadstring(src, "@" .. name .. ".script"))
	local this = setmetatable({}, { __index = W })
	W[name] = this
	setfenv(f, this)
	f()
	return this
end

ECON = { "coop_economy_core", "coop_economy_group", "coop_economy_travel", "coop_economy_world",
	"coop_economy_mdata", "coop_economy_money" }

function start_world(W)
	for _, n in ipairs(ECON) do load_script(W, n) end
	for _, n in ipairs(ECON) do
		local m = W[n]
		if m.on_game_start then m.on_game_start() end
	end
	-- the router's tick service (coop_route.every) runs in every world, as axr_main starts it in the game; its one
	-- actor_on_update comes after the economy's, as the script order puts it
	W.coop_route.on_game_start()
end

function tick(W, ms)
	W.NOW = W.NOW + (ms or 600)
	fire(W, "actor_on_update")
end

function tick_all(ms)
	for _, W in pairs(WORLDS) do tick(W, ms) end
	deliver_all()
end

function last(t) return t[#t] end
function has(t, pattern)
	for _, s in ipairs(t) do
		if tostring(s):find(pattern) then return true end
	end
	return false
end

-- how many lines of W's log match `pattern`
function log_count(W, pattern)
	local n = 0
	for _, s in ipairs(W.LOG) do
		if s:find(pattern) then n = n + 1 end
	end
	return n
end

-- `ms` of W's frames, 100 ms each; each() after every frame
function run_frames(W, ms, each)
	for _ = 1, math.floor(ms / 100) do
		tick(W, 100)
		if each then each() end
	end
end

-------------------------------------------------------------------------------
-- a player's own bolts: two machines, the stock's first update, the leased ids of his decider
-------------------------------------------------------------------------------
-- The host (the world server with `server`) as peer 0 and the player anna (peer 1, character 501), each machine with the
-- real mode layers over the coop.* stubs. The server mode: the world server has no player's map, the player stands on a
-- split level. Returns the worlds of peer 0 and of anna.
function bolts_session(server)
	local modes = dofile("tests/lua/support/modes.lua")
	BRIDGES = {}
	PLAYERS = { [0] = { nick = server and "world" or "host", proxy = 0 }, [1] = { nick = "anna", proxy = 501 } }
	POS = { [0] = { x = 0, y = 0, z = 0 }, [1] = { x = 2, y = 0, z = 0 } }
	QUEUE, WORLDS = {}, {}
	for p in pairs(PLAYERS) do
		local W = make_world(p)
		for q, info in pairs(PLAYERS) do
			local lid = (p == 0) and info.proxy or (info.proxy == 0 and PLAYERS[p].proxy or (info.proxy == PLAYERS[p].proxy and 0 or info.proxy))
			add_entity(W, lid, "coop_player_avatar", nil, POS[q])
		end
		if server then
			W.coop.is_dedicated = function() return p == 0 end
			W.coop.levels = { split = function() return true end, level_of_player = function() return 2 end }
		end
	end
	for _, W in pairs(WORLDS) do
		modes.live(load_script(W, "coop_mode"), function(name) return load_script(W, name) end)
		start_world(W)
	end
	return WORLDS[0], WORLDS[1]
end

-- the stock's first update (GAMMA itms_manager.script 222-242), word for word in what it reads and calls
function stock_bolts_first_update(W)
	local m = W.alife_storage_manager.get_state()
	if m.bolt_first then W.alife_create_item(m.bolt_first, W.db.actor) m.bolt_first = nil end
	if m.bolt_slot then W.alife_create_item(m.bolt_slot, W.db.actor) end
	if m.bolts then
		for sec, cnt in pairs(m.bolts) do
			for _ = 1, cnt do W.alife_create_item(sec, W.db.actor) end
		end
	end
end

BOLT_LEASE = 48 -- lease::kLeaseSize (xrCoop/coop_id_lease.h): the ids a player holds

-- The engines of the player's machine W and of the process that decides for him (the returned D), as coop_requests*.cpp
-- treat a create into his actor: under a leased id the item is his at once (lua_create -> create_leased); without one a
-- plain request goes to the decider (client_forward_spawn), which drops it while it counts him joining and makes it
-- otherwise; before live his machine drops it itself. D.join_end(n) ends his join there and hands n ids, D.top_up(n) gives
-- back n ids for creates it confirmed (a spent id is replaced 1:1), up to a whole lease. W.LEASED and W.PLAIN count what
-- reached his inventory by section, W.NOT_LIVE what his machine dropped before live.
function lease_engines(W)
	local D = { joining = true, dropped = 0 }
	W.LIVE, W.POOL, W.LEASED, W.PLAIN, W.NOT_LIVE = false, 0, {}, {}, 0
	W.coop.is_live = function() return W.ACTIVE and W.LIVE == true end
	W.coop.lease_ids = function() return W.LIVE and W.POOL or 0 end
	W.alife_create_item = function(sec, to)
		if to ~= W.db.actor then return nil end
		if not W.LIVE then
			W.NOT_LIVE = W.NOT_LIVE + 1
			return nil
		end
		if W.POOL > 0 then
			W.POOL = W.POOL - 1
			W.LEASED[sec] = (W.LEASED[sec] or 0) + 1
			return { id = 3000 + W.POOL }
		end
		if D.joining then
			D.dropped = D.dropped + 1
		else
			W.PLAIN[sec] = (W.PLAIN[sec] or 0) + 1
		end
		return nil
	end
	function D.join_end(n)
		D.joining = false
		W.POOL = n or BOLT_LEASE
	end
	function D.top_up(n) W.POOL = math.min(BOLT_LEASE, W.POOL + n) end
	-- a new world on his machine: the ids of the old one are void, the decider counts him joining again
	function D.new_world()
		D.joining = true
		W.POOL = 0
	end
	return D
end

-- The copy of an item-state rider (coop_mods_item_state add_rider): a deep copy, 0 for a rider that is not there.
function rider_copy(v)
	if type(v) ~= "table" then return v == nil and 0 or v end
	local out = {}
	for k, x in pairs(v) do out[k] = rider_copy(x) end
	return out
end

-- the sum of a { key = count } table
function count_sum(t)
	local n = 0
	for _, c in pairs(t) do n = n + c end
	return n
end

-- the bolts of `sec` that reach his inventory: made under a leased id, or made by the decider from a plain request
function bolts_arrived(W, sec) return (W.LEASED[sec] or 0) + (W.PLAIN[sec] or 0) end
