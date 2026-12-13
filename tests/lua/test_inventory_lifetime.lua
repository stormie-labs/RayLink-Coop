-- Exercise the installed inventory and death callbacks without a running level.
-- A nil input proves what a parser does with it, not that a clean game supplies it.
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/mod_source.lua")
dofile("tests/lua/support/script_sets.lua")

local item = { section = function() return "test_item" end, id = function() return 42 end }
local function parse(path, all)
	local env = { UIInventory = {}, SYS_GetParam = function() return "test" end }
	inv_test = env
	local fn = assert(mod_chunk(path, {"function UIInventory:ParseInventory("}, "inv_test", "return UIInventory.ParseInventory"))
	local ui = { IsInvOwner = function() return true end, possible_kind = {s_all = true} }
	local value = item
	local function iterate(_, visit) visit(nil, value) end
	local holder = { [all and "iterate_inventory" or "iterate_ruck"] = iterate }
	check(fn(ui, holder, all)[1] == item, "live entry is readable " .. path)
	value = nil
	local ok, err = pcall(fn, ui, holder, all)
	check(not ok and tostring(err):find("obj", 1, true), "nil callback reproduces the parser failure " .. path)
end

local modes = dofile("tests/lua/support/modes.lua")
local window = dofile("tests/lua/support/inventory_window.lua")
local gamma = build_script("gamma", "ui_inventory")
for _, name in ipairs(modes.names()) do
	local answers = modes.set(name)
	parse(stock_script("ui_inventory"), false)
	parse(gamma, true)
	parse(gamma, false)
	if answers.actor_is_player() then
		for _, actor in ipairs({true, false}) do
			local dropped, refresh = window(gamma, function(_, visit)
				visit(nil, {section = function() return "neighbor" end})
			end)
			dropped(actor)
			refresh()
			check(true, "one open window refresh for " .. (actor and "actor" or "NPC"))
		end
	end
end

-- The active item can be released by the wrapped callback before the request
-- to put it back. The local game object outlives the server record in this model.
local record = {}
local npc = {
	active_item = function() return item end,
	spawn_ini = function() return { section_exist = function(_, name) return name == "dont_keep_items" end } end,
}
local trace = {}
local dm = {
	always_keep_item = {},
	alife_object = function(id) if id == item:id() then return record end end,
	alife_release = function(se)
		assert(se == record)
		record = nil
		trace[#trace + 1] = "release"
	end,
}
inv_death = dm
local keep = assert(mod_chunk(build_script("gamma", "death_manager"), {"function keep_item("}, "inv_death", "return keep_item"))
inv_hook = { old_keep_item = keep }
local hook = assert(mod_chunk(build_script("gamma", "keep_guns_on_bodies"), {"function keep_item_hook("}, "inv_hook", "return keep_item_hook"))
function npc:transfer_item(obj, target)
	assert(obj == item and self == target)
	trace[#trace + 1] = record and "present" or "missing"
end
hook(npc, item)
check(table.concat(trace, ",") == "release,missing", "self transfer after the real keep_item released the active item")
record = {}
dm.always_keep_item.test_item = true
hook(npc, item)
check(trace[3] == "present", "a kept item also needs its ordinary self transfer")

done("INVENTORY LIFETIME")
