-- Personal debug commands use the requesting character even when everyone travels together.
dofile("tests/lua/support/harness_faction.lua")
local modes = dofile("tests/lua/support/modes.lua")
local CHAR_A, CHAR_B = 501, 502

local function prepare(M)
	local e = M.env
	e.coop.is_host = function() return M.active and M.role == "host" end
	e.coop.is_dedicated = function() return SPLIT and M.role == "host" end
	e.coop.is_map_server = function() return false end
	e.coop.members = function() return {{id = CHAR_A}, {id = CHAR_B}} end
	e.coop.debug = { state = function() return {on = Hm.debug == true} end }
	M.expected = {}
	e.coop.progress = { expect_profile = function(peer, cid, field, value)
		if not M.debug or M.loading or cid ~= 500 + peer then return false end
		M.expected[cid .. field] = value
		return true
	end }
	e.coop.stash_get = function() return "" end
	e.coop.stash_set = function() return true end
	for _, p in ipairs(M.players) do p.level = "l01_escape" end
	M.world_faction = "stalker"
	local facade = load_script(M, "coop_mode")
	modes.live(facade, function(name) return load_script(M, name) end)
	load_script(M, "coop_route")
	load_script(M, "coop_trust")
	e.coop_trust._test.reset({ default = "log" })
	local get = e.alife_object
	e.alife_object = function(id)
		local se = get(id)
		if se then se.section_name = function() return se._o._sec end end
		return se
	end
	local config = {
		game_relations = {
			communities = "stalker, 4, actor_stalker, 5, bandit, 6, actor_bandit, 7, arena_enemy, 8",
			rating_names = "rookie, 3999, trainee, 5999, advanced",
			reputation_names = "bad, -499, average, 499, good",
		},
		action_points = { community_goodwill_limits = "-3000, 3000" },
	}
	e.ini_sys.r_string_ex = function(_, s, k) return (config[s] or {})[k] end
	M.actor._score, M.actor._rep = 20, -40
	function M.ObjMT:character_rank() return self._score or 20 end
	function M.ObjMT:character_reputation() return self._rep or -40 end
	function M.ObjMT:set_character_rank(value) self._score = value end
	function M.ObjMT:set_character_reputation(value) self._rep = value end
	M.goodwill = {}
	e.relation_registry = {
		set_community_goodwill = function(c, id, n) M.goodwill[c .. id] = n end,
		community_goodwill = function(c, id) return M.goodwill[c .. id] or 0 end,
	}
	load_script(M, "coop_progress_check")
	load_script(M, "coop_debug_cmds")
	load_script(M, "coop_debug_profile")
	load_script(M, "coop_debug_client")
	local player = load_script(M, "coop_npc_players")
	player.to_host = function(id) return M.self_peer == 0 and id or 500 + M.self_peer end
	player.player = function(peer)
		local cid = peer == 0 and 0 or 500 + peer
		return { peer = peer, character = cid, link = peer == M.self_peer and "local" or "net", standing = true,
			object = function() return cid == 0 and M.actor or e.level.object_by_id(cid) end }
	end
	e.coop_main.add_event_handler("coop.dbg.order", e.coop_debug_client.on_order)
	local server = load_script(M, "coop_debug_server")
	server.debug_on = function() return M.debug == true end
	server.announce = function() end
end

