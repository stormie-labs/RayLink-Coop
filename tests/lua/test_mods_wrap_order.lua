-- The build-wide install order of the adapters (P34-02). Run: tools\test_lua.cmd mods_wrap_order
-- A G.A.M.M.A. player must not notice that the adapters were split per mod and moved to the build's set: for each of the
-- five processes of the two modes (W5_ROLES: cooph, coopc, srvw, srvm, srvc) the w5 world of the build run is built as
-- tests\lua\test_w5.lua builds it (the same build input, the same options), and its WRAP / STATUS lines are compared with
-- the record taken before the split, tests\lua\fixtures\p34_wraps_before_<role>.txt:
--   - per target slot (the WRAP key) the same wraps in the same order of phases; a phase's wraps are a set (SET);
--   - the same labels coop_status prints as wrapped, and the same other lines of the core (a moved label keeps its text).
-- The approved differences, each named where it is applied:
--   1. the legs of smr_loot.try_spawn merged: the client's window and notice context labels are gone;
--   2. Mags Redux and Experience Framework (not in the build) are gone;
--   3. the first-party wraps of coop_mods_pdata.apply_loaded are post-load handlers (coop_mods_pdata.on_loaded), called in
--      the file-name order of the adapters that register them;
--   4. the phantom steps (psy, contact, squad, fix) install from the on_game_start of their adapters instead of
--      coop_npc_compat's, and compat's applied list loses their native:phantom_* entries;
--   5. a step that moved to another adapter is wrapped in that adapter's phase with the same label; on its slot it keeps
--      its place among the other steps. A step whose old file this world never loads is new in the trace: the table
--      OUTSIDE names it with that file;
--   7. the build declares four stock joints replaced and reports why the stock attachment stays off;
--   8. an adapter of a mod the build ships disabled (its script is absent) reports itself inactive: nothing is wrapped,
--      so the player sees no difference (INACTIVE_OPTIONAL).
--   9. the stock upgrade dialog must check admission before its first side effect in every role.
--  10. the inventory shows a pending amount list on Update and cancels it on Close.
-- Anything else fails. A plain install's run checks that its five processes load no file of a build's set and wrap
-- through none.
dofile("tests/lua/support/w5/harness_w5.lua")
dofile("tests/lua/support/script_sets.lua")
local stock_replaced = dofile("tests/lua/support/stock_replaced.lua")
local VARIANT = script_variant()
local ROLES = { "cooph", "coopc", "srvw", "srvm", "srvc" }

-- 1. the ZCP adapter attaches the window and notice context legs together.
local MERGED_LABELS = {
	["smr_loot.try_spawn (a client's window)"] = true,
	["smr_loot.try_spawn (notice context)"] = true,
}
-- 2. the scripts of Mags Redux and the head of Experience Framework's
local GONE_MODULES = { magazines = true, magazine_binder = true, mags_patches = true }
local GONE_PREFIX = "experience_"
-- 3. the labels the apply_loaded wraps had; the PDA's own pair became coop_mods_pdata's no-pass stage
local LOADED_PAIR = { ["pda.apply_loaded"] = true, ["pda.on_before_load_state"] = true }
local LOADED_WRAP = { key = "alife_storage_manager.on_before_load_state", by = "coop_mods_pdata_pda" }
-- 4. the phantom adapters and the file they came from
local PHANTOM_FROM = "coop_npc_compat"
local PHANTOM_TO = { coop_mods_gamma_psy_rework = true, coop_mods_xcv_phantoms = true, coop_mods_xcv_phantoms_fix = true }
-- 5. moved steps whose old file is not one of this world's scripts: label -> { the old file, the adapter now }
local OUTSIDE = {
	["compui.squad_near"] = { "coop_npc_companions_ui", "coop_mods_voiced_actor_refined" },
	["compui.squad_can_hear"] = { "coop_npc_companions_ui", "coop_mods_voiced_actor_refined" },
	["compui.squad_out"] = { "coop_npc_companions_ui", "coop_mods_voiced_actor_refined" },
	["g93.death_manager.validate_drop"] = { "coop_credit_loot", "coop_mods_gamma_helmet_repair_kits" },
	["npcrel.sin_shooter"] = { "coop_npc_relations", "coop_mods_gamma_sin_mutants" },
	["npcrel.sin_behaviour"] = { "coop_npc_relations", "coop_mods_gamma_sin_mutants" },
	["nta_utils.spawn_pulse light"] = { "coop_world_fx_mods", "coop_mods_tasks_qol" },
	["compui.unload_ammo"] = { "coop_npc_companions_ui", "coop_mods_gamma_economy" },
}

