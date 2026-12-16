-- Exercise the installed workshop and its nearby-stash selector in their load order.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")
local actor = make_actor()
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
utils_item = { is_degradable = function() return true end }
game_statistics = { increment_statistic = function() uses = uses + 1 end }
function SYS_GetParam(_, sec, key)
	if (sec == source or sec == product) and key == "kind" then return "i_arty" end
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
AddScriptCallback("GUI_on_show")
AddScriptCallback("GUI_on_hide")
MODS_FILES = { "coop_mods_core", "coop_mods_guard" }
start_all(ROLE_INSTALL.cooph)
SendScriptCallback("actor_on_update")
clsid = { inventory_box_s = 77 }
function box:clsid() return 77 end
local function mixed(allowed, stale, delayed)
	local _, bag = spawn(source, nil, actor:id())
	local _, stored = spawn(source, nil, box:id())
	bag:set_condition(0.75)
	stored:set_condition(delayed and 1 or 0.25)
	local p = setmetatable({
		craft_allow_r = allowed, stashId = box:id(),
		craft_item = { { bag:id(), stored:id() } }, craft_item_remain = { {} },
		craft_item_r = { product, 1 }, owner = {},
	}, { __index = workshop.UIWorkshopCraft })
	creates, last, uses = 0, nil, 0
	if stale then release_id(bag:id()) end
	local release, calls = alife_release_id, 0
	if delayed then
		-- The object remains enumerable in the box until the next frame.
		alife_release_id = function(id)
			if id == stored:id() then calls = calls + 1 else release(id) end
		end
	end
	p:Craft()
	if delayed then
		alife_release_id = release
		check(calls == 1 and not SE[bag:id()], "the second selector cannot spend the pending removal again")
		check(p.stashId == box:id() and creates == 1, "the workshop keeps its box after crafting")
		release(stored:id())
		if SE[bag:id()] then release(bag:id()) end
		return
	end
	if stale then
		check(creates == 0 and uses == 0 and SE[stored:id()], "the selected ingredient vanished before the click, the other stays")
		release_id(stored:id())
	elseif allowed then
		check(creates == 1 and last == 0.5 and uses == 1, "a mixed craft preserves both condition contributions")
		check(not SE[bag:id()] and not SE[stored:id()], "the selected pair is spent")
	else
		check(creates == 0 and uses == 0, "a refused craft gives no result")
		check(SE[bag:id()] and SE[stored:id()], "a refused craft takes nothing from the box or bag")
		release_id(bag:id())
		release_id(stored:id())
	end
end
mixed(false)
mixed(nil)
mixed(true, true)
mixed(true)
mixed(true, false, true)
done("mixed artefact craft")
