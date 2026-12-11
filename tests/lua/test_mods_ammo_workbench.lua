-- A GAMMA recipe is selected before the host confirms the client-side merge of its ingredients. A workshop that counts
-- full boxes only keeps Create off meanwhile; one that pools the rounds of partial boxes offers it, and a craft then waits
-- for the merge (coop_mods_guard): it would take or merge the same packs while their release is in flight.
MODE = "client"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

local actor = make_actor()
local ingredients = { "casing_p", "powder_1", "bullet_pistol" }
local product = "ammo_9x18_fmj"
for _, sec in ipairs(ingredients) do INI[sec] = { box_size = 15 } end
INI[product] = { box_size = 15 }

local go = getmetatable(actor)
function go:ammo_get_count() return self.count end
function go:ammo_box_size() return INI[self:section()].box_size end
function go:ammo_set_count(n) self.count = n end
function go:iterate_belt() end
function IsItem(kind, sec) return kind == "ammo" and INI[sec] and INI[sec].box_size end

local function pack(sec, count)
	local se, obj = spawn(sec, vec3(0, 0, 0), actor:id())
	obj._kind, obj.count = "ammo", count
	return se
end

local pending, produced = {}, 0
function alife_release(se) pending[#pending + 1] = se.id end
function alife_release_id(id) return alife_release(assert(alife_object(id))) end
function alife_create_item(sec, owner, opts)
	assert(owner == actor)
	if sec == product then produced = produced + 1 end
	return pack(sec, opts.ammo)
end
local function acknowledge()
	for _, id in ipairs(pending) do release_id(id) end
	pending = {}
end
local function rounds(sec)
	local total, full_boxes = 0, 0
	actor:iterate_inventory(function(_, item)
		if item:section() == sec then
			local count = item:ammo_get_count()
			total = total + count
			if count == item:ammo_box_size() then full_boxes = full_boxes + 1 end
		end
	end)
	return total, full_boxes
end

local noop = function() end
function class(name)
	local env = getfenv(2)
	return function(base) env[name] = setmetatable({}, { __index = base }) end
end
CUIScriptWnd = { Update = noop }
utils_xml = { get_color = function() return "" end, set_icon = noop }
ui_item = { get_sec_name = function(sec) return sec end }
utils_obj = { play_sound = noop }
utils_item = { is_degradable = function() return false end }
GetARGB = function() return 0 end
game_statistics = { increment_statistic = noop }
SYS_GetParam = function() return "w_ammo" end
random_number = function() return 1 end

local function gamma(name) return load_script(name, build_script("gamma", name)) end
local workshop = gamma("ui_workshop")
workshop.SetTip = noop
gamma("zz_ui_workshop_keep_crafting_window_open")
gamma("craft_use_low_cond").on_game_start()
gamma("zzzzzz_craft_use_low_cond_nearby_stashes").on_game_start()
gamma("zzzzzz_ui_workshop_nearby_stashes").on_game_start()

local Widget = {
	SetText = function(self, text) self.text = text end,
	Show = function(self, shown) self.shown = shown end,
	Enable = function(self, enabled) self.enabled = enabled end,
	IsShown = function(self) return self.shown end,
	IsEnabled = function(self) return self.enabled end,
	IsCursorOverWindow = function() return false end,
	SetTextColor = noop, Colorize = noop,
}
local function widget() return setmetatable({ shown = true }, { __index = Widget }) end
local function page()
	local p = setmetatable({ shown = true, recounts = 0, IsShown = Widget.IsShown }, { __index = workshop.UIWorkshopCraft })
	function p:UpdateItem(n, sec, amount, result, ...)
		if result then self.recounts = self.recounts + 1 end
		return workshop.UIWorkshopCraft.UpdateItem(self, n, sec, amount, result, ...)
	end
	p.owner = widget()
	p.owner.dlg_craft, p.owner.item_info = p, { Update = noop }
	workshop.GUI = p.owner
	for _, key in ipairs({ "itm_line", "itm_b", "itm_name", "itm_num", "itm_ico_temp", "itm_ico", "itm_line_c" }) do
		p[key] = { widget(), widget(), widget(), widget() }
	end
	for _, key in ipairs({ "cap_components", "itm_line_r1", "itm_line_r3", "itm_b_r", "cap_r", "itm_b_t",
		"itm_num_r", "btn_craft", "itm_name_r", "itm_ico_temp_r", "itm_ico_r", "itm_name_t", "itm_ico_temp_t", "itm_ico_t" }) do
		p[key] = widget()
	end
	p.list_menu = { GetSelectedItem = function() return { idx = 1 } end }
	local cell = widget()
	cell.flags = { info = 1 }
	p.CC = { list = { cell = { cell }, Update = function() return false end, Reinit = noop } }
	local recipe = { sec = product, tool = 5, rsp = "recipe_ammo_0" }
	for _, sec in ipairs(ingredients) do recipe[#recipe + 1] = { sec, 1 } end
	p.recipes, p.recipes_items, p.toolkits_state = { { recipe } }, { recipe_ammo_0 = true }, { [5] = true }
	p:ListItems()
	p:On_CC_Mouse1("list", 1)
	return p
end

AddScriptCallback("GUI_on_show")
AddScriptCallback("GUI_on_hide")
MODS_FILES = { "coop_mods_core", "coop_mods_ammo", "coop_mods_guard" }
start_all(ROLE_INSTALL.coopc)
local function tick(ms)
	NOW = NOW + ms
	SendScriptCallback("actor_on_update")
end

local function run(role, total, view)
	ROLE_INSTALL[role](coop_mode)
	for _, sec in ipairs(ingredients) do
		for _, count in ipairs({ total - 10, 5, 5 }) do pack(sec, count) end
	end
	produced = 0
	SendScriptCallback("GUI_on_show", "UIWorkshop")
	local p = page()
	local tag = role .. " " .. total .. "/15 " .. view .. ": "
	local selected = p.recounts
	tick(500)
	local releases = total == 15 and 6 or 3
	local offered = p.btn_craft:IsEnabled()
	check(#pending == releases and p.itm_num[1].text == total .. "/15" and p.recounts == selected,
		tag .. "partial stacks await authority")
	local waits = coop_mods_guard.stats.ammo_waits
	if offered then p:Craft() end
	check(#pending == releases and produced == 0 and coop_mods_guard.stats.ammo_waits == waits + (offered and 1 or 0),
		tag .. "Create waits while the merge of its ingredients is in flight: nothing spent, nothing made, counted")
	if offered then
		p:Craft()
		check(#pending == releases and produced == 0 and coop_mods_guard.stats.ammo_waits == waits + 2,
			tag .. "and a second click waits too")
	end

	if view == "closed" then
		SendScriptCallback("GUI_on_hide", "UIWorkshop")
		p.owner:Show(false)
	elseif view == "hidden tab" then
		p.shown = false
	elseif view == "cleared selection" then
		p:ShowComponents(false)
		p.CC.list.cell[1]:Show(false)
	elseif view == "reused cell" then
		p.CC.list.cell[1].flags.info = 2
	elseif view == "craft settling" then
		-- Keep Crafting disables the accepted recipe's button until its scheduled refresh.
		p.craft_allow_r = true
		p.btn_craft:Enable(false)
	end
	acknowledge()
	tick(500)
	for i = 1, 5 do p:Update() end
	for _, sec in ipairs(ingredients) do
		local count, boxes = rounds(sec)
		check(count == total and boxes == 1, tag .. "inventory holds one full box of " .. sec .. " after acknowledgement")
	end
	if view == "selected" then
		check(p.recounts == selected + 1 and p.btn_craft:IsEnabled(), tag .. "confirmed merge enables the selected recipe once")
		p:Craft()
		check(#pending == 3 and produced == 1 and rounds(product) == 15, tag .. "Create produces one full box")
		acknowledge()
		for _, sec in ipairs(ingredients) do
			check(rounds(sec) == total - 15, tag .. "exactly 15 " .. sec .. " spent")
		end
	else
		local kept = view == "craft settling" and not p.btn_craft:IsEnabled() or p.btn_craft:IsEnabled() == offered
		check(p.recounts == selected and kept, tag .. "merge preserves the current UI state")
	end
	SendScriptCallback("GUI_on_hide", "UIWorkshop")
	p.owner:Show(false)
	tick(2000)
	tick(2000)
	for id, se in pairs(SE) do if se.parent_id == actor:id() then release_id(id) end end
end

-- A release the host never answers is dropped after KEEP_MS: the packs keep their rounds, the wait ends and a craft goes on.
local function abandoned(role)
	ROLE_INSTALL[role](coop_mode)
	for _, sec in ipairs(ingredients) do
		for _, count in ipairs({ 5, 5, 5 }) do pack(sec, count) end
	end
	produced = 0
	SendScriptCallback("GUI_on_show", "UIWorkshop")
	local p = page()
	local tag = role .. " abandoned release: "
	tick(500)
	local offered = p.btn_craft:IsEnabled()
	local waits = coop_mods_guard.stats.ammo_waits
	if offered then p:Craft() end
	check(produced == 0 and #pending > 0, tag .. "a craft waits while the release is in flight")
	local dropped = coop_mods_ammo.stats.dropped
	for _ = 1, 31 do tick(2000) end
	check(coop_mods_ammo.stats.dropped > dropped and not coop_mods_ammo.merging(ingredients[1]),
		tag .. "the unanswered release is dropped, the section no longer merging")
	waits = coop_mods_guard.stats.ammo_waits
	pending = {}
	if offered then
		-- a workshop that pools partial boxes
		p:Craft()
		check(produced == 1 and coop_mods_guard.stats.ammo_waits == waits and #pending == 9,
			tag .. "a craft then goes on: one box made from the nine packs, no wait counted")
	else
		-- a workshop that counts full boxes offers no Create on partial packs, so there is no craft to wait
		check(not p.btn_craft:IsEnabled() and produced == 0 and coop_mods_guard.stats.ammo_waits == waits,
			tag .. "partial packs offer no Create, nothing waits")
	end
	SendScriptCallback("GUI_on_hide", "UIWorkshop")
	p.owner:Show(false)
	acknowledge()
	tick(2000)
	tick(2000)
	for id, se in pairs(SE) do if se.parent_id == actor:id() then release_id(id) end end
end

for _, role in ipairs({ "coopc", "srvc" }) do
	run(role, 15, "selected")
	run(role, 16, "selected")
end
for _, view in ipairs({ "closed", "hidden tab", "cleared selection", "reused cell", "craft settling" }) do run("coopc", 16, view) end
for _, role in ipairs({ "coopc", "srvc" }) do abandoned(role) end
done("AMMO WORKBENCH")
