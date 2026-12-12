-- Anomaly Coop B3 review round 1 (.superpowers\sdd\2026-10-23-live-bugs\b3-review.md C1 C2 C3 I1 I3): item paths of
-- mods on a co-op client. There a world call is a request to the host (call router, F2 T12): alife():create and
-- alife():register answer nil, alife():create(.., false) answers an unregistered entity, alife_release only asks the
-- host to remove. A mod written for single player that indexes such a result between its create and its release
-- stops on a Lua error (the router's pcall) with the create already sent: "created, never released", a duplicate.
-- The tests run the mods' own functions, taken out of the real files (tests\lua\support\mod_source.lua: the modded
-- exes' layer engine\gamedata\scripts always, GAMMA's scripts when GAMMA_SCRIPTS / E:\AnomalyCoopGamma is there) on a
-- client emulation of the router, first as they are (the bug, documented) and then with the client guards of
-- gamedata\scripts\coop_mods_guard.script, and check the economy: no spawn request without the release of what it
-- replaces, the condition goes with the item, the input comes back.
MODE = "client"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/mod_source.lua")
dofile("tests/lua/support/script_sets.lua")
print("== mods guard (client)")
local BS = string.char(92)
local actor = make_actor(vec3(1, 2, 3))
local GO = getmetatable(actor).__index
local SEM = getmetatable(SE[0])

