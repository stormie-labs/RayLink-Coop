-- Anomaly Coop test: the bolts the scripts give a player by the deciding process, and nothing on his machine that would make
-- them a second time. A bolt cannot be saved (CSE_ALifeItemBolt::can_save is false): the engine relays one made in a player's
-- online character with EntityLocal (coop_events.cpp relayed_spawn; tests/tools/test_player_bolt_once.py follows it to his
-- machine). One made while the decider has no game object of his character would go through the registering spawn_item and
-- reach no save, so the kit of a character made before the world carries its bolts in his bolts record instead
-- (coop_economy_mdata.record_kit_bolts; tests/lua/test_new_character_bolt_record.lua follows the record to his machine).
-- Real coop_menu_char.script (the kit of a new character: apply_kit in the world, host_make_character before it),
-- coop_economy_mdata.script (his record) and coop_debug_cmds.script (F7: basic_kit), the stock
-- configs\items\settings\new_game_loadouts.ltx. Co-op: the host decides for every character. Server: the world server makes
-- the kit, the map server of his map runs his F7 commands. Not shipped.
dofile("tests/lua/support/menu_stubs.lua")
dofile("tests/lua/support/stubs.d/money.lua") -- install_money_stubs: coop.money_* of the host ledger

local BOLTS = { bolt = true, bolt_bullet = true } -- the sections of the stock bolt class (itms_manager.save_state)

game = { translate_string = function(id) return id end }
function ini_file(name)
	assert(name == "items\\settings\\new_game_loadouts.ltx", name)
	return ini_over(REF .. "configs/items/settings/new_game_loadouts.ltx")
end
ini_sys = ini_table({})
function ini_sys:section_exist(s) return s ~= "cash" end
function ini_sys:r_string_ex() return nil end
function ini_sys:r_float_ex() return nil end
coop_game_settings = { world_faction = function() return "stalker" end, value = function() return nil end }

