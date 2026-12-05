-- 452- Interaction Dot Marks has one adapter (coop_mods_dotmarks): the wounded help, the backpack stash, the personal
-- container flags, the container prompts, the defuse exchange, the remote planting and the player-mark filter all attach
-- from it, in the order they attached before (help, stash, personal flags, prompts, defuse), and no common file names
-- the mod's scripts. The same adapter serves both modes: its checks of who decides are the facade's.
local modes = dofile("tests/lua/support/modes.lua")
local set = modes.names()[1]
MODE = set == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")
if set == "srv_world" then coop.is_dedicated = function() return true end end
if set == "srv_map" then coop.is_map_server = function() return true end end
make_actor(vec3(0, 0, 0))
modes.install(load_script("coop_mode"), set)
load_script("coop_main").on_game_start()
local C = load_script("coop_mods_core")
C.on_game_start()
load_script("coop_trust")
load_script("coop_mods_pdata").on_game_start()
load_script("coop_mods_xchg").on_game_start()
coop_npc_players = { is_proxy = function(id) return id == 500 end, live_player_mirror = function() return false end,
	others = function() return {} end, report = function() end, log = function() end, error_count = function() return 0 end }

local function noop() end
dotmarks_main = { cfg = { write_to_save = true, invboxes = {}, dropped_items = {} }, is_invbox_found = noop,
	is_invbox_searched = noop, is_concealed_stash_marker = noop, init_inventory_box = noop,
	is_container_unsearched_stash = noop }
local marked = {}
ui_hud_dotmarks = { validate_object_tables = noop, get_inventory_table = noop, marker_loop_container_updates = noop,
	remove_bomb = noop, unregister_scanned_entity = noop, replace_invitem_with_bomb = noop, get_mark = noop,
	destroy_marker = noop, help_wounded_stalker = noop, deploy_backpack = noop, remove_placed_backpack = noop,
	try_init_heal_anim = noop, is_body_claimed = noop,
	setup_marker_for_object = function(id) marked[#marked + 1] = id return true end }
local hud = ui_hud_dotmarks
local before = {}
for k, v in pairs(hud) do before[k] = v end

local ticks = axr_main.count("actor_on_update")
load_script("coop_mods_dotmarks").on_game_start()
local active = set ~= "none"
-- HOT-8: the identity check and the player-mark drop (each a 1 s timer) share one registration
check(axr_main.count("actor_on_update") - ticks == 1, set .. ": the Dot Marks adapter registers one tick")

local at = {}
for i, label in ipairs(C.wrapped) do at[label] = at[label] or i end
if active then
	-- the order they attached in before, help and stash first (they arrive with the lead's stitches from U1 and U2)
	local ORDER = { "ui_hud_dotmarks.help_wounded_stalker", "ui_hud_dotmarks.deploy_backpack",
		"ui_hud_dotmarks.remove_placed_backpack", "pda.dotmarks.validate_object_tables", "pda.dotmarks.is_invbox_found",
		"pda.dotmarks.is_invbox_searched", "pda.dotmarks.is_concealed_stash_marker", "ui_hud_dotmarks.get_inventory_table",
		"ui_hud_dotmarks.marker_loop_container_updates", "xchg_world.remove_bomb" }
	local last = 0
	for _, label in ipairs(ORDER) do
		check(at[label] ~= nil, set .. ": the Dot Marks adapter attaches " .. label)
		if at[label] then
			check(at[label] > last, set .. ": " .. label .. " attaches after the steps it followed before")
			last = at[label]
		end
	end
	check(hud.replace_invitem_with_bomb ~= before.replace_invitem_with_bomb, set .. ": remote planting goes through the request")
	check(hud.setup_marker_for_object ~= before.setup_marker_for_object, set .. ": player characters get no mark")
	hud.setup_marker_for_object(500, {})
	hud.setup_marker_for_object(77, {})
	check(#marked == 1 and marked[1] == 77, set .. ": an NPC keeps its mark, a player's character gets none")
	check(C.upvalue(coop_mods_pdata.on_loaded, "loaded") ~= nil and coop_mods_pdata.owns("coop_dotmarks_pdata"),
		set .. ": the personal flags are a pdata key with a post-load handler")
else
	hud.setup_marker_for_object(77, {})
	check(#marked == 1 and marked[1] == 77, set .. ": single player: an NPC's mark goes through as the mod made it")
end

-- no common file names the mod's scripts any more
for _, name in ipairs({ "coop_world_compat", "coop_mods_xchg_world", "coop_mods_pdata" }) do
	local path = our_file("scripts", name .. ".script")
	local fh = path and io.open(path, "r")
	local text = fh and fh:read("*a") or ""
	if fh then fh:close() end
	check(path ~= nil and not text:find("ui_hud_dotmarks", 1, true) and not text:find("dotmarks_main", 1, true),
		set .. ": " .. name .. " names no Interaction Dot Marks script")
end

done("dotmarks " .. set)