-------------------------------------------------------------------------------
-- the router of a client (coop_requests.cpp lua_create / lua_clone / lua_register_spawn / lua_release, F2 T12)
-------------------------------------------------------------------------------
REQ = {}
local function request_spawn(sec, cond, parent) REQ[#REQ + 1] = { kind = "spawn", sec = sec, cond = cond, parent = parent } end
-- a release on a client: a request when the item's root is our actor (coop_calls.h own_release), else refused and
-- logged by the gate (an item in a stash, a box, the world)
local function owned(id)
	local se, n = SE[id], 0
	while se and se.parent_id ~= nil and se.parent_id ~= 65535 and n < 10 do
		if se.parent_id == 0 then return true end
		se, n = SE[se.parent_id], n + 1
	end
	return false
end
local function request_destroy(id)
	if not owned(id) then
		REQ[#REQ + 1] = { kind = "refused", id = id, sec = SE[id] and SE[id]._sec }
		return
	end
	REQ[#REQ + 1] = { kind = "destroy", id = id, sec = SE[id] and SE[id]._sec }
end
-- an alife():create(.., false) / clone_weapon result: no id until the host creates it (65535, g_lua_temps)
local function unregistered(sec, parent, cond)
	return setmetatable({ id = 65535, _sec = sec, parent_id = parent, cond = cond or 1, temp = true,
		position = vec3(0, 0, 0), m_level_vertex_id = 7, m_game_vertex_id = 8 }, SEM)
end
function alife()
	return {
		object = function(_, id) return SE[id] end,
		level_name = function() return "l01_escape" end,
		create = function(_, sec, pos, lv, gv, pid, reg)
			if reg == false then return unregistered(sec, pid) end
			if MODE == "client" then
				request_spawn(sec, 1, pid) -- the request carries the entity's condition: a fresh one's is 1
				return nil
			end
			return (spawn(sec, pos, pid))
		end,
		clone_weapon = function(_, se, sec, pos, lv, gv, pid, reg)
			return unregistered(sec, pid, se.cond)
		end,
		register = function(_, se)
			if not (se and se.temp) or se.registered then return nil end -- lua_register_spawn: once, temps only
			se.registered = true
			if MODE == "client" then
				request_spawn(se._sec, se.cond, se.parent_id)
				return nil
			end
			return (spawn(se._sec, nil, se.parent_id, { kind = "weapon" }))
		end,
		release = function(_, se)
			if MODE == "client" then request_destroy(se.id) else release_id(se.id) end
		end,
	}
end
function alife_release(se)
	if se and type(se.id) == "function" then se = SE[se:id()] end
	if not se then return end
	if MODE == "client" then request_destroy(se.id) else release_id(se.id) end
end
function alife_release_id(id)
	if SE[id] then alife_release(SE[id]) end
end
function alife_record() end
function copy_table(d, s) for k, v in pairs(s) do d[k] = v end end
item_parts = { copy_parts_con = function() end, clear_parts_con = function() end }
-- itms_manager.create_item in GAMMA's shape (ItemProcessor:Create_Item, an item into a game object): created at once,
-- the condition waits in the processor's table under the new id for the item's first update
COND = {}
itms_manager = {
	create_item = function(section, owner, t)
		t = t or {}
		if not INI[section] then return nil end
		local se = alife():create(section, owner:position(), owner:level_vertex_id(), owner:game_vertex_id(), owner:id())
		if se and t.cond then COND[se.id] = t.cond end
		return se
	end,
}
function alife_create_item(section, obj, t) return itms_manager.create_item(section, obj, t) end -- stock _g.script
local stock_create = alife_create_item
function give_object_to_actor(sec) return alife_create_item(sec, db.actor) end
function IsItem(typ, sec) local t = INI[sec]; return t ~= nil and t["is_" .. typ] == true end
utils_item = { is_degradable = function(obj, sec) local t = INI[sec]; return t ~= nil and t.degradable == true end }
utils_stpk = {
	get_item_data = function(se) if not se then return nil end return { condition = se.cond } end,
	set_item_data = function(d, se) if se then se.cond = d.condition end end,
}
actor_effects = { play_item_fx = function() end }
function parse_list(ini, sec, key)
	local out = {}
	for v in tostring(ini:r_string_ex(sec, key) or ""):gmatch("[^,%s]+") do out[#out + 1] = v end
	return out
end
function spairs(t, f)
	local keys = {}
	for k in pairs(t) do keys[#keys + 1] = k end
	table.sort(keys, function(a, b) return f(t, a, b) end)
	local i = 0
	return function() i = i + 1; if keys[i] ~= nil then return keys[i], t[keys[i]] end end
end
function sort_func_keys_length_descend(t, a, b) return #a > #b end
function sort_func_keys_descend(t, a, b) return a > b end
if not string.endswith then function string.endswith(s, e) return e == "" or s:sub(-#e) == e end end
-- utils_item.attach_addon / detach_addon stand-ins: the engine attach of a silencer or an engine scope
utils_item.attach_addon = function(w, addon, typ) ADDON = (ADDON or 0) + 1 end
utils_item.detach_addon = function(w, addon, typ) ADDON = (ADDON or 0) + 1 end
function GO:get_state() return 0 end
function GO:clsid() return self._clsid or 0 end
function GO:iterate_inventory_box(f, o)
	for id, se in pairs(SE) do if se.parent_id == self._id and OBJ[id] then f(o, OBJ[id]) end end
end
clsid = { inventory_box_s = 77 }
function distance_between_safe(a, b) return a:position():distance_to(b:position()) end
function GO:cast_Weapon() return { GetScopeName = function() return self._native_scope end } end
function GO:active_slot() return self._slot or 2 end
function GO:activate_slot(n) self._slot = n end

local function act(f, ...)
	REQ, HUD = {}, nil
	return pcall(f, ...)
end
local function count(kind, sec)
	local n = 0
	for _, r in ipairs(REQ) do if r.kind == kind and (sec == nil or r.sec == sec) then n = n + 1 end end
	return n
end
local function destroyed(id)
	for _, r in ipairs(REQ) do if r.kind == "destroy" and r.id == id then return true end end
	return false
end
local function spawn_of(sec)
	for i, r in ipairs(REQ) do if r.kind == "spawn" and r.sec == sec then return r, i end end
end
local function index_of_destroy(id)
	for i, r in ipairs(REQ) do if r.kind == "destroy" and r.id == id then return i end end
end
local function load(path, headers, module, tail)
	local ok, why = mod_chunk(path, headers, module, tail or "return true")
	check(ok == true, "the real " .. module .. " code loads from " .. path .. (ok and "" or (": " .. tostring(why))))
	return ok == true
end

-- weapons with scope variants (parent_section, GAMMA / 3DSS): wpn_test + scope_a = wpn_test_scope_a
INI.wpn_test = { parent_section = "wpn_test", scopes = "scope_a,scope_b", class = "WP_AK74" }
INI.wpn_test_scope_a = { parent_section = "wpn_test", scopes = "scope_a,scope_b", class = "WP_AK74" }
INI.wpn_test_scope_b = { parent_section = "wpn_test", scopes = "scope_a,scope_b", class = "WP_AK74" }
INI.scope_a, INI.scope_b, INI.scope_n = {}, {}, {}
local se_w, wpn = spawn("wpn_test", nil, 0, { kind = "weapon" })
local se_ws, wpn_scoped = spawn("wpn_test_scope_a", nil, 0, { kind = "weapon" })
local _, scope_a = spawn("scope_a", nil, 0)
local _, scope_b = spawn("scope_b", nil, 0)

-------------------------------------------------------------------------------
-- the mods' own code: the modded exes' layer (engine\gamedata\scripts, also GAMMA's copies)
-------------------------------------------------------------------------------
local G_PATCHES = ENGINE_DIR .. BS .. "_g_patches.script"
local ITEM_WEAPON = ENGINE_DIR .. BS .. "item_weapon.script"
local FIXES_MP = ENGINE_DIR .. BS .. "aaaa_script_fixes_mp.script"
load(G_PATCHES, { "_G.alife_clone_weapon = function(" }, "_g_patches")
item_weapon = { scopes_table = { scope_a = true, scope_b = true } }
load(ITEM_WEAPON, { "local function check_scope(", "function attach_scope(item, weapon)", "function detach_scope(weapon)" },
	"item_weapon")
local engine_detach = item_weapon.detach_scope

print("-- C1 as it is: the weapon variant swap on a client")
local ok, err = act(item_weapon.attach_scope, scope_a, wpn)
check(not ok and count("spawn", "wpn_test_scope_a") == 1 and not destroyed(wpn:id()) and not destroyed(scope_a:id()),
	"bug (documented): attaching a scope asks for the scoped weapon, then indexes register's nil and never releases "
	.. "the old weapon nor the scope: three items where one was (" .. tostring(err) .. ")")
ok = act(engine_detach, wpn_scoped)
check(not ok and count("spawn", "scope_a") == 1 and count("spawn", "wpn_test") == 1 and not destroyed(wpn_scoped:id()),
	"bug (documented): detaching asks for the scope and the bare weapon and keeps the scoped one")
load(FIXES_MP, { "function item_weapon.detach_scope(weapon)" }, "aaaa_script_fixes_mp")
check(item_weapon.detach_scope ~= engine_detach, "aaaa_script_fixes_mp replaces item_weapon.detach_scope (GAMMA's fix)")
ok = act(item_weapon.detach_scope, wpn_scoped)
check(not ok and count("spawn", "scope_a") == 1 and not destroyed(wpn_scoped:id()),
	"bug (documented): aaaa_script_fixes_mp's detach does the same")

-- GAMMA's own entry points: its scripts are an input of the suite (a missing one fails the run, script_sets.lua)
local GAMMA = have_file((build_script("gamma", "ish_toggle_scope")))
print("-- GAMMA scripts from " .. GAMMA_DIR)
local wheel
if GAMMA then
	ish_toggle_scope = { log = function() end, log_trace = function() end, reset_state = function() end,
		is_secondary_weapon = function() return false end }
	load(GAMMA_DIR .. BS .. "ish_toggle_scope.script", { "function attach_scope_override(item, weapon)" }, "ish_toggle_scope")
	-- Toggle Scope's on_game_start: its override takes item_weapon.attach_scope
	ish_toggle_scope.attach_scope_original = item_weapon.attach_scope
	item_weapon.attach_scope = ish_toggle_scope.attach_scope_override
	ok = act(item_weapon.attach_scope, scope_b, wpn_scoped)
	check(not ok and count("spawn", "scope_a") == 1 and count("spawn", "wpn_test_scope_b") == 1
		and not destroyed(scope_b:id()) and not destroyed(wpn_scoped:id()),
		"bug (documented): Toggle Scope's scope change (its key) gives the old scope back, asks for the new variant "
		.. "and keeps both the scoped weapon and the new scope")
	haru_quick_action_wheel_mcm = { QScopeWheelOption = {}, get_obj_inv_slot = function() return nil end,
		AttachmentWheelOption = { Attach = function() end, Detach = function() end } }
	load(GAMMA_DIR .. BS .. "haru_quick_action_wheel_mcm.script",
		{ "function QScopeWheelOption:Attach(obj, wpn)", "function QScopeWheelOption:Detach(wpn)" },
		"haru_quick_action_wheel_mcm")
	wheel = setmetatable({ section = "scope_a" }, { __index = haru_quick_action_wheel_mcm.QScopeWheelOption })
	ok = act(wheel.Detach, wheel, wpn_scoped)
	check(not ok and count("spawn", "scope_a") == 1 and count("spawn", "wpn_test") == 1 and not destroyed(wpn_scoped:id()),
		"bug (documented): the Quick Action Wheel's scope detach does the same")
end

-- a later mod wraps over every entry point (3DSS hooks at actor_on_first_update, Mags Redux at load), its own
-- world calls before the inner one (scripted_canted_irons: remove_irons before attach_scope)
local LATE = {}
local function late_wraps()
	local clone = _G.alife_clone_weapon
	_G.alife_clone_weapon = function(se, sec, pid)
		local r = clone(se, sec, pid)
		LATE.clone_after = true -- Mags Redux: set_data(old_id, nil) even when nothing was cloned
		return r
	end
	local attach = item_weapon.attach_scope
	item_weapon.attach_scope = function(item, weapon)
		LATE.irons = true
		alife_create_item("scope_b", db.actor) -- canted irons back into the bag before the swap
		return attach(item, weapon)
	end
end

-------------------------------------------------------------------------------
-- the guards
-------------------------------------------------------------------------------
print("-- client guards (coop_mods_guard)")
local guard = coop_mods_guard
check(type(guard) == "table" and type(guard.on_game_start) == "function",
	"gamedata\\scripts\\coop_mods_guard.script is there")
if type(guard) ~= "table" then
	done("MODS GUARD")
	return
end
local modes = dofile("tests/lua/support/modes.lua")
modes.live(load_script("coop_mode"), load_script)
guard.on_game_start()
SendScriptCallback("actor_on_update") -- the first update of a client installs the guards (outermost)

print("-- C1 with the guard: refused before any world call, the player is told")
local SWAP_TEXT = "not available on a client now"
local function refused(f, ...)
	local okc, e = act(f, ...)
	return okc and #REQ == 0 and HUD ~= nil and HUD:find(SWAP_TEXT, 1, true) ~= nil, e
end
check(refused(item_weapon.attach_scope, scope_a, wpn), "attach a scope (drag and drop, menu): no request, a message")
NOW = NOW + 3000
check(refused(item_weapon.detach_scope, wpn_scoped), "detach a scope (aaaa_script_fixes_mp's detach): no request")
NOW = NOW + 3000
check(refused(alife_clone_weapon, se_w, "wpn_test_scope_a"),
	"alife_clone_weapon itself (magnifier fallback, MP-412 upgrade): nil, no request, a message")
check(alife_clone_weapon(se_w, "wpn_test_scope_a") == nil and #REQ == 0, "the backstop answers nil")
act(item_weapon.attach_scope, scope_a, wpn)
check(HUD == nil, "the message is not repeated within 2 s (a mouse wheel would spam it)")
NOW = NOW + 3000
INI.wpn_plain = { class = "WP_PM" }
local _, plain = spawn("wpn_plain", nil, 0, { kind = "weapon" })
local okc = act(item_weapon.attach_scope, scope_a, plain)
check(okc and #REQ == 0 and HUD == nil, "a weapon without scope variants goes to the mod (nothing to swap, no message)")
if GAMMA then
	NOW = NOW + 3000
	check(refused(item_weapon.attach_scope, scope_b, wpn_scoped),
		"Toggle Scope's scope change on a scoped weapon: refused before its scope create")
	NOW = NOW + 3000
	check(refused(wheel.Detach, wheel, wpn_scoped), "Quick Action Wheel detach: refused before its scope create")
	NOW = NOW + 3000
	check(refused(wheel.Attach, wheel, scope_a, wpn), "Quick Action Wheel attach: refused")
	wpn._native_scope = "scope_native"
	local _, scope_n = spawn("scope_n", nil, 0)
	okc = act(wheel.Attach, wheel, scope_n, wpn)
	check(okc and #REQ == 0 and HUD == nil and ADDON == 1,
		"Quick Action Wheel on a weapon with an engine scope goes to the mod (utils_item.attach_addon, no clone)")
	wpn._native_scope = nil
	ADDON = nil
end
late_wraps()
NOW = NOW + 3000
SendScriptCallback("actor_on_update")
check(refused(alife_clone_weapon, se_w, "wpn_test_scope_a") and LATE.clone_after == nil,
	"a later wrapper of alife_clone_weapon: the guard goes outermost again, the wrapper never runs on a refusal")
NOW = NOW + 3000
check(refused(item_weapon.attach_scope, scope_a, wpn) and LATE.irons == nil,
	"a later wrapper of item_weapon.attach_scope with its own create first: refused before it")
NOW = NOW + 3000
check(refused(utils_item.attach_addon, wpn, scope_a, "scope", true) and ADDON == nil,
	"utils_item.attach_addon to a scope variant (Toggle Scope, inventory menu): refused")
NOW = NOW + 3000
check(refused(utils_item.detach_addon, wpn_scoped, nil, "scope") and ADDON == nil,
	"utils_item.detach_addon of a variant's scope: refused")
okc = act(utils_item.attach_addon, wpn, scope_a, "sil")
check(okc and ADDON == 1, "utils_item.attach_addon of a silencer goes to the mod (the engine attaches it)")

MODE = "host"
REQ = {}
local new_w = alife_clone_weapon(se_w, "wpn_test_scope_a")
check(new_w ~= nil and LATE.clone_after == true and SE[se_w.id] == nil,
	"on the host every guard passes: the swap happens (new weapon, old one released)")
MODE = "client"

print("-- I1: the condition goes with an item a client creates in its own bag")
INI.batt_x = { degradable = true }
INI.multi_x = { degradable = true, is_multiuse = true }
INI.box_x = {}
local _, box = spawn("box_x", nil, nil, { kind = "box" })
act(alife_create_item, "batt_x", db.actor, { cond = 0.4 })
local r = spawn_of("batt_x")
check(r ~= nil and r.cond == 0.4 and #REQ == 1,
	"alife_create_item(.., db.actor, {cond = 0.4}): one request, condition 0.4 (3DSS battery swap, canted irons, "
	.. "Repair Notifications' battery; was 1.0)")
act(alife_create_item, "batt_x", db.actor)
r = spawn_of("batt_x")
check(r ~= nil and r.cond == 1 and #REQ == 1, "without a condition: the stock path, one request")
act(alife_create_item, "multi_x", db.actor, { cond = 0.4 })
check(#REQ == 1 and spawn_of("multi_x").cond == 1, "a multi-use item: the stock path (uses are not a condition)")
act(alife_create_item, "batt_x", box, { cond = 0.4 })
check(#REQ == 1 and spawn_of("batt_x").cond == 1, "into another object: the stock path (the router judges it)")
MODE = "host"
local se_b = alife_create_item("batt_x", db.actor, { cond = 0.3 })
check(se_b ~= nil and COND[se_b.id] == 0.3, "on the host: the stock path (the processor applies the condition)")
MODE = "client"

print("-- I4 (round 2): a random condition range (cond_r / cond_cr: mutant parts, loot) goes with the item too")
-- the processor of GAMMA / 1.5.3 (itms_manager.get_item_processor): Random_Condition({a, b}) = random(a, b) / 100,
-- Random_Choice(list) = one of the list
PROC_CALLS = {}
itms_manager.get_item_processor = function()
	return {
		Random_Condition = function(_, arg) PROC_CALLS[#PROC_CALLS + 1] = "range"; return math.random(arg[1], arg[2]) / 100 end,
		Random_Choice = function(_, arg) PROC_CALLS[#PROC_CALLS + 1] = "choice"; return arg[math.random(1, #arg)] end,
	}
end
INI.part_m = { degradable = true, is_part = true }
local loot_props = { cond_r = { 30, 70 }, cond_ct = "part", cond_cr = { 0.5, 0.75, 1 } } -- ui_mutant_loot.script:24
local in_range = true
for _ = 1, 20 do
	act(alife_create_item, "part_m", db.actor, loot_props)
	local rq = spawn_of("part_m")
	in_range = in_range and rq ~= nil and #REQ == 1 and rq.cond >= 0.3 and rq.cond <= 0.7
end
check(in_range and PROC_CALLS[1] == "range",
	"a mutant part looted on a client comes with 0.30-0.70 rolled by the processor's Random_Condition, as on the host "
	.. "(the processor reads the global cond_ct, a typo, so its cond_cr branch never runs; was 1.0)")
PROC_CALLS = {}
act(alife_create_item, "part_m", db.actor, { cond_r = { 0.2, 0.4, 0.6 } })
local rc = spawn_of("part_m")
check(rc ~= nil and (rc.cond == 0.2 or rc.cond == 0.4 or rc.cond == 0.6) and PROC_CALLS[1] == "choice",
	"more than two values: one of them (Random_Choice)")
act(alife_create_item, "part_m", db.actor, { cond = 0.9, cond_r = { 30, 30 } })
check(spawn_of("part_m") ~= nil and spawn_of("part_m").cond == 0.3, "cond_r wins over cond, as in the processor")
MODE = "host"
local se_m = alife_create_item("part_m", db.actor, loot_props)
check(se_m ~= nil and COND[se_m.id] == nil, "on the host: the stock path (the processor rolls it itself)")
MODE = "client"

print("-- C3: keep-crafting-window mods on a client: the window stays open and refreshes after the host's answer")
local function domain_of(callback, script)
	return (coop.route.of(callback, from_script(script, "return function() end")))
end
for _, n in ipairs({ "zz_item_cooking_keep_crafting_window_open", "zz_ui_workshop_keep_crafting_window_open" }) do
	check(domain_of("time_event", n) == "host",
		n .. ": its refresh timers are host-only (no re-enabled button from ingredients the host has not removed yet)")
	check(domain_of("actor_on_update", n) == "owner", n .. ": its other handlers stay owner")
end
do
	local function load_gamma(name, env)
		setfenv(assert(loadfile(GAMMA_DIR .. "/" .. name .. ".script")), setmetatable(env, { __index = _G }))()
	end
	local module = { empty_table = function(t) for k in pairs(t) do t[k] = nil end end }
	local script = "zz_item_cooking_keep_crafting_window_open"
	coop_route.install()
	demonized_time_events, _G[script] = module, {}
	load_gamma("demonized_time_events", module)
	coop_route.on_game_start() -- the module may load after the router's initial install
	local patch = {}
	load_gamma("zz_time_events_keep_crafting_window_open", patch)
	patch.on_game_start() -- the actual mod copies the module's event registrar
	for _, mode in ipairs({ "client", "host" }) do
		MODE = mode
		local target = { runs = 0 }
		local refresh = from_script(script, "return function(self) self.runs = self.runs + 1; return true end")
		_G[script].CreateTimeEvent("cook", "refresh", 0.1, refresh, target)
		NOW = NOW + 100
		module.ProcessEventQueue()
		module.ProcessEventQueue()
		check(target.runs == (mode == "host" and 1 or 0), mode .. ": the actual cooking event queue respects the refresh route")
	end
	MODE = "client"
	demonized_time_events, _G[script] = nil, nil
end

local function window(cls)
	return setmetatable({ shown = true, IsShown = function(self) return self.shown end }, { __index = cls })
end
-- The keep-window mods' shape: the action releases its ingredient, asks for the product, leaves the window open with
-- the selection remembered; UpdateUi is the mod's own refresh (its 0.1 s timer is host-only on a client).
INI.c3_bread, INI.c3_meal = {}, {}
local function ingredient() local se = spawn("c3_bread", nil, 0); return se.id end
local function action(counter)
	return function(self)
		if not self.ing then return end -- nothing selected: the mod returns before it does anything
		self[counter] = (self[counter] or 0) + 1
		alife_release_id(self.ing)
		alife_create_item("c3_meal", db.actor)
		if self.stock then self:Close() end -- the stock window closes itself
	end
end
local function refresh(self, cont, idx)
	self.refreshed = (self.refreshed or 0) + 1
	self.refreshed_with = tostring(cont) .. "/" .. tostring(idx)
	return true
end
item_cooking = { UICook = { OnCook = action("cooked"), UpdateUi = refresh,
	Close = function(self) self.closed = (self.closed or 0) + 1; self.shown = false end } }
local owner = { shown = true, IsShown = function(self) return self.shown end,
	Close = function(self) self.closed = (self.closed or 0) + 1; self.shown = false end }
local function tab(name)
	local cls = { Close = function(self) self.owner:Close() end, UpdateUi = refresh }
	cls[name] = action("done")
	return cls
end
ui_workshop = { UIWorkshopCraft = tab("Craft"), UIWorkshopRepair = tab("Repair"), UIWorkshopUpgrade = tab("Upgrade") }
NOW = NOW + 3000
SendScriptCallback("actor_on_update")
local function tick(ms) NOW = NOW + ms; SendScriptCallback("actor_on_update") end
local function host_takes(id) release_id(id) end -- the host's answer to the destroy request: the item leaves this client
local function product_comes()
	local _, meal = spawn("c3_meal", nil, 0)
	SendScriptCallback("actor_on_item_take", meal)
end

local cook = window(item_cooking.UICook)
cook.ing, cook.last_cont, cook.last_idx = ingredient(), "cc", 3
HUD = nil
cook:OnCook()
check(cook.cooked == 1 and cook.closed == nil and cook.shown, "cooking: the meal is cooked and the window stays open")
tick(300)
check(cook.refreshed == nil, "no refresh while the host has not taken the ingredient (the local lists still show it)")
local ghost = cook.ing
HUD = nil
cook:OnCook()
check(cook.cooked == 1 and HUD ~= nil and HUD:find("host", 1, true) ~= nil,
	"a second cook from an ingredient the host has not taken yet is refused, the player is told")
host_takes(ghost)
tick(100)
check(cook.refreshed == nil, "the ingredient is gone, the product is not here yet: the refresh waits for it")
product_comes()
tick(50)
check(cook.refreshed == 1 and cook.refreshed_with == "cc/3" and cook.closed == nil,
	"the host took the ingredient and the product came: the mod's own refresh runs once, with its selection")
tick(3000)
check(cook.refreshed == 1, "one refresh per action")
cook.ing = ingredient()
cook:OnCook()
check(cook.cooked == 2 and cook.closed == nil, "the next cook from real ingredients goes on in the same window")
host_takes(cook.ing)
tick(200)
check(cook.refreshed == 1, "the product is waited for")
tick(1500)
check(cook.refreshed == 2, "a product that does not come (made into a stash, refused) does not hold the refresh for more than 1.5 s")

local slow = window(item_cooking.UICook)
slow.ing, slow.last_cont, slow.last_idx = ingredient(), "cc", 1
slow:OnCook()
tick(4000)
check(slow.closed == nil, "the host is slow: the window waits")
tick(1200)
check(slow.closed == 1 and slow.refreshed == nil,
	"the host did not take the ingredient in 5 s: the window closes without a refresh, as it did after every action before")
host_takes(slow.ing)

for _, p in ipairs({ { "UIWorkshopCraft", "Craft" }, { "UIWorkshopRepair", "Repair" }, { "UIWorkshopUpgrade", "Upgrade" } }) do
	owner.shown, owner.closed = true, nil
	local w = setmetatable({ owner = owner, ing = ingredient(), last_cont = "list", last_idx = 2 }, { __index = ui_workshop[p[1]] })
	w[p[2]](w)
	check(w.done == 1 and owner.closed == nil, "workshop " .. p[2] .. ": done, the workshop stays open")
	local other = setmetatable({ owner = owner, ing = w.ing }, { __index = ui_workshop.UIWorkshopRepair })
	other:Repair()
	check(other.done == nil, "workshop " .. p[2] .. ": another tab of the workshop cannot use the same ingredient meanwhile")
	host_takes(w.ing)
	product_comes()
	tick(150)
	check(w.refreshed == 1 and w.refreshed_with == "list/2" and owner.closed == nil,
		"workshop " .. p[2] .. ": refreshed by the mod's UpdateUi when the host has answered")
end

local stock_cook = window(item_cooking.UICook)
stock_cook.stock, stock_cook.ing = true, ingredient()
stock_cook:OnCook()
check(stock_cook.cooked == 1 and stock_cook.closed == 1, "a window that closed itself is not closed twice")
local again = window(item_cooking.UICook)
again.ing = stock_cook.ing
again:OnCook()
check(again.cooked == nil, "a window opened again at once cannot cook from the ingredient the host has not taken yet")
host_takes(stock_cook.ing)
product_comes()
tick(150)
check(stock_cook.refreshed == nil and stock_cook.closed == 1, "a closed window is neither refreshed nor closed again")
again.ing = ingredient()
again:OnCook()
check(again.cooked == 1, "after the host's answer cooking goes on")
host_takes(again.ing)
product_comes()
tick(150)

local idle = window(item_cooking.UICook)
idle.last_cont, idle.last_idx = "cc", 1
idle:OnCook()
tick(500)
check(idle.refreshed == nil and idle.closed == nil, "an action that did nothing (no meal selected) changes nothing")
local unselected = window(item_cooking.UICook)
unselected.ing = ingredient()
unselected:OnCook()
host_takes(unselected.ing)
product_comes()
tick(150)
check(unselected.refreshed == nil and unselected.closed == nil,
	"without a remembered selection the mod itself does not refresh: the window is left as it is")

MODE = "host"
local host_cook = window(item_cooking.UICook)
host_cook.ing = ingredient()
host_cook:OnCook()
host_cook.ing = ingredient()
host_cook:OnCook()
tick(500)
check(host_cook.cooked == 2 and host_cook.closed == nil and host_cook.refreshed == nil,
	"on the host the guard does nothing: the window stays open, the mod refreshes it itself, nothing is refused")
MODE = "client"

-------------------------------------------------------------------------------
-- GAMMA: artefact containers (C2) and the artefact inspection (I3)
-------------------------------------------------------------------------------
if GAMMA then
	print("-- C2: artefact containers (zz_item_artefact)")
	INI.af_x, INI.lead_box, INI.af_x_lead_box, INI.tch_af_x_hud = {}, {}, {}, {}
	zz_item_artefact = { cond_t = {}, pr = function() end, r = function(v) return v end }
	load(GAMMA_DIR .. BS .. "zz_item_artefact.script",
		{ "function itms_manager.dropdrop_ArtyContainer(", "function itms_manager.use_arty_container(" }, "zz_item_artefact")
	local _, af = spawn("af_x", nil, 0, { cond = 0.37 })
	local _, lead = spawn("lead_box", nil, 0)
	local _, cont = spawn("af_x_lead_box", nil, 0, { cond = 0.41 })
	zz_item_artefact.cond_t[af:id()] = 0.37
	zz_item_artefact.cond_t[cont:id()] = 0.41
	-- as it is (the guard wraps at the next client update; call the mod's functions kept from before)
	local drop, use = itms_manager.dropdrop_ArtyContainer, itms_manager.use_arty_container
	ok = act(drop, af, lead, "af_x", "lead_box")
	check(not ok and count("spawn", "af_x_lead_box") == 1 and not destroyed(af:id()) and not destroyed(lead:id()),
		"bug (documented): a filled container is asked for, get_item_data(nil) stops the mod, the artefact and the "
		.. "empty container stay: endless artefacts")
	ok = act(use, cont)
	check(not ok and count("spawn", "af_x") == 1 and count("spawn", "lead_box") == 1 and not destroyed(cont:id()),
		"bug (documented): emptying a container gives the artefact and the box and keeps the filled container")
	NOW = NOW + 3000
	SendScriptCallback("actor_on_update")
	ok = act(itms_manager.dropdrop_ArtyContainer, af, lead, "af_x", "lead_box")
	local sp, at = spawn_of("af_x_lead_box")
	check(ok and sp ~= nil and sp.cond == 0.37 and destroyed(af:id()) and destroyed(lead:id())
		and at > index_of_destroy(af:id()) and at > index_of_destroy(lead:id()) and #REQ == 3,
		"with the guard: the artefact and the box are released first, then the filled container comes with the "
		.. "artefact's condition 0.37")
	ok = act(itms_manager.use_arty_container, cont)
	local sa, ia = spawn_of("af_x")
	local sb, ib = spawn_of("lead_box")
	check(ok and sa ~= nil and sa.cond == 0.41 and sb ~= nil and destroyed(cont:id())
		and ia > index_of_destroy(cont:id()) and ib > index_of_destroy(cont:id()) and #REQ == 3,
		"with the guard: the filled container is released, the artefact (condition 0.41) and the empty box come")
	check(rawget(_G, "alife_create_item") == stock_create, "alife_create_item is the stock one again after the call")
	MODE = "host"
	local _, af_h = spawn("af_x", nil, 0, { cond = 0.5 })
	local _, lead_h = spawn("lead_box", nil, 0)
	itms_manager.dropdrop_ArtyContainer(af_h, lead_h, "af_x", "lead_box")
	check(SE[af_h:id()] == nil and SE[lead_h:id()] == nil, "on the host the mod's own function runs")
	MODE = "client"

	print("-- I3: the artefact inspection (af_inspect) locks the input until its temporary item comes")
	INPUT_OFF = false
	LEVEL_CALLS = {}
	level.disable_input = function() INPUT_OFF = true end
	level.enable_input = function() INPUT_OFF = false end
	level.add_call = function(c, a) LEVEL_CALLS[#LEVEL_CALLS + 1] = { c = c, a = a } end
	level.remove_call = nil -- not reliable in the engine (stock _g.script, AddUniqueCall): the guard must not need it
	local function run_level_calls() -- the engine's ph_commander: a true condition runs its action once
		for i = #LEVEL_CALLS, 1, -1 do
			local e = LEVEL_CALLS[i]
			if e and e.c() then
				table.remove(LEVEL_CALLS, i)
				e.a()
			end
		end
	end
	local function advance(ms)
		local stop = NOW + ms
		while NOW < stop do
			NOW = NOW + 250
			run_level_calls()
			SendScriptCallback("actor_on_update")
		end
	end
	function system_ini() return { line_exist = function() return false end } end
	function get_hud() return { HideActorMenu = function() end } end
	af_inspect = { containers = { "af_aac", "af_aam", "af_iam", "lead_box" },
		ini = { section_exist = function() return true end },
		particle = { play_at_pos = function() end, stop = function() end, move_to = function() end },
		get_play_pos = function() return vec3(0, 0, 0) end, get_light_rgb = function() return 1, 1, 1 end,
		light_on = function() end, light_off = function() end }
	load(GAMMA_DIR .. BS .. "af_inspect.script", { "function inspect(itm)", "function release_af()", "function on_key_press()" },
		"af_inspect")
	local inspect = af_inspect.inspect
	actor._slot = 2
	act(inspect, af)
	check(INPUT_OFF and count("spawn", "tch_af_x_hud") == 1 and #LEVEL_CALLS == 2,
		"inspect locks the input and asks the host for its temporary item tch_af_x_hud")
	advance(10000)
	check(INPUT_OFF, "bug (documented): the item never comes (refused, rate-limited, not live) and the input stays "
		.. "locked: on_key_press never runs while the input is off")
	INPUT_OFF, LEVEL_CALLS, af_inspect.af_anim_item = false, {}, nil
	NOW = NOW + 3000
	SendScriptCallback("actor_on_update")
	check(af_inspect.inspect ~= inspect, "the guard wraps af_inspect.inspect on a client")
	act(af_inspect.inspect, af)
	check(INPUT_OFF and #LEVEL_CALLS == 2, "with the guard: the inspection starts as before")
	advance(4500)
	check(INPUT_OFF and HUD == nil, "within 5 s (hide + draw of the item, ~1-2 s in single player, plus the round "
		.. "trip) the guard waits")
	advance(1000)
	check(not INPUT_OFF and #LEVEL_CALLS == 0 and af_inspect.af_anim_item == nil and HUD ~= nil
		and HUD:find("inspect", 1, true) ~= nil and actor._slot == 2,
		"after 5 s without the item: the input comes back, the mod's waiting calls end without running, the player is told")
	local okk, ek = pcall(af_inspect.on_key_press)
	check(okk and not INPUT_OFF and #LEVEL_CALLS == 0,
		"a key press after that does not start the mod's release of an item that is not there (" .. tostring(ek) .. ")")
	REQ = {}
	local _, late = spawn("tch_af_x_hud", nil, 0)
	advance(500)
	check(destroyed(late:id()), "the temporary item arriving late is released (it is ours)")
	-- the item comes in time: the mod runs as in single player
	REQ, HUD = {}, nil
	NOW = NOW + 3000
	actor._slot = 2
	act(af_inspect.inspect, af)
	local _, tch = spawn("tch_af_x_hud", nil, 0)
	advance(6000)
	check(not INPUT_OFF and actor._slot == 14 and HUD == nil and #LEVEL_CALLS == 0 and not destroyed(tch:id()),
		"the item comes in time: slot 14, the mod gives the input back itself, no message, nothing released")
	MODE = "host"
	INPUT_OFF, INI.tch_af_x_hud = false, nil -- the host could not create the item
	SE[late:id()], SE[tch:id()] = nil, nil
	actor._slot = 2
	act(af_inspect.inspect, af)
	advance(8000)
	check(INPUT_OFF and HUD == nil, "on the host the guard does not touch the mod (its own lock, its own item)")
	MODE = "client"

	print("-- C4 (round 2): crafting, cooking, repair and the melter from nearby stashes (zzzzzz_*_nearby_stashes)")
	local NEARBY = GAMMA_DIR .. BS .. "zzzzzz_ui_workshop_nearby_stashes.script"
	load(NEARBY, { "function _G.GetStashesInRange(range)", "function _G.IterateStashesInRange(func, range, exclude_id)",
		"function _G.collect_amount_in_range(range, section, exclude_id)" }, "zzzzzz_ui_workshop_nearby_stashes")
	-- a player stash 3 m away (player_created_stashes) with a degradable ingredient; the backpack has none
	local _, stash = spawn("inv_box_x", vec3(3, 2, 3), nil, { kind = "box" })
	stash._clsid = clsid.inventory_box_s
	alife_storage_manager.get_state().player_created_stashes = { [stash:id()] = true }
	INI.part_s, INI.prod_x, INI.meat_x = { degradable = true }, {}, {}
	local _, in_stash = spawn("part_s", nil, stash:id(), { cond = 0.5 })
	local _, meat_stash = spawn("meat_x", nil, stash:id())
	local _, meat_own = spawn("meat_x", nil, 0)
	-- craft_use_low_cond's Craft over the stashes (calls base_craft: the workshop's own craft, here its essentials)
	ui_workshop.UIWorkshopCraft = {}
	function base_craft(self)
		if not self.craft_allow_r then return end
		for i = 1, #self.craft_item do
			for j = 1, #self.craft_item[i] do alife_release_id(self.craft_item[i][j]) end
		end
		alife_create_item(self.craft_item_r[1], db.actor)
	end
	load(GAMMA_DIR .. BS .. "zzzzzz_craft_use_low_cond_nearby_stashes.script",
		{ "function on_game_start()", "function value_sort_ascending(t, a, b)", "function value_sort_descending(t, a, b)" },
		"zzzzzz_craft_use_low_cond_nearby_stashes")
	zzzzzz_craft_use_low_cond_nearby_stashes.on_game_start()
	SYS_GetParam = function() return nil end
	-- the workshop window: UpdateItem lists the ingredient from the backpack and the stashes, the button follows
	local function craft_window(sec)
		local ids = {}
		db.actor:iterate_inventory(function(_, o) if o:section() == sec then ids[#ids + 1] = o:id() end end)
		IterateStashesInRange(function(_, o) if o:section() == sec then ids[#ids + 1] = o:id() end end, 10)
		local cwin = setmetatable({ craft_item = { ids }, craft_item_r = { "prod_x", 1 } },
			{ __index = ui_workshop.UIWorkshopCraft })
		cwin.craft_allow_r = next(collect_amount_in_range(10, sec)) ~= nil
		return cwin
	end
	local function cook_window()
		return setmetatable({ meals = { { { sec = "meat_x", amt = 1 } } }, fuel = {}, objs = {} },
			{ __index = item_cooking.UICook })
	end
	item_cooking.UICook.Load_ActorItems = function() end
	item_cooking.UICook.CollectValidItems = function() end
	zzzzzz_item_cooking_nearby_stashes = { default_range = 50 } -- a file local of the mod (outside the taken function)
	load(GAMMA_DIR .. BS .. "zzzzzz_item_cooking_nearby_stashes.script", { "function on_game_start()" },
		"zzzzzz_item_cooking_nearby_stashes")
	zzzzzz_item_cooking_nearby_stashes.on_game_start()
	ui_furniture_workshop = {}
	ui_workshop.get_workshop_ui = function(a, b, c, d, stash_id)
		GUI_STASH = stash_id
		return { ShowDialog = function() end, dlg_craft = {}, dlg_upgrade = {}, dlg_state = {}, dlg_repair = {} }
	end
	load(GAMMA_DIR .. BS .. "ui_furniture_workshop.script", { "function OpenWorkshop(stashId)" }, "ui_furniture_workshop")

	-- as it is (the guard wraps them at the next client update)
	local w = craft_window("part_s")
	ok = act(w.Craft, w)
	check(ok and count("refused") == 1 and count("spawn", "prod_x") == 1,
		"bug (documented): a craft from a stash asks for the product, the gate refuses the release of the stash's "
		.. "ingredient (not ours): a free product, endless")
	local cw = cook_window()
	cw:Load_ActorItems()
	check(cw.objs.meat_x[meat_stash:id()] ~= nil and cw.objs.meat_x[meat_own:id()] ~= nil,
		"bug (documented): cooking lists the stash's meat beside the bag's")
	ui_furniture_workshop.OpenWorkshop(stash:id())
	check(ui_furniture_workshop.workshop_ui_ref.dlg_craft.stashId == stash:id() and GUI_STASH == stash:id(),
		"bug (documented): the workbench opens with its stash as the ingredient source (stashId)")
	check(collect_amount_in_range(10, "part_s", stash:id())[in_stash:id()] == 1,
		"bug (documented): collect_amount_in_range counts the stash")

	NOW = NOW + 3000
	SendScriptCallback("actor_on_update")
	HUD = nil
	check(#GetStashesInRange(10) == 0 and HUD ~= nil and HUD:find("backpack", 1, true) ~= nil,
		"with the guard: no stash is in range on a client, the player is told the ingredients come from the backpack")
	local seen = 0
	IterateStashesInRange(function() seen = seen + 1 end, 10)
	check(seen == 0, "IterateStashesInRange finds nothing (cooking, repair, melter, workshop lists all use it)")
	check(next(collect_amount_in_range(10, "part_s", stash:id())) == nil,
		"collect_amount_in_range counts the backpack only, the workbench stash (exclude_id) is left out too")
	w = craft_window("part_s")
	ok = act(w.Craft, w)
	check(ok and #REQ == 0 and not w.craft_allow_r, "the craft from the stash is not possible: nothing asked, nothing free")
	local _, in_bag = spawn("part_s", nil, 0, { cond = 0.4 })
	w = craft_window("part_s")
	ok = act(w.Craft, w)
	check(ok and destroyed(in_bag:id()) and count("spawn", "prod_x") == 1 and count("refused") == 0,
		"with the ingredient in the backpack the craft works: released (ours), product asked for")
	cw = cook_window()
	cw:Load_ActorItems()
	check(cw.objs.meat_x[meat_stash:id()] == nil and cw.objs.meat_x[meat_own:id()] ~= nil,
		"cooking lists the bag's meat only")
	GUI_STASH = "unset"
	NOW = NOW + 31000
	HUD = nil
	ui_furniture_workshop.OpenWorkshop(stash:id())
	local ref = ui_furniture_workshop.workshop_ui_ref
	check(ref.dlg_craft.stashId == nil and ref.stashId == nil and GUI_STASH == nil and HUD ~= nil,
		"the workbench (Hideout Furniture, coop_mods_hf opens it with its box) opens without a stash on a client, "
		.. "the player is told")
	GUI_STASH = "unset"
	ui_workshop.get_workshop_ui(1, 2, 3, 4, stash:id(), 6)
	check(GUI_STASH == nil, "ui_workshop.get_workshop_ui drops its stash argument on a client")
	MODE = "host"
	check(#GetStashesInRange(10) == 1 and collect_amount_in_range(10, "part_s", stash:id())[in_stash:id()] == 1,
		"on the host the stashes are used as the mod wants")
	ui_furniture_workshop.OpenWorkshop(stash:id())
	check(ui_furniture_workshop.workshop_ui_ref.dlg_craft.stashId == stash:id(), "on the host the workbench keeps its stash")
	MODE = "client"
end

-------------------------------------------------------------------------------
-- F2 T12b: leased ids
-------------------------------------------------------------------------------
-- The engine of a client with ids the host leased it (coop_requests.cpp lua_create / lua_clone / lua_register_spawn /
-- lua_release over xrCoop/coop_id_lease.h): an item into our actor is created here at once under a leased id and asked
-- for with it (ReqSpawn 0xC7); create / clone_weapon (.., false) answer an object that holds its id already, register
-- answers the item; a clone names the weapon it replaces, whose release then goes with the clone (the host releases
-- it when it creates the clone). Without an id: the request path above (nil).
print("-- F2 T12b: leased ids - own items at once, the scope swap goes through")
local base_alife, base_release = alife, alife_release
local LEASE = {}
local function refill(n)
	LEASE = {}
	for i = 1, n do LEASE[i] = 4000 + i end
end
refill(48)
local CLONE_SOURCE = {} -- weapon id -> the leased id of its clone (a temporary object or a create the host has not answered)
local PENDING = {} -- leased id -> true until the host's answer (coop_requests.cpp SpecBook)
coop.lease_ids = function() return MODE == "client" and #LEASE or 0 end
-- round 1 (review C1): an item that waits for the host - its create is not answered, or a clone of ours replaces it
coop.lease_waiting = function(id) return MODE == "client" and (PENDING[id] == true or CLONE_SOURCE[id] ~= nil) end
-- the host's Ok to the create of `id`: a clone's source goes with it (EntityDestroy)
local function host_ok(id)
	PENDING[id] = nil
	for src, cl in pairs(CLONE_SOURCE) do
		if cl == id then
			CLONE_SOURCE[src] = nil
			SE[src], OBJ[src] = nil, nil
		end
	end
end
local function take_lease(pid)
	if MODE ~= "client" or pid ~= 0 or #LEASE == 0 then return nil end
	return table.remove(LEASE, 1)
end
local function leased_spawn(sec, pid, id, cond, source, kind)
	local se = spawn(sec, nil, pid, { id = id, kind = kind, cond = cond })
	se.cond = cond
	REQ[#REQ + 1] = { kind = "spawn", sec = sec, cond = cond, parent = pid, lease = id, source = source }
	if source then CLONE_SOURCE[source] = id end
	PENDING[id] = true
	return se
end
function alife()
	local a = base_alife()
	local create, clone, reg_path = a.create, a.clone_weapon, a.register
	a.create = function(self, sec, pos, lv, gv, pid, reg)
		local id = take_lease(pid)
		if not id then return create(self, sec, pos, lv, gv, pid, reg) end
		if reg == false then
			local t = unregistered(sec, pid)
			t.id = id
			return t
		end
		return leased_spawn(sec, pid, id, 1)
	end
	a.clone_weapon = function(self, se, sec, pos, lv, gv, pid, reg)
		if coop.lease_waiting(se.id) then return nil end -- round 1: the engine refuses (lua_clone, lease_waiting)
		local t = clone(self, se, sec, pos, lv, gv, pid, reg)
		local id = owned(se.id) and take_lease(pid) or nil
		if id then
			t.id, t.source = id, se.id
			CLONE_SOURCE[se.id] = id
		end
		return t
	end
	a.register = function(self, se)
		if MODE == "client" and type(se) == "table" and se.temp and not se.registered and se.id ~= 65535 then
			se.registered = true
			return leased_spawn(se._sec, se.parent_id, se.id, se.cond, se.source, "weapon")
		end
		return reg_path(self, se)
	end
	return a
end
function alife_release(se)
	if se and type(se.id) == "function" then se = SE[se:id()] end
	if MODE == "client" and se and CLONE_SOURCE[se.id] then
		REQ[#REQ + 1] = { kind = "with_clone", id = se.id } -- no request: the host releases it with the clone
		return
	end
	return base_release(se)
end
SEM.name = function(self) return tostring(self._sec) .. tostring(self.id) end -- se_obj:name() (_g_patches names m_data)
PARTS = {}
item_parts.copy_parts_con = function(from, to) PARTS[#PARTS + 1] = { from = from, to = to } end
local function all_leased()
	for _, rq in ipairs(REQ) do
		if rq.kind == "spawn" and rq.lease == nil then return false end
	end
	return true
end
local function clone_of(source)
	for _, rq in ipairs(REQ) do
		if rq.kind == "spawn" and rq.source == source then return rq end
	end
end

-- the backstop itself (magnifier fallback, MP-412 upgrade): _g_patches' clone with Mags Redux's wrapper over it
local se_l = spawn("wpn_test", nil, 0, { kind = "weapon" })
local m_data_se = alife_storage_manager.get_state().se_object
m_data_se[se_l.id] = { parts = "barrel 80" }
LATE.clone_after = nil
NOW = NOW + 3000
local okl, new_l = act(alife_clone_weapon, se_l, "wpn_test_scope_a")
local rq = clone_of(se_l.id)
check(okl and new_l ~= nil and new_l.id ~= 65535 and SE[new_l.id] ~= nil and rq ~= nil and rq.lease == new_l.id,
	"alife_clone_weapon on a client with ids: the clone is here at once under its leased id, one request with that id "
	.. "naming the weapon it replaces")
check(#PARTS == 1 and PARTS[1].from == se_l.id and PARTS[1].to == new_l.id and m_data_se[new_l.id] ~= nil
	and m_data_se[new_l.id].parts == "barrel 80",
	"the parts and m_data move to the clone's real id (was 65535: lost, the barrel rolled again; review I2)")
check(not destroyed(se_l.id) and count("with_clone") == 1 and HUD == nil and LATE.clone_after == true,
	"the old weapon's release is the clone's part (the host releases it with the clone): no request of its own, no "
	.. "message, the later wrapper ran")
check(#REQ == 2 and all_leased(), "nothing else went out: one create, one release that goes with it")

-- attach a scope to a weapon in our bag: the scope is used up, the variant replaces the weapon (canted irons' wrapper
-- gives its irons back first)
local se_a, wpn_a = spawn("wpn_test", nil, 0, { kind = "weapon" })
local _, scope_l = spawn("scope_a", nil, 0)
NOW = NOW + 3000
okl = act(item_weapon.attach_scope, scope_l, wpn_a)
rq = clone_of(se_a.id)
check(okl and rq ~= nil and SE[rq.lease] ~= nil and not destroyed(se_a.id) and HUD == nil and all_leased(),
	"attach a scope: the scoped variant is created at once under a leased id and replaces the weapon (its release goes "
	.. "with the clone), every create carries an id")
-- C6 (2026-11-08): the addon's release waits for the host's answer to the clone (a refusal would lose it)
check(not destroyed(scope_l:id()), "the scope's release waits for the host's answer to the clone")
REQ = {}
host_ok(rq.lease)
SendScriptCallback("actor_on_update")
check(destroyed(scope_l:id()) and #REQ == 1, "the host's Ok: the attached scope is used up (released) once")

-------------------------------------------------------------------------------
-- 2026-11-08 live report (GAMMA, stable 41.4): a client could not fit an upgrade kit (PP Vityaz), the host could. A kit
-- is a scope-style addon (mod_system_weapon_addons_upg_kits.ltx, 3DSS weapon_kit) whose variant names itself in
-- parent_section: wpn_vityaz + vitup = wpn_vityaz_vitup. The engine refused that clone (coop_requests.cpp lua_clone /
-- clone_variant, tests\test_id_lease.cpp lease_addon_variant); here: what the kit's way does once the clone goes.
-------------------------------------------------------------------------------
print("-- C6: an upgrade kit on a client - used up once, after the host's Ok; kept on a refusal")
INI.wpn_vk = { parent_section = "wpn_vk", scopes = "scope_a, vitup", class = "WP_AK74" }
INI.wpn_vk_vitup = { parent_section = "wpn_vk_vitup", scopes = "scope_a", class = "WP_AK74" }
INI.wpn_vk_scope_a = { parent_section = "wpn_vk", scopes = "scope_a, vitup", class = "WP_AK74" }
INI.vitup = {}
local FIT_WAIT = "being fitted"
local FIT_REFUSED = "did not accept"
-- the host refuses the clone `id`: the engine takes it back here (rollback_leased), the weapon it replaced stays
local function host_refused(id)
	PENDING[id] = nil
	for src, cl in pairs(CLONE_SOURCE) do
		if cl == id then CLONE_SOURCE[src] = nil end
	end
	SE[id], OBJ[id] = nil, nil
end
local se_k1, wpn_k1 = spawn("wpn_vk", nil, 0, { kind = "weapon" })
local se_k2, wpn_k2 = spawn("wpn_vk", nil, 0, { kind = "weapon" })
local _, kit1 = spawn("vitup", nil, 0)
NOW = NOW + 3000
okl = act(item_weapon.attach_scope, kit1, wpn_k1)
local k1 = clone_of(se_k1.id)
check(okl and k1 ~= nil and k1.sec == "wpn_vk_vitup" and PENDING[k1.lease] and SE[k1.lease] ~= nil and HUD == nil
	and all_leased(), "a kit on a client: the kit's variant is here at once under a leased id, its create waits for the host")
check(not destroyed(kit1:id()) and count("destroy") == 0 and count("with_clone") == 1,
	"the kit's release waits for the host's answer (no release request; the old weapon's release goes with the clone)")
NOW = NOW + 3000
local okw = act(item_weapon.attach_scope, kit1, wpn_k2)
check(okw and #REQ == 0 and clone_of(se_k2.id) == nil and HUD ~= nil and HUD:find(FIT_WAIT, 1, true) ~= nil,
	"the same kit onto another weapon while it waits: refused before any world call, a message (one kit, two weapons)")
REQ = {}
SendScriptCallback("actor_on_update")
check(#REQ == 0 and not destroyed(kit1:id()), "no answer yet: the kit stays")
host_ok(k1.lease)
SendScriptCallback("actor_on_update")
check(destroyed(kit1:id()) and #REQ == 1 and SE[se_k1.id] == nil and SE[k1.lease] ~= nil,
	"the host's Ok (the old weapon went with the clone): the kit is used up, one release")
SendScriptCallback("actor_on_update")
check(#REQ == 1, "and only once")

-- the host refuses the clone: the weapon stays as it was, so does the kit, and the player is told
local _, kit2 = spawn("vitup", nil, 0)
NOW = NOW + 3000
okl = act(item_weapon.attach_scope, kit2, wpn_k2)
local k2 = clone_of(se_k2.id)
check(okl and k2 ~= nil and PENDING[k2.lease] and not destroyed(kit2:id()), "a second kit: its variant waits for the host")
REQ, HUD = {}, nil
host_refused(k2.lease)
NOW = NOW + 3000
SendScriptCallback("actor_on_update")
check(#REQ == 0 and SE[kit2:id()] ~= nil and SE[se_k2.id] ~= nil and HUD ~= nil and HUD:find(FIT_REFUSED, 1, true) ~= nil,
	"the host refused the clone: the weapon is as it was, the kit stays (not released), the player is told")
HUD = nil
NOW = NOW + 3000
SendScriptCallback("actor_on_update")
check(#REQ == 0 and HUD == nil, "the refusal is told once, nothing is released later")
NOW = NOW + 3000
okl = act(item_weapon.attach_scope, kit2, wpn_k2)
local k3 = clone_of(se_k2.id)
check(okl and k3 ~= nil and k3.lease ~= k2.lease and HUD == nil, "the kept kit can be fitted again")
host_ok(k3.lease)
SendScriptCallback("actor_on_update")
check(destroyed(kit2:id()), "and is used up after the host's Ok")

-- the host's Ok without the old weapon's destroy here (its destroy failed on the host): the kit goes after the wait
local se_k4, wpn_k4 = spawn("wpn_vk", nil, 0, { kind = "weapon" })
local _, kit4 = spawn("vitup", nil, 0)
NOW = NOW + 3000
okl = act(item_weapon.attach_scope, kit4, wpn_k4)
local k4 = clone_of(se_k4.id)
check(okl and k4 ~= nil, "a third kit: its variant waits for the host")
PENDING[k4.lease], CLONE_SOURCE[se_k4.id] = nil, nil -- answered Ok, the old weapon still here
REQ = {}
NOW = NOW + 3000
SendScriptCallback("actor_on_update")
check(#REQ == 0 and not destroyed(kit4:id()), "answered, the clone and the old weapon both here: the kit waits a while")
NOW = NOW + 60000
SendScriptCallback("actor_on_update")
check(destroyed(kit4:id()) and #REQ == 1, "after the wait the clone is still here: the kit is used up (never two)")

-- a clone the host has not answered for long (its budget queue): the engine's own book decides, the kit waits for it
local se_k5, wpn_k5 = spawn("wpn_vk", nil, 0, { kind = "weapon" })
local _, kit5 = spawn("vitup", nil, 0)
NOW = NOW + 3000
okl = act(item_weapon.attach_scope, kit5, wpn_k5)
local k5 = clone_of(se_k5.id)
REQ, HUD = {}, nil
NOW = NOW + 120000
SendScriptCallback("actor_on_update")
check(okl and k5 ~= nil and #REQ == 0 and not destroyed(kit5:id()) and HUD == nil,
	"unanswered after two minutes: the kit is neither used up nor given up")
host_refused(k5.lease) -- the engine took the create back (no answer after its resends)
SendScriptCallback("actor_on_update")
check(#REQ == 0 and SE[kit5:id()] ~= nil and HUD ~= nil and HUD:find(FIT_REFUSED, 1, true) ~= nil,
	"then taken back: the kit stays, the player is told")

-- the host's Ok, and a sight put on the new variant at once: that variant is replaced by its own clone too before this
-- machine looks - the old weapon gone says the host made the kit's clone
local se_k6, wpn_k6 = spawn("wpn_vk", nil, 0, { kind = "weapon" })
local _, kit6 = spawn("vitup", nil, 0)
NOW = NOW + 3000
okl = act(item_weapon.attach_scope, kit6, wpn_k6)
local k6 = clone_of(se_k6.id)
check(okl and k6 ~= nil, "a kit whose variant gets a sight at once")
host_ok(k6.lease)
SE[k6.lease], OBJ[k6.lease] = nil, nil -- released with the sight's clone
REQ, HUD = {}, nil
SendScriptCallback("actor_on_update")
check(destroyed(kit6:id()) and HUD == nil, "the old weapon is gone: the kit is used up, no refusal told")

-- no ALife on this machine for a moment (a level change): nothing is decided, then it is
local _, kit7 = spawn("vitup", nil, 0)
local se_k7, wpn_k7 = spawn("wpn_vk", nil, 0, { kind = "weapon" })
NOW = NOW + 3000
okl = act(item_weapon.attach_scope, kit7, wpn_k7)
local k7 = clone_of(se_k7.id)
host_refused(k7.lease)
local with_alife = alife
alife = function() error("no ALife") end
REQ, HUD = {}, nil
SendScriptCallback("actor_on_update")
alife = with_alife
check(okl and k7 ~= nil and #REQ == 0 and HUD == nil, "no ALife: the kit waits, nothing told")
SendScriptCallback("actor_on_update")
check(#REQ == 0 and SE[kit7:id()] ~= nil and HUD ~= nil and HUD:find(FIT_REFUSED, 1, true) ~= nil,
	"the ALife back: the refusal is seen, the kit stays")

-- detach (aaaa_script_fixes_mp's detach): the scope comes back, the bare weapon replaces the scoped one
local se_d, wpn_d = spawn("wpn_test_scope_a", nil, 0, { kind = "weapon" })
NOW = NOW + 3000
okl = act(item_weapon.detach_scope, wpn_d)
rq = clone_of(se_d.id)
check(okl and rq ~= nil and rq.sec == "wpn_test" and count("spawn", "scope_a") == 1 and spawn_of("scope_a").lease ~= nil
	and not destroyed(se_d.id) and HUD == nil and all_leased(),
	"detach a scope: the scope and the bare weapon are created at once under leased ids, the scoped weapon goes with "
	.. "the clone")

if GAMMA then
	local se_w2, wpn_w2 = spawn("wpn_test_scope_a", nil, 0, { kind = "weapon" })
	NOW = NOW + 3000
	okl = act(wheel.Detach, wheel, wpn_w2)
	rq = clone_of(se_w2.id)
	check(okl and rq ~= nil and not destroyed(se_w2.id) and HUD == nil and all_leased(),
		"Quick Action Wheel detach with ids: done as in single player")
end

-- a weapon outside our bag (a stash): the clone could not take an id (it goes where the weapon is), refused as before
local _, stash_l = spawn("box_x", nil, nil, { kind = "box" })
local se_s, wpn_s = spawn("wpn_test", nil, stash_l:id(), { kind = "weapon" })
NOW = NOW + 3000
check(refused(item_weapon.attach_scope, scope_a, wpn_s), "a weapon in a stash: refused before any world call, a message")
NOW = NOW + 3000
check(refused(alife_clone_weapon, se_s, "wpn_test_scope_a"), "its clone through the backstop: refused too")

-- no ids (right after joining, before the host's lease): refused as before
local _, wpn_n = spawn("wpn_test", nil, 0, { kind = "weapon" })
refill(2)
NOW = NOW + 3000
check(refused(item_weapon.attach_scope, scope_a, wpn_n), "fewer ids than a swap may take: refused, a message")
refill(48)

-- round 1 (review C1): put a scope on and take it off at once, the clone still waiting for the host (its budget queue):
-- the second swap is refused before the mod creates the scope (else: the detach's clone refused, the scope made - a
-- duplicate); so is a second swap of the old weapon, which the first clone replaces
local se_c, wpn_c = spawn("wpn_test", nil, 0, { kind = "weapon" })
local _, scope_c = spawn("scope_a", nil, 0)
NOW = NOW + 3000
okl = act(item_weapon.attach_scope, scope_c, wpn_c)
local x = clone_of(se_c.id)
check(okl and x ~= nil and PENDING[x.lease], "a scope on: the scoped variant is here, its create waits for the host")
local wpn_x = OBJ[x.lease]
NOW = NOW + 3000
check(refused(item_weapon.detach_scope, wpn_x), "and off at once: refused before any world call (no scope created), "
	.. "a message")
NOW = NOW + 3000
check(refused(item_weapon.attach_scope, scope_a, wpn_c), "a second swap of the old weapon (a clone replaces it): refused")
NOW = NOW + 3000
check(refused(alife_clone_weapon, SE[x.lease], "wpn_test"), "the backstop on the waiting clone: refused")
host_ok(x.lease)
NOW = NOW + 3000
okl = act(item_weapon.detach_scope, wpn_x)
check(okl and clone_of(x.lease) ~= nil and count("spawn", "scope_a") == 1 and HUD == nil,
	"after the host's Ok the scope comes off as in single player")

-- I1 with an id: register answers the item, with its condition
NOW = NOW + 3000
local okc1, made = act(alife_create_item, "batt_x", db.actor, { cond = 0.4 })
r = spawn_of("batt_x")
check(okc1 and made ~= nil and made.id == r.lease and SE[made.id] ~= nil and r.cond == 0.4 and #REQ == 1,
	"alife_create_item(.., db.actor, {cond = 0.4}) with an id: the battery itself comes back (was nil), condition 0.4")
-- a plain create into the own bag answers the item at once too
INI.food_x = {}
local okc2, made2 = act(alife_create_item, "food_x", db.actor)
check(okc2 and made2 ~= nil and made2.id ~= 65535 and SE[made2.id] ~= nil and spawn_of("food_x").lease == made2.id,
	"a plain create into the own bag answers the item at once (bind_item's func_separate, relocate_item_to_actor: "
	.. "their next line indexes it)")

MODE = "host"
REQ = {}
local se_h = spawn("wpn_test", nil, 0, { kind = "weapon" })
local new_h = alife_clone_weapon(se_h, "wpn_test_scope_a")
check(new_h ~= nil and SE[se_h.id] == nil and coop.lease_ids() == 0,
	"on the host the guard and the lease stay out: the stock swap")
MODE = "client"
alife, alife_release = base_alife, base_release

-------------------------------------------------------------------------------
-- C5, C6: what a client's copy must not do
-------------------------------------------------------------------------------
print("-- C5: a pack of _bad rounds put into a box")
function GO:ammo_get_count() return self._rounds or 0 end
function GO:ammo_box_size() return 30 end
function GO:ammo_set_count(n) self._rounds = n end
local function is_box(o) return o and o._kind == "box" end
IsInvbox = is_box
_NO_DAMAGED_AMMO = true
-- alife:create_ammo and alife:create on a client: the parent must be ours (coop_calls.h own_spawn), else refused
local base_create = alife_create_item
function alife_create_item(section, owner, t)
	if owner:id() ~= 0 and not owned(owner:id()) then
		REQ[#REQ + 1] = { kind = "refused_spawn", sec = section }
		return nil
	end
	return base_create(section, owner, t)
end
INI.ammo_test_bad, INI.ammo_test = {}, {}
local _, ammo_box = spawn("inv_box", vec3(1, 2, 4))
ammo_box._kind = "box"
local function bad_pack(rounds)
	local _, pack = spawn("ammo_test_bad", nil, 0) -- a move to a box waits for the host: here it is still ours
	pack._rounds = rounds
	return pack
end
if GAMMA then
	item_weapon.string_find, item_weapon.string_gsub = string.find, string.gsub
	load(build_script("gamma", "item_weapon"), { "function ammo_aggregation(obj, npc)" }, "item_weapon")
	local pack = bad_pack(20)
	ok = act(item_weapon.ammo_aggregation, pack, ammo_box)
	check(ok and destroyed(pack:id()) and count("refused_spawn", "ammo_test") == 1,
		"bug (documented): the release goes to the host, which took the pack into the box (destroy_check: allowed there), "
		.. "the new pack into the box is refused: the pack is lost")
	NOW = NOW + 3000
	SendScriptCallback("actor_on_update")
	pack = bad_pack(20)
	ok = act(item_weapon.ammo_aggregation, pack, ammo_box)
	check(ok and #REQ == 0, "with the guard: a box is not this machine's, nothing is asked, the pack stays as it is")
	ok = act(item_weapon.ammo_aggregation, pack)
	check(ok and destroyed(pack:id()) and count("spawn", "ammo_test") == 1, "the own inventory goes on as in the stock")
	local mine = bad_pack(20)
	ok = act(item_weapon.ammo_aggregation, mine, db.actor)
	check(ok and destroyed(mine:id()) and count("spawn", "ammo_test") == 1, "the actor given by name too")
	MODE = "host"
	REQ = {}
	check(pcall(item_weapon.ammo_aggregation, bad_pack(20), ammo_box), "the host's own box runs the stock")
	MODE = "client"
else
	print("-- skipped: no GAMMA scripts")
end
alife_create_item = base_create

print("-- a dying NPC's items: a client's copy needs the stock's wear")
local KEEP = 0
death_manager = { decide_items_to_keep = function() KEEP = KEEP + 1 end }
NOW = NOW + 3000
SendScriptCallback("actor_on_update")
death_manager.decide_items_to_keep({})
check(KEEP == 1, "on a client it runs: nothing else wears the weapon of its copy, which spawned whole")

print("-- texts: st_coop_mods.xml (eng, rus; windows-1251) and the script's fallbacks")
local function read_raw(p)
	local fh = io.open(p, "rb")
	if not fh then return nil end
	local s = fh:read("*a")
	fh:close()
	return s
end
local src = read_raw(assert(our_file("scripts", "coop_mods_guard.script"))) or ""
local ids = {}
for id in src:gmatch('{%s*"(st_coop_guard_[%w_]+)"') do ids[#ids + 1] = id end
local function uniform_line_ends(text)
	local _, crlf = text:gsub("\r\n", "")
	local _, lf = text:gsub("\n", "")
	return crlf == 0 or crlf == lf
end
check(#ids == 8, "the guard asks for 8 texts")
local HEADER = '<?xml version="1.0" encoding="windows-1251"?>'
for _, lang in ipairs({ "eng", "rus" }) do
	local raw = read_raw(assert(our_file("configs", "text/" .. lang .. "/st_coop_mods.xml"))) or ""
	check(raw:sub(1, #HEADER) == HEADER and uniform_line_ends(raw),
		lang .. ": windows-1251 header, uniform line ends")
	for _, id in ipairs(ids) do
		local text = raw:match('<string id="' .. id .. '">%s*<text>(.-)</text>')
		check(text ~= nil and #text > 0, lang .. ": " .. id .. " has a text")
		if text and lang == "eng" then
			check(src:find('"' .. id .. '",%s*"' .. text:gsub("%p", "%%%0") .. '"') ~= nil,
				"eng: " .. id .. " is the script's fallback")
		elseif text then
			check(text:find("[\192-\255]") ~= nil and not text:find("[\208\209][\128-\191]"),
				"rus: " .. id .. " is cp1251 Cyrillic, not UTF-8")
		end
	end
end
done("MODS GUARD")
