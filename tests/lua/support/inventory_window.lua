-- Real UI handlers and refresh timer, with the rendering calls replaced by a bag read.
return function(path, iterate)
	local now, visible = 300, false
	local function noop() end
	local ui = { IsShown = function() return visible end, IsInvOwner = function() return true end,
		npc_id = 7, possible_kind = {s_all = true}, CC = {}, tg_info_step = 20, Print = noop }
	inventory_window = { UIInventory = ui, IsOutfit = function() return false end,
		SYS_GetParam = function() return "test" end, time_global = function() return now end }
	assert(mod_chunk(path, {"function UIInventory:ParseInventory(", "function UIInventory:UpdateInfo(",
		"function UIInventory:actor_on_item_drop(", "function UIInventory:npc_on_item_drop(",
		"function UIInventory:On_Item_Update("}, "inventory_window", "return true"))
	for _, name in ipairs({"UpdateWeight", "UpdateCharacter", "UpdateSlots", "UpdateBelt", "UpdateQuick",
		"UpdateStats", "UpdateItems", "Picker_Refresh"}) do ui[name] = noop end
	local held = {name = function() return "removed" end}
	local reads = 0
	function ui:UpdateInventories()
		reads = reads + 1
		local bag = self:ParseInventory({iterate_ruck = iterate}, false)
		assert(#bag == 1 and bag[1]:section() == "neighbor", "bag contains only its surviving neighbor")
	end
	ui:actor_on_item_drop(held)
	assert(not ui.update_info, "hidden window")
	visible = true
	ui:npc_on_item_drop({id = function() return 8 end}, held)
	assert(not ui.update_info, "unrelated NPC")
	return function(actor)
		if actor then ui:actor_on_item_drop(held) else ui:npc_on_item_drop({id = function() return 7 end}, held) end
		assert(ui.update_info, "open window scheduled")
	end, function()
		ui:UpdateInfo()
		assert(reads == 0 and not ui.update_info, "one deferred refresh")
		now = now + ui.tg_info_step
		ui:UpdateInfo()
		ui:UpdateInfo()
		assert(reads == 1, "bag read once")
	end
end
