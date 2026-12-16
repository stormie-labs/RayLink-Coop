-- Garbage Transition Point in Rostok CLOSER (lc_custom) through coop_npc_logic's own-player rule and the mod's adapter
-- (coop_mods_lc_custom). The mod's two shortcut objects run the logic of its configs\scripts\lc_base.ltx: once "the actor"
-- stands within 10 m, lc_custom.teleport_actor moves db.actor and changes the level. Per answer set:
--   hostplay   the co-op host's copy fires for the host alone, never when a client walks up; the client's own copy fires
--              for him (his level change then meets the engine's host-only refusal);
--   srv_map    a map server's copy never fires (its actor is a ghost); a server client's copy fires for him;
--   srv_world  the world server's copy never fires;
--   none       single player: the stock logic, the mod's own way.
-- The mod's wait section switches to a section of no scheme (on_timer = 5000| ph_i@idle): 5 s after firing the object's
-- logic stops. In a session a playing process re-arms it once its player has left the shortcut's reach (he walks into it
-- again, and is not put back on the point while he stands there); single player keeps the mod's behaviour. Not shipped.
local modes = dofile("tests/lua/support/modes.lua")
dofile("tests/lua/support/harness_npc.lua")
dofile("tests/lua/support/script_sets.lua")
local set = modes.names()[1]
local BS = string.char(92)
local ADAPTER = "coop_mods_lc_custom"
local STYPE_ITEM = 8
local CLIENT = { actor_is_player = function() return true end, decides_world = function() return false end,
	leads_here = function() return false end, is_player_mirror = function() return true end }