SENT, PLAYERS = {}, {}
coop = {
	is_active = function() return true end,
	is_player = function() return true end,
	players = function() return PLAYERS end,
	avatar_of = function(peer) for _, p in ipairs(PLAYERS) do if p.id == peer then return p.avatar_id end end end,
	send_event = function(name, payload, target) SENT[#SENT + 1] = { name = name, t = PAYLOADS[payload], to = target } return true end,
	game = { world_faction = function() return "" end },
}
install_money_stubs(coop, { is_host = function() return true end })
PAYLOADS = {}
local pn = 0
coop_main = { handlers = {} }
function coop_main.encode(t) pn = pn + 1; local k = "p" .. pn; PAYLOADS[k] = t; return k end
function coop_main.decode(s) local c = {}; for a, b in pairs(PAYLOADS[s] or {}) do c[a] = b end; return c end
function coop_main.add_event_handler(n, f) coop_main.handlers[n] = f; return true end
local function deliver(name, t, from) coop_main.handlers[name](coop_main.encode(t), from, name) end

SE = {}
function se_save_var(id, _, var, val) SE[id] = SE[id] or {}; SE[id][var] = val end
function se_load_var(id, _, var) return SE[id] and SE[id][var] end
SE_OBJ = {}
function alife_object(id) return SE_OBJ[id] end
-- What a script asked this process to create: the section and the owner as alife_create_item got it (a game object of the level,
-- or a server object).
CREATED = {}
function alife_create_item(sec, owner)
	CREATED[#CREATED + 1] = { sec = sec, owner = owner }
	return { id = 9000 + #CREATED }
end
function alife_release_id() end
local function game_object(id)
	local o = { _id = id, community = "stalker" }
	function o:id() return self._id end
	function o:iterate_inventory() end
	function o:set_character_community(c) self.community = c end
	function o:give_game_news() end
	return o
end
NPCS = {}
level = { object_by_id = function(id) return NPCS[id] end, present = function() return true end }
game_difficulties = { get_eco_factor = function(k) return k == "type" and 1 or nil end }
db = { actor = game_object(0) }
relation_registry = { community_relation = function() return 0 end }
axr_main = { config = config_stub() }
function RegisterScriptCallback() end
function AddScriptCallback() end
-- the stock new game's first bolt (itms_manager.actor_on_first_update makes m_data.bolt_first): the state the stock keeps it in
STORAGE = {}
alife_storage_manager = { get_state = function() return STORAGE end }

-- The bolts of CREATED, from index `from` on: { n, parent ids, made into a game object? (false: a server object) }.
local function bolts(from)
	local n, parents, online = 0, {}, true
	for i = from or 1, #CREATED do
		local c = CREATED[i]
		if BOLTS[c.sec] then
			n = n + 1
			local game_obj = type(c.owner.id) == "function"
			parents[#parents + 1] = game_obj and c.owner:id() or c.owner.id
			online = online and game_obj
		end
	end
	return n, parents, online
end

local modes = dofile("tests/lua/support/modes.lua")
local facade = load_module("coop_mode")
load_module("coop_util")
load_module("coop_economy_core")
load_module("coop_economy_mdata") -- the records of the players' own bolts, kept in the world's m_data
local mc = load_module("coop_menu_char")
mc.on_game_start()
local cmds = load_module("coop_debug_cmds")
local basic_kit = cmds.get("basic_kit").run

-- the premise: each faction's free kit has one bolt, as the stock new game gives one (ui_mm_faction_select: bolt_first)
for _, f in ipairs(mc.FACTIONS) do
	local kit = mc.read_kit(f, 1)
	local n = 0
	for _, s in ipairs(kit and kit.free or {}) do if BOLTS[s] then n = n + 1 end end
	check(n == 1, "the free kit of " .. f .. " has one bolt (" .. n .. ")")
end

local PROXY = 500
-- his bolts record in the world's m_data (coop_economy_mdata: coop_peer_mdata[<character id>].keys)
local function record()
	local root = STORAGE.coop_peer_mdata
	return root and root[PROXY] and root[PROXY].keys or {}
end
-- the record carries one bolt, in the slot, and tells his bolts (an empty count table is "none besides")
local function one_bolt_told(keys)
	return keys.bolt_slot == "bolt" and type(keys.bolts) == "table" and next(keys.bolts) == nil
end

local function new_proxy(online)
	SE[PROXY] = nil
	se_save_var(PROXY, nil, "coop_new_char", true)
	PLAYERS = { { id = 0, nick = "host", is_self = true, avatar_id = 0 }, { id = 1, nick = "Guest", avatar_id = PROXY } }
	SE_OBJ[PROXY] = { id = PROXY, position = { x = 0, y = 0, z = 0 }, m_level_vertex_id = 1, m_game_vertex_id = 1,
		name = function() return "coop_player_avatar" .. PROXY end }
	NPCS[PROXY] = online and game_object(PROXY) or nil
end

print("== Co-op: the host decides for every character")
modes.install(facade, "hostplay")
new_proxy(true)
CREATED = {}
deliver("menu.new_character", { faction = "stalker", buy = "" }, 1)
local res = SENT[#SENT]
local n, parents, online = bolts()
check(res and res.name == "menu.char_result" and res.t.ok == true and res.to == 1, "the host takes the client's choice")
check(n == 1 and parents[1] == PROXY and online,
	"his new character's kit makes one bolt, in his character's game object (the engine relays it to his machine)")

new_proxy(false)
CREATED, STORAGE = {}, {}
check(mc.host_make_character(1, PROXY, "stalker", "") == true, "a character made before the world gets his kit")
n = bolts()
check(n == 0 and #CREATED > 0 and CREATED[1].owner == SE_OBJ[PROXY],
	"... its items into his server object, but no bolt: offline at the host it would be registered and reach no save")
check(one_bolt_told(record()), "... his bolts record carries the kit's bolt, in the slot, with his bolts told")
CREATED, STORAGE = {}, {}
check(mc.host_make_character(1, PROXY, "stalker", "", false) == true and #CREATED == 0,
	"a bare character made before the world (a retired key) gets nothing")
check(type(record().bolts) == "table" and next(record().bolts) == nil and record().bolt_slot == nil,
	"... and a record that tells no bolt: the host's own counts in the save are not his")

CREATED = {}
check(basic_kit({ a = {}, pl = { object = function() return NPCS[PROXY] or game_object(PROXY) end } }) == true,
	"F7 basic items for a client run at the host")
n, parents, online = bolts()
check(n == 1 and parents[1] == PROXY and online, "F7 makes one bolt, in the client's character (the engine relays it)")
CREATED = {}
basic_kit({ a = {}, pl = { object = function() return db.actor end } })
n, parents = bolts()
check(n == 1 and parents[1] == 0, "the host's own F7 bolt goes into his own actor (not a player's character: it stays here)")

print("== Co-op: his machine")
-- the host's answer to his choice: his machine takes the faction and makes nothing of the kit itself (its items, the bolt among
-- them, come from the host)
modes.install(facade, "hostplay", { decides_world = function() return false end, is_player_mirror = function() return true end })
CREATED, STORAGE = {}, {}
db.actor = game_object(0)
deliver("menu.char_result", { ok = true, faction = "stalker", money = 1000, items = 12 }, 0)
check(db.actor.community == "actor_stalker", "his machine takes the host's answer")
check(#CREATED == 0 and STORAGE.bolt_first == nil and STORAGE.bolts == nil,
	"his machine makes no item of the kit and keeps no first bolt for the stock's first update to make again")

print("== Server: the world server makes the kit, the map server of his map runs his F7")
modes.install(facade, "srv_world")
new_proxy(false)
CREATED, SENT = {}, {}
deliver("menu.new_character", { faction = "stalker", buy = "" }, 1)
check(#CREATED == 0 and SENT[#SENT] and SENT[#SENT].t.ok == false,
	"the world server has no game object of his character: an in-world kit is not made there")
CREATED, STORAGE = {}, {}
check(mc.host_make_character(1, PROXY, "stalker", "") == true, "the world server makes his new character's kit")
n = bolts()
check(n == 0 and #CREATED > 0 and CREATED[1].owner == SE_OBJ[PROXY],
	"... its items into his server object, but no bolt: the world server would register it, and no map server gets it")
check(one_bolt_told(record()), "... his bolts record carries the kit's bolt, in the slot, with his bolts told")
modes.install(facade, "srv_map")
CREATED = {}
basic_kit({ a = {}, pl = { object = function() return game_object(PROXY) end } })
n, parents, online = bolts()
check(n == 1 and parents[1] == PROXY and online,
	"F7 at the map server of his map makes one bolt, in his character's game object (the engine relays it)")

print(string.format("new_character_bolt: %d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then error("new_character_bolt FAILED") end