SETUP_HOOK = prepare
local function run(split)
	if split then table.insert(FACTION_SCRIPTS, "coop_srv_faction") end
	setup(split)
	local r, profile, server = Hm.env.coop_debug_cmds, Hm.env.coop_debug_profile, Hm.env.coop_debug_server
	local function command(peer, field, value, faction)
		local ok, code = server.serve("self", peer, {v = r.VERSION, cmd = "profile", field = field,
			value = value, c = faction, peer = 2, t = CHAR_B})
		pump()
		return ok, code
	end

	local ranks = profile.levels("rank")
	local reps = profile.levels("reputation")
	check(#ranks == 3 and ranks[1].value == 0 and ranks[2].value == 3999 and ranks[3].value == 5999,
		"custom rank thresholds match inventory upper_bound")
	check(reps[1].value < -499 and reps[2].value == 0 and reps[3].value == 499,
		"negative, neutral and positive presets")
	check(profile.level_name(reps, -500) == "bad" and profile.level_name(reps, -499) == "average"
		and profile.level_name(reps, 499) == "good", "boundaries are not rounded")
	check(not command(1, "rank", 77), "server switch is enforced")
	Hm.debug = true
	check(not command(1, "reputation", 10, "bandit") and not command(1, "faction", 1, "bandit")
		and not command(1, "goodwill", 100), "cross-field and incomplete requests are refused")
	check(not command(1, "rank", -1) and not command(1, "rank", 1.5) and not command(1, "rank", math.huge),
		"bad rank requests refused")
	check(not command(1, "faction", nil, "arena_enemy") and not command(1, "faction", nil, "dolg"),
		"only playable factions available in the active game are accepted")
	check(not command(1, "goodwill", 3001, "bandit") and not command(1, "goodwill", -3001, "bandit"),
		"configured goodwill bounds enforced")
	check(command(1, "goodwill", -3000, "bandit") and Hm.goodwill.bandit501 == -3000 and not Hm.goodwill.bandit502,
		"only the owner's community goodwill was changed")
	check(command(1, "rank", 14000) and A.actor._score == 14000 and A.actor._rep == -40 and B.actor._score == 20,
		"remote rank sent only to owner")
	check(command(1, "reputation", 0) and A.actor._rep == 0 and A.actor._score == 14000,
		"zero reputation does not reset rank")
	check(command(1, "reputation", -700) and A.actor._rep == -700, "negative reputation")
	local ledger = Hm.env.coop_progress_check
	local budget, rep_budget = ledger.rank_budget(CHAR_A)
	for i = 1, 5 do command(1, "rank", 14000) end
	local after, after_rep = ledger.rank_budget(CHAR_A)
	check(budget < 100 and budget == after and rep_budget == after_rep, "repeat orders never inflate rank or reputation credit")
	check(Hm.expected["501rank"] == 14000 and Hm.expected["501reputation"] == -700
		and not Hm.expected["502rank"], "only each last exact assignment for this character is expected")
	local expect = Hm.env.coop.progress.expect_profile
	Hm.env.coop.progress.expect_profile = nil
	local ok, why = command(1, "rank", 22000)
	check(not ok and why == "no_engine" and A.actor._score == 14000, "an older keeper cannot issue an unchecked assignment")
	Hm.env.coop.progress.expect_profile = expect
	Hm.loading = true
	check(not command(1, "rank", 23000) and A.actor._score == 14000, "an unfinished join gets no assignment")
	Hm.loading = false
	local players = Hm.env.coop_npc_players
	local send = players.send
	players.send = function() return false end
	check(not command(1, "rank", 24000) and Hm.expected["501rank"] == nil
		and Hm.expected["501reputation"] == -700, "a failed send revokes its field only")
	players.send = send
	local late = {k = "profile", field = "rank", value = 25000, cid = CHAR_A}
	Hm.debug = false
	A.env.coop_debug_client.on_order(late, 0)
	check(A.actor._score == 14000, "revoked debug rejects a delayed order")
	Hm.debug = true
	A.env.coop.life_of = function() return "down" end
	A.env.coop_debug_client.on_order(late, 0)
	check(A.actor._score == 14000, "downed character rejects a delayed order")
	A.env.coop.life_of = nil
	A.env.coop_debug_client.on_order({k = "profile", field = "rank", value = 9999, cid = CHAR_A}, 2)
	A.env.coop_debug_client.on_order({k = "profile", field = "rank", value = 9999, cid = CHAR_B}, 0)
	check(A.actor._score == 14000, "foreign peer and stale character ignored")
	check(not Hm.env.coop_faction.change_personal(1, CHAR_B, "bandit"), "peer must own the character")
	local restore_faction = A.env.gameplay_disguise.update_default
	A.env.gameplay_disguise.update_default = function() end
	check(command(1, "faction", nil, "bandit") and comm(A) == "actor_stalker", "a refused client change leaves the actor unchanged")
	A.env.gameplay_disguise.update_default = restore_faction
	NOW = NOW + 15000
	fire(A, "actor_on_update")
	pump()
	check(comm(A) == "actor_bandit", "ordinary faction sync repairs a missed personal update")
	check(command(1, "faction", nil, "bandit") and comm(A) == "actor_bandit" and comm(B) == "actor_stalker"
		and comm(Hm) == "actor_stalker" and Hm.env.coop_faction.faction_of(1) == "bandit",
		"personal faction applied and recorded without moving the group")
	A.env.gameplay_disguise._test_load("stalker")
	A.actor._comm = "actor_stalker"
	NOW = NOW + 15000
	fire(A, "coop_world_back")
	fire(A, "actor_on_update")
	pump()
	check(comm(A) == "actor_bandit", "world sync brings back the personal faction")
	if not split then
		Hm.env.set_actor_true_community("stalker")
		pump()
		check(Hm.env.coop_faction.faction_of(1) == "bandit", "reasserting the group keeps personal factions")
		fire(Hm, "save_state", Hm.storage_state)
		check(Hm.storage_state.coop_personal_factions.chars[CHAR_A] == "bandit", "saved choice is keyed by character")
		check(command(0, "rank", 600) and Hm.actor._score == 600, "host changes own rank")
		local restore_host = Hm.env.gameplay_disguise.update_default
		Hm.env.gameplay_disguise.update_default = function() end
		check(not command(0, "faction", nil, "bandit") and Hm.env.coop_faction.faction_of(0) == "stalker",
			"an unapplied host faction does not change the save")
		Hm.env.gameplay_disguise.update_default = restore_host
		check(command(0, "faction", nil, "bandit") and comm(Hm) == "actor_bandit" and comm(B) == "actor_stalker"
			and Hm.env.coop_faction.group_faction() == "stalker" and Hm.env.coop_faction.faction_of(2) == "stalker",
			"host changes own faction without changing group or other players")
		Hm.env.set_actor_true_community("dolg")
		pump()
		check(comm(A) == "actor_dolg" and comm(B) == "actor_dolg" and Hm.env.coop_faction.faction_of(1) == "dolg",
			"a later ordinary storyline faction change still moves the group")
	end
end

section("personal changes in co-op")
run(false)
section("personal changes on a dedicated world")
run(true)
print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