-- The mod's logic file as the build ships it.
local function logic_ini()
	local path = build_input_dir("gamma") .. BS .. ".." .. BS .. "configs" .. BS .. "scripts" .. BS .. "lc_base.ltx"
	local fh = assert(io.open(path, "r"), "the build's configs\\scripts\\lc_base.ltx: " .. path)
	local data, cur = {}, nil
	for line in fh:lines() do
		line = line:gsub(";.*$", "")
		local sec = line:match("^%s*%[([^%]]+)%]")
		if sec then
			cur = {}
			data[sec] = cur
		elseif cur then
			local k, v = line:match("^%s*([^=]-)%s*=%s*(.-)%s*$")
			if k and k ~= "" then cur[#cur + 1] = { k, v } end
		end
	end
	fh:close()
	return make_ini(data)
end
local LOGIC = logic_ini()
check(LOGIC:r_string_ex("ph_idle@wait", "on_timer") == "5000| ph_i@idle", "the build's wait section still names ph_i@idle")
check((LOGIC:r_string_ex("ph_idle@idle", "on_info") or ""):find("{=dist_to_actor_le(10)}", 1, true) == 1,
	"the build's shortcut reaches 10 m (the adapter re-arms beyond it)")

-- A real mod script in a machine, loaded the way the engine loads a script module.
local function load_mod(M, name)
	local fh = assert(io.open(build_script("gamma", name), "r"))
	local src = fh:read("*a")
	fh:close()
	local header = "local this = {} " .. name .. " = this setmetatable(this, {__index = _G}) setfenv(1, this) "
	local f = assert(loadstring(header .. src, "@" .. name .. ".script"))
	setfenv(f, M.env)
	f()
	return M.env[name]
end

-- The stock pieces the shortcut's logic runs through (Anomaly 1.5.2): parse_func_params (xr_logic.script:664-676) and the
-- condlist grammar "{=cond(args)} %=effect(args)% section", pick_section_from_condlist (:365-501, kind 3 conditions and
-- effects), try_switch_to_another_section for on_info and on_timer (:537-617), switch_to_section (:503-531) and
-- activate_by_section (:167-272: a section of a scheme the item stype has not stops the logic), determine_section_to_activate
-- (:123-151) and initialize_obj (:1252-1275); xr_effects.script (xr_effects_addon.script:6-22); dist_to_actor_le
-- (G.A.M.M.A.'s xr_conditions.script); generic_physics_binder:update (bind_physic_object.script:45-55) with ph_idle's
-- action_idle:update (ph_idle.script:17-28).
local function params(s)
	local t = {}
	for p in s:gmatch("[^:]+") do t[#t + 1] = tonumber(p) or p end
	return t
end
local function parse_condlist(src)
	local list = {}
	for part in src:gmatch("[^,]+") do
		local conds, fx = {}, {}
		for body in part:gmatch("{(.-)}") do
			for name, args in body:gmatch("=([%w_]+)%(([^)]*)%)") do conds[#conds + 1] = { name, 3, params(args) } end
		end
		for body in part:gmatch("%%(.-)%%") do
			for name, args in body:gmatch("=([%w_]+)%(([^)]*)%)") do fx[#fx + 1] = { name, 3, params(args) } end
		end
		local section = part:gsub("{.-}", ""):gsub("%%.-%%", ""):match("^%s*(.-)%s*$")
		list[#list + 1] = { section, conds, fx }
	end
	return list
end
local function switch_conditions(ini, section)
	local lst = {}
	for i = 0, ini:line_count(section) - 1 do
		local _, id, value = ini:r_line(section, i)
		if id == "on_info" then
			lst[#lst + 1] = { name = id, condlist = parse_condlist(value) }
		elseif id == "on_timer" then
			local n, rest = value:match("^%s*(%d+)%s*|(.*)$")
			lst[#lst + 1] = { name = id, v1 = tonumber(n), condlist = parse_condlist(rest) }
		else
			error("the shortcut's logic has a switch this test does not model: " .. tostring(id))
		end
	end
	return lst
end
local ITEM_SCHEMES = { ph_idle = true }

local function stock(M)
	local E = M.env
	M.changes, M.inited = {}, {}
	E.modules = { stype_restrictor = 4, stype_item = STYPE_ITEM }
	E.VEC_ZERO = vec(0, 0, 0)
	E.SIMBOARD = { smarts_by_names = { gar_smart_terrain_5_2 = { m_game_vertex_id = 101 },
		bar_zastava_dogs_lair = { m_game_vertex_id = 202 } } }
	E.level.vertex_id = function() return 7 end
	E.story_objects = { object_id_by_story_id = {} }
	E.get_story_object_id = function(story_id) return story_id and E.story_objects.object_id_by_story_id[story_id] end
	E.ini_sys = { section_exist = function(_, s) return s == "lc_garbage_bar" or s == "lc_bar_garbage" end }
	E.getFS = function() return { exist = function() return nil end } end
	E.ChangeLevel = function(pos, lvid, gvid, angle, anim)
		M.changes[#M.changes + 1] = { x = pos.x, z = pos.z, gvid = gvid, anim = anim }
	end
	M.ticks = {}
	E.coop_route = { every = function(ms, fn, eligible)
		M.ticks[#M.ticks + 1] = { ms = ms, fn = fn, eligible = eligible }
		return true
	end }
	E.xr_effects = {
		script = function(a, b, c)
			local args = {}
			for i = 3, #c do args[i - 2] = c[i] end
			E[c[1]][c[2]](a, b, args)
		end,
	}
	E.xr_conditions = {
		dist_to_actor_le = function(actor, npc, p)
			local d = p[1]
			return d and npc:position():distance_to_sqr(actor:position()) <= tonumber(d) ^ 2
		end,
	}
	local xl = {}
	E.xr_logic = xl
	function xl.pick_section_from_condlist(obj, npc, condlist)
		for _, cond in ipairs(condlist or {}) do
			local met = true
			for _, c in ipairs(cond[2]) do
				if not E.xr_conditions[c[1]](obj, npc, c[3]) then
					met = false
					break
				end
			end
			if met then
				for _, fx in ipairs(cond[3]) do E.xr_effects[fx[1]](obj, npc, fx[3]) end
				return cond[1] or ""
			end
		end
	end
	function xl.activate_by_section(npc, ini, section, gulag, loading)
		local st = E.db.storage[npc:id()]
		if not loading then st.activation_time = E.time_global() end
		if section == "nil" then
			st.active_section, st.active_scheme = nil, nil
			return
		end
		local scheme = section:gsub("@.*", "")
		if not ITEM_SCHEMES[scheme] then return end
		st[scheme] = st[scheme] or {}
		st[scheme].ini = ini
		st[scheme].logic = switch_conditions(ini, section)
		st.active_section, st.active_scheme = section, scheme
	end
	function xl.switch_to_section(npc, ini, section)
		if section == "" or section == nil then return false end
		local st = E.db.storage[npc:id()]
		if st.active_section == section then return false end
		st.active_section, st.active_scheme = nil, nil
		E.xr_logic.activate_by_section(npc, ini, section, "", false)
		return true
	end
	function xl.try_switch_to_another_section(npc, st, actor)
		if not actor then return end
		local switched = false
		for _, c in pairs(st.logic or {}) do
			if c.name == "on_info" then
				switched = E.xr_logic.switch_to_section(npc, st.ini,
					E.xr_logic.pick_section_from_condlist(actor, npc, c.condlist))
			elseif c.name == "on_timer" then
				if E.time_global() >= E.db.storage[npc:id()].activation_time + c.v1 then
					switched = E.xr_logic.switch_to_section(npc, st.ini,
						E.xr_logic.pick_section_from_condlist(actor, npc, c.condlist))
				end
			end
			if switched == true then break end
		end
		return switched
	end
	function xl.determine_section_to_activate(npc, ini, section_logic, actor)
		if not (ini and ini:section_exist(section_logic)) then return "nil" end
		return ini:r_string_ex(section_logic, "active") or "nil"
	end
	function xl.initialize_obj(obj, st, loaded, actor, stype)
		st.stype, st.ini, st.section_logic = stype, obj._logic, "logic"
		local section = E.xr_logic.determine_section_to_activate(obj, st.ini, "logic", actor)
		E.xr_logic.activate_by_section(obj, st.ini, section, "", true)
	end
	function xl.save_obj() end
	function xl.parse_func_params(s) return params(s) end
end

-- A machine with the facade under the set, Core's logic, the real mod script and (when it is in the set) its adapter.
local function boot(M, name, overrides)
	local E = M.env
	E.coop_mode = load_script(M, "coop_mode")
	modes.install(E.coop_mode, name, overrides)
	load_script(M, "coop_mods_core")
	stock(M)
	E.coop_npc_players = load_script(M, "coop_npc_players")
	E.coop_npc_logic = load_script(M, "coop_npc_logic")
	E.lc_custom = load_mod(M, "lc_custom")
	E.coop_npc_logic.on_game_start()
	if our_file("scripts", ADAPTER .. ".script") then load_script(M, ADAPTER).on_game_start() end
	return E
end

-- Both shortcuts as lc_custom.actor_on_first_update places them; the binder's storage as generic_physics_binder:__init.
local function shortcuts(M)
	local E = M.env
	local function spawn(id, section, x, y, z)
		local obj = M.add(make_obj(id, x, y, z, { _section = section, _name = section, _logic = LOGIC }))
		E.db.storage[id] = {}
		E.story_objects.object_id_by_story_id[section] = id
		return obj
	end
	return spawn(300, "lc_garbage_bar", -30, 5, 245), spawn(301, "lc_bar_garbage", 279, 1, -63)
end

-- One shedule tick of the object's binder (first one initializes the logic), then a frame later.
local function update(M, obj)
	local E = M.env
	local st = E.db.storage[obj:id()]
	if not M.inited[obj:id()] then
		M.inited[obj:id()] = true
		E.xr_logic.initialize_obj(obj, st, false, E.db.actor, STYPE_ITEM)
	end
	if st.active_section ~= nil then
		E.xr_logic.try_switch_to_another_section(obj, st[st.active_scheme], E.db.actor)
	end
	NOW = NOW + 1
end

-- The periodic ticks the adapter registered (coop_route.every), as the router runs them.
local function tick(M)
	for _, t in ipairs(M.ticks) do
		if not t.eligible or t.eligible() then t.fn() end
	end
end

local function section_of(M, obj) return M.env.db.storage[obj:id()].active_section end
local function at(o, x, y, z) o._pos = vec(x, y, z) end

-- The whole cycle on a process whose own player stands at the shortcut: it fires once, its 5 s run out, then what
-- happens next on that process.
local function wait_out(M, obj)
	NOW = NOW + 5000
	update(M, obj)
end

local function adapter_present(E)
	check(our_file("scripts", ADAPTER .. ".script") ~= nil, set .. ": the adapter is in the build's set")
	check(type(E.coop_npc_logic.add_own_player_rule) == "function", set .. ": Core declares add_own_player_rule")
end

print("== lc_custom shortcuts, answer set " .. set)
reset_world()
if set == "hostplay" then
	local H = machine("host", 0, { [1] = 500 })
	local C = machine("client", 1, { [0] = 500 })
	local HE = boot(H, "hostplay")
	local CE = boot(C, "hostplay", CLIENT)
	adapter_present(HE)
	local hg, hb = shortcuts(H)
	local cg = shortcuts(C)
	-- On the host: the host far away, the client's character 5 m from the Garbage shortcut.
	local proxy = H.add(make_obj(500, -30, 5, 240, { _name = "client" }))
	at(HE.db.actor, 0, 0, 0)
	update(H, hg)
	update(H, hb)
	check(#H.changes == 0, "hostplay: a client within 10 m does not fire the host's copy (no level change on the host)")
	check(HE.db.actor:position().x == 0 and HE.db.actor:position().z == 0, "hostplay: the host is not moved by a client")
	check(section_of(H, hg) == "ph_idle@idle", "hostplay: the host's copy stays armed")
	-- On the client's own machine his copy reads his own actor.
	local host_proxy = C.add(make_obj(500, 0, 0, 0, { _name = "host" }))
	at(CE.db.actor, -30, 5, 240)
	update(C, cg)
	check(#C.changes == 1 and C.changes[1].gvid == 202 and C.changes[1].x == 260,
		"hostplay: the client's own copy fires for him and asks for the Bar (the engine refuses it to a co-op client)")
	check(CE.db.actor:position().z == 245, "hostplay: the mod puts the client on its point, as in single player")
	-- The host walks up himself: his copy fires for him, as in single player.
	at(HE.db.actor, -30, 5, 238)
	at(proxy, 500, 0, 500)
	update(H, hg)
	check(#H.changes == 1 and H.changes[1].gvid == 202 and H.changes[1].x == 260 and H.changes[1].anim == true,
		"hostplay: the host's own approach fires his copy and asks the engine for the group's trip")
	check(HE.db.actor:position().z == 245 and section_of(H, hg) == "ph_idle@wait", "hostplay: the host is put on the point")
	-- The trip waits for the group: 5 s later the mod's wait section names no scheme.
	wait_out(H, hg)
	check(section_of(H, hg) == nil, "hostplay: the mod's on_timer stops the logic 5 s after it fired (stock)")
	tick(H)
	update(H, hg)
	check(section_of(H, hg) == nil and #H.changes == 1,
		"hostplay: while the host stands on it, the stopped shortcut stays stopped (he is not put back on the point)")
	at(HE.db.actor, -30, 5, 230)
	tick(H)
	check(section_of(H, hg) == "ph_idle@idle", "hostplay: once the host is out of its reach, his process re-arms it")
	at(HE.db.actor, -30, 5, 238)
	update(H, hg)
	check(#H.changes == 2, "hostplay: walking into it again, the host's copy fires again as the mod means it to")
	-- The client's copy, refused by the engine, stops too and is re-armed on his machine once he walks off.
	wait_out(C, cg)
	check(section_of(C, cg) == nil, "hostplay: the client's copy stops 5 s after it fired (stock)")
	tick(C)
	update(C, cg)
	check(section_of(C, cg) == nil and #C.changes == 1, "hostplay: standing on it, the client is not refused again and again")
	at(CE.db.actor, 500, 0, 500)
	tick(C)
	check(section_of(C, cg) == "ph_idle@idle", "hostplay: the client's process re-arms his copy once he walked off")
	update(C, cg)
	check(#C.changes == 1, "hostplay: away from it, the client's copy waits")
	-- The Bar shortcut: the host's copy fires for the host only, too.
	at(HE.db.actor, 0, 0, 0)
	at(proxy, 279, 1, -60)
	update(H, hb)
	check(#H.changes == 2 and section_of(H, hb) == "ph_idle@idle", "hostplay: a client at the Bar shortcut does not fire the host's copy")
	check(host_proxy ~= nil, "hostplay: the client sees the host's character")
	-- Story items can be absent from the ordinary story-object index.
	HE.story_objects.object_id_by_story_id.lc_bar_garbage = nil
	HE.story_objects.item_object_id_by_story_id = { lc_bar_garbage = hb:id() }
	at(HE.db.actor, 279, 1, -60)
	update(H, hb)
	check(#H.changes == 3 and section_of(H, hb) == "ph_idle@wait", "an item-only gate still starts its first trip")
	wait_out(H, hb)
	-- A stale story ID can point to another object after a level reload.
	local original = hb._section
	hb._section = "different_object"
	tick(H)
	check(section_of(H, hb) == nil, "a reused item id does not restart unrelated logic")
	hb._section = original
	tick(H)
	check(section_of(H, hb) == "ph_idle@idle", "the Bar return point outside the gate permits a fresh visit after cancellation")
	at(HE.db.actor, 279, 1, -60)
	update(H, hb)
	check(#H.changes == 4, "a second visit to the item-only gate starts another trip")
elseif set == "srv_map" then
	local S = machine("host", 0x101, { [1] = 501 })
	local SC = machine("client", 1, {})
	local SE = boot(S, "srv_map")
	local CE = boot(SC, "srv_map", CLIENT)
	adapter_present(SE)
	local sg = shortcuts(S)
	local cg = shortcuts(SC)
	-- The map server's ghost and the player's character both stand at the Garbage shortcut.
	S.add(make_obj(501, -30, 5, 240, { _name = "player" }))
	at(SE.db.actor, -30, 5, 244)
	update(S, sg)
	update(S, sg)
	check(#S.changes == 0, "srv_map: a player within 10 m does not fire the map server's copy (no level change there)")
	check(SE.db.actor:position().z == 244, "srv_map: the map server's ghost is not moved")
	check(section_of(S, sg) == "ph_idle@idle", "srv_map: the map server's copy stays armed and quiet")
	tick(S)
	check(section_of(S, sg) == "ph_idle@idle" and #S.changes == 0, "srv_map: the map server's ticks change nothing")
	-- The server client's own copy fires for him: his own trip.
	at(CE.db.actor, -30, 5, 240)
	update(SC, cg)
	check(#SC.changes == 1 and SC.changes[1].gvid == 202 and SC.changes[1].anim == true,
		"srv_map: the server client's own copy fires for him and asks for his own trip")
	wait_out(SC, cg)
	at(CE.db.actor, 0, 0, 0)
	tick(SC)
	check(section_of(SC, cg) == "ph_idle@idle", "srv_map: a server client's stopped copy is re-armed on his machine once he left")
elseif set == "srv_world" then
	local W = machine("host", 0, { [1] = 501 })
	local WE = boot(W, "srv_world")
	adapter_present(WE)
	local wg = shortcuts(W)
	-- Even with a player's character and the ghost online at the shortcut, the world server never fires it.
	W.add(make_obj(501, -30, 5, 240, { _name = "player" }))
	at(WE.db.actor, -30, 5, 244)
	update(W, wg)
	update(W, wg)
	tick(W)
	check(#W.changes == 0 and WE.db.actor:position().z == 244 and section_of(W, wg) == "ph_idle@idle",
		"srv_world: the world server's copy never fires and its ghost is not moved")
else
	local N = machine("single", 9, {})
	local NE = boot(N, "none")
	adapter_present(NE)
	local ng = shortcuts(N)
	at(NE.db.actor, 0, 0, 0)
	update(N, ng)
	check(#N.changes == 0 and section_of(N, ng) == "ph_idle@idle", "none: far from it, nothing fires")
	at(NE.db.actor, -30, 5, 240)
	update(N, ng)
	check(#N.changes == 1 and N.changes[1].gvid == 202 and N.changes[1].anim == true and NE.db.actor:position().z == 245,
		"none: single player fires it for the player as the mod does")
	wait_out(N, ng)
	at(NE.db.actor, 0, 0, 0)
	tick(N)
	check(section_of(N, ng) == nil, "none: single player keeps the mod's own logic (it stops after the wait)")
end

-- The mod absent: a fresh adapter registers no rule and says nothing loud.
if our_file("scripts", ADAPTER .. ".script") then
	reset_world()
	local A = machine("host", 0, { [1] = 500 })
	local AE = A.env
	AE.coop_mode = load_script(A, "coop_mode")
	modes.install(AE.coop_mode, set == "none" and "none" or "hostplay")
	load_script(A, "coop_mods_core")
	stock(A)
	AE.coop_npc_players = load_script(A, "coop_npc_players")
	AE.coop_npc_logic = load_script(A, "coop_npc_logic")
	local registered = 0
	local add = AE.coop_npc_logic.add_own_player_rule
	AE.coop_npc_logic.add_own_player_rule = function(rule)
		registered = registered + 1
		return add(rule)
	end
	load_script(A, ADAPTER).on_game_start()
	local loud = 0
	for _, line in ipairs(A.log) do
		if line:find("lc_custom", 1, true) and line:find("! ", 1, true) then loud = loud + 1 end
	end
	check(registered == 0 and #A.ticks == 0 and loud == 0, set .. ": the mod absent, the adapter registers nothing and stays quiet")
	-- The mod present without the effect its shortcuts run: the adapter says so and claims nothing.
	reset_world()
	local B = machine("host", 0, { [1] = 500 })
	local BE = B.env
	BE.coop_mode = load_script(B, "coop_mode")
	modes.install(BE.coop_mode, set == "none" and "none" or "hostplay")
	load_script(B, "coop_mods_core")
	stock(B)
	BE.coop_npc_players = load_script(B, "coop_npc_players")
	BE.coop_npc_logic = load_script(B, "coop_npc_logic")
	BE.lc_custom = load_mod(B, "lc_custom")
	BE.lc_custom.teleport_actor = nil
	local claims = 0
	local add_b = BE.coop_npc_logic.add_own_player_rule
	BE.coop_npc_logic.add_own_player_rule = function(rule)
		claims = claims + 1
		return add_b(rule)
	end
	load_script(B, ADAPTER).on_game_start()
	local told = false
	for _, line in ipairs(B.log) do
		if line:find("! mod lc_custom changed", 1, true) and line:find("teleport_actor", 1, true) then told = true end
	end
	check(told and claims == 0 and #B.ticks == 0,
		set .. ": a mod without the shortcuts' effect is reported loudly and nothing is claimed")
end

print(("%d passed, %d failed"):format(PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
