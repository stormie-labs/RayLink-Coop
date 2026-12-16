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
dofile("tests/lua/support/script_sets.lua")
local file = assert(io.open(build_script("gamma", "ui_hud_dotmarks"), "rb"))
local src = file:read("*a")
file:close()
local function hud_function(name)
	local body = assert(src:match("(function " .. name .. "%(.-\nend)"), name)
	setfenv(assert(loadstring(body, "@" .. name)), hud)()
end
setmetatable(hud, { __index = _G })
hud.cfg, hud.use_dik = { watch_use = true }, 10
hud.fdda_handles_pickups = function() return true end
hud.get_fdda_callback, hud.vl, hud.dl, hud.nameid = noop, noop, noop, noop
hud.get_current_target = function() return hud.target end
hud.get_game_object = function(id) return OBJ[id] end
hud.recent_long_press = function() return hud.long end
hud_function("killswitch")
hud_function("item_pickup_intercept")
hud_function("try_init_search_anim")
hud_function("can_play_search_anim")
hud_function("set_item_anim_callbacks")
hud_function("pick_up_backpack")
local can_search = hud.can_play_search_anim
hud_function("take_all_from_box")
hud_function("trigger_autoloot")
hud_function("on_item_use_anim_start")
hud_function("on_item_use_anim_stop")
hud_function("set_loot_window_flag")
hud_function("clear_loot_window_flag")
local timer
local function gamma(name, env)
	env = setmetatable(env or {}, { __index = _G })
	setfenv(assert(loadfile((build_script("gamma", name)))), env)()
	return env
end
AddScriptCallback("actor_on_before_death")
AddScriptCallback("game_object_on_net_destroy")
lam2 = gamma("lam2", { ui_pda_npc_tab = {} })
lam2.on_game_start()
local function settings(pickup_anim)
	hud.cfg.fddar_body_search, hud.cfg.search_anim_on_takeall, hud.cfg.fddar_container_search = true, true, true
	hud.cfg.fddar_pickup_anim = pickup_anim
	hud.fddar_installed = true
	hud.anims_enabled = hud.fddar_installed and hud.cfg.fddar_pickup_anim
	hud.clear_loot_window_flag("option change")
	hud.set_item_anim_callbacks()
end
settings(true)
level.remove_cam_effector = noop
key_bindings, bind_to_dik = { kUSE = 1 }, function() return hud.use_dik end
local disabled = false
level.enable_input = function() disabled = false end
level.disable_input = function() disabled = true end
game = { get_motion_length = function() return 1 end, play_hud_motion = noop, stop_hud_motion = noop,
	set_actor_allow_ladder = noop }
ini_sys = { r_string_ex = noop, r_float_ex = noop }
liz_fdda_input_manager = { is_input_disabled = false }
local options = { ["body_search/ui_open_delay"] = 0.42, ["body_search/wpn_lower_mode"] = 0 }
liz_fdda_redone_mcm = { get_config = function(key) return options[key] end }
local body = gamma("liz_fdda_redone_body_search", { ui_inventory = {}, get_console_cmd = noop })
body.pick_hand = noop
body.get_template_action_looting_start = function() return { tag = "body_search" } end
hud.fddar_bodysearch = body
local function walk(lock)
	options["body_search/disable_walk"] = lock
	body.initialize()
end
walk(true)
hud.CreateTimeEvent = function(_, _, _, fn) timer = fn end

hud.hijack_autoloot_keybind, hud.zz_autoloot_dotmarks = noop, {}
hud.utils_obj = { play_sound = noop }
local function take_all(auto, animate)
	local calls, callbacks = 0, 0
	local function request() calls = calls + 1 end
	local box = { transfer_item = request, id = function() return 42 end }
	local lookup = hud.get_game_object
	hud.get_game_object = function() return box end
	hud.can_play_search_anim = function() return animate end
	hud.iterate_any_inventory = function(_, visit) visit({}, {}) end
	hud.SendScriptCallback = function() callbacks = callbacks + 1 end
	hud.z_auto_looter = { config = {}, auto_looter = request, handle_unload = noop, handle_strip = noop,
		handle_disassemble = noop, handle_queue = noop, recursive_time_event = noop, continue_looter = noop,
		handle_loot = noop, handle_delete = noop, CreateTimeEvent = noop, collect_items = noop, get_actor = noop,
		is_right_key = noop, is_placable_stash = noop }
	timer = nil
	local run = auto and hud.trigger_autoloot or hud.take_all_from_box
	run(42, {})
	local immediate = calls
	if timer then lam2.abort() assert(timer()) end
	hud.get_game_object = lookup
	return calls, callbacks, immediate
end
for _, auto in ipairs({ false, true }) do
	local calls, callbacks, immediate = take_all(auto, true)
	check(calls == 2 and callbacks == (auto and 0 or 2) and immediate == 1,
		set .. ": original timer repeats the action, auto=" .. tostring(auto))
end

local function logged(first, needle)
	local n = 0
	for i = first + 1, #LOG do if LOG[i]:find(needle, 1, true) then n = n + 1 end end
	return n
end
-- The engine issues a new local generation on every successful spawn, even in one frame.
local instances, generation = setmetatable({}, { __mode = "k" }), 0
coop.object_generation = function(id)
	local obj = level.object_by_id(id)
	if not obj then return end
	if not instances[obj] then generation = generation + 1 instances[obj] = generation end
	return instances[obj]
