-- Anomaly Coop: one public home per shared helper (docs\CODE_RULES.md LUA-1, OWN-10). Each helper answers what the copies
-- it replaces answered: those copies are written out below as the oracles, as they stood in the adapters and common files,
-- and every helper is compared with them on the same inputs. The cases run under every answer set of the facade coop_mode
-- (tests\lua\support\modes.lua): hostplay is the Co-op host's process, srv_world and srv_map are the Server's world server
-- and map server, none is single player (no session). The helpers that ask the facade are compared under the set's own
-- answers and under three changed rosters (a joining and an away peer, a seat that plays nobody, a peer decided elsewhere).
-- Not shipped. Run: tools\test_lua.cmd shared_helpers
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
local modes = dofile("tests/lua/support/modes.lua")

-- a helper that is not there yet, or raises, fails its check instead of the whole file
local function try(f, ...)
	if type(f) ~= "function" then return false, "no such function" end
	return pcall(f, ...)
end

local function ids(list, field)
	local out = {}
	for i, x in ipairs(list or {}) do
		local o = field and x[field] or x
		out[i] = tostring(o and o:id())
	end
	return table.concat(out, ",")
end

-------------------------------------------------------------------------------
-- The world of every case: two maps, five seats, one NPC, one box
-------------------------------------------------------------------------------
local LEVELS = { [1] = "l01_escape", [2] = "l02_garbage" }
local GV_LEVEL = { [10] = 1, [20] = 2, [30] = false } -- 30 is a valid vertex of no level
local ROWS = {
	{ id = 0, nick = "host", is_self = true, avatar_id = 0, level = 1 },
	{ id = 1, nick = "one", avatar_id = 500, level = 1 },
	{ id = 2, nick = "two", avatar_id = 501, level = 2 },
	{ id = 3, nick = "three", avatar_id = 502, level = 1 },
	{ id = 4, nick = "four", avatar_id = 503, level = 1 },
}
local AVATAR = { [0] = 0, [1] = 500, [2] = 501, [3] = 502, [4] = 503 }
local PEER = { [0] = 0, [500] = 1, [501] = 2, [502] = 3, [503] = 4 }
local LIFE = { [502] = "wounded", [503] = "dead" }
local COMM = { [0] = "actor_stalker", [500] = "army", [501] = "actor_isg", [502] = "monolith" }

local function placed(id, x, gv, kind, alive)
	local _, o = spawn("coop_player_avatar", vec3(x, 0, 0), nil, { id = id, kind = kind or "stalker", alive = alive })
	function o:game_vertex_id() return gv end
	return o
end

local function boot(name)
	MODE = name == "none" and "sp" or "host"
	local passes, fails = PASSES or 0, FAILS or 0
	dofile("tests/lua/support/stubs_mods.lua")
	PASSES, FAILS = passes, fails
	game_graph = function()
		return {
			valid_vertex_id = function(_, v) return GV_LEVEL[v] ~= nil end,
			vertex = function(_, v) return { level_id = function() return GV_LEVEL[v] or nil end } end,
		}
	end
	local base_alife = alife
	alife = function()
		local sim = base_alife()
		sim.level_name = function(_, id) return LEVELS[id] end
		return sim
	end
	coop.players = function() if MODE == "sp" then return {} end return ROWS end
	coop.avatar_of = function(peer) return AVATAR[peer] end
	coop.peer_of_avatar = function(id) return PEER[id] end
	coop.life_of = function(id) return LIFE[id] or "alive" end
	character_community = function(o) return COMM[o:id()] end
	local actor = make_actor(vec3(0, 0, 0))
	function actor:game_vertex_id() return 10 end
	placed(500, 5, 10)
	placed(501, 3, 20)
	placed(502, 2, 10)
	placed(503, 8, 10, "stalker", false)
	load_script("coop_main")
	load_script("coop_mode")
	modes.install(coop_mode, name)
	load_script("coop_util")
	load_script("coop_npc_players")
	load_script("coop_quests_core")
	load_script("coop_mods_core")
	load_script("coop_trust")
	load_script("coop_credit")
	load_script("coop_economy_core")
	coop_mods_core.on_game_start()
	coop_credit.on_game_start()
	return actor
end

-- the rosters every facade question is compared under
local VARIANTS = {
	{ tag = "the set's answers" },
	{ tag = "peer 2 joining, peer 3 away", over = { where = function(p)
		if p == 2 then return "joining" elseif p == 3 then return "away" end
		return "here"
	end } },
	{ tag = "peer 4 plays no seat", over = { seat_plays = function(p) return p ~= 4 end, where = function() return "here" end } },
	{ tag = "peer 1 decided elsewhere", over = { decider = function(p) return p == 1 and "other" or "this" end,
		where = function() return "here" end } },
}

local function each_variant(name, fn)
	for _, v in ipairs(VARIANTS) do
		modes.install(coop_mode, name, v.over)
		NOW = NOW + 1
		coop_npc_players.invalidate()
		fn(v.tag)
	end
	modes.install(coop_mode, name)
	NOW = NOW + 1
	coop_npc_players.invalidate()
end

