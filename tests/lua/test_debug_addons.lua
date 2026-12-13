-- Virtual inventory records. Exercise both halves of the real debug gateway
-- and catch disagreement between the world and the player's map.
local fixture = dofile("tests/lua/support/debug_server.lua")

local function install(m)
	local e = m.env
	local function base()
		return { class = "WP_AK74", kind = "w_rifle", ammo_class = "a", parent_section = "test_item",
			scope_status = "0", grenade_launcher_status = "2", grenade_launcher_name = "opt_b",
			silencer_status = "2", silencer_name = "opt_c" }
	end
	local data = {
		test_item = base(), test_item_red = base(), test_item_alt = base(),
		red = { class = "WP_SCOPE", inv_name = "st_red" }, alt = { class = "WP_SCOPE" },
		opt_b = { class = "WP_GLAUN" }, opt_c = { class = "WP_SILEN" }, opt_d = { class = "WP_SILEN" },
		bad = { class = "WP_SCOPE" }, test_item_bad = { class = "II_MEDKI" },
		acc = { class = "WP_SCOPE" }, absent = { class = "WP_SCOPE" },
		medkit = { class = "II_MEDKI", scope_status = "2", scope_name = "acc" },
		legacy = base(), slot = { scope_name = "acc" },
	}
	data.test_item.scopes = "red, alt, bad, absent, ghost, red"
	data.test_item_alt.silencer_name = "opt_d"
	data.test_item_alt.grenade_launcher_status = "1"
	data.legacy.parent_section, data.legacy.scope_status, data.legacy.scopes_sect = "legacy", "2", "slot"
	e.ini_sys = {
		section_exist = function(_, s) return data[s] ~= nil end,
		r_string_ex = function(_, s, k) return data[s] and data[s][k] end,
		r_float_ex = function(_, s, k) return tonumber(data[s] and data[s][k]) end,
	}
	e.game.translate_string = function(id) return id == "st_red" and "Ruby" or id end
	e.coop_debug_ui = { lower = string.lower }
	e.IsWeapon = function(_, cl) return cl == 17 end
	local sim = {}
	e.alife = function() return sim end
	e.alife_create = function(sec, pos, lv, gv, parent, reg)
		assert(reg == false and parent and pos and lv and gv)
		if m.deny_create then return nil end
		return { id = 42, sec = sec, parent = parent, flags = 0, clsid = function() return 17 end }
	end
	e.utils_stpk = {
		get_weapon_data = function(se) return { addon_flags = se.flags, condition = 1 } end,
		set_weapon_data = function(d, se)
			assert(d.condition == 1)
			if not m.drop_write then se.flags = d.addon_flags end
		end,
	}
	function sim:register(temp)
		if m.deny_register then return nil end
		m.next_id = m.next_id + 1
		local item = { id = m.next_id, sec = temp.sec, parent = temp.parent, flags = temp.flags }
		m.created[#m.created + 1] = item
		return item
	end
	function sim:release(se) m.cancelled = se.id end
	return load_script(m, "coop_debug_addons"), data
end

local function request(pick, at, n)
	return { v = 1, cmd = "spawn_item", sec = "test_item", at = at or "kit", n = n, addons = pick }
end

local function ask(m, args, peer)
	return fixture.ask(m, "coop.dbg.spawn", peer or 3, args)
end

local h = fixture.world()
local a, conf = install(h)
local client = load_script(h, "coop_debug_client")
local build = client.action("spawn_item").build
local full = { scope = "red", launcher = "opt_b", silencer = "opt_c" }
local cats = a.categories("test_item")
check(#cats == 4 and cats[1].id == "all", "categories discovered from the active config")
local rows = a.list("test_item", "RUB", "all")
check(#rows == 1 and rows[1].label == "Ruby" and rows[1].id == "red" and rows[1].icon == "red"
	and rows[1].kind == "scope" and rows[1].category == cats[2].label, "translated name, category and icon section")
check(#a.list("test_item", "", "scope") == 2, "deduplicated variants with valid child records only")
check(#a.list("test_item", "%[", "all") == 0 and #a.list("test_item", "OPT_B", "launcher") == 1,
	"literal query, case folding, search by section")
check(#a.categories("medkit") == 1 and #a.list("medkit") == 0, "no modifiers on unrelated items")
check(a.valid("legacy", { scope = "acc" }) and not a.valid("legacy", { scope = "red" }), "native config indirection")
check(a.valid("test_item", full) and a.valid("test_item", {}), "compatible choices")
check(not a.valid("test_item", { scope = "alt", launcher = "opt_b" })
	and not a.valid("test_item", { scope = "alt", silencer = "opt_c" }), "re-read slots from the final variant")
check(#a.list("test_item", "", "scope", full) == 1 and #a.list("test_item", "", "launcher", { scope = "alt" }) == 0
	and a.list("test_item", "", "silencer", { scope = "alt" })[1].id == "opt_d", "filter conflicts with other choices")
check(not a.valid("test_item", { unknown = "opt_b" }) and not a.valid("test_item", { launcher = {} }),
	"unknown categories and malformed IDs refused")
conf.test_item_red.parent_section = "test_item_red"
check(a.valid("test_item", full), "a variant may start a new family in the active mod")
conf.legacy.silencer_name = "medkit"
check(not a.valid("legacy", { silencer = "medkit" }), "reject invalid item class in a native slot")
conf.legacy.modular_attachments = "true"
check(not a.valid("legacy", { scope = "acc" }), "never present a random slot as a selectable option")
conf.legacy.modular_attachments = nil
local args = build({ sec = "test_item", addons = full, at = "inv", n = 2 })
check(args and args.at == "kit" and args.addons == "red,opt_b,opt_c" and args.sec == "test_item", "bounded flat wire payload")
local plain = build({ sec = "test_item", addons = {} })
check(plain.at == "inv" and plain.addons == nil, "empty selection preserves old wire form")
check(not build({ sec = "test_item", at = "near", addons = full }), "configured mode is inventory only")
check(not build({ sec = "test_item", at = "kit", addons = full }), "unknown UI destination refused")
check(not build({ sec = "test_item", addons = true }), "malformed UI selection rejected")
check(not ask(h, request("alt,opt_b,opt_c")) and not ask(h, request("red,,", "near"))
	and not ask(h, request("red,,", "inv")) and not ask(h, request(nil)), "server rejects conflicts and wrong destination")
check(not ask(h, request("red,,,")) and not ask(h, request(",,")) and not ask(h, request({}))
	and not ask(h, request("../red,,")) and not ask(h, request(string.rep("x", 300))), "malformed payloads never spawn")
check(not ask(h, request(args.addons, "kit", 21)), "ordinary quantity cap stays in effect")
local spoof = request(args.addons, "kit", 21)
spoof.ok = true
check(not ask(h, spoof), "an unrelated category confirmation never raises the kit cap")
local misplaced = request(args.addons)
misplaced.lv = 42
check(not ask(h, misplaced), "inventory kit can never take a point")
h.dbg.on = false
check(not ask(h, request(args.addons)) and #h.created == 0, "debug-off refusal before any write")
h.dbg.on = true
local ok, res = ask(h, request(args.addons, "kit", 2))
check(ok and #h.created == 2 and res.id == 9002 and res.msg == "test_item_red x2 (inv)",
	"reports final inventory IDs and section, never the temporary record")
check(h.created[1] and h.created[1].parent == 503 and h.created[1].sec == "test_item_red"
	and h.created[1].flags == 6 and h.created[2].flags == 6, "requested state present on registration for the requester only")
check(ask(h, request("red,,"), 0) and h.created[3].sec == "test_item_red" and h.created[3].t[4] == 0,
	"variant alone uses the ordinary creation path on host")
check(ask(h, request(nil, "inv")) and h.created[4].sec == "test_item", "ordinary issue unchanged")
local legacy = request("acc,,")
legacy.sec = "legacy"
check(ask(h, legacy) and h.created[5].flags == 1, "native choice without a replacement section")
h.deny_create = true
check(not ask(h, request(args.addons)), "failed creation does not fall back to a plain item")
h.deny_create, h.deny_register = false, true
check(not ask(h, request(args.addons)), "failed registration is not counted")
h.deny_register, h.drop_write = false, true
check(not ask(h, request(args.addons)) and h.cancelled == h.next_id, "a refused state update is cleaned up")

h.drop_write = false
local lookup = h.env.alife_object
h.env.alife_object = function(id)
	if id == 42 then return { id = id } end
	return lookup(id)
end
local before = #h.created
check(not ask(h, request(args.addons)) and h.cancelled == 42 and #h.created == before,
	"already registered objects are never rewritten or registered again")

local world = fixture.world({ dedicated = true })
install(world)
local map = fixture.map_authority()
local _, config = install(map)
check(ask(world, request(args.addons)) and #world.created == 0, "dedicated world only forwards")
pump()
local notes = fixture.sent(world, "coop.dbg.note")
check(#map.created == 1 and map.created[1].parent == 900 and map.created[1].flags == 6
	and #notes == 1 and notes[1].target == 3 and notes[1].t.msg == "test_item_red x1 (inv)",
	"one registration by map authority and note to owner")
config.test_item_red.silencer_status = "0"
check(ask(world, request(args.addons)), "the world still knows that variant")
pump()
notes = fixture.sent(world, "coop.dbg.note")
check(#map.created == 1 and #notes == 2 and notes[2].t.ok == false and notes[2].t.code == "addon_invalid",
	"map authority checks its own config and returns an explicit refusal")
config.test_item_red.silencer_status = "2"
check(ask(world, request(args.addons)), "command leaves the world while debug is on")
map.dbg.on = false
pump()
notes = fixture.sent(world, "coop.dbg.note")
check(#map.created == 1 and #notes == 3 and notes[3].t.code == "debug_off", "the map respects a revoked grant")
map.dbg.on = true
check(ask(world, request(args.addons)), "the world sees a standing player")
local player = map.env.coop_npc_players.player
map.env.coop_npc_players.player = function(id)
	local pl = player(id)
	pl.standing = false
	return pl
end
pump()
notes = fixture.sent(world, "coop.dbg.note")
check(#map.created == 1 and #notes == 4 and notes[4].t.code == "not_standing", "the player must still be standing at delivery")
print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