local SEARCH = "ui_hud_dotmarks.try_init_search_anim"
local WRAP_LABEL_DELTAS = {
	["ui_hud_dotmarks.trigger_autoloot"] = 1, -- diagnose missing Auto Looter before the HUD returns early
	["z_auto_looter.auto_looter"] = 1, -- direct and animated requests share the same scheduler
	[SEARCH] = 1, -- one continuation shared by take-all and Auto Looter
	["economy.upgrade"] = 1,
	-- The two existing setter guards now register through coop_mods_core.wrap.
	["settings: set_game_factor"] = 1,
	["settings: set_eco_factor"] = 1,
	-- The settings overlay registers its three methods through coop_mods_core.wrap.
	["settings: r_value"] = 1,
	["settings: w_value"] = 1,
	["settings: save"] = 1,
	-- The HEAD trace already includes the four Immersive Skinning labels from the common FX service.
	["Immersive Skinning authority chooses bones"] = 0, -- an attachment that moved from direct assignment or another file to coop_mods_core.wrap reports its label (MOD-8)
	["Immersive Skinning before corpse close"] = 0, -- an attachment that moved from direct assignment or another file to coop_mods_core.wrap reports its label (MOD-8)
	["Immersive Skinning install loot hook"] = 0, -- an attachment that moved from direct assignment or another file to coop_mods_core.wrap reports its label (MOD-8)
	["Immersive Skinning loot counts"] = 0, -- an attachment that moved from direct assignment or another file to coop_mods_core.wrap reports its label (MOD-8)
	["companions.escorteval"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["companions.onEvalEnemy"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["bind_artifact_harvester.artifact_harvester_wrapper.__init.ensure_defaults"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["bind_artifact_harvester.artifact_harvester_wrapper.__init.sync_display_for_active"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["bind_artifact_harvester.artifact_harvester_wrapper.refresh_sound_state.is_production_running"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["smr_loot.npc_on_death_callback"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["companions.fft_bring"] = 1, -- an attachment that moved from direct assignment or another file to coop_mods_core.wrap reports its label (MOD-8)
	["smr_loot PDA message (opener)"] = 1, -- an attachment that moved from direct assignment or another file to coop_mods_core.wrap reports its label (MOD-8)
	["smr_loot box use (local opener)"] = 1, -- an attachment that moved from direct assignment or another file to coop_mods_core.wrap reports its label (MOD-8)
	["stealth_overhaul.banks"] = 2, -- an attachment that moved from direct assignment or another file to coop_mods_core.wrap reports its label (MOD-8)
	["drx_da_main.register_callback"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["drx_da_main.anomalies_hit_functions.zone_mine_flash"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["tasks_skyfall.set_player_enemy"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["xcv_phantoms.contact"] = 2, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["xcv_phantoms.squad"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["gamma_psy_rework.get_ppe_intensity"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["misc.damage_balancer"] = 1, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["item_state.clone_finish"] = 1, -- the item-state adapter forgets an id a clone commit or rollback discarded, once the clone ends
	["z_3dss_silencer_condition.get_parts_wear_multiplier"] = 1, -- the player's own debug flag no_part_wear (3DSS adapter)
	["arti_jamming.persist_current_weapon"] = 1, -- the player's own debug flag no_part_wear (Unjam Reload adapter)
}

-- 8. The status text of an adapter whose optional mod is absent from the build (coop_mods_core INACTIVE).
local INACTIVE_OPTIONAL = " optional in this build: script absent, adapter inactive ("

-- 7. The stock joint stays off where the build supplies its own script. A duplicate line is still a mismatch.
local REPLACED_STOCK_JOINTS = {
	["stock dialogs replaced in this build: joint not attached (dialogs.actor_true_isg (stock)/actor_true_isg)"] = true, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["stock dialogs_lostzone replaced in this build: joint not attached (xr_effects.lttz_set_squad_enemy_to_actor (stock)/lttz_set_squad_enemy_to_actor)"] = true, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["stock dialogs_lostzone replaced in this build: joint not attached (dialogs_lostzone.actor_on_first_update (stock)/actor_on_first_update)"] = true, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
	["stock item_device replaced in this build: joint not attached (item_device.device_binder.update (stock)/update)"] = true, -- an attachment that moved from direct assignment to coop_mods_core.wrap reports its label (MOD-8)
}

local function head(name)
	return (name:match("^([%w_]+)") or name)
end

local function gone_module(name)
	local m = head(name)
	return GONE_MODULES[m] == true or m:sub(1, #GONE_PREFIX) == GONE_PREFIX
end

-- the record of one role: WRAP lines in their order, the wrapped labels and the other core lines (multisets)
local function parse(lines, role)
	local t = { wraps = {}, labels = {}, other = {}, modules = {} }
	local function count(set, v) set[v] = (set[v] or 0) + 1 end
	for _, line in ipairs(lines) do
		local phase, key, by = line:match("^WRAP " .. role .. " (%S+) (%S+) (%S+) SET$")
		if phase then
			t.wraps[#t.wraps + 1] = { phase = phase, key = key, by = by, line = line }
			t.modules[by] = true
			local file = phase:match("^on_game_start:(.+)$")
			if file then t.modules[file] = true end
		else
			local label = line:match("^STATUS " .. role .. " wrapped (.+)$")
			if label then count(t.labels, label)
			else
				local text = line:match("^STATUS " .. role .. " (.+)$")
				if text then count(t.other, text) end
			end
		end
	end
	return t
end

local function read_fixture(role)
	local fh = assert(io.open("tests/lua/fixtures/p34_wraps_before_" .. role .. ".txt", "rb"))
	local lines = {}
	for line in fh:read("*a"):gmatch("[^\r\n]+") do lines[#lines + 1] = line end
	fh:close()
	return lines
end

local function build_mods(build)
	local map
	for _, b in ipairs(set_builds()) do
		if b.name == build then map = b.map end
	end
	local mods = {}
	local fh = assert(io.open(assert(map, "no provider map of " .. build), "rb"))
	for line in fh:read("*a"):gmatch("[^\r\n]+") do
		local n, how = line:match("^script%s+([%w_]+)%s*|[^|]*|%s*(%a+)%s*|")
		if n and how == "new" and not STOCK[n] then mods[n] = true end
	end
	fh:close()
	return mods
end

-- one role's world, as test_w5.lua builds it, and its trace lines
local function trace(role, opts)
	MACHINES, QUEUE, NOW = {}, {}, 100000
	local M = machine(role, nil, opts)
	stock_replaced.answer(M.env.ini_sys, VARIANT)
	load_script(M, "coop_trust")
	start_game(M)
	first_update(M)
	local n0 = #M.log
	local ok, err = pcall(rawget(M.env, "coop_main").print_status)
	check(ok, role .. ": coop_main.print_status runs: " .. tostring(err))
	local lines = {}
	for _, w in ipairs(M.wrap_log) do
		lines[#lines + 1] = string.format("WRAP %s %s %s %s SET", role, w.phase, w.key, w.by)
	end
	local core = rawget(M.env, "coop_mods_core")
	local labels = core and rawget(core, "wrapped") or {}
	for _, label in ipairs(labels) do lines[#lines + 1] = "STATUS " .. role .. " wrapped " .. label end
	local whole = "wrapped: " .. table.concat(labels, ", ")
	local prefix = "[coop-mods] [core] "
	for i = n0 + 1, #M.log do
		local text = M.log[i]:sub(1, #prefix) == prefix and M.log[i]:sub(#prefix + 1)
		if text and not text:find("^role ") and not whole:find(text, 1, true) then lines[#lines + 1] = "STATUS " .. role .. " " .. text end
	end
	return M, lines
end

-- 3. the post-load handlers of coop_mods_pdata: { label, source module } in their call order
local function loaded_handlers(M)
	local pdata = rawget(M.env, "coop_mods_pdata")
	local on_loaded = pdata and rawget(pdata, "on_loaded")
	if type(on_loaded) ~= "function" then return nil end
	for i = 1, 64 do
		local name, v = debug.getupvalue(on_loaded, i)
		if not name then break end
		if name == "loaded" and type(v) == "table" then
			local out = {}
			for _, h in ipairs(v) do
				local src = debug.getinfo(h.fn, "S").source or ""
				out[#out + 1] = { label = h.label, module = src:match("([%w_]+)%.script$") or src }
			end
			return out
		end
	end
	return nil
end

local function in_files(M, name)
	for _, n in ipairs(M.files) do
		if n == name then return true end
	end
	return false
end

-- 4. and 5. a wrap that vanished on its slot and the one that took its place: the same slot and phase kind, the phase's
-- file and the wrapping module either unchanged or an adapter the old record never names (a split or renamed step)
local function phase_kind(phase) return phase:match("^(on_game_start):") or phase end
local function phase_file(phase) return phase:match("^on_game_start:(.+)$") end
-- The build adapters call the stock providers' common bodies at their named startup points.
local STOCK_SLOT_MOVES = {
	["dialogs.actor_true_isg"] = { "actor_on_first_update", "coop_mods_nta",
		"on_game_start:coop_mods_stop_selling_documents" },
	["item_device.device_binder:update"] = { "on_game_start:coop_mods_xchg_fdda", "coop_mods_xchg_fdda",
		"on_game_start:coop_mods_fdda" },
}
local SLOT_OWNER_MOVES = {
	{ slot = "ui_mutant_loot.UIMutantLoot:SetMutantState", from = "coop_world_fx_mods",
		to = "coop_mods_immersive_skinning" }, -- the Immersive Skinning attachments moved from the common FX service into the mod's own adapter
	{ slot = "ui_mutant_loot.UIMutantLoot:Loot", from = "coop_world_fx_mods",
		to = "coop_mods_immersive_skinning" }, -- the Immersive Skinning attachments moved from the common FX service into the mod's own adapter
}
local function moved(old, new, before)
	if old.key ~= new.key then return false end
	for _, move in ipairs(SLOT_OWNER_MOVES) do
		if old.key == move.slot and old.by == move.from and old.phase == "on_game_start:" .. move.from then
			return new.by == move.to and new.phase == "on_game_start:" .. move.to
		end
	end
	local joint = STOCK_SLOT_MOVES[old.key]
	if joint and old.phase == joint[1] and old.by == joint[2] and new.phase == joint[3] and new.by == "coop_mods_fixes" then
		return true
	end
	if phase_kind(old.phase) ~= phase_kind(new.phase) then return false end
	local of, nf = phase_file(old.phase), phase_file(new.phase)
	local file_ok = of == nf or (nf ~= nil and not before.modules[nf]) or (of == PHANTOM_FROM and PHANTOM_TO[nf])
	local by_ok = old.by == new.by or not before.modules[new.by] or (old.by == PHANTOM_FROM and PHANTOM_TO[new.by])
	return file_ok and by_ok
end

local function compare(role, before, after, M)
	local function fail(what) check(false, role .. ": " .. what) end
	-- slots: every key's wraps in phase order; the vanished wraps of the deltas 2 and 3 are left out of the old record
	local slots, order = {}, {}
	local function slot(key)
		if not slots[key] then slots[key] = { old = {}, new = {} } order[#order + 1] = key end
		return slots[key]
	end
	for _, w in ipairs(before.wraps) do
		local dropped = gone_module(w.key) or gone_module(w.by)
			or (w.key == LOADED_WRAP.key and w.by == LOADED_WRAP.by)
		if not dropped then table.insert(slot(w.key).old, w) end
	end
	-- These readers must be installed before a follower's first read, even at level load.
	if role == "coopc" or role == "srvm" or role == "srvc" then
		for _, method in ipairs({ "get_game_factor", "get_eco_factor", "get_state" }) do
			local key = (method == "get_state" and "alife_storage_manager." or "game_difficulties.") .. method
			local line = "WRAP " .. role .. " load " .. key .. " coop_settings_snapshot SET"
			table.insert(slot(key).old, { phase = "load", key = key, by = "coop_settings_snapshot", line = line })
			local label = "settings: " .. method
			before.labels[label] = 1
			check(after.labels[label] == 1, role .. ": one overlay reader " .. method)
		end
	end
	-- 10. Require one installation of each inventory hook in the same phase as UpdateCharacter.
	for _, method in ipairs({ "Update", "Close" }) do
		local key = "ui_inventory.UIInventory:" .. method
		local phase = "on_game_start:coop_ui"
		local line = "WRAP " .. role .. " " .. phase .. " " .. key .. " coop_ui SET"
		table.insert(slot(key).old, { phase = phase, key = key, by = "coop_ui", line = line })
	end
	for _, w in ipairs(after.wraps) do table.insert(slot(w.key).new, w) end
	-- 9. Require exactly one guard, installed by the economy module in its own phase.
	-- Keep the historical trace intact and compare all other slots as before.
	check(after.labels["economy.upgrade"] == 1, role .. ": one upgrade guard in the shared registry")
	local guard = slot("ui_inventory.UIInventory:RMode_UpgradeYes")
	check(#guard.old == 0 and #guard.new == 1 and guard.new[1].phase == "on_game_start:coop_economy_money"
		and guard.new[1].by == "coop_economy_money", role .. ": one early guard on the stock upgrade dialog")
	local bad_slots = 0
	for _, key in ipairs(order) do
		local s = slots[key]
		local same = s == guard or #s.old == #s.new
		for i = 1, same and #s.old or 0 do
			local o, n = s.old[i], s.new[i]
			if not (o.line:gsub("^WRAP %S+ ", "") == n.line:gsub("^WRAP %S+ ", "") or moved(o, n, before)) then same = false end
		end
		if not same then
			bad_slots = bad_slots + 1
			local function list(ws)
				local out = {}
				for _, w in ipairs(ws) do out[#out + 1] = w.phase .. " by " .. w.by end
				return table.concat(out, "; ")
			end
			fail("slot " .. key .. " changed: before [" .. list(s.old) .. "], after [" .. list(s.new) .. "]")
		end
	end
	check(bad_slots == 0, role .. ": every slot keeps its wraps in the order of their phases (" .. #order .. " slots)")

	-- labels: the deltas 1, 2, 3 vanish, the steps of OUTSIDE appear; everything else is the same multiset
	local handlers = loaded_handlers(M) or {}
	local by_label = {}
	for _, h in ipairs(handlers) do by_label[h.label] = h end
	check(after.labels[SEARCH] == 1, role .. ": exactly one DotMarks search adapter")
	check(after.labels["z_auto_looter.auto_looter"] == 1 and after.labels["ui_hud_dotmarks.trigger_autoloot"] == 1,
		role .. ": both Auto Looter entrances attached once")
	local extra, missing = {}, {}
	for label, n in pairs(before.labels) do
		local now = after.labels[label] or 0
		if now < n then
			local restorer = label:match("%.pdata_restore$") ~= nil
			local why_gone = MERGED_LABELS[label] or gone_module(label) or LOADED_PAIR[label] or (restorer and by_label[label])
			if not why_gone then missing[#missing + 1] = label end
			if restorer and not by_label[label] then fail("the apply_loaded wrap " .. label .. " has no post-load handler") end
		end
	end
	for label, n in pairs(after.labels) do
		local allowed = (before.labels[label] or 0) + (WRAP_LABEL_DELTAS[label] or 0)
		if n > allowed then
			local from = OUTSIDE[label]
			if not from then extra[#extra + 1] = label
			else
				check(not in_files(M, from[1]) and in_files(M, from[2]),
					role .. ": " .. label .. " moved from " .. from[1] .. " (not a script of this world) to " .. from[2])
			end
		end
	end
	table.sort(missing)
	table.sort(extra)
	check(#missing == 0, role .. ": no wrapped label is lost: " .. table.concat(missing, ", "))
	check(#extra == 0, role .. ": no wrapped label is new: " .. table.concat(extra, ", "))
	check(after.labels["settings: set_game_factor"] == 1 and after.labels["settings: set_eco_factor"] == 1,
		role .. ": both difficulty guards are registered exactly once")
	for _, method in ipairs({ "r_value", "w_value", "save" }) do
		check(after.labels["settings: " .. method] == 1, role .. ": the settings file registers " .. method .. " exactly once")
	end

	-- 3. the post-load handlers in the file-name order of their adapters
	local sorted = true
	for i = 2, #handlers do
		if handlers[i - 1].module > handlers[i].module then sorted = false end
	end
	check(#handlers > 0 and sorted, role .. ": coop_mods_pdata's post-load handlers run in the file-name order of their adapters")

	-- the other lines of the core: the deltas 2 and 4 vanish; a moved step's line keeps its text
	local lost, new = {}, {}
	for text, n in pairs(before.other) do
		if (after.other[text] or 0) < n and not (text:find("native:phantom_", 1, true) or gone_module(text:match("mod ([%w_]+)") or ""))
		then lost[#lost + 1] = text end
	end
	for text, n in pairs(after.other) do
		-- 8. an inactive optional adapter wraps nothing: its one status line is no change for the player
		local inactive = text:find(INACTIVE_OPTIONAL, 1, true) ~= nil
		local allowed = (before.other[text] or 0) + (REPLACED_STOCK_JOINTS[text] and 1 or 0) + (inactive and n or 0)
		if n > allowed then new[#new + 1] = text end
	end
	table.sort(lost)
	table.sort(new)
	check(#lost == 0, role .. ": no other line of the core is lost: " .. table.concat(lost, " | "))
	check(#new == 0, role .. ": no other line of the core is new: " .. table.concat(new, " | "))
end

if VARIANT ~= "anomaly" then
	local opts = { w5 = true, mods = build_mods(VARIANT), files = ROLE_FILES, mod_dir = build_input_dir(VARIANT) }
	print("== the build-wide install order, variant " .. VARIANT .. ": " .. #ROLE_FILES .. " scripts")
	for _, role in ipairs(ROLES) do
		local M, lines = trace(role, opts)
		compare(role, parse(read_fixture(role), role), parse(lines, role), M)
	end
else
	-- a plain install: its processes load the listed scripts only, and none of a build's set
	local build_set = build_set_modules()
	local opts = { w5 = true }
	print("== a plain install's five processes")
	for _, role in ipairs(ROLES) do
		local M, lines = trace(role, opts)
		check(parse(lines, role).labels["economy.upgrade"] == 1, role .. ": one plain upgrade guard in registry")
		local loaded = {}
		for _, n in ipairs(M.files) do if build_set[n] then loaded[#loaded + 1] = n end end
		check(#loaded == 0, role .. ": a plain install loads no script of a build's set: " .. table.concat(loaded, ", "))
		local wraps = wraps_by_set(M.wrap_log, build_set)
		check(#wraps == 0, role .. ": a plain install has no wrap by a build's set: " .. table.concat(wraps, ", "))
	end
end

print(string.format("\nwrap order: %d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then error("wrap order: failed checks") end