-------------------------------------------------------------------------------
-- The copies the helpers replace, as they were written (golden)
-------------------------------------------------------------------------------
local old = {}
local core = function() return coop_mods_core end

-- coop_mods_dao, coop_mods_nta, coop_mods_gamma_economy: map_name (the same body in the three files)
function old.map_name(vertex)
	local graph = game_graph()
	if vertex ~= nil and graph:valid_vertex_id(vertex) then
		return alife():level_name(graph:vertex(vertex):level_id())
	end
end
-- the same three files: players_here
function old.players_here(map)
	local players = {}
	for _, obj in ipairs(coop_npc_players.everyone()) do
		local peer = coop_npc_players.peer_of(obj)
		if peer ~= nil and coop_mode.seat_plays(peer) and coop_mode.where(peer) == "here"
			and coop_npc_players.standing(obj) and old.map_name(obj:game_vertex_id()) == map then
			players[#players + 1] = obj
		end
	end
	return players
end
-- coop_mods_dao, coop_mods_gamma_economy: nearest
function old.nearest(players, pos)
	local player, distance = nil, math.huge
	for _, obj in ipairs(players) do
		local d = pos:distance_to_sqr(obj:position())
		if d < distance then player, distance = obj, d end
	end
	return player, distance
end
-- coop_mods_nta: standing, nearest_standing
function old.standing(obj)
	local api = coop
	if not (api and api.life_of) then return true end
	local ok, life = pcall(api.life_of, obj:id())
	return not (ok and type(life) == "string") or life == "alive"
end
function old.nearest_standing(pos, here_only)
	local best, best_d
	local far_view = coop_quests_core.far_seen and coop_quests_core.far_seen()
	for _, p in ipairs(core().player_objects()) do
		if old.standing(p.obj) and not (far_view and p.obj:id() == 0)
			and (not here_only or (coop_mode.where(p.peer) == "here" and coop_mode.seat_plays(p.peer))) then
			local d = p.obj:position():distance_to_sqr(pos)
			if not best_d or d < best_d then best, best_d = p.obj, d end
		end
	end
	return best, best_d or math.huge
end
-- coop_mods_nta, coop_mods_gamma_economy: assigned_to
function old.assigned_to(character, map)
	if not core().object_id(character) then return false end
	local id = core().lid(character)
	if not id then return false end
	for _, p in ipairs(core().players()) do
		if p.avatar_id == id and p.level ~= nil and coop_mode.seat_plays(p.id)
			and coop_mode.where(p.id) ~= "joining" and alife():level_name(p.level) == map then return true end
	end
	return false
end
-- coop_mods_nta: others_here, faction_of, any_of_faction
function old.others_here()
	local out = {}
	for _, p in ipairs(core().all_players()) do
		if (not db.actor or p.obj:id() ~= db.actor:id()) and p.obj:alive() and old.standing(p.obj) then
			out[#out + 1] = p
		end
	end
	return out
end
function old.faction_of(obj)
	local comm = character_community(obj)
	return type(comm) == "string" and (comm:gsub("^actor_", "")) or nil
end
function old.any_of_faction(name)
	for _, p in ipairs(core().all_players()) do
		if old.faction_of(p.obj) == name then return true end
	end
	return false
end
-- coop_credit_misc: here; the inline copies of coop_mods_gamma_economy install_nimble, coop_credit_loot, coop_mods_radio rf_take
function old.here(peer)
	return coop_mode.seat_plays(peer) and coop_mode.where(peer) == "here" and coop_mode.decider(peer) == "this"
end
-- coop_mods_items, coop_mods_gamma_zcp: stash_section
function old.stash_section(id)
	local book = alife_storage_manager.get_state().player_created_stashes
	return type(book) == "table" and book[id] or nil
end
-- coop_mods_items, coop_mods_gamma_unjam_reload, coop_mods_momopate_barrel_condition: own
function old.own(id)
	return type(id) == "number" and id ~= 0 and core().root_of(id) == 0
end
-- coop_mods_items: holder_of
function old.holder_of(obj)
	local ok, p = pcall(function() return obj:parent() end)
	if not (ok and p) or p:id() == 0 then return nil end
	if IsInvbox(p) then return p end
	if (IsStalker(p) or IsMonster(p)) and not p:alive() and not core().is_player(p:id()) then return p end
	return nil
end
-- coop_mods_gamma_unjam_reload: wpo_tip
function old.wpo_tip(id, suffix)
	local msg = core().text(id, id)
	if suffix and ui_item and ui_item.get_sec_name then msg = msg .. " " .. ui_item.get_sec_name(suffix) end
	if db.actor and news_manager and news_manager.send_tip then pcall(news_manager.send_tip, db.actor, msg, nil, "swiss_knife", 6000) end
end
-- coop_mods_gamma_actor_damage_balancer, coop_mods_momopate_improved_pulses: find (depth 8 with a seen set)
function old.find(f, name, seen, depth)
	if type(f) ~= "function" or seen[f] or depth > 8 then return end
	seen[f] = true
	local v, holder, idx = core().upvalue(f, name)
	if holder then return v, holder, idx end
	for i = 1, 255 do
		local n, child = debug.getupvalue(f, i)
		if not n then break end
		if type(child) == "function" then
			v, holder, idx = old.find(child, name, seen, depth + 1)
			if holder then return v, holder, idx end
		end
	end
end
-- coop_mods_core: upvalue (own upvalues only) and upvalue_deep (one wrapper down)
function old.upvalue(f, name)
	if type(f) ~= "function" then return nil end
	for i = 1, 255 do
		local n, v = debug.getupvalue(f, i)
		if n == nil then return nil end
		if n == name then return v, f, i end
	end
	return nil
end
function old.upvalue_deep(f, name)
	local val, holder, idx = old.upvalue(f, name)
	if holder then return val, holder, idx end
	for i = 1, 255 do
		local n, v = debug.getupvalue(f, i)
		if n == nil then break end
		if type(v) == "function" then
			val, holder, idx = old.upvalue(v, name)
			if holder then return val, holder, idx end
		end
	end
	return nil
end
-- coop_credit_events: wrap_private
function old.wrap_private(fn, holder, index, label, make)
	local slot = { fn = fn }
	if core().wrap(slot, "fn", label, make) then
		debug.setupvalue(holder, index, slot.fn)
		return slot.fn
	end
end
-- coop_credit_events: authority, character_here, send, own_event, event_key, first_delivery, local_object
local MAX_ID, MAX_STAMP = 65534, 4294967295
local old_sequence = 0
local function uint(v, max) return type(v) == "number" and v >= 0 and v <= max and v % 1 == 0 end
function old.authority() return core().active() and coop_mode.leads_here() end
function old.character_here(obj)
	local character, peer = coop_credit.who(obj)
	if character ~= nil and coop_mode.where(peer) == "here" then return character end
end
function old.send(character, verb, data)
	data.c = core().hid(character)
	if not uint(data.c, MAX_ID) then return end
	old_sequence = old_sequence % MAX_STAMP + 1
	data.n = old_sequence
	data.ts = time_global() % (MAX_STAMP + 1)
	data.map = level.name()
	coop_credit.to_owner(character, verb, data)
end
function old.own_event(t)
	local actor = db.actor
	if core().active() and actor and coop_mode.actor_is_player()
		and uint(t.c, MAX_ID) and t.c == core().hid(actor:id())
		and uint(t.n, MAX_STAMP) and t.n > 0 and uint(t.ts, MAX_STAMP)
		and type(t.map) == "string" and #t.map > 0 and #t.map <= 64 then
		return actor
	end
end
function old.event_key(t) return t.map .. ":" .. t.c .. ":" .. t.ts .. ":" .. t.n end
function old.local_object(id)
	if not uint(id, MAX_ID) then return end
	local local_id = core().lid(id)
	if uint(local_id, MAX_ID) then return level.object_by_id(local_id) end
end

-------------------------------------------------------------------------------
-- The cases
-------------------------------------------------------------------------------
local function run(name)
	local actor = boot(name)
	local U, P, Q, C, CR = coop_util, coop_npc_players, coop_quests_core, coop_mods_core, coop_credit

	print("== " .. name .. ": H1 coop_util.level_of_gvid(gvid, as_name)")
	local same = true
	for _, v in ipairs({ 10, 20, 30, 99, nil }) do
		local ok, got = try(U.level_of_gvid, v, true)
		same = same and ok and got == old.map_name(v)
	end
	check(same, name .. ": level_of_gvid(v, true) names the level as map_name did")
	check(U.level_of_gvid(10) == 1 and U.level_of_gvid(20) == 2 and U.level_of_gvid(99) == nil and U.level_of_gvid("10") == nil,
		name .. ": without as_name the level id, as before")
	local ok, got = try(U.level_of_gvid, "10", true)
	check(ok and got == nil, name .. ": as_name with a vertex that is no number: nil")
	local real_graph = game_graph
	game_graph = function() error("no graph") end
	ok, got = try(U.level_of_gvid, 10, true)
	game_graph = real_graph
	check(ok and got == nil, name .. ": as_name with a raising graph: nil, under the same pcall")
	local real_alife = alife
	alife = function() error("no alife") end
	ok, got = try(U.level_of_gvid, 10, true)
	alife = real_alife
	check(ok and got == nil, name .. ": as_name with a raising alife: nil")

	print("== " .. name .. ": H24 coop_util.decided_here(peer)")
	each_variant(name, function(tag)
		local all = true
		for _, peer in ipairs({ 0, 1, 2, 3, 4, 9, "1" }) do
			local okd, v = try(U.decided_here, peer)
			all = all and okd and v == old.here(peer)
		end
		check(all, name .. ": decided_here = coop_credit_misc's here (" .. tag .. ")")
	end)
	local expect_here = { hostplay = true, srv_world = false, srv_map = true, none = false }
	ok, got = try(U.decided_here, 1)
	check(ok and got == expect_here[name], name .. ": decided_here(1) under the set's answers is " .. tostring(expect_here[name]))

	print("== " .. name .. ": H2 coop_npc_players.standing_on(map)")
	each_variant(name, function(tag)
		for _, map in ipairs({ "l01_escape", "l02_garbage", "l03_agroprom" }) do
			local oks, recs = try(P.standing_on, map)
			local want = old.players_here(map)
			local good = oks and type(recs) == "table" and #recs == #want
			for i = 1, good and #want or 0 do
				good = good and recs[i].obj:id() == want[i]:id() and recs[i].peer == P.peer_of(want[i])
			end
			check(good, name .. ": standing_on(" .. map .. ") = players_here as records { obj, peer } (" .. tag .. "): "
				.. ids(oks and recs or {}, "obj") .. " / " .. ids(want))
		end
	end)
	local oks, first = try(P.standing_on, "l01_escape")
	local _, second = try(P.standing_on, "l01_escape")
	check(oks and first ~= second, name .. ": a fresh array on every call")

	print("== " .. name .. ": H3 coop_quests_core.nearest_character(pos, flat, eligible)")
	local pos = vec3(1, 0, 0)
	local o1, p1, d1 = Q.nearest_character(pos, false)
	local o2, p2, d2 = Q.nearest_among(Q.characters(), pos, false)
	check(tostring(o1 and o1:id()) == tostring(o2 and o2:id()) and p1 == p2 and d1 == d2,
		name .. ": without eligible it answers as before (nearest_among over characters())")
	local function not_first(o) return not (o1 and o:id() == o1:id()) end
	local okn, en, ep, ed = try(Q.nearest_character, pos, false, not_first)
	local wo, wp, wd = Q.nearest_among(Q.characters(), pos, false, not_first)
	check(okn and o1 ~= nil and tostring(en and en:id()) == tostring(wo and wo:id()) and ep == wp and ed == wd
		and not (en and en:id() == o1:id()), name .. ": nearest_character skips who eligible refuses")
	local all_std = true
	each_variant(name, function(tag)
		local bo, bd = old.nearest_standing(pos, false)
		local okc, no, _, nd = try(Q.nearest_character, pos, false, P.standing)
		all_std = all_std and okc and tostring(no and no:id()) == tostring(bo and bo:id())
			and ((nd == nil and bd == math.huge) or nd == bd)
	end)
	check(all_std, name .. ": nearest_character(pos, false, standing) = NTA's nearest_standing (a nil distance where it said math.huge)")
	-- a far view of the same level: the objects stay the stock's, only this machine's actor stands elsewhere
	Q.set_far_view({ name = "l01_escape", object_by_id = function(id, orig) return orig(id) end,
		storage = function() return nil end, zone = function() return nil end, on_actor_level = function() return true end })
	local far_ok, fo = try(Q.nearest_character, vec3(0, 0, 0), false, P.standing)
	local bo = old.nearest_standing(vec3(0, 0, 0), false)
	Q.set_far_view(nil)
	check(far_ok and not (fo and fo:id() == 0) and tostring(fo and fo:id()) == tostring(bo and bo:id()),
		name .. ": in a far view this machine's actor is never the answer")
	local expect_near = { hostplay = "0", srv_map = "500", srv_world = "nil", none = "nil" }
	each_variant(name, function(tag)
		local okm, list = try(P.standing_on, "l01_escape")
		local no, _, nd = nil, nil, nil
		if okm then no, _, nd = Q.nearest_among(list, pos) end
		local wo2, wd2 = old.nearest(old.players_here("l01_escape"), pos)
		check(okm and tostring(no and no:id()) == tostring(wo2 and wo2:id()) and ((nd == nil and wd2 == math.huge) or nd == wd2),
			name .. ": nearest_among over standing_on(map) = dao's nearest over players_here (" .. tag .. ")")
		if tag == VARIANTS[1].tag then
			check(okm and tostring(no and no:id()) == expect_near[name],
				name .. ": the nearest standing player of that map is " .. expect_near[name] .. " (got " .. tostring(no and no:id()) .. ")")
		end
	end)

	print("== " .. name .. ": H6 coop_mods_core.plays_on_map(character, map)")
	each_variant(name, function(tag)
		local all = true
		for _, c in ipairs({ 0, 500, 501, 502, 503, 999, "500", 70000 }) do
			for _, map in ipairs({ "l01_escape", "l02_garbage" }) do
				local okp, v = try(C.plays_on_map, c, map)
				all = all and okp and v == old.assigned_to(c, map)
			end
		end
		check(all, name .. ": plays_on_map = assigned_to (" .. tag .. ")")
	end)

	print("== " .. name .. ": H7 coop_mods_core.upvalue(f, name, depth)")
	local TARGET = {}
	local function chain(n)
		local src = "local target = ... local f" .. n .. " = function() return target end\n"
		for i = n - 1, 0, -1 do src = src .. "local f" .. i .. " = function() return f" .. (i + 1) .. "() end\n" end
		return assert(loadstring(src .. "return f0"))(TARGET)
	end
	local deep_same, one_same = true, true
	for n = 0, 10 do
		local f = chain(n)
		local wv, wh, wi = old.find(f, "target", {}, 0)
		local okv, v, h, i = try(C.upvalue, f, "target", 8)
		deep_same = deep_same and okv and v == wv and h == wh and i == wi and (wh == nil) == (n > 8)
		local dv, dh, di = old.upvalue_deep(f, "target")
		local okd, v1, h1, i1 = try(C.upvalue, f, "target", 1)
		one_same = one_same and okd and v1 == dv and h1 == dh and i1 == di
	end
	check(deep_same, name .. ": upvalue(f, name, 8) = the adapters' find (eight levels down, each function once)")
	check(one_same, name .. ": upvalue(f, name, 1) = the old upvalue_deep")
	local own_same = true
	for n = 0, 2 do
		local f = chain(n)
		local wv, wh, wi = old.upvalue(f, "target")
		local v, h, i = C.upvalue(f, "target")
		local v0, h0, i0 = C.upvalue(f, "target", 0)
		own_same = own_same and v == wv and h == wh and i == wi and v0 == wv and h0 == wh and i0 == wi
	end
	check(own_same, name .. ": without depth (or 0) only f's own upvalues, as before")
	local order = assert(loadstring([[
		local a_val, b_val = ...
		local function a_leaf() local target = a_val return function() return target end end
		local function b_leaf() local target = b_val return function() return target end end
		local a, b = a_leaf(), b_leaf()
		local function top() return a(), b() end
		return top
	]]))("first", "second")
	local okw, ov = try(C.upvalue, order, "target", 2)
	check(okw and ov == "first" and ov == old.find(order, "target", {}, 0), name .. ": depth first in upvalue order")
	local cycle = assert(loadstring("local g; local function f() return g() end; g = function() return f() end; return f"))()
	local okc, cv, ch = try(C.upvalue, cycle, "target", 8)
	check(okc and cv == nil and ch == nil, name .. ": functions that keep each other end the search")
	check(C.upvalue(nil, "target", 8) == nil and C.upvalue(5, "target", 1) == nil, name .. ": no function: nil")
	fake_shared_mod = { run = assert(loadstring("local target = 7 local function inner() return target end return function() return inner() end"))() }
	local fv, fh = C.find_local(fake_shared_mod, "target")
	check(fv == 7 and fh ~= nil, name .. ": find_local still looks one wrapper down")
	fake_shared_mod = nil

	print("== " .. name .. ": H8 coop_mods_core.all_players(opts)")
	local base = C.all_players()
	local base_old = C.player_objects()
	check(ids(base, "obj") == ids(base_old, "obj"), name .. ": without opts the same list as before")
	local function filtered(opts, keep)
		local out = {}
		for _, p in ipairs(C.all_players()) do if keep(p) then out[#out + 1] = p end end
		local okf, got = try(C.all_players, opts)
		return okf and ids(got, "obj") == ids(out, "obj") and (not got[1] or got[1].peer ~= nil), ids(okf and got or {}, "obj")
	end
	local not_self = function(p) return not db.actor or p.obj:id() ~= db.actor:id() end
	local okh, gh = try(C.all_players, { others = true, alive = true, standing = true })
	check(okh and ids(gh, "obj") == ids(old.others_here(), "obj"),
		name .. ": all_players({ others, alive, standing }) = NTA's others_here: " .. ids(okh and gh or {}, "obj"))
	check((filtered({ others = true }, not_self)), name .. ": others leaves out this machine's actor, by id")
	check((filtered({ alive = true }, function(p) return p.obj:alive() end)), name .. ": alive keeps who is alive")
	check((filtered({ standing = true }, function(p) return P.standing(p.obj) end)),
		name .. ": standing keeps who is on his feet (coop_npc_players.standing)")

	print("== " .. name .. ": H9 coop_mods_core.any_player_of(faction)")
	same = true
	for _, f in ipairs({ "stalker", "army", "isg", "monolith", "actor_army", "freedom" }) do
		local oka, v = try(C.any_player_of, f)
		same = same and oka and v == old.any_of_faction(f)
	end
	check(same, name .. ": any_player_of = NTA's any_of_faction")

	print("== " .. name .. ": H11 coop_death.STASH_SECTION")
	local death = load_script("coop_death")
	check(rawget(death, "STASH_SECTION") == "coop_death_stash", name .. ": the death bag's section is coop_death's field")

	print("== " .. name .. ": H12 coop_mods_core.stash_section(id)")
	local state = alife_storage_manager.get_state()
	state.player_created_stashes = { [700] = "stash_box" }
	same = true
	for _, id in ipairs({ 700, 701, "700" }) do
		local okt, v = try(C.stash_section, id)
		same = same and okt and v == old.stash_section(id)
	end
	state.player_created_stashes = nil
	local okt, nv = try(C.stash_section, 700)
	check(same and okt and nv == nil and old.stash_section(700) == nil, name .. ": stash_section = the items' and ZCP's stash_section")

	print("== " .. name .. ": H13 coop_mods_core.spend(id) / spent(id)")
	local se = spawn("backpack_stash", vec3(1, 0, 0))
	local frames = axr_main.count("actor_on_update")
	local oks1 = try(C.spend, se.id)
	local _, marked = try(C.spent, se.id)
	check(oks1 and marked == true and axr_main.count("actor_on_update") == frames,
		name .. ": a spent id is marked, and no frame callback is added for it")
	SendScriptCallback("actor_on_update")
	local _, still = try(C.spent, se.id)
	check(still == true, name .. ": kept while its object is there")
	release_id(se.id)
	SendScriptCallback("actor_on_update")
	local decider = coop_mode.decides_world() or coop_mode.leads_here()
	local _, after = try(C.spent, se.id)
	check(after == not decider, name .. ": the decider forgets it on the next frame once it is gone ("
		.. (decider and "decides here" or "decides nothing here") .. ")")
	if decider then
		modes.install(coop_mode, name, { decides_world = function() return false end, leads_here = function() return false end,
			is_player_mirror = function() return true end })
		local se2 = spawn("backpack_stash", vec3(1, 0, 0))
		try(C.spend, se2.id)
		release_id(se2.id)
		SendScriptCallback("actor_on_update")
		check(select(2, try(C.spent, se2.id)) == true, name .. ": a player's machine keeps its marks (it decides nothing)")
		modes.install(coop_mode, name)
	end
	local se3 = spawn("backpack_stash", vec3(1, 0, 0))
	try(C.spend, se3.id)
	SendScriptCallback("load_state", {})
	local _, gone = try(C.spent, se3.id)
	check(gone == false, name .. ": a load forgets every mark")
	check(select(2, try(C.spent, nil)) == false and select(2, try(C.spent, 12345)) == false, name .. ": an id never spent is not spent")

	print("== " .. name .. ": H14 coop_mods_core.actor_carries(id)")
	local bag_item = spawn("medkit", vec3(0, 0, 0), 0)
	local box = select(2, spawn("box", vec3(2, 0, 0), nil, { kind = "box" }))
	local in_box = spawn("bandage", vec3(2, 0, 0), box:id())
	local outer = spawn("backpack", vec3(0, 0, 0), 0)
	local nested = spawn("ammo", vec3(0, 0, 0), outer.id)
	same = true
	for _, id in ipairs({ bag_item.id, in_box.id, nested.id, 0, 65535, "1", nil }) do
		local okc2, v = try(C.actor_carries, id)
		same = same and okc2 and v == old.own(id)
	end
	check(same and C.actor_carries(nested.id) == true and C.actor_carries(0) == false,
		name .. ": actor_carries = the adapters' own (in the bag, belt or slots, never the actor himself)")

	print("== " .. name .. ": H15 coop_mods_core.holder_box(obj)")
	local _, npc = spawn("bandit", vec3(3, 0, 0), nil, { kind = "stalker", alive = false })
	local _, live_npc = spawn("bandit", vec3(3, 0, 0), nil, { kind = "stalker" })
	OBJ[500]._alive = false
	local cases = {
		{ "a box", select(2, spawn("bread", vec3(2, 0, 0), box:id())) },
		{ "a dead NPC", select(2, spawn("bread", vec3(3, 0, 0), npc:id())) },
		{ "a living NPC", select(2, spawn("bread", vec3(3, 0, 0), live_npc:id())) },
		{ "a dead player's body", select(2, spawn("bread", vec3(5, 0, 0), 500)) },
		{ "the actor", select(2, spawn("bread", vec3(0, 0, 0), 0)) },
		{ "nothing", select(2, spawn("bread", vec3(0, 0, 0))) },
	}
	same = true
	local detail = {}
	for _, c in ipairs(cases) do
		local okb, v = try(C.holder_box, c[2])
		local w = old.holder_of(c[2])
		local good = okb and tostring(v and v:id()) == tostring(w and w:id())
		same = same and good
		if not good then detail[#detail + 1] = c[1] end
	end
	local okb, nb = try(C.holder_box, nil)
	local raising = setmetatable({}, { __index = function() error("stale object") end })
	local okr, rb = try(C.holder_box, raising)
	OBJ[500]._alive = nil
	check(same and okb and nb == nil and okr and rb == nil,
		name .. ": holder_box = the items' holder_of (a box, or a dead body that is no player's; a stale object: nil) "
		.. table.concat(detail, ", "))
	check(C.WORK_REACH == 12, name .. ": WORK_REACH is 12 m")

	print("== " .. name .. ": H18 coop_economy_core.tip(text, ms, icon, section)")
	local E = coop_economy_core
	local calls = {}
	news_manager = { send_tip = function(a, text, x, icon, ms) calls[#calls + 1] = { a = a, text = text, x = x, icon = icon, ms = ms } end }
	rawset(_G, "ui_item", { get_sec_name = function(s) return "<" .. s .. ">" end })
	old.wpo_tip("st_wpo_part", "wpn_ak74")
	local okt2 = try(E.tip, core().text("st_wpo_part", "st_wpo_part"), 6000, "swiss_knife", "wpn_ak74")
	local w, g = calls[1], calls[2]
	check(okt2 and w and g and g.text == w.text and g.text == "st_wpo_part <wpn_ak74>" and g.icon == "swiss_knife"
		and g.ms == 6000 and g.x == nil and g.a == db.actor,
		name .. ": tip passes the icon as send_tip's fourth argument and adds the section's name (Unjam's wpo_tip)")
	calls = {}
	E.tip("plain")
	check(calls[1] and calls[1].text == "plain" and calls[1].icon == nil and calls[1].ms == 6000 and calls[1].x == nil,
		name .. ": without icon and section the call is today's (nil, 6000 ms)")
	rawset(_G, "ui_item", nil)
	calls = {}
	E.tip("no names", 5000, "swiss_knife", "wpn_ak74")
	check(calls[1] and calls[1].text == "no names" and calls[1].ms == 5000, name .. ": without ui_item the text stays as it is")
	news_manager = { send_tip = function() error("no news") end }
	HUD = nil
	E.tip("to the hud", 6000, "swiss_knife")
	check(HUD == "to the hud", name .. ": a raising send_tip leaves the line to the HUD")
	rawset(_G, "news_manager", nil)
	local globals, fs = getmetatable(_G), getFS
	local lazy_calls = 0
	setmetatable(_G, { __index = function(t, k)
		if k ~= "news_manager" then return globals.__index(t, k) end
		local news = { send_tip = function(a, text)
			if a == db.actor and text == "load the PDA news" then lazy_calls = lazy_calls + 1 end
		end }
		rawset(t, k, news)
		return news
	end })
	getFS = function()
		return { exist = function(_, alias, file)
			if alias == "$game_scripts$" and file == "news_manager.script" then return {} end
			return fs():exist(alias, file)
		end }
	end
	HUD = nil
	E.tip("load the PDA news")
	check(lazy_calls == 1 and HUD == nil,
		name .. ": a loadable news_manager sends the PDA tip (PDA " .. lazy_calls .. ", HUD " .. tostring(HUD) .. ")")
	getFS = fs
	setmetatable(_G, globals)
	news_manager = { send_tip = function() end }

	print("== " .. name .. ": K1 coop_mods_core.wrap_upvalue(fn, holder, index, label, make)")
	local public = assert(loadstring("local function private(x) return x + 1 end return function(x) return private(x) end"))()
	local fn, holder, index = C.upvalue(public, "private")
	local okw2, wrapper = try(C.wrap_upvalue, fn, holder, index, "test.private (shared)", function(orig)
		return function(x) return orig(x) * 10 end
	end)
	local listed = false
	for _, l in ipairs(C.wrapped) do if l == "test.private (shared)" then listed = true end end
	check(okw2 and type(wrapper) == "function" and public(1) == 20 and select(1, C.upvalue(public, "private")) == wrapper and listed,
		name .. ": wrap_upvalue wraps the private function in its slot under its label (coop_credit_events' wrap_private)")
	local public2 = assert(loadstring("local private = nil return function() return private end"))()
	local _, holder2, index2 = C.upvalue(public2, "private")
	local okw3, none = try(C.wrap_upvalue, nil, holder2, index2, "test.missing (shared)", function(o) return o end)
	check(okw3 and none == nil and public2() == nil and old.wrap_private(nil, holder2, index2, "test.missing (old)", function(o) return o end) == nil,
		name .. ": no function to wrap: nil, the slot stays as it was")

	print("== " .. name .. ": K2 coop_mods_core.on_corpse_used(npc, who)")
	local heard = {}
	C.listen("corpse_used", function(n, w2) heard[#heard + 1] = { n = n, w = w2 } end)
	C.listen("corpse_used", function() error("listener broke") end)
	C.listen("corpse_used", function(n) heard[#heard + 1] = { n = n, late = true } end)
	local errors = C.stats.errors
	local okk = try(C.on_corpse_used, "the npc", "the searcher")
	local session = C.active()
	if session then
		check(okk and #heard == 2 and heard[1].n == "the npc" and heard[1].w == "the searcher" and heard[2].late
			and C.stats.errors == errors + 1, name .. ": every corpse_used listener hears (npc, who) once; a fault is reported, the next runs")
	else
		check(okk and #heard == 0, name .. ": no session: no listener runs")
	end

	print("== " .. name .. ": K3 coop_credit (the event delivery of coop_credit_events)")
	local okj, judges = try(CR.judges_here)
	check(okj and judges == old.authority(), name .. ": judges_here = authority (" .. tostring(old.authority()) .. ")")
	each_variant(name, function(tag)
		local all = true
		for _, o in ipairs({ actor, OBJ[500], OBJ[501], npc, 500, 0 }) do
			local okc3, v = try(CR.character_here, o)
			all = all and okc3 and v == old.character_here(o)
		end
		check(all, name .. ": character_here = the credit events' character_here (" .. tag .. ")")
	end)
	SENT = {}
	old_sequence = 0
	old.send(500, "credit_test", { i = 7 })
	old.send(500, "credit_test", { i = 8 })
	local old_sent = {}
	for i, s in ipairs(SENT) do old_sent[i] = s end
	SENT = {}
	local oks2 = try(CR.send_stamped, 500, "credit_test", { i = 7 })
	try(CR.send_stamped, 500, "credit_test", { i = 8 })
	local stamps_same = oks2 and #SENT == #old_sent
	for i = 1, #old_sent do
		stamps_same = stamps_same and SENT[i].payload == old_sent[i].payload and SENT[i].target == old_sent[i].target
	end
	check(stamps_same, name .. ": send_stamped stamps c, n, ts, map and goes to_owner as send did (" .. #SENT .. " sent)")
	SENT = {}
	try(CR.send_stamped, nil, "credit_test", { i = 9 })
	check(#SENT == 0, name .. ": a character with no host id: nothing sent")
	-- the edge of the id range: 65534 is the last id, 65535 is "none", NaN, infinity, negatives and fractions are no id
	local edge_same = true
	for _, character in ipairs({ 65534, 65535, 0 / 0, math.huge, -1, 1.5, 500 }) do
		local want, got = { i = 10 }, { i = 10 }
		old.send(character, "credit_test", want)
		local okb = try(CR.send_stamped, character, "credit_test", got)
		edge_same = edge_same and okb and tostring(got.c) == tostring(want.c) and got.n == want.n and got.ts == want.ts
			and got.map == want.map
	end
	check(edge_same, name .. ": send_stamped stamps the same ids at the edge of the range as send did")
	local events = {
		{ c = core().hid(0), n = 1, ts = 5, map = "l01_escape" },
		{ c = core().hid(0), n = 0, ts = 5, map = "l01_escape" },
		{ c = 500, n = 1, ts = 5, map = "l01_escape" },
		{ c = core().hid(0), n = 1, ts = -1, map = "l01_escape" },
		{ c = core().hid(0), n = 1, ts = 5, map = "" },
		{ c = core().hid(0), n = 1, ts = 5, map = string.rep("m", 65) },
		{ c = "0", n = 1, ts = 5, map = "l01_escape" },
	}
	same = true
	for _, t in ipairs(events) do
		local oke, v = try(CR.own_event, t)
		local want = old.own_event(t)
		same = same and oke and tostring(v and v:id()) == tostring(want and want:id())
	end
	check(same, name .. ": own_event = the credit events' own_event")
	local mine = select(2, try(CR.own_event, events[1]))
	local plays = name == "hostplay"
	check((mine ~= nil and mine:id() == 0) == plays,
		name .. ": an event for this machine's own character is " .. (plays and "its actor" or "nobody's here (no player of its own)"))
	local okk2, key = try(CR.event_key, events[1])
	check(okk2 and key == old.event_key(events[1]) and key == "l01_escape:" .. events[1].c .. ":5:1", name .. ": event_key as before")
	local unique = { c = core().hid(0), n = 99, ts = 7, map = "l02_garbage" }
	local okf2, once1 = try(CR.first_delivery, unique, "credit_test")
	local _, once2 = try(CR.first_delivery, unique, "credit_test")
	local _, other_verb = try(CR.first_delivery, unique, "credit_other")
	check(okf2 and once1 == true and once2 == false and other_verb == true and CR.once(old.event_key(unique), "credit_test") == false,
		name .. ": first_delivery holds once per event and verb, in coop_credit's once ledger under event_key")
	same = true
	for _, id in ipairs({ 500, 0, 503, -1, 70000, "500", 1.5, 65534, 65535, 0 / 0, math.huge }) do
		local okl, v = try(CR.local_object, id)
		local want = old.local_object(id)
		same = same and okl and tostring(v and v:id()) == tostring(want and want:id())
	end
	check(same, name .. ": local_object = the credit events' local_object")
	-- One id rule per file (LUA-1, OWN-10): the stamped events check ids with the whole() that who() and to_owner() use
	-- and hold no id bound of their own, so a change to the rule reaches every caller at once.
	local rule = old.upvalue(CR.to_owner, "whole")
	local one_rule = type(rule) == "function"
	for _, f in ipairs({ CR.send_stamped, CR.own_event, CR.local_object }) do
		one_rule = one_rule and old.upvalue(f, "whole") == rule
		for i = 1, 255 do
			local n, v = debug.getupvalue(f, i)
			if n == nil then break end
			one_rule = one_rule and v ~= 65534 and v ~= 65535
		end
	end
	check(one_rule, name .. ": send_stamped, own_event and local_object check ids with coop_credit's one whole()")
	local kills = {}
	check(CR.on_player_kill and CR.on_player_kill(5) == false, name .. ": on_player_kill refuses what is no function")
	try(CR.on_player_kill, function(v, c, m) kills[#kills + 1] = { v = v, c = c, m = m } end)
	try(CR.on_player_kill, function() error("kill listener broke") end)
	try(CR.on_player_kill, function(v) kills[#kills + 1] = { v = v, late = true } end)
	local okpk = try(CR.player_kill, "victim", 500, true)
	check(okpk and #kills == 2 and kills[1].v == "victim" and kills[1].c == 500 and kills[1].m == true and kills[2].late,
		name .. ": player_kill tells every on_player_kill listener the same arguments; a fault stops nobody")
	news_manager = nil
end

for _, name in ipairs(modes.names()) do
	run(name)
end
print(string.format("shared_helpers: %d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then error("shared_helpers FAILED") end
