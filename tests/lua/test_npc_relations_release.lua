-- A squad wiped out in a fight releases itself in the stock sim_squad_scripted:remove_npc (its last member gone), never
-- through remove_squad. Its relation policy (coop_npc_relations_v1) must go with it: kept, it stays in the save for good
-- (one entry per such squad, across sessions), and the update applies it every second to whatever entity gets the id next.
local modes = dofile("tests/lua/support/modes.lua")
local mode = modes.names()[1]
MODE = mode == "none" and "sp" or "host" -- single player has no session at any time
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

local function read(path)
	local f = assert(io.open(path, "r")); local s = f:read("*a"); f:close(); return s
end
local function function_source(path, first, following)
	local s = read(path)
	local a = assert(s:find(first, 1, true)); local b = assert(s:find(following, a + #first, true))
	return s:sub(a, b - 1)
end
local function module(name, source)
	local m = {}; setmetatable(m, { __index = _G }); _G[name] = m
	local f = assert(loadstring(source, "@" .. name .. ".script")); setfenv(f, m); f(); return m
end
-- G.A.M.M.A.'s squad class: its own set_squad_relation, remove_squad and remove_npc
local squad_src = (build_script("gamma", "sim_squad_scripted"))
local real_relation = function_source(squad_src, "function sim_squad_scripted:set_squad_relation(relation)", "local function reset_animation")
local real_remove = function_source(squad_src, "function sim_squad_scripted:remove_squad()", "function sim_squad_scripted:on_npc_death(")
local class = module("sim_squad_scripted", "sim_squad_scripted = {}\n" .. real_relation .. real_remove).sim_squad_scripted
is_squad_monster = {}
SIMBOARD = { squads = {}, assign_squad_to_smart = function() end }
safe_release_manager = { release = function(se) release_id(se.id) end }

make_actor()
spawn("coop_player_avatar", nil, nil, { id = PROXY, offline = true })
local writes = {}
local function clear() for k in pairs(writes) do writes[k] = nil end end
local function member(id)
	local m = spawn("stalker", nil, nil, { id = id, offline = true })
	function m:force_set_goodwill(value, target) writes[self.id .. ":" .. tostring(target)] = value end
	function m:smart_terrain_id() return 65535 end
	return m
end
local function squad(id, member_ids)
	local members = {}
	for i, mid in ipairs(member_ids) do members[i] = mid; member(mid) end
	local q = setmetatable({ id = id, player_id = "stalker" }, { __index = class })
	function q:squad_members()
		local i = 0
		return function() i = i + 1; local mid = members[i]; if mid then return { id = mid, object = SE[mid] } end end
	end
	function q:npc_count() return #members end
	function q:unregister_member(mid)
		for i = #members, 1, -1 do if members[i] == mid then table.remove(members, i) end end
	end
	function q:refresh() end
	function q:hide() end
	function q:name() return "ambush_" .. id end
	SE[id] = q
	return q
end

start_all()
modes.install(coop_mode, mode)
local R = load_script("coop_npc_relations")
R.on_game_start()
local live = mode ~= "none"

local function tick()
	NOW = NOW + 1000
	SendScriptCallback("actor_on_update")
end
local function saved()
	local data = {}
	SendScriptCallback("save_state", data)
	return data.coop_npc_relations_v1
end
local function kept(t)
	local n = 0
	for _ in pairs(type(t) == "table" and t or {}) do n = n + 1 end
	return n
end
local function removal_sent(sid)
	for _, e in ipairs(SENT) do
		if e.name == "mods.npcrel_policy" then
			local t = coop_main.decode(e.payload)
			if t and t.s == sid and t.x == true then return true end
		end
	end
	return false
end

SendScriptCallback("load_state", {})
tick()

print("-- a squad with a relation is wiped out in a fight")
local q = squad(200, { 102 })
q:set_squad_relation("enemy")
tick()
if live then
	check(writes["102:" .. PROXY] == -1000, mode .. ": the squad's relation reaches its member")
	check(kept(saved()) == 1 and saved()[200] ~= nil, mode .. ": the policy is in the save while the squad lives")
end
SENT = {}
q:remove_npc(102) -- the member's death: stock on_npc_death -> remove_npc; the last one releases the squad
check(SE[200] == nil and SE[102] == nil, mode .. ": the stock remove_npc still releases the member and the emptied squad")
if live then
	check(saved()[200] == nil, mode .. ": the released squad's policy is no longer saved")
	check(removal_sent(200), mode .. ": its removal is published, as remove_squad does")
else
	check(saved() == nil, "none: single player never writes the record")
end

print("-- the id comes back as another squad without a relation")
clear()
squad(200, { 103 })
tick()
check(writes["103:" .. PROXY] == nil, mode .. ": the dead squad's relation is not written on the new squad's member")

print("-- a squad that loses a member but not the last keeps its policy")
local big = squad(300, { 104, 105 })
big:set_squad_relation("friend")
tick()
big:remove_npc(104)
if live then
	check(SE[300] ~= nil and saved()[300] ~= nil, mode .. ": a squad with members left keeps its relation")
end

print("-- a long session: thousands of squads made hostile and wiped out")
local N = 3000
collectgarbage("collect")
local before = collectgarbage("count")
for i = 1, N do
	local s = squad(1000 + i, { 20000 + i })
	s:set_squad_relation("enemy")
	s:remove_npc(20000 + i)
	if i % 100 == 0 then SENT = {}; tick() end
end
SENT = {}
tick()
collectgarbage("collect")
local after = collectgarbage("count")
local left = kept(saved())
print(string.format("  Lua heap %.0f KB -> %.0f KB over %d squads, %d policies saved", before, after, N, left))
if live then
	check(left == 1, mode .. ": only the living squad's policy stays (" .. left .. " of " .. N + 2 .. ")")
end

done("npc relations release " .. mode)
