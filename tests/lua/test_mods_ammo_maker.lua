MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

local adapter = "coop_mods_ammo_maker"
MODS_FILES = listed_present({ "coop_mods_core", adapter, "coop_mods_items" })
make_actor(vec3(20, 0, 0))

if script_variant() == "anomaly" then
	start_all(ROLE_INSTALL.cooph)
	check(our_file("scripts", adapter .. ".script") == nil and rawget(_G, adapter) == nil,
		"Plain Anomaly: the ammo maker adapter is neither installed nor loaded")
	done("ammo maker (Anomaly)")
	return
end

local moves, discharges, payouts = {}, {}, 0
local parts = { "fixture_powder", "fixture_casings", "fixture_bullets" }
local GO = getmetatable(db.actor)
function GO:transfer_item(item, to)
	moves[#moves + 1] = { id = item:id(), from = self:id(), to = to:id() }
end
function GO:ammo_get_count()
	return 2
end

ui_inventory = { UIInventory = {} }
item_parts = { disassembly_item = function() error("expected the ammo-specific repair notification path") end }
zzz_dit = { options = {} }
function IsOutfit() return false end
function IsHeadgear() return false end

ui_item = { get_sec_name = function(sec) return sec end }
actor_effects = { is_animations_on = function() return false end, play_item_fx = function() end }
game_statistics = { increment_statistic = function() end }
ui_options = { get = function() return false end }
itms_manager = {}
function actor_menu.set_item_news(_, kind)
	if kind == "weapon_ammo" then
		payouts = payouts + 1
	end
end
function create_ammo(sec, pos, lv, gv, parent, count)
	alife_create(sec, pos, lv, gv, parent)
	CREATED[#CREATED].count = count
end
utils_item = {
	-- Model the engine boundary: a remote release from the box is refused, but spawns into the bag are accepted.
	discharge = function(ammo)
		local parent = ammo:parent():id()
		discharges[#discharges + 1] = parent
		if MODE == "host" or parent == db.actor:id() then
			release_id(ammo:id())
		end
	end,
	degrade = function() end,
}

local mod = load_script("ammo_maker", (game_script("ammo_maker")))
mod.ini_file_ex = function()
	return {
		r_float_ex = function() return 0.45 end,
		r_value = function(_, _, key)
			if key == "parts" then
				return table.concat(parts, ",1,") .. ",1"
			end
			return nil
		end,
	}
end
mod.ini_file = function() return { section_for_each = function() end } end
mod.math = { random = function() return 0.1 end }
mod.str_explode = function(text)
	local list = {}
	for value in text:gmatch("[^,]+") do
		list[#list + 1] = value
	end
	return list
end
mod.on_game_start()
load_script("zzz_dit_repair_notifications", (game_script("zzz_dit_repair_notifications")))
start_all(ROLE_INSTALL.cooph)

local _, box = spawn("inv_box", vec3(21, 0, 0), nil, { kind = "box" })
local _, tool = spawn("leatherman_tool", db.actor:position(), db.actor:id())

local function pack_in(holder)
	moves, discharges, payouts = {}, {}, 0
	CREATED, RELEASED = {}, {}
	local _, ammo = spawn("fixture_ammo", box:position(), holder, { kind = "ammo" })
	return ammo, ammo:id()
end

local function one_consume_and_payout(id, holder)
	if SE[id] or #RELEASED ~= 1 or RELEASED[1].id ~= id or #discharges ~= 1 or discharges[1] ~= holder
		or payouts ~= 1 or #CREATED ~= #parts then
		return false
	end
	local expected = { [parts[1]] = true, [parts[2]] = true, [parts[3]] = true }
	for _, part in ipairs(CREATED) do
		if not expected[part.sec] or part.count ~= 2 or part.parent ~= db.actor:id() then
			return false
		end
		expected[part.sec] = nil
	end
	return true
end

local function no_effects(id)
	return SE[id] and #discharges == 0 and #RELEASED == 0 and payouts == 0 and #CREATED == 0
end

-- The Co-op host leads the shared map and can release its box ammo without a move.
local ammo, id = pack_in(box:id())
item_parts.func_disassembly(ammo, tool)
run_time_events(0)
check(#moves == 0 and one_consume_and_payout(id, box:id()),
	"Co-op host: disassembles box ammo in place with one consume and one payout")

local function remote(role, label)
	MODE = "client"
	ROLE_INSTALL[role](coop_mode)

	local ammo, id = pack_in(box:id())
	check(coop_mode.is_player_mirror() and not coop_mode.writes(id), label .. ": does not write box ammo")
	item_parts.func_disassembly(ammo, tool)
	run_time_events(300)
	check(no_effects(id) and #moves == 1 and moves[1].id == id and moves[1].from == box:id()
		and moves[1].to == db.actor:id(), label .. ": asks to take box ammo and waits without breakdown or payout")
	item_parts.func_disassembly(ammo, tool)
	-- ALife sees the move first. The online object must still reject a release until its parent changes.
	ammo.parent = function() return box end
	SE[id].parent_id = db.actor:id()
	item_parts.func_disassembly(ammo, tool)
	run_time_events(300)
	check(no_effects(id), label .. ": repeat during split arrival produces no early payout")
	ammo.parent = nil
	run_time_events(300)
	check(no_effects(id), label .. ": waits for the owner scan after arrival")
	run_time_events(800)
	check(#moves == 1 and one_consume_and_payout(id, db.actor:id()),
		label .. ": repeated action while waiting still consumes once and pays once after arrival")

	ammo, id = pack_in(box:id())
	item_parts.func_disassembly(ammo, tool)
	run_time_events(6500)
	check(no_effects(id) and SE[id].parent_id == box:id() and #moves == 1,
		label .. ": refused move leaves the pack in the box with zero output")

	ammo, id = pack_in(db.actor:id())
	item_parts.func_disassembly(ammo, tool)
	run_time_events(0)
	check(#moves == 0 and one_consume_and_payout(id, db.actor:id()),
		label .. ": own-inventory ammo disassembles directly with one consume and one payout")
end

-- The Co-op host validates the move on its shared map and sends the new parent to the guest.
remote("coopc", "Co-op guest")
-- The world server decides world state; the map server leads this map, has the box and actor, and reports the move.
remote("srvc", "Server player on a led map")

local adapter_path = our_file("scripts", adapter .. ".script")
local miss = "mod ammo_maker changed: no function breakdown"
if adapter_path then
	mod.breakdown = nil
	load_script(adapter).on_game_start()
end
check(log_has(miss), "a missing breakdown attachment point is logged at startup")
LOG = {}
coop_mods_core.print_status()
check(log_has(miss), "coop_status lists the missing breakdown attachment point")

done("ammo maker (G.A.M.M.A.)")