end
local function search(role, auto, stop, next_auto, at)
	local events = gamma("optimized_time_events", { _G = {}, empty_table = function(t) for k in pairs(t) do t[k] = nil end end })
	local tag = role .. " " .. stop .. " auto=" .. tostring(auto)
	local calls, callbacks, item = {}, 0, 41
	local box = { id = function() return 42 end, transfer_item = function(_, id) calls[#calls + 1] = id end }
	local lookup = hud.get_game_object
	local packed, second, stages, second_callbacks, second_stages = 0, 0, 0, 0, 0
	local pack = { id = function() return 43 end, is_inv_box_empty = function() return false end,
		transfer_item = function() second = second + 1 end }
	hud.cfg.markers = { [43] = { func_pickup = function() packed = packed + 1 end } }
	hud.get_game_object = function(id) return id == 43 and pack or id == 42 and box end
	local find = level.object_by_id
	level.object_by_id = hud.get_game_object
	walk(true)
	local old_remove = RemoveTimeEvent
	RemoveTimeEvent = events.RemoveTimeEvent
	hud.CreateTimeEvent = events.CreateTimeEvent
	hud.can_play_search_anim = can_search
	local split = stop == "late_abort" or stop == "slow_complete"
	settings(not split)
	hud.iterate_any_inventory = function(obj, visit) visit({}, obj == pack and 43 or item) end
	hud.SendScriptCallback = function(event, obj)
		if event == "actor_on_item_take_from_box" and obj == box then callbacks = callbacks + 1 end
		if event == "actor_on_item_take_from_box" and obj == pack then second_callbacks = second_callbacks + 1 end
	end
	local mixed = stop == "reentrant" or stop:match("^mixed") or stop:match("^reverse") or stop:match("^direct")
	local fault = stop:match("^fault_(.+)")
	local nested = stop:match("^nested_") or mixed or fault or stop:match("^cost") or stop == "cadence"
	local function fail(point)
		if fault == point then fault = nil error("injected " .. point) end
	end
	local preparing, lifo = {}, {}
	local detached, deletes, recorded, order = 0, 0, #LOG, {}
	local looter = setmetatable({ config = {}, CreateTimeEvent = events.CreateTimeEvent,
		is_right_key = function() return true end, is_placable_stash = function() return false end,
		handle_unload = function(obj)
			fail("unload")
			preparing[obj:id()] = nested
			if stop == "unload_death" and stages == 0 then SendScriptCallback("actor_on_before_death") end
			if obj == pack then second_stages = second_stages + 1 else stages = stages + 1 end
		end, handle_disassemble = noop, handle_delete = noop,
		is_not_empty = next, IsWeapon = function(v) return type(v) == "table" end,
		collect_items = function(obj)
			if preparing[obj:id()] then
				preparing[obj:id()] = nil
				local n = obj == pack and 83 or 73
				local list = { [n] = { id = function() return n end }, [n + 1] = { id = function() return n + 1 end } }
				local first = next(list)
				lifo[obj:id()] = next(list, first) .. "," .. first
				return list
			end
			local id = obj == pack and 43 or item
			return { [id] = id }
		end }, { __index = _G })
	local file = assert(io.open(build_script("gamma", "z_auto_looter"), "rb"))
	local text = file:read("*a")
	if stop == "cadence" then
		text = text:gsub('("detach_scope_auto_looter_" %.%. id, )0%.040', '%1' .. '0.090')
		assert(text:find('id, 0.090', 1, true))
	end
	file:close()
	setfenv(assert(loadstring("local actors_being_processed = {}\n" ..
		assert(text:match("(function auto_looter%(.-\nend)")) .. "\n" ..
		assert(text:match("(function continue_looter%(.-\nend)")) .. "\n" ..
		assert(text:match("(local queued_weapons = {}.-function recursive_time_event%(.-\nend)")))), looter)()
	if nested then
		local attachments = { [73] = { id = 73 }, [74] = { id = 74 }, [83] = { id = 83 }, [84] = { id = 84 } }
		level.object_by_id = function(id) return attachments[id] or hud.get_game_object(id) end
		looter.config.strip_attachments = true
		looter.ui_inventory = { GUI = { Cond_Detach_GL = noop, Cond_Detach_Silencer = noop,
			Cond_Detach_Scope = function() return true end,
			Action_Detach_Scope = function(_, attachment)
				assert(attachment and attachment.id, "live attachment must be resolved by ID")
				fail("nested")
				order[#order + 1] = attachment.id
				detached = detached + 1
				if stop == "nested_during" and detached == 1 then SendScriptCallback("actor_on_before_death") end
			end } }
	end
	local swap = stop == "swap_failure" or stop == "register_failure"
	local direct = stop:match("^direct") or stop == "restore_delete" or swap
	if direct then RegisterScriptCallback("on_key_press", looter.auto_looter) end
	local processing = C.upvalue(looter.auto_looter, "actors_being_processed")
	local original_auto = looter.auto_looter
	if stop == "late_point" then looter.auto_looter = nil end
	local handle_strip = looter.handle_strip
	hud.z_auto_looter, z_auto_looter = looter, looter
	hud.update_mark_after_autoloot = noop
	hud.zz_autoloot_dotmarks = gamma("zz_autoloot_dotmarks", { z_auto_looter = looter, ui_hud_dotmarks = hud,
		get_object_by_id = hud.get_game_object, IsAmmo = function() return true end, SendScriptCallback = hud.SendScriptCallback })
	looter.config.loot_ammo = true
	local plain = stop:match("^plain_")
	local settle = stop:match("^settle_") or plain or stop == "collect_wait" or stop == "stable"
		or ((stop == "repeat" or stop == "repeat_anim" or stop == "delete_nested") and role ~= "cooph")
	local interrupt = stop:match("^interrupt_(.+)")
	if interrupt then
		local function both() return { [41] = 41, [88] = 88 } end
		looter.collect_items = both
		hud.iterate_any_inventory = function(_, visit) visit({}, 41) visit({}, 88) end
		local move = box.transfer_item
		box.transfer_item = function(self, id)
			move(self, id)
			if #calls == 1 then
				if interrupt == "destroy" then SendScriptCallback("game_object_on_net_destroy", box)
				elseif interrupt == "death" then SendScriptCallback("actor_on_before_death")
				else SendScriptCallback("coop_on_world_leaving", 2) end
			end
		end
	end
	box.section, pack.section = function() return "regular" end, function() return "regular" end
	coop_death = { STASH_SECTION = "protected" }
	coop_mods_items = { take_busy = function() return false end }
	local save_create, save_reset, send = CreateTimeEvent, ResetTimeEvent, C.to_host
	if settle then
		CreateTimeEvent, ResetTimeEvent = events.CreateTimeEvent, events.ResetTimeEvent
		looter.config.delete_misc = true
		C.to_host = function(verb, data)
			assert(verb == "al_del" and data.c == C.hid(42))
			deletes = deletes + 1
		end
	end
	local delete, wrap = looter.handle_delete, C.wrap
	local unregister, register = UnregisterScriptCallback, RegisterScriptCallback
	if stop == "swap_failure" then
		UnregisterScriptCallback = function(name, fn)
			if name == "on_key_press" and fn == original_auto then error("key is still registered") end
			return unregister(name, fn)
		end
	elseif stop == "register_failure" then
		RegisterScriptCallback = function(name, fn)
			if name == "on_key_press" and fn ~= original_auto then error("replacement rejected") end
			return register(name, fn)
		end
	end
	if stop == "delete_nested" then looter.handle_delete = function() deletes = deletes + 1 end end
	if stop == "restore_delete" then looter.handle_delete = nil end
	if stop == "denied" then
		C.wrap = function(mod, key, ...)
			if mod == looter and key == "auto_looter" then return false end
			return wrap(mod, key, ...)
		end
	end
	coop_mods_autolooter.on_game_start()
	if fault == "delete" then
		local original = looter.handle_delete
		looter.handle_delete = function(obj) fail("delete") return original(obj) end
	end
	local run = auto and hud.trigger_autoloot or hud.take_all_from_box
	local function advance(ms)
		for _ = 1, ms do NOW = NOW + 1 events.ProcessEventQueue() end
		-- Pump the actor after the timer callback returns. Active LAM2 actions
		-- are stepped explicitly below so tests can hold a particular idle.
		if not lam2.is_running() then SendScriptCallback("actor_on_update", nil, 1) end
	end
	local function start() run(42, { is_container = true }) end
	local function complete()
		if not lam2.is_running() then return false end
		lam2.set_current_action(lam2.pop_next_action())
		lam2.set_current_action(lam2.pop_next_action())
		lam2.set_current_action(lam2.get_template_action_stop_lam2())
		return true
	end
	local function cleanup()
		SendScriptCallback("coop_on_world_leaving", 2)
		CreateTimeEvent, ResetTimeEvent, C.to_host = save_create, save_reset, send
		hud.get_game_object, RemoveTimeEvent, level.object_by_id = lookup, old_remove, find
	end
	local function timers(name)
		local state, total = {}, 0
		events.ProcessEventQueueState(state, true)
		for event, group in pairs(state.event_queue) do
			if not name or event == name then total = total + group.__size end
		end
		return total
	end
	if stop == "delete_nested" then
		hud.cfg.fddar_container_search = false
		looter.handle_unload = function()
			looter.handle_delete(pack)
			check(deletes == 0 and timers() == 0, tag .. ": delete waits for the stage to return")
			SendScriptCallback("game_object_on_net_destroy", pack)
			SendScriptCallback("actor_on_before_death")
		end
		start()
		advance(500)
		check(deletes == 0 and timers() == 0 and not processing[42], tag .. ": no effect from interrupted delete")
		return cleanup()
	end
	if stop == "stable" or stop == "repeat" or stop == "repeat_anim" then
		hud.cfg.fddar_container_search = false
		start()
		advance(900)
		if stop == "stable" then
			item = 88
			advance(300)
			check(table.concat(calls, ",") == "41" and deletes == 0, tag .. ": new ID restarts quiet period")
			advance(800)
			check(table.concat(calls, ",") == "41,88" and deletes == 1, tag .. ": new contents after quiet period")
		else
			advance(300)
			item = 88
			hud.cfg.fddar_container_search = stop == "repeat_anim"
			start()
			if stop == "repeat_anim" then complete() end
			advance(400)
			local expected = settle and "41,41,88" or "41,88"
			check(table.concat(calls, ",") == expected and deletes == 0, tag .. ": fresh search supersedes delete " .. table.concat(calls, ","))
			advance(1600)
			check(table.concat(calls, ",") == (settle and "41,41,88,88" or expected) and
				deletes == (settle and 1 or 0) and timers() == 0, tag .. ": only latest wait sends")
		end
		return cleanup()
	end
	if stop == "restore_delete" or stop == "denied" or swap then
		looter.news_manager, looter.game = { send_tip = noop }, { translate_string = noop }
		hud.cfg.fddar_container_search = false
		start()
		local at = #LOG
		C.print_status()
		local name = stop == "restore_delete" and "handle_delete" or "auto_looter"
		check(stages == 0 and logged(at, "missing z_auto_looter." .. name) > 0, tag .. ": fail closed before recovery")
		if swap then
			check(coop_main.callback_registered("on_key_press", original_auto) and looter.auto_looter == original_auto,
				tag .. ": original key slot intact after failure")
		end
		UnregisterScriptCallback, RegisterScriptCallback = unregister, register
		C.wrap, looter.handle_delete = wrap, stop == "restore_delete" and delete or looter.handle_delete
		start()
		SendScriptCallback("actor_on_before_death")
		advance(450)
		check(stages == 1 and #calls == 0 and callbacks == 0 and timers() == 0 and not processing[42],
			tag .. ": recovery must own both points")
		if direct then
			hud.zz_autoloot_dotmarks.override_id = 42
			SendScriptCallback("on_key_press", 14)
			SendScriptCallback("actor_on_before_death")
			advance(450)
			check(stages == 2 and #calls == 0 and not processing[42] and timers() == 0,
				tag .. ": registered key also recovers")
			UnregisterScriptCallback("on_key_press", looter.auto_looter)
			if coop_main.callback_registered("on_key_press", original_auto) then
				UnregisterScriptCallback("on_key_press", original_auto)
			end
		end
		return cleanup()
	end
	if stop == "replace_move" or stop == "replace_unload" then
		hud.cfg.fddar_container_search = false
		local old, replaced = box, 0
		local function replace()
			box = { id = old.id, section = old.section, transfer_item = function() replaced = replaced + 1 end }
			start()
			SendScriptCallback("game_object_on_net_destroy", old)
		end
		if stop == "replace_move" then
			local move = box.transfer_item
			box.transfer_item = function(...) move(...) replace() end
		else
			local unload = looter.handle_unload
			looter.handle_unload = function(obj) unload(obj) if obj == old then replace() end end
		end
		start()
		advance(500)
		check(#calls == (stop == "replace_move" and 1 or 0) and replaced == 1 and stages == 2 and
			not processing[42] and timers() == 0, tag .. ": synchronous replacement " .. #calls .. "/" .. replaced)
		return cleanup()
	end
	if stop == "anim_child" or stop == "anim_cancel_child" then
		local move = box.transfer_item
		box.transfer_item = function(...)
			move(...)
			if stop == "anim_cancel_child" then SendScriptCallback("game_object_on_net_destroy", box) end
			run(43, { is_container = true })
		end
		hud.take_all_from_box(42, { is_container = true })
		complete()
		advance(280)
		complete()
		advance(500)
		check(#calls == 1 and second == 1 and second_callbacks == 1 and timers() == 0, tag .. ": nested timer delivers")
		run(43, { is_container = true })
		complete()
		advance(500)
		check(second == 2 and timers() == 0, tag .. ": HUD usable again")
		return cleanup()
	end
	if stop:match("^take_") then
		hud.cfg.fddar_container_search = false
		local move, inside = box.transfer_item, false
		local take = pack.transfer_item
		pack.transfer_item = function(...)
			check(not inside, tag .. ": child starts outside parent callback")
			take(...)
			if stop == "take_death" then SendScriptCallback("actor_on_before_death") end
		end
		hud.iterate_any_inventory = function(obj, visit)
			if obj == pack then return visit({}, 43) end
			visit({}, 41)
			visit({}, 88)
		end
		box.transfer_item = function(self, id)
			move(self, id)
			if id == 41 then
				inside = true
				if stop == "take_destroy" then SendScriptCallback("game_object_on_net_destroy", box) end
				run(43, { is_container = true })
				inside = false
			end
		end
		start()
		check(#calls == (stop == "take_live" and 2 or 1) and second == 1 and callbacks == #calls and
			second_callbacks == 1, tag .. ": isolated visits " .. #calls .. "/" .. second)
		return cleanup()
	end
	if stop:match("^strip_") then
		hud.cfg.fddar_container_search = false
		local collect, first = looter.collect_items, true
		looter.collect_items = function(obj)
			if first and obj == box then first = false run(43, { is_container = true }) end
			return collect(obj)
		end
		start()
		advance(25)
		if stop == "strip_death" then SendScriptCallback("actor_on_before_death")
		elseif stop == "strip_destroy" then
			local old = pack
			pack = { id = old.id, section = old.section, transfer_item = old.transfer_item }
			SendScriptCallback("game_object_on_net_destroy", old)
		end
		advance(500)
		local n = stop == "strip_live" and 1 or 0
		check(#calls == (stop == "strip_death" and 0 or 1) and second == n and timers() == 0 and
			not processing[43] and not processing[42], tag .. ": both slots released")
		looter.news_manager, looter.game = { send_tip = noop }, { translate_string = noop }
		run(43, { is_container = true })
		advance(500)
		check(second == n + 1 and not processing[43], tag .. ": retry 43")
		return cleanup()
	end
	if stop == "lookup_interrupt" then
		local lookup = looter.get_actor
		hud.zz_autoloot_dotmarks.override_id = 42
		looter.get_actor = function()
			local target = lookup()
			looter.auto_looter(14, pack)
			check(second_stages == 0, tag .. ": no stage inside target lookup")
			SendScriptCallback("actor_on_before_death")
			return target
		end
		looter.auto_looter(14)
		advance(500)
		check(stages == 0 and second_stages == 0 and timers() == 0 and not processing[42]
			and not processing[43], tag .. ": both intents belong to the interrupted life")
		return cleanup()
	end
	if stop == "remote_local" or stop == "remote_probe" then
		hud.cfg.fddar_container_search = false
		local bridge, move = hud.zz_autoloot_dotmarks, box.transfer_item
		bridge.actor_menu = { get_last_mode = function() return "local_box" end }
		bridge.ui_inventory, looter.valid_modes = { GUI = { npc_id = 43 } }, { local_box = true }
		box.transfer_item = function(...)
			move(...)
			if stop == "remote_probe" then looter.auto_looter(14, looter.get_actor())
			else looter.auto_looter(14) end
		end
		start()
		advance(500)
		check(#calls == 1 and second == 1 and callbacks == 1 and second_callbacks == 0, tag ..
			": nested local lookup preserves remote callback " .. callbacks .. "/" .. second_callbacks)
		return cleanup()
	end
	if stop == "idle_gc" then
		start()
		lam2.set_current_action(lam2.pop_next_action())
		lam2.set_current_action(lam2.pop_next_action())
		local weak = setmetatable({ box }, { __mode = "v" })
		SendScriptCallback("game_object_on_net_destroy", box)
		box = nil
		collectgarbage("collect")
		collectgarbage("collect")
		check(not weak[1] and lam2.is_running(), tag .. ": idle releases target before stop")
		lam2.abort()
		return cleanup()
	end
	if stop == "cost" then
		hud.cfg.fddar_container_search = false
		local source, changes, recursive = nil, 0, looter.recursive_time_event
		looter.recursive_time_event = function(...)
			if source ~= looter.table then source, changes = looter.table, changes + 1 end
			return recursive(...)
		end
		local values, targets, get = {}, {}, level.object_by_id
		for i = 101, 300 do
			values[i] = { id = function() return i end }
			targets[i] = { id = i }
		end
		level.object_by_id = function(id) return targets[id] or get(id) end
		for i = 101, 300 do coop.object_generation(i) end
		looter.collect_items = function() return values end
		local function measure(include)
			looter.ui_inventory.GUI.Cond_Detach_Scope = function() return include end
			start()
			advance(15)
			collectgarbage("collect")
			collectgarbage("stop")
			local before = collectgarbage("count")
			advance(10)
			local bytes = (collectgarbage("count") - before) * 1024
			collectgarbage("restart")
			return bytes
		end
		if jit then jit.off() end
		local empty = measure(false)
		SendScriptCallback("actor_on_before_death")
		local delta = measure(true) - empty
		check(delta < 8192, tag .. ": extra bytes for 200 entries " .. delta)
		run(43, { is_container = true })
		advance(25)
		local generation_of, polls = coop.object_generation, 0
		coop.object_generation = function(id)
			if id == 43 then polls = polls + 1 end
			return generation_of(id)
		end
		for i = 1, 100 do NOW = NOW + 5 events.ProcessEventQueue() end
		coop.object_generation = generation_of
		if jit then jit.on() end
		check(polls == 0 and processing[43] and detached > 0, tag .. ": parked polls " .. polls)
		check(changes <= 1, tag .. ": ID source tables for one queue " .. changes)
		SendScriptCallback("actor_on_before_death")
		check(not processing[42] and not processing[43] and timers() == 0, tag .. ": cancel parked search")
		return cleanup()
	end
	if stop == "cadence" then
		hud.cfg.fddar_container_search = false
		start()
		advance(90)
		check(detached == 0, tag .. ": mod controls delay")
		advance(40)
		check(detached == 1, tag .. ": first action on changed schedule")
		advance(400)
		return cleanup()
	end
	if stop == "plain_quiet" or stop == "plain_retry" then
		hud.cfg.fddar_container_search = false
		start()
		advance(200)
		local collect = looter.collect_items
		if stop == "plain_quiet" then
			advance(800)
			looter.collect_items = function(obj)
				SendScriptCallback("actor_on_before_death")
				return collect(obj)
			end
		else
			local move = box.transfer_item
			box.transfer_item = function(self, id)
				move(self, id)
				SendScriptCallback("actor_on_before_death")
			end
			looter.collect_items = function() return { [41] = 41, [88] = 88 } end
		end
		local ok, err = pcall(advance, 1700)
		local expected = stop == "plain_retry" and 2 or 1
		check(ok and timers() == 0 and deletes == 0 and #calls == expected and callbacks == expected,
			tag .. ": synchronous cancellation in wait " .. tostring(err))
		return cleanup()
	end
	if stop == "late_point" then
		start()
		local at = #LOG
		C.print_status()
		check(logged(at, "missing z_auto_looter.auto_looter") > 0 and not lam2.is_running(),
			tag .. ": missing at installation")
		looter.auto_looter = original_auto
		start()
		complete()
		advance(255)
		SendScriptCallback("actor_on_before_death")
		advance(450)
		check(stages == 1 and #calls == 0 and timers() == 0 and not processing[42],
			tag .. ": restored entry inherits cancellation")
		return cleanup()
	end
	if stop == "missing_actor" then
		local orig = looter.get_actor
		looter.get_actor = nil
		local ok = pcall(start)
		complete()
		advance(450)
		local at = #LOG
		C.print_status()
		check(ok and stages == 0 and not hud.zz_autoloot_dotmarks.override_id and
			logged(at, "missing z_auto_looter.get_actor") == 1, tag .. ": preflight before override")
		looter.get_actor = orig
		start()
		complete()
		advance(450)
		check(stages == 1 and #calls == 1 and callbacks == 1, tag .. ": restored actor lookup")
		return cleanup()
	end
	if stop:match("^missing_point") then
		local mod, key, label = lam2, "get_all_actions", "lam2.get_all_actions"
		if auto then mod, key, label = looter, "auto_looter", "z_auto_looter.auto_looter" end
		local original = mod[key]
		label = "missing " .. label
		mod[key] = nil
		start()
		mod[key] = original
		local started = complete()
		advance(500)
		check(not started and #calls == 0 and callbacks == 0 and logged(recorded, label) > 0,
			tag .. ": missing " .. label .. " blocks before side effects")
		local before_status = #LOG
		C.print_status()
		check(logged(before_status, label) > 0, tag .. ": status names " .. label)
		start()
		complete()
		advance(500)
		before_status = #LOG
		C.print_status()
		check(logged(before_status, label) == 0 and #calls == 1 and callbacks == 1, tag .. ": recovered")
		return cleanup()
	end
	if mixed then
		hud.cfg.fddar_container_search = false
		local function animated() run(42, { is_stalker = true }) complete() end
		local function ordinary()
			if direct then
				hud.zz_autoloot_dotmarks.override_id = 43
				SendScriptCallback("on_key_press", 14)
			else run(43, { is_container = true }) end
		end
		if stop == "reentrant" then
			local unload = looter.handle_unload
			looter.handle_unload = function(obj)
				unload(obj)
				if obj == box then ordinary() end
			end
			animated()
			advance(270)
			looter.handle_unload = unload
		elseif stop:match("^reverse") then
			animated()
			advance(240)
			ordinary()
			advance(40)
		else
			animated()
			advance(280)
			ordinary()
			advance(25)
		end
		check(stages == 1 and second_stages == 1 and processing[42] and processing[43] and timers() == 1,
			tag .. ": two busy searches share one active timer, got " .. timers())
		local cancelled = stop:match("cancel$") or stop == "reentrant"
		if cancelled then SendScriptCallback("game_object_on_net_destroy", box) end
		advance(600)
		local n = cancelled and 0 or 1
		local first, other = lifo[42] or "", lifo[43] or ""
		local expected = cancelled and other or stop:match("^reverse") and other .. "," .. first or first .. "," .. other
		check(table.concat(order, ",") == expected, tag .. ": separate LIFO queues " .. table.concat(order, ","))
		check(#calls == n and callbacks == n and second == 1 and second_callbacks == 1
			and detached == 2 * (1 + n), tag .. ": moves " .. #calls .. "/" .. second .. " callbacks " ..
			callbacks .. "/" .. second_callbacks .. " nested " .. detached)
		check(not processing[42] and not processing[43] and timers() == 0, tag .. ": no orphan timer or busy flag")
		if not processing[42] and not processing[43] then
			ordinary()
			animated()
			advance(700)
		end
		check(#calls == n + 1 and second == 2 and callbacks == #calls and second_callbacks == second
			and not processing[42] and not processing[43], tag .. ": both can be searched again")
		if direct then UnregisterScriptCallback("on_key_press", looter.auto_looter) end
		return cleanup()
	end
	if stop == "replace_stage" then
		start()
		complete()
		advance(255)
		local old = box
		box = { id = old.id, section = old.section, transfer_item = old.transfer_item }
		hud.cfg.fddar_container_search = false
		looter.news_manager, looter.game = { send_tip = noop }, { translate_string = noop }
		start()
		SendScriptCallback("game_object_on_net_destroy", old)
		advance(450)
		check(stages == 2 and #calls == 1 and callbacks == 1 and not processing[42] and timers() == 0,
			tag .. ": stale busy operation cannot reject a fresh ordinary search")
		return cleanup()
	end
	if plain then hud.cfg.fddar_container_search = false end
	start()
	if stop == "replace_active" or stop == "replace_waiting" then
		local queued = stop == "replace_waiting"
		if queued then run(43, { is_container = true }) end
		local old = queued and pack or box
		local fresh = { id = old.id, section = old.section, transfer_item = old.transfer_item }
		if queued then pack = fresh else box = fresh end
		run(fresh:id(), { is_container = true })
		run(fresh:id(), { is_container = true })
		SendScriptCallback("game_object_on_net_destroy", old)
		complete()
		advance(450)
		complete()
		advance(450)
		check(#calls == 1 and callbacks == 1 and second == (queued and 1 or 0) and second_callbacks == second
			and not lam2.is_running() and timers() == 0, tag .. ": only the replacement owns the new command")
		return cleanup()
	end
	if stop:match("^collect_") then
		if stop == "collect_fifo" then run(43, { is_container = true }) end
		complete()
		if stop == "collect_stage" then advance(255) elseif stop == "collect_wait" then advance(420) end
		local weak = setmetatable({ stop == "collect_fifo" and pack or box }, { __mode = "v" })
		if stop == "collect_fifo" then pack = nil else box = nil end
		collectgarbage("collect")
		collectgarbage("collect")
		check(not weak[1], tag .. ": no strong game_object retained")
		return cleanup()
	end
	if interrupt or fault then
		complete()
		advance(600)
		if interrupt then
			check(#calls == 1 and calls[1] == (auto and next(looter.collect_items(box)) or 41) and callbacks == 1 and not processing[42] and timers() == 0,
				tag .. ": first item only, got " .. #calls .. " moves and " .. callbacks .. " callbacks")
		else
			local prior = stop == "fault_delete" and 1 or 0
			check(not fault and #calls == prior and not processing[42] and timers() == 0, tag .. ": exception releases job")
			if not processing[42] then start() complete() advance(600) end
			check(#calls == prior + 1 and callbacks == #calls and not processing[42] and timers() == 0,
				tag .. ": retry completes through nested queue")
		end
		return cleanup()
	end
	local idle
	if not plain then
		local _, last, actions = lam2.get_all_actions()
		idle = assert(actions[last])
		check(idle.obj_id == 42, tag .. ": idle receives a numeric target")
		lam2.set_current_action(lam2.pop_next_action())
		lam2.set_current_action(lam2.pop_next_action())
		check(disabled and not liz_fdda_input_manager.is_input_disabled and idle.target == box
			and (not not hud.anim_playing) == (not split), tag .. ": FDDA locks walking independently of movement keys")
		advance(240)
		check(#calls == 0 and callbacks == 0, tag .. ": nothing immediate")
		if split then
			advance(20)
			check(lam2.is_running() and disabled and #calls == 0 and callbacks == 0 and stages == 0,
				tag .. ": no transfer or Auto Looter stage at 260 ms")
		end
	end
	if settle or nested or stop == "unbound" or stop == "unload_death" then
		if not plain then lam2.set_current_action(lam2.get_template_action_stop_lam2()) end
		if stop == "unbound" then
			looter.handle_strip = nil
			advance(15)
			local label = "missing z_auto_looter.handle_strip"
			check(stages == 0 and logged(recorded, label) > 0, tag .. ": refuse before unload and name missing point")
			local before_status = #LOG
			C.print_status()
			check(logged(before_status, label) > 0, tag .. ": missing point in coop_status")
			looter.handle_strip = handle_strip
			start()
			lam2.set_current_action(lam2.pop_next_action())
			lam2.set_current_action(lam2.pop_next_action())
			lam2.set_current_action(lam2.get_template_action_stop_lam2())
			advance(450)
			before_status = #LOG
			C.print_status()
			check(logged(before_status, label) == 0 and stages == 1 and #calls == 1 and callbacks == 1,
				tag .. ": recovery clears stale status and restores search")
		else
			local between = stop:match("send$")
			local partial = stop == "nested_partial"
			local done = (partial or stop == "nested_during") and 1 or 0
			advance((done == 1 and 85 or nested and 45 or between and 1200 or 150) + (plain and not between and 240 or 0))
			local prior = (nested or stop == "unload_death") and 0 or between and 2 or 1
			check(stages == 1 and #calls == prior and callbacks == prior and deletes == 0 and detached == done,
				tag .. ": interrupted at the requested stage")
			item = 88
			if stop:find("replace") then
				box = { id = box.id, section = box.section, transfer_item = box.transfer_item }
				start()
				complete()
				advance(1900)
				check(#calls == prior + 2 and callbacks == #calls and deletes == 1 and timers() == 0,
					tag .. ": replacement gets its own wait, moves " .. #calls .. " deletes " .. deletes)
				return cleanup()
			end
			if stop:find("disconnect") then
				local active = coop.is_active
				coop.is_active = function() return false end
				SendScriptCallback("actor_on_update", nil, 1)
				coop.is_active = active
			elseif stop:find("wrapper") then
				instances[box] = nil -- destroy invalidates generation before the Lua callback
				SendScriptCallback("game_object_on_net_destroy", { id = box.id })
			elseif partial or (stop:find("death") and stop ~= "unload_death") then SendScriptCallback("actor_on_before_death")
			elseif stop:find("leave") then SendScriptCallback("coop_on_world_leaving", 2)
			elseif stop:find("reuse") then
				SendScriptCallback("game_object_on_net_destroy", box)
				box = { id = box.id, section = box.section, transfer_item = box.transfer_item }
			end
			local live = stop:find("live")
			local function has_wait()
				local state = {}
				events.ProcessEventQueueState(state, true)
				return (state.event_queue.coop_mods_al or {}).__size or 0
			end
			if settle then check(has_wait() == (live and 1 or 0), tag .. ": client timer ownership") end
			if nested and not live then check(timers() == 0, tag .. ": nested timer removed immediately") end
			advance(1800)
			local count = live and (nested and 1 or 2) or prior
			check(#calls == count and callbacks == count and deletes == (live and settle and 1 or 0)
				and detached == (live and nested and 2 or done), tag .. ": transfers " .. #calls .. " callbacks " ..
				callbacks .. " deletes " .. deletes .. " nested " .. detached)
			if not live then
				start()
				complete()
				advance(1800)
				check(#calls == count + (settle and 2 or 1) and callbacks == #calls and
					deletes == (settle and 1 or 0) and detached == (nested and done + 2 or 0), tag .. ": retry on same ID")
			end
		end
		SendScriptCallback("coop_on_world_leaving", 2)
		CreateTimeEvent, ResetTimeEvent, C.to_host = save_create, save_reset, send
		hud.get_game_object, RemoveTimeEvent, level.object_by_id = lookup, old_remove, find
		return
	end
	if stop:match("^overflow") or stop == "missing" or stop:match("^deadline") then
		local targets, order = {}, {}
		local status = C.upvalue(C.status_line, "status_lines").dotmarks
		local get = hud.get_game_object
		hud.get_game_object = function(id) return targets[id] or get(id) end
		level.object_by_id = hud.get_game_object
		lam2.set_current_action(lam2.get_template_action_stop_lam2())
		local deadline = tonumber(stop:match("^deadline(%d+)"))
		local last_id = stop == "overflow" and 53 or stop == "overflow_one" and 52 or 45
		for id = 44, last_id do
			targets[id] = { id = function() return id end,
				transfer_item = function() order[#order + 1] = id end }
			run(id, { is_container = true })
			if id == 52 then
				check(status():find("overflow 1", 1, true) and logged(recorded, "search queue: overflow") == 1,
					tag .. ": first eviction logged")
			end
		end
		local first = stop == "overflow" and 46 or deadline and 44 or 45
		if stop == "missing" then targets[44] = nil
		elseif deadline then
			NOW = NOW + deadline
			events.ProcessEventQueue()
			advance(0)
			local expired = deadline >= 5000
			check(lam2.is_running() ~= expired and logged(recorded, "search queue: expired") == (expired and 1 or 0)
				and (expired and status():find("expired 2", 1, true) or not expired and not status():find("expired", 1, true)),
				tag .. ": exact deadline and first expiry log")
			if expired then first = 46 end
		elseif stop == "overflow" then check(status():find("overflow 2", 1, true) and logged(recorded, "search queue: overflow") == 1,
			tag .. ": count both evictions but log only once") end
		if not deadline then advance(20) end
		for id = first, last_id do
			if not lam2.is_running() then break end
			lam2.set_current_action(lam2.pop_next_action())
			lam2.set_current_action(lam2.pop_next_action())
			check(lam2.get_current_action().target == targets[id], tag .. ": FIFO target " .. id)
			lam2.set_current_action(lam2.get_template_action_stop_lam2())
			advance(260)
		end
		local expected = deadline and (deadline < 5000 and 1 or 0) or last_id - first + 1
		if deadline == 4999 then
			check(status():find("expired 1", 1, true) and logged(recorded, "search queue: expired") == 1,
				tag .. ": only the remaining entry expires during the next animation")
		end
		check(#calls == 1 and #order == expected and (expected == 0 or order[1] == first and order[#order] == first + expected - 1),
			tag .. ": surviving tail runs once in order")
		SendScriptCallback("coop_on_world_leaving", 2)
		check(not status():find("overflow", 1, true) and not status():find("expired", 1, true), tag .. ": session clears counters")
		hud.get_game_object, RemoveTimeEvent, level.object_by_id = lookup, old_remove, find
		return
	end
	if at then
		tag = tag .. " next=" .. tostring(next_auto) .. " at=" .. at
		local next_run = next_auto and hud.trigger_autoloot or hud.take_all_from_box
		local same = stop == "same_abort"
		local function request() next_run(same and 42 or 43, { is_container = true }) end
		lam2.set_current_action(lam2.get_template_action_stop_lam2())
		if at == 400 then NOW = NOW + 160 else advance(at - 240) end
		if at < 250 or at == 400 then
			start() -- repeated first intent while its timer is still outstanding
			check(#calls == 0 and stages == 0, tag .. ": no effect before timer processing")
		end
		request()
		request()
		if stop == "cancel_pair" then SendScriptCallback("coop_on_world_leaving", 2)
		elseif stop == "destroy_first" then SendScriptCallback("game_object_on_net_destroy", box)
		elseif stop == "reuse_pair" then SendScriptCallback("game_object_on_net_destroy", pack)
		elseif stop == "replace_pair" then pack = { id = pack.id, transfer_item = pack.transfer_item }
		elseif stop == "expire_pair" then NOW = NOW + 30000 end
		advance(20)
		local live = stop == "pair" or stop == "destroy_first"
		local cancel_second = stop == "destroy_second" or stop == "abort_second" or stop == "same_abort"
		local started = lam2.is_running()
		check(started == (live or cancel_second) and second == 0 and second_stages == 0, tag .. ": second animation before transfer")
		if started then
			lam2.set_current_action(lam2.pop_next_action())
			lam2.set_current_action(lam2.pop_next_action())
			check(lam2.get_current_action().target == (same and box or pack), tag .. ": second idle resolves its own object")
			if stop == "destroy_second" then SendScriptCallback("game_object_on_net_destroy", pack) end
			if stop == "abort_second" or stop == "same_abort" then lam2.abort()
			elseif lam2.is_running() then lam2.set_current_action(lam2.get_template_action_stop_lam2()) end
		end
		advance(220)
		check(second == 0 and second_stages == 0, tag .. ": second deadline independent")
		advance(400)
		local first_count = (stop == "cancel_pair" or stop == "destroy_first") and 0 or 1
		check(#calls == first_count and callbacks == first_count and stages == (auto and first_count or 0)
			and second == (live and 1 or 0) and second_callbacks == second and second_stages == (next_auto and second or 0)
			and not hud.cfg.block_loot_window and not disabled, tag .. ": counts " .. #calls .. "/" .. second)
		SendScriptCallback("coop_on_world_leaving", 2)
		hud.get_game_object, RemoveTimeEvent, level.object_by_id = lookup, old_remove, find
		return
	end
	local late = stop == "chain_leave" or stop == "chain_death" or stop == "chain_destroy"
	if stop == "walk_abort" then walk(false) lam2.abort()
	elseif stop == "walk_complete" then
		walk(false)
		assert(idle:execute(1) == lam2.states.success)
		lam2.pop_next_action()
		lam2.set_current_action(lam2.get_template_action_stop_lam2())
	elseif stop == "complete" or stop == "second" or stop == "slow_complete" or stop == "unsubscribe" or late then
		if stop == "unsubscribe" then settings(false) end
		lam2.set_current_action(lam2.get_template_action_stop_lam2())
		if late then
			advance(stop == "chain_destroy" and 40 or 15)
			check(stages == 1 and #calls == 0, tag .. ": Auto Looter started before interruption")
			item = 88
			if stop == "chain_destroy" then SendScriptCallback("game_object_on_net_destroy", box)
			else SendScriptCallback(stop == "chain_leave" and "coop_on_world_leaving" or "actor_on_before_death") end
		end
		if stop == "second" then hud.pick_up_backpack(43) end
	elseif stop == "reuse" or stop == "reuse_unsubscribed" then
		if stop == "reuse_unsubscribed" then settings(false) end
		SendScriptCallback("game_object_on_net_destroy", box)
		item = 88
		box = { id = box.id, transfer_item = box.transfer_item }
		if lam2.is_running() then lam2.set_current_action(lam2.get_template_action_stop_lam2()) end
	else
		item = 88
		if stop == "abort_end" then
			lam2.set_current_action({ tag = "body_search" })
			lam2.abort()
		elseif stop == "restart" then
			lam2.abort()
			start()
			lam2.set_current_action(lam2.pop_next_action())
			lam2.set_current_action(lam2.pop_next_action())
			lam2.set_current_action(lam2.get_template_action_stop_lam2())
		elseif stop == "death" then SendScriptCallback("actor_on_before_death")
		elseif stop == "destroy" then SendScriptCallback("game_object_on_net_destroy", db.actor)
		elseif stop == "leave" or stop == "late_abort" then SendScriptCallback("coop_on_world_leaving", 2)
		else
			local active = coop.is_active
			coop.is_active = function() return false end
			SendScriptCallback("actor_on_update", nil, 1)
			coop.is_active = active
			SendScriptCallback("actor_on_update", nil, 1)
		end
	end
	check(not lam2.is_running() and not disabled and not liz_fdda_input_manager.is_input_disabled
		and not hud.anim_playing, tag .. ": real queue exit releases input")
	advance(9)
	if not split then check(#calls == 0, tag .. ": before the deadline") end
	advance(151)
	if stop == "restart" then
		check(#calls == 0 and callbacks == 0, tag .. ": cancelled deadline cannot run the next search")
		advance(250)
	end
	if stop == "second" then check(second == 1 and packed == 1, tag .. ": transfer and pack a second container") end
	if stop == "unsubscribe" then
		advance(3500)
		settings(true)
		start()
		check(lam2.is_running(), tag .. ": next animated search accepted after changing settings")
		if lam2.is_running() then lam2.abort() end
	end
	local expected = (stop == "complete" or stop == "restart" or stop == "second" or stop == "slow_complete"
		or stop == "walk_complete" or stop == "unsubscribe") and 1 or 0
	check(stages == (late and 1 or auto and expected or 0), tag .. ": no orphan Auto Looter stage")
	check(#calls == expected and (expected == 0 or calls[1] == item) and callbacks == expected
		and not hud.cfg.block_loot_window, tag .. ": timer runs once on completion only")
	if late then
		check(not processing[42], tag .. ": interrupted job releases guard")
		if not processing[42] then
			start()
			lam2.set_current_action(lam2.pop_next_action())
			lam2.set_current_action(lam2.pop_next_action())
			lam2.set_current_action(lam2.get_template_action_stop_lam2())
			advance(400)
			check(#calls == 1 and calls[1] == 88 and callbacks == 1 and not processing[42], tag .. ": fresh search succeeds")
		end
	end
	-- Isolate cases even when the previous search failed to release its state.
	SendScriptCallback("coop_on_world_leaving", 2)
	hud.on_item_use_anim_stop()
	hud.get_game_object, RemoveTimeEvent, level.object_by_id = lookup, old_remove, find
end
local taken, busy, target = 0, false, nil
local items_in_pickup = {}
liz_fdda_redone_item_pickup = { get_template_action_pickup = function() return items_in_pickup end,
actor_on_item_before_pickup = function(obj, args)
	args.ret_value = false
	if not busy then taken, target = taken + 1, obj end
end }
local intercept = setmetatable({}, { __index = _G })
z_fdda_pickup_intercept_dotmarks = intercept
local patch_path = build_script("gamma", "z_fdda_pickup_intercept_dotmarks")
setfenv(assert(loadfile(patch_path)), intercept)()
local pickup = liz_fdda_redone_item_pickup.actor_on_item_before_pickup
local writes = {}
local function observe(_, key, value)
	if key == "ret_value" then writes[#writes + 1] = tostring(value) end
end
local function decisions(item)
	writes = {}
	pickup(item, setmetatable({}, { __index = { ret_value = true }, __newindex = observe }))
	return table.concat(writes, ",")
end
local _, obj = spawn("meat", vec3(0, 0, 0))
check(decisions(obj) == "false", set .. ": GAMMA writes one provisional veto without a target")
hud.cfg.held_key = hud.use_dik
check(decisions(obj) == "false,false", set .. ": a held key writes the second veto")
hud.cfg.held_key = nil
local flags = { ret_value = true }
pickup(obj, flags)
check(not flags.ret_value and taken == 0, set .. ": original pair cancels before FDDA even without our adapter")
AddScriptCallback("actor_on_item_before_pickup")
RegisterScriptCallback("actor_on_item_before_pickup", pickup)
load_script("coop_mods_fdda").on_game_start()
SendScriptCallback("actor_on_update")
pickup = liz_fdda_redone_item_pickup.actor_on_item_before_pickup
local inventory = {}
dotmarks_main.init_inventory_box = function() return inventory end
hud.get_inventory_table = function() return { obj }, 1 end
local before = {}
for k, v in pairs(hud) do before[k] = v end

local ticks = axr_main.count("actor_on_update")
load_script("coop_mods_autolooter")
load_script("coop_mods_dotmarks").on_game_start()
local active = set ~= "none"
local roles = { hostplay = { "cooph", "coopc" }, srv_map = { "srvc" }, none = { "none" } }
for _, role in ipairs(roles[set] or {}) do
	if active then
		ROLE_INSTALL[role](coop_mode)
		coop_mods_autolooter.on_game_start()
		check(C.upvalue(C.status_line, "status_lines").autolooter_search ~= nil,
			role .. ": status registered before the first search")
	end
	hud.target, taken = nil, 0
	local function attempt() pickup(obj, { ret_value = true }) end
	if active then
		z_fdda_pickup_intercept_dotmarks = nil
		attempt()
		check(taken == 0, role .. ": without the bridge the original veto stands")
		z_fdda_pickup_intercept_dotmarks = intercept
		attempt()
		check(taken == 1, role .. ": pickup sees the restored bridge on the next attempt")
		taken = 0
		local handler = hud.item_pickup_intercept
		local previous, same
		hud.item_pickup_intercept = function(item, args)
			if previous then same = previous == args end
			previous = args
			return handler(item, args)
		end
		attempt()
		attempt()
		check(same and taken == 2, set .. ": the bridge reuses its observer across independent flags")
		hud.item_pickup_intercept, taken = handler, 0
		local original = coop.is_active
		local reads = 0
		coop.is_active = function() reads = reads + 1 return original() end
		SendScriptCallback("actor_on_update", nil, 1)
		reads = 0
		for i = 1, 100 do SendScriptCallback("actor_on_update", nil, 1) end
		coop.is_active = original
		local budget = { cooph = 500, coopc = 700, srvc = 1000 }
		check(reads <= budget[role], role .. ": HOT-3 empty updates " .. reads)
		-- Same redirected pickup and live facade, with and without the provisional-veto observer.
		local function allocation(patched)
			intercept.patched, taken = patched, 0
			for i = 1, 100 do attempt() end
			collectgarbage("collect")
			collectgarbage("stop")
			local kb = collectgarbage("count")
			for i = 1, 1000 do attempt() end
			local bytes = (collectgarbage("count") - kb) * 1024 / 1000
			collectgarbage("restart")
			assert(taken == 1100)
			return bytes
		end
		hud.target = obj:id()
		if jit then jit.off() end
		local plain = allocation(false)
		local observed = allocation(true)
		if jit then jit.on() end
		check(observed <= plain + 4, role .. ": HOT-4 bytes per pickup " .. plain .. " -> " .. observed)
		hud.target, taken = nil, 0
	end
	attempt()
	check(taken == (active and 1 or 0), set .. ": no marker uses the original object once in a session")
	taken = 0
	hud.cfg.held_key = hud.use_dik
	attempt()
	hud.cfg.held_key, hud.long = nil, true
	attempt()
	hud.long, busy = false, true
	attempt()
	check(taken == 0, set .. ": held key, long press and busy animation still veto pickup")
	busy, hud.cfg.killswitch_all = false, true
	attempt()
	check(taken == (active and 1 or 0) and hud.cfg.killswitch_all, set .. ": dependency switch stays set")
	taken, hud.cfg.held_key = 0, hud.use_dik
	attempt()
	hud.cfg.held_key, hud.long = nil, true
	attempt()
	check(taken == 0, set .. ": killswitch never converts holding into pickup")
	hud.cfg.killswitch_all, hud.long, taken = false, false, 0
	local _, other = spawn("hide", vec3(0, 0, 0))
	hud.target = other:id()
	attempt()
	check(taken == 1 and target == other, set .. ": an explicit redirected target wins")
	if active then
		for _, auto in ipairs({ false, true }) do
			local calls, callbacks, immediate = take_all(auto, false)
			check(calls == 1 and immediate == 1 and callbacks == (auto and 0 or 1), set .. ": unanimated action")
		end
		for _, auto in ipairs({ false, true }) do
			for _, next_auto in ipairs({ false, true }) do
				for _, at in ipairs({ 240, 249, 250, 251, 400 }) do search(role, auto, "pair", next_auto, at) end
				for _, stop in ipairs({ "destroy_first", "abort_second", "destroy_second" }) do
					search(role, auto, stop, next_auto, 240)
				end
			end
			for _, stop in ipairs({ "cancel_pair", "reuse_pair", "replace_pair", "expire_pair" }) do
				search(role, auto, stop, true, 240)
			end
			for _, stop in ipairs({ "complete", "death", "leave", "destroy", "disconnect", "abort_end", "restart", "walk_abort",
				"second", "reuse", "reuse_unsubscribed", "late_abort", "slow_complete", "walk_complete", "unsubscribe" }) do search(role, auto, stop) end
		end
		for _, scenario in ipairs({ "replace_move", "replace_unload", "repeat", "delete_nested", "strip_live", "strip_death",
			"strip_destroy", "remote_local", "remote_probe", "lookup_interrupt", "restore_delete", "denied",
			"swap_failure", "register_failure", "cadence", "cost" }) do
			search(role, true, scenario)
		end
		for _, scenario in ipairs({ "take_live", "take_destroy", "take_death", "idle_gc", "anim_child" }) do
			search(role, false, scenario)
		end
		search(role, true, "anim_child")
		for _, auto in ipairs({ false, true }) do search(role, auto, "anim_cancel_child") end
		if role ~= "cooph" then
			search(role, true, "stable")
			search(role, true, "repeat_anim")
		end
		for _, scenario in ipairs({ "mixed_live", "mixed_cancel", "reverse_live", "reverse_cancel", "direct_live", "direct_cancel", "reentrant",
			"missing_actor", "late_point", "fault_unload", "fault_nested", "fault_delete", "collect_stage", "replace_stage" }) do search(role, true, scenario) end
		for _, auto in ipairs({ false, true }) do
			for _, scenario in ipairs({ "interrupt_death", "interrupt_leave", "interrupt_destroy", "replace_active",
				"replace_waiting", "missing_point", "collect_active", "collect_fifo" }) do search(role, auto, scenario) end
		end
		if role ~= "cooph" then
			search(role, true, "collect_wait")
			search(role, true, "plain_live")
			search(role, true, "plain_quiet")
			search(role, true, "plain_retry")
			for _, suffix in ipairs({ "", "_send" }) do
				for _, reason in ipairs({ "death", "leave", "reuse", "replace", "disconnect", "wrapper" }) do
					search(role, true, "plain_" .. reason .. suffix)
				end
				search(role, true, "settle_replace" .. suffix)
			end
		end
		search(role, false, "overflow_one")
		search(role, true, "chain_leave")
		search(role, true, "chain_death")
		search(role, true, "chain_destroy")
		search(role, true, "same_abort", false, 240)
		search(role, true, "nested_disconnect")
		search(role, true, "nested_wrapper")
		search(role, true, "nested_partial")
		search(role, true, "nested_during")
		search(role, true, "unload_death")
		for _, stop in ipairs({ "live", "death", "leave", "reuse" }) do
			search(role, true, "nested_" .. stop)
			if role ~= "cooph" then
				search(role, true, "settle_" .. stop)
				if stop ~= "live" then search(role, true, "settle_" .. stop .. "_send") end
			end
		end
		search(role, true, "unbound")
		for _ = 1, 2 do
			search(role, false, "overflow")
			for _, ms in ipairs({ 4999, 5000, 5001 }) do search(role, false, "deadline" .. ms) end
		end
		search(role, false, "missing")
		local mark = { id = 42, can_display = true }
		hud.marker_loop_container_updates(mark, obj)
		mark.has_items, mark.refresh_container_now = false, true
		hud.marker_loop_container_updates(mark, obj)
		check(mark.has_items and mark.num_items == 1, set .. ": refusal restores the contents inside the cache interval")
	end
end
modes.install(coop_mode, set)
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
