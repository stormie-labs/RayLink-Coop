-- The client waits for the selected items to arrive before calling the installed recipe.
MODE = "client"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")
local actor = make_actor(vec3(0, 0, 0))
function actor:iterate_belt() end
local _, box = spawn("box_x", vec3(1, 0, 0), nil, { kind = "box" })
box.iterate_inventory_box = box.iterate_inventory
local source, product = "af_cristall", "af_fireball"
local creates, last, uses = 0, nil, 0
local function noop() end
function class(name)
	local env = getfenv(2)
	return function(base) env[name] = setmetatable({}, { __index = base }) end
end
CUIScriptWnd = { Update = noop }
utils_xml = { get_color = function() return "" end, set_icon = noop }
utils_item = { is_degradable = function(obj) return obj:section() ~= "mutant_part_pseudogigant_eye" end }
game_statistics = { increment_statistic = function() uses = uses + 1 end }
function SYS_GetParam(_, sec, key)
	if (sec == source or sec == "af_lobster_eyes" or sec == product) and key == "kind" then return "i_arty" end
end
function IsItem() return false end
function spairs(t, order)
	local keys, n = {}, 0
	for k in pairs(t) do keys[#keys + 1] = k end
	table.sort(keys, function(a, b) return order(t, a, b) end)
	return function()
		n = n + 1
		if keys[n] then return keys[n], t[keys[n]] end
	end
end
function alife_release_id(id) release_id(id) end
function alife_create_item(sec, owner, opts)
	assert(owner == actor and sec == product)
	creates = creates + 1
	last = opts.cond
	return spawn(sec, nil, owner:id())
end
local function gamma(name) return load_script(name, build_script("gamma", name)) end
local workshop = gamma("ui_workshop")
workshop.SetTip = noop
gamma("zz_ui_workshop_keep_crafting_window_open")
gamma("craft_use_low_cond").on_game_start()
gamma("zzzzzz_craft_use_low_cond_nearby_stashes").on_game_start()
gamma("zzzzzz_ui_workshop_nearby_stashes").on_game_start()
-- Count entry into the installed chain even when the recipe itself would reject the call.
local attempts, installed = 0, workshop.UIWorkshopCraft.Craft
function workshop.UIWorkshopCraft:Craft(...)
	attempts = attempts + 1
	return installed(self, ...)
end
AddScriptCallback("GUI_on_show")
AddScriptCallback("GUI_on_hide")
MODS_FILES = { "coop_mods_core", "coop_mods_guard" }
ui_furniture_workshop = { OpenWorkshop = function(id)
	assert(id == nil)
	return true
end }
local _, bench = spawn("placeable_workshop", vec3(1, 0, 0))
start_all(ROLE_INSTALL[... or "coopc"])
SendScriptCallback("actor_on_update")
ui_item = { get_sec_name = function(sec) return sec end }
clsid = { inventory_box_s = 77 }
function box:clsid() return clsid.inventory_box_s end
function GetARGB() return 1 end
function distance_between_safe(a, b) return a:position():distance_to(b:position()) end
local requests = {}
function box:transfer_item(item, to)
	assert(to == actor)
	requests[#requests + 1] = item:id()
end
local function tick(dt)
	NOW = NOW + dt
	SendScriptCallback("actor_on_update")
end
local label = { SetText = noop, SetTextColor = noop }
local function recipe_window()
	local owner = { shown = true, IsShown = function(self) return self.shown end }
	return setmetatable({
		craft_item = {}, craft_item_remain = {}, craft_allow = {}, craft_item_r = { product, 1 },
		owner = owner, Close = function() owner.shown = false end, itm_num = {}, itm_name = {}, itm_ico_temp = {}, itm_ico = {},
	}, { __index = workshop.UIWorkshopCraft }), owner
end

local function scenario(kind)
	attempts = 0
	creates, last, uses, requests = 0, nil, 0, {}
	local md = alife_storage_manager.get_state()
	local built_in = kind == "bench" or kind == "unlinked" or kind == "switched"
	box.position = function() return vec3(1, built_in and -50 or 0, 0) end
	md.workshop_stashes = built_in and { [bench:id()] = box:id() } or {}
	md.player_created_stashes = not built_in and { [box:id()] = true } or {}
	local _, bag = spawn(source, nil, actor:id())
	local _, stored = spawn(source, nil, box:id())
	bag:set_condition(0.75)
	stored:set_condition(0.25)
	local p, owner = recipe_window()
	ui_furniture_workshop.workshop_ui_ref = owner
	if built_in then assert(ui_furniture_workshop.OpenWorkshop(box:id())) end
	p.itm_num[1], p.itm_name[1] = label, label
	p:UpdateItem(1, source, 2, false)
	check(p.craft_allow[1] and #p.craft_item[1] == 2, kind .. ": both sources are listed")
	check(#GetStashesInRange(10) == 0, "other consumers still see the backpack only")
	p.craft_allow_r = p.craft_allow[1]
	p:Craft()
	p:Craft()
	check(#requests == 1 and requests[1] == stored:id(), kind .. ": one transfer and no duplicate")
	check(creates == 0 and SE[bag:id()] and SE[stored:id()], "the host has not confirmed yet")
	if kind == "unlinked" then md.workshop_stashes = {} end
	if kind == "switched" then owner.coop_bench = nil end
	if kind ~= "refuse" and kind ~= "unlinked" then SE[stored:id()].parent_id = actor:id() end
	if kind == "taken" then SE[stored:id()].parent_id = 500 end
	if kind == "lost" then SE[bag:id()].parent_id = 500 end
	if kind == "declined" then p.craft_allow_r = false end
	local generation = coop.object_generation
	if kind == "reused" then
		coop.object_generation = function(id)
			if id == bag:id() then return generation(id) + 1 end
			return generation(id)
		end
	end
	if kind == "closed" then owner.shown = false end
	if kind == "changed" then p.craft_item_r = { "other", 1 } end
	if kind == "bench" then
		local iterate = actor.iterate_inventory
		function actor:iterate_inventory(callback, owner)
			iterate(self, function(temp, obj)
				if obj:id() ~= stored:id() then callback(temp, obj) end
			end, owner)
		end
		tick(40)
		check(creates == 0 and SE[bag:id()] and SE[stored:id()], "parent changed before the inventory list")
		actor.iterate_inventory = iterate
	end

	tick(80)
	tick(9000)
	coop.object_generation = generation
	if kind == "bench" or kind == "nearby" then
		check(creates == 1 and last == 0.5 and uses == 1, kind .. ": one product from two conditions")
		check(not SE[bag:id()] and not SE[stored:id()], kind .. ": both consumed once")
	else
		check(creates == 0 and uses == 0 and SE[bag:id()] and SE[stored:id()], kind .. ": nothing spent")
	end
	if kind == "declined" then check(attempts == 0, "a withdrawn permission stops the call before the installed recipe") end
	if kind == "refuse" then check(not owner.shown, "the unanswered request times out") end
	if SE[bag:id()] then release_id(bag:id()) end
	if SE[stored:id()] then release_id(stored:id()) end
	tick(9000)
end
for _, kind in ipairs({"bench", "unlinked", "switched", "nearby", "refuse", "closed", "changed", "taken", "lost", "declined", "reused"}) do scenario(kind) end
-- A refusal must leave the entire recipe available for a later confirmation.
local function fireball(swap_rows)
	attempts = 0
	creates, last, uses, requests = 0, nil, 0, {}
	local ids = {}
	local eye, part = "af_lobster_eyes", "mutant_part_pseudogigant_eye"
	local md = alife_storage_manager.get_state()
	md.player_created_stashes = { [box:id()] = true }
	for i, sec in ipairs({ source, eye, part, part, part }) do
		local _, obj = spawn(sec, nil, (i == 2 or i == 5) and box:id() or actor:id())
		ids[i] = obj:id()
		if i <= 2 then obj:set_condition(i == 1 and 0.75 or 0.25) end
	end
	local p = recipe_window()
	for i, sec in ipairs({ source, eye, part }) do
		p.itm_num[i], p.itm_name[i] = label, label
		local count = i == 3 and 3 or 1
		p:UpdateItem(i, sec, count, false)
		check(p.craft_allow[i] and #p.craft_item[i] == count, sec .. " is listed in full")
	end
	p.craft_allow_r = false
	p:Craft()
	check(creates == 0 and #requests == 0, "a refusal takes nothing from storage")
	for _, id in ipairs(ids) do check(SE[id] ~= nil, "the refused component still exists") end
	p.craft_allow_r = true
	p:Craft()
	p:Craft()
	check(#requests == 2 and creates == 0, "one request for each stored ingredient")
	SE[ids[2]].parent_id = actor:id()
	tick(40)
	check(creates == 0 and SE[ids[2]] and SE[ids[1]], "one missing part blocks the whole craft")
	-- The same five objects can still exist after the menu has changed its selection.
	if swap_rows then p.craft_item[1], p.craft_item[2] = p.craft_item[2], p.craft_item[1] end
	SE[ids[5]].parent_id = actor:id()
	tick(80)
	tick(9000)
	if swap_rows then
		check(attempts == 0 and creates == 0 and uses == 0, "a changed row cancels the pending craft")
		for _, id in ipairs(ids) do
			check(SE[id] and SE[id].parent_id == actor:id(), "the transferred component stays with its owner")
			if SE[id] then release_id(id) end
		end
		return
	end
	check(attempts == 1, "only one confirmation enters the installed recipe")
	check(creates == 1 and uses == 1 and last == 0.5, "one fireball from two artefacts and three parts")
	for _, id in ipairs(ids) do check(not SE[id], "the confirmed component is gone") end
end
fireball(true)
fireball(false)
done("client workshop transfers")
