-- Cooking selects only the required portions, then waits for ownership before spending them.
MODE = "client"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")
local actor = make_actor(vec3(0, 0, 0))
local function noop() end
function class(name)
	local env = getfenv(2)
	return function(base) env[name] = setmetatable({}, { __index = base }) end
end
CUIScriptWnd = { Update = noop }
utils_xml = { get_color = function() return "" end }
ui_item = { get_sec_name = function(sec) return sec end }
function IsItem(kind, sec) return kind == "multiuse" and sec == "flask" end
local GO = getmetatable(actor).__index
function GO:get_remaining_uses() return self.uses or 3 end
function GO:set_remaining_uses(n) self.uses = n end
function distance_between_safe(a, b) return a:position():distance_to(b:position()) end
function empty_table(t) for k in pairs(t) do t[k] = nil end end
function random_key_table(t) return next(t) end
function get_object_by_id(id) return level.object_by_id(id) end
local creates, requests, fuel
function alife_create_item(sec, owner)
	assert(sec == "meat_flesh_b" and owner == actor)
	creates = creates + 1
	return spawn(sec, nil, owner:id())
end
utils_item = { discharge = function(o) assert(o:parent()==actor) fuel = fuel + 1 release_id(o:id()) end }
local function gamma(name) return load_script(name, build_script("gamma", name)) end
local cook = gamma("item_cooking")
gamma("zz_item_cooking_keep_crafting_window_open")
gamma("zzzzzz_ui_workshop_nearby_stashes")
gamma("zzzzzz_item_cooking_nearby_stashes").on_game_start()
-- A stale order must stop before any installed cooking handler runs.
local attempts, installed = 0, cook.UICook.OnCook
function cook.UICook:OnCook(...)
	attempts = attempts + 1
	return installed(self, ...)
end
AddScriptCallback("GUI_on_show")
AddScriptCallback("GUI_on_hide")
MODS_FILES = { "coop_mods_core", "coop_mods_guard" }
start_all(ROLE_INSTALL[... or "coopc"])
SendScriptCallback("actor_on_update")
clsid = { inventory_box_s = 77 }
local function tick(dt)
	NOW = NOW + dt
	SendScriptCallback("actor_on_update")
end
local function scenario(kind)
	creates, requests, fuel, attempts = 0, {}, 0, 0
	local _, box = spawn("box_x", vec3(1, 0, 0), nil, { kind = "box" })
	box.iterate_inventory_box = box.iterate_inventory
	function box:clsid() return 77 end
	function box:transfer_item(item, to)
		assert(to == actor)
		requests[#requests+1] = item:id()
	end
	local md=alife_storage_manager.get_state()
	md.player_created_stashes = { [box:id()] = true }
	local _, meat = spawn("mutant_part_flesh_meat",nil,actor:id())
	local _, flask = spawn("flask",nil,box:id())
	local _, gas = spawn("fuel",nil,box:id())
	local meal = { sec="meat_flesh_b",fuel_tier=1,{sec=meat:section(),amt=1},{sec="flask",amt=2} }
	local p=setmetatable({ CC={selected=1,cell={{section=meal.sec}}},meals={meal},objs={},fuel={fuel=1},
		cooking_fuel={fuel=true},section="fieldcooker",multiUseItemsObj={},cap_menu={SetText=noop},
		IsShown=function(self) return not self.closed end, Close=function(self) self.closed=true end
	},{__index=cook.UICook})
	local tool
	if kind == "lost_tool" or kind == "switched_tool" then
		local _, cooker = spawn("fieldcooker", nil, actor:id())
		tool, p.obj, p.cooking_limited = cooker, cooker, true
	end
	p:Load_ActorItems()
	check(p:CheckAvail_main(meal),kind.." lists food and fuel")
	check(#GetStashesInRange(10)==0,"other operations still use the backpack")
	if p:CheckAvail_main(meal) then p:OnCook() p:OnCook() end
	check(#requests==2 and creates==0 and fuel==0,kind.." only requests two transfers")
	if kind~="refused" then
		for _,id in ipairs(requests) do SE[id].parent_id=actor:id() end
	end
	if kind == "reload" then SendScriptCallback("load_state", {}) end
	if kind=="changed" then p.CC.selected=nil end
	if kind=="closed" then p.closed=true end
	if kind=="taken" then SE[meat:id()].parent_id=box:id() end
	if kind == "lost_tool" then release_id(tool:id()) end
	if kind == "switched_tool" then p.cooking_limited = false end
	if kind == "new_pantry" then p.coop_pantry = {} end
	if kind == "new_dish" then p.meals[1] = { sec = meal.sec } end
	if kind == "renamed" then
		meal.sec = "other_meal"
		p.CC.cell[1].section = meal.sec
	end
	if kind == "stale_list" then p.objs.flask[flask:id()] = 2 end
	if kind=="less" then flask.uses=1 end
	tick(100)
	tick(9000)
	check(attempts == (kind == "ok" and 1 or 0), kind .. " validates the order before cooking")
	if kind == "switched_tool" then release_id(tool:id()) end
	if kind=="ok" then
		check(creates==1 and fuel==1 and flask.uses==1 and not SE[meat:id()],"one meal, one fuel, exact portions")
	else
		check(creates==0 and fuel==0 and SE[meat:id()],kind.." spends nothing")
	end
	for _,id in ipairs({meat:id(),gas:id(),flask:id(),box:id()}) do if SE[id] then release_id(id) end end
	tick(9000)
end
for _,kind in ipairs({"ok","changed","closed","refused","taken","less","lost_tool","reload",
	"switched_tool","new_pantry","new_dish","renamed","stale_list"}) do scenario(kind) end
done("cooking from nearby boxes")
