-- The favorite menu and bulk action share the item parts service. A reader only sees the authority's parts.
local modes = dofile("tests/lua/support/modes.lua")
local set = modes.names()[1]
MODE = (set == "hostplay" or set == "srv_map") and "client" or set == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")
local mod = "coop_mods_indirect_parts_favoriter"

load_script("coop_main").on_game_start()
load_script("coop_mode")
local mirror = MODE == "client"
modes.install(coop_mode, set, mirror and {
	actor_is_player = function() return true end,
	decides_world = function() return false end,
	leads_here = function() return false end,
	is_player_mirror = function() return true end,
} or nil)
local core = load_script("coop_mods_core")
core.on_game_start()

local state = load_script("coop_mods_item_state")
state.on_game_start()
local adapter = our_file("scripts", mod .. ".script")
if script_variant() == "anomaly" then
	check(not adapter, "plain Anomaly has no Indirect Parts Favoriter adapter")
	check(not state.parts_missing(nil), "the common parts service is idle without the mod")
	done("indirect parts favoriter")
	return
end
check(adapter ~= nil, "the build includes the Indirect Parts Favoriter adapter")

make_actor()
local _, gun = spawn("wpn_test", vec3(0, 0, 0), 0, { kind = "weapon" })
function gun:name() return "favorite_weapon" end
local vars, menu, action, tip = {}, 0, 0
function se_load_var(id, _, key) return key == "parts" and vars[id] or nil end
item_parts = { evaluate_parts = function() end, get_parts_con = function(obj) return vars[obj:id()] end }
local cc = { GetCell_ID = function(_, id) return id == gun:id() or nil end }
ui_inventory = { GUI = { IsShown = function() return true end, CC = { inventory = cc } } }
news_manager.send_tip = function(_, text, _, icon, ms) tip = { text, icon, ms } end

local function open(item)
	if mirror then assert(vars[item:id()], "menu read unknown parts") end
	menu = menu + 1
end
local function apply() action = action + 1 end
local action_slot
indirect_parts_favoriter = { init_favorite_parts_menu = open, act_favorite_part = apply, on_game_start = function()
	action_slot = indirect_parts_favoriter.act_favorite_part
end }
indirect_parts_favoriter.on_game_start()
state.install_parts(item_parts)
if adapter then load_script(mod, adapter).on_game_start() end
check(indirect_parts_favoriter.init_favorite_parts_menu == open, "favorite menu attaches at the first update")
SendScriptCallback("actor_on_first_update")
check(indirect_parts_favoriter.init_favorite_parts_menu ~= open and action_slot ~= apply
	and action_slot == indirect_parts_favoriter.act_favorite_part, "favorite menu and registered action attach from their adapter")

local ok = pcall(indirect_parts_favoriter.init_favorite_parts_menu, gun, "actor_bag", "inventory")
check(ok and menu == (mirror and 0 or 1), "favorite menu waits for unknown parts on a player mirror")
SendScriptCallback("actor_on_update")
if mirror then
	local ask = sent("mods.wpo_eval")
	check(ask and ask.n == 1 and ask.w1 == gun:id() and sent_count("mods.wpo_eval") == 1,
		"favorite menu asks the authority once for the selected item")
	vars[gun:id()] = { barrel = 70 }
	SendScriptCallback("actor_on_update")
	SendScriptCallback("actor_on_update")
	check(menu == 1, "favorite menu opens once when the parts arrive")

	SENT, vars[gun:id()] = {}, nil
	action_slot(gun:id(), nil, 3)
	SendScriptCallback("actor_on_update")
	local retry = sent("mods.wpo_eval")
	check(action == 0 and retry and retry.n == 1 and retry.w1 == gun:id(),
		"favorite action waits for the authority's parts")
	if retry then
		coop_main.on_event("mods.wpo_eval_no", coop_main.encode({ w = retry.w1, name = retry.s1, q = retry.q1 }), 0)
	end
	check(action == 0 and tip and tip[1]:find("could not be done", 1, true)
		and tip[2] == "swiss_knife" and tip[3] == 6000, "favorite action reports the authority refusing unknown parts")

	tip = nil
	action_slot(65534, nil, 3)
	check(action == 0 and tip and tip[1]:find("could not be done", 1, true)
		and tip[2] == "swiss_knife" and tip[3] == 6000, "favorite action without an online item tells the player")
else
	check(not sent("mods.wpo_eval"), "the process running the original menu sends no parts request")
	action_slot(gun:id(), nil, 3)
	check(action == 1 and not tip, "favorite action runs locally on a non-mirror")
end

done("indirect parts favoriter")
