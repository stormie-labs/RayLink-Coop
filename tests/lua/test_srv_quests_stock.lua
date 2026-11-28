-- The servers' joints with the stock quest scripts (coop_srv_quests_stock, common: the Lost Zone stages, the Barrier
-- defense, the Darkscape cleanup, the vendor fill, the vendors' caches and the map rosters) over the task scripts of the
-- run's variant and the real offer entry point, and the north picker of 463- Tasks QoL Pack (coop_srv_tasks_qol, the
-- build's set) over the build's blacklist_helper.
dofile("tests/lua/support/harness_quests.lua")
local modes = dofile("tests/lua/support/modes.lua")
dofile("tests/lua/support/script_sets.lua")
-- The run's variant: "anomaly" is a plain install with the stock task scripts, where the joints attach as on a build;
-- its set carries no north picker, even where a blacklist_helper is present.
local VARIANT = script_variant()
local PLAIN = VARIANT == "anomaly"
local ROSTERS = "coop_srv_no_exos_south" -- the build's other reader of the map rosters (156- No Exos in the South)
-- The wire name the servers of a session exchange the map rosters under: a world and its map servers keep it.
local ROSTER_SHARE = "srv_faction_rosters"
local DAY = 86400
local DEFENSE = "barrier_defense_monolith"
local STARTED = "lttz_hb_task_1_1_dushman_intel_started"
local BREAKTHROUGH = "lttz_hb_isg_breakthrough"
local CROSSFIRE = "lttz_hb_task_4_1_crossfire_done"

local function vendor(M, name)
	local path = game_script(name) -- the task scripts of this run's variant: stock Anomaly's or the build's
	local mod = setmetatable({}, { __index = M.env })
	M.env[name] = mod
	-- The game's way: G.A.M.M.A.'s emission_fix_task_defense_mdata.ltx makes tasks_defense's MDATA a module field; a plain
	-- install has no unlocalizer, so there it stays the file local of the stock script.
	local chunk, err
	if PLAIN then chunk, err = loadfile(path) else chunk, err = dofile("tests/lua/support/unlocalize.lua").loadfile(path) end
	setfenv(assert(chunk, err), mod)()
	return mod
end

local function time_at(seconds)
	return { seconds = seconds, diffSec = function(self, other) return self.seconds - other.seconds end }
end

local function base(mode, live_map)
	local M = live_map and machine("client", 0x101) or machine("host", 0)
	M.mode = mode
	local e = M.env
	M.active = mode ~= "none"
	M.players = { { id = 0, is_self = true }, { id = 1, avatar_id = 501, level = 1 }, { id = 2, avatar_id = 502, level = 2 } }
	M.factions = { [1] = "stalker", [2] = "monolith" }
	M.maps = { "k01_darkscape", "jupiter_underground", "jupiter", "l01_escape" }
	M.seconds = 0
	M.world_level_reads = 0
	e.level.name = function()
		M.world_level_reads = M.world_level_reads + 1
		return M.map or "fake_start"
	end
	e.level.get_start_time = function() return time_at(0) end
	e.alife = function() return { level_name = function(_, id) return M.maps[id] end } end
	e.game.get_game_time = function() return time_at(M.seconds) end
	e.utils_data = {
		CTime_to_table = function(t) return { seconds = t.seconds } end,
		CTime_from_table = function(t) return time_at(t.seconds) end,
	}
	local random = 0
	e.math = setmetatable({ random = function(n)
		if n then return 1 end
		random = random + 1
		return M.random_roll or 0.99
	end }, { __index = math })
	M.rolls = function() return random end
	M.ObjMT.has_info = function(_, name) return M.infos[name] == true end
	e.printdbg = function() end
	e.give_info = function(name) M.infos[name] = true end
	e.get_actor_true_community = function() return "stalker" end
	e.character_community = function(obj) return obj:character_community() end
	e.coop_faction = { faction_of = function(peer) return M.factions[peer] end }
	e.dialogs.actor_true_isg = function() return M.isg == true end
	e.game_relations = { is_factions_enemies = function(a) return a == "monolith" end }
	e.task_functor = {}
	e.alife_storage_manager = { get_state = function() return M.state end }
	e.dynamic_news_helper = { send_tip = function() M.tips = M.tips + 1 end }
	e.serious_the_job_can_wait_mcm = { get_config = function() return 0 end }
	M.state, M.squads, M.removed, M.tips = {}, {}, {}, 0
	e.xr_effects.clear_smart_terrain = function() end
	e.xr_effects.create_squad = function(_, _, p) M.squads[p[1]] = (M.squads[p[1]] or 0) + 1 end
	e.xr_effects.remove_squad = function(_, _, p) M.removed[p[1]] = (M.removed[p[1]] or 0) + 1 end
	e.db.OnlineStalkers = {}
	e.axr_task_manager.ongoing_tasks = {}
	M.events = {}
	e.CreateTimeEvent = function(id, action, seconds, f, ...)
		local key = id .. ":" .. action
		M.events[key] = M.events[key] or { at = NOW + seconds * 1000, f = f, args = { ... } }
	end
	e.RemoveTimeEvent = function(id, action) M.events[id .. ":" .. action] = nil end
	e.ResetTimeEvent = function(id, action, seconds)
		local ev = M.events[id .. ":" .. action]
		if ev then ev.at = NOW + seconds * 1000 end
	end
	load_script(M, "coop_mode")
	load_script(M, "coop_mods_core")
	if live_map then
		e.coop.is_map_server = function() return true end
		modes.live(e.coop_mode, function(name) return load_script(M, name) end)
	else
		modes.install(e.coop_mode, mode, mode == "srv_world" and {
			level_request = function(_, payload, from) return "here", payload, from, false end, -- fixture has no bridge
			where = function(peer)
				for _, player in ipairs(M.players) do
					if player.id == peer and peer ~= 0 then return player.level and "away" or "joining" end
				end
				return "away"
			end,
		} or nil)
	end
	return M
end

local function boot(M)
	-- The game loads a script once, on the first use of its name.
	local stock = rawget(M.env, "coop_srv_quests_stock") or load_script(M, "coop_srv_quests_stock")
	stock.on_game_start()
	if PLAIN then
		check(our_file("scripts", "coop_srv_tasks_qol.script") == nil, "a plain install's set has no north picker")
	else
		load_script(M, "coop_srv_tasks_qol").on_game_start()
	end
	for _, name in ipairs({ "dialogs_lostzone", "tasks_defense" }) do
		local mod = M.env[name]
		-- The game's router keeps these vendor callbacks on the world process.
		if mod and M.mode ~= "srv_map" then mod.on_game_start() end
	end
	fire(M, "load_state", {})
	fire(M, "actor_on_first_update")
end

local function advance(M, day, elapsed)
	M.seconds = day * DAY
	NOW = NOW + (elapsed or 21) * 1000
	fire(M, "actor_on_update")
	for key, event in pairs(M.events) do
		if event.at <= NOW and event.f(unpack(event.args)) and M.events[key] == event then M.events[key] = nil end
	end
end

local function defense_packets(M, expire)
	local count = 0
	for _, msg in ipairs(M.sent) do
		if msg.name == "mods.npcrel_offer" then
			local data = M.env.coop_main.decode(msg.payload)
			if data.tid == DEFENSE and (data.expire == true) == expire and (expire or msg.target == 1) then count = count + 1 end
		end
	end
	return count
end

local function lost_zone()
	print("== m09:2 Lost Zone stages during one world session")
	local M = base("srv_world")
	vendor(M, "dialogs_lostzone")
	M.isg = true
	boot(M)
	check(M.squads.ds_isg_leader_squad == 1, "first world update creates the Darkscape leader")
	M.infos[STARTED], M.infos[BREAKTHROUGH] = true, true
	advance(M, 1)
	local stash = M.events["cycle:isg_stash"]
	check(stash ~= nil, "accepting Dushman's task starts the stash timer without a reload")
	local started_at = M.state.lttz_hb_last_stash_time
	check(started_at and started_at.seconds == DAY, "the first stash interval starts at acceptance")
	check(not M.removed.ds_isg_leader_squad, "the leader stays while a participant is in Darkscape")
	check(not M.squads.jup_u_isg_guard_squad, "an Underpass participant blocks the guard spawn")
	M.players[3].level = nil
	advance(M, 1)
	check(not M.squads.jup_u_isg_guard_squad, "a joining participant is not treated as having left")
	M.players[3].level = 3
	advance(M, 1)
	check(M.squads.jup_u_isg_guard_squad == 1 and M.squads.jup_u_isg_guard_2_squad == 1,
		"both guard squads spawn after the last Underpass participant leaves")
	M.players[2].level = 3
	advance(M, 1)
	check(M.removed.ds_isg_leader_squad == 1 and M.removed.ds_isg_recon_squad == 1,
		"both leader squads leave after the last Darkscape participant leaves")
	check(stash ~= nil and M.events["cycle:isg_stash"] == stash, "later checks keep the original stash timer")
	M.infos[CROSSFIRE] = true
	advance(M, 2)
	check(M.events["cycle:isg_stash"] == nil, "finishing Crossfire ends the stash cycle")
	advance(M, 2.1)
	check(M.infos.lttz_hb_leaving_jup_u_done and not M.infos.lttz_hb_leaving_jup_done,
		"the two-hour epilogue waits separately for Jupiter and the Underpass")
	M.players[2].level, M.players[3].level = 4, 4
	advance(M, 2.1)
	check(M.infos.lttz_hb_leaving_jup_done, "the Jupiter epilogue completes after its participants leave")
	check(M.world_level_reads == 0 and M.squads.jup_u_isg_guard_squad == 1 and M.removed.ds_isg_leader_squad == 1,
		"no world-map read or repeated squad effects")
end

local function darkscape_map()
	print("== Darkscape cleanup uses the map server's online NPCs")
	local M = base("srv_map")
	local e = M.env
	M.map = "k01_darkscape"
	M.infos.lttz_hb_spawned_ds_isg_leader_squad = true
	vendor(M, "dialogs_lostzone")
	local npc = M.new_obj(901, "stalker_npc", vec(), { _stalker = true })
	local proxy = M.new_obj(501, "coop_player_avatar", vec(), { _stalker = true })
	M.ObjMT.kill = function(self) self._dead = true end
	e.db.OnlineStalkers = { npc:id(), proxy:id() }
	boot(M)
	advance(M, 1)
	advance(M, 1)
	check(not npc:alive() and proxy:alive(), "the stock cleanup can kill a local NPC and excludes player proxies")
	check(M.infos.killed_darkscape_stalkers and not M.squads.ds_isg_leader_squad and not M.events["cycle:isg_stash"],
		"the map server records cleanup and leaves quest progression to the world server")
end

local function defense()
	print("== m09:4 two Barrier defense offers without a reload")
	local M = base("srv_world")
	vendor(M, "tasks_defense")
	boot(M)
	advance(M, 6)
	check(defense_packets(M, false) == 0 and M.rolls() == 0, "the first week blocks offers and rolls")
	advance(M, 7)
	advance(M, 7)
	check(defense_packets(M, false) == 1 and M.rolls() == 1, "the first eligible check announces once to the friendly seat")
	advance(M, 8.1)
	advance(M, 9)
	check(defense_packets(M, true) == 2, "the skipped offer expires once per seat")
	advance(M, 13.9)
	check(defense_packets(M, false) == 1 and M.rolls() == 1, "the weekly cooldown still blocks another check")
	M.players[3].level = 1
	advance(M, 14)
	advance(M, 14)
	local state = {}
	fire(M, "save_state", state)
	local md = state.defense_task_data[DEFENSE]
	check(defense_packets(M, false) == 2 and M.rolls() == 2 and md.last_check_time and md.last_check_time.seconds == 14 * DAY,
		"a second offer rolls on the week boundary and keeps the stock saved check timestamp")
	M.env.axr_task_manager.ongoing_tasks[DEFENSE] = true
	advance(M, 15.1)
	advance(M, 21)
	check(defense_packets(M, false) == 2, "an ongoing defense blocks another announcement")
end

local function defense_daily_roll()
	print("== m09:4 failed Barrier rolls keep the daily check interval")
	local M = base("srv_world")
	local mod = vendor(M, "tasks_defense")
	local available, calls = mod.barrier_defense_available, 0
	mod.barrier_defense_available = function(...)
		calls = calls + 1
		return available(...)
	end
	M.random_roll = 0.1
	boot(M)
	advance(M, 7)
	local first = calls
	advance(M, 7.5)
	check(M.rolls() == 2 and calls == first, "sub-day polling skips the stock picker after failed rolls")
	advance(M, 8)
	check(M.rolls() == 4 and defense_packets(M, false) == 0, "both defense types can roll again the following day")
end

-- other_reader (a map server): when the build's other reader of the map rosters starts, "before" or "after" the north
-- picker, or "absent": the picker reads the common rosters and needs no other mod's file.
local function north(mode, other_reader)
	print("== m15:4 north picker in " .. mode .. (other_reader and (", the other roster reader " .. other_reader) or ""))
	local M = base(mode, mode == "srv_map")
	local e = M.env
	local helper = vendor(M, "blacklist_helper")
	local stock_blacklist = helper.TaskBlacklist
	local bounty_cache, probe_cache, probed = {}, {}, nil
	e.tasks_bounty = {}
	-- The installed module keeps this cache in an exported effect's closure, not on its module table.
	e.xr_effects.setup_bounty_task = function()
		if bounty_cache.map == nil then bounty_cache.map = helper.ShouldBlacklistNorth() and "south" or "north" end
		if not helper.TaskBlacklist.pool then helper.TaskBlacklist.pool = bounty_cache.map end
		return helper.TaskBlacklist.pool
	end
	local npc = M.new_obj(700, "quest_giver", vec(0, 0, 0), { _stalker = true })
	e.db.storage[700] = { object = npc, pstor = {} }
	local generated = 0
	e.axr_task_manager.generate_available_tasks = function(giver)
		generated = generated + 1
		if e.xr_effects.setup_probe_task then probed = e.xr_effects.setup_probe_task() end
		e.axr_task_manager.available_tasks[giver:id()] = { e.xr_effects.setup_bounty_task() }
	end
	load_script(M, "coop_quests_core")
	load_script(M, "coop_quests_offer").on_game_start()
	if mode == "srv_map" then
		M.map = "l01_escape"
		e.coop_faction = { faction_of = function() error("world faction lookup on the map") end }
		M.new_obj(501, "coop_player_avatar", vec(), { _stalker = true })
		M.new_obj(502, "coop_player_avatar", vec(), { _stalker = true })
		-- The game loads a script on the first use of its name; its on_game_start runs in the order of the files.
		load_script(M, "coop_srv_quests_stock")
		local reader = other_reader ~= "absent" and load_script(M, ROSTERS)
		if other_reader == "before" then reader.on_game_start() end
		boot(M)
		if other_reader == "after" then reader.on_game_start() end
	else
		e.coop_faction.faction_of_character = function(id) return ({ [501] = "stalker", [502] = "monolith" })[id] end
		boot(M)
	end
	if mode == "srv_world" then
		-- One list of the vendors' caches serves the north picker and the vendor fill: a cache added to the common list is
		-- the requester's during his offer too.
		local caches = e.coop_srv_quests_stock.VENDOR_CACHES
		check(type(caches) == "table" and #caches == 7, "the vendors' caches of a pick are one list of the common file")
		if type(caches) == "table" then
			e.tasks_probe = {}
			e.xr_effects.setup_probe_task = function() return probe_cache end
			caches[#caches + 1] = { "tasks_probe", "setup_probe_task", "probe_cache" }
		end
	end
	local roster = e.coop_quests_core.shared().down[ROSTER_SHARE]
	if mode == "srv_world" or mode == "srv_map" then
		check(roster ~= nil, mode .. ": the map rosters travel under the servers' wire name " .. ROSTER_SHARE)
		if not roster then return end
	end
	if mode == "srv_world" then
		local sent = roster.get()
		check(type(sent) == "table" and sent.k01_darkscape and sent.k01_darkscape[501] == "stalker"
			and sent.jupiter_underground and sent.jupiter_underground[502] == "monolith",
			"the world sends each map the true factions of its players for the map servers' pickers")
	end
	local function offer(peer)
		NOW = NOW + 2100
		local before = #M.sent
		local from = mode == "srv_map" and 0 or peer
		M.handlers["quests.offer_req"](e.coop_main.encode({ n = 700, q = 1, peer = 99, _peer = peer }), from)
		local sent = last_sent(M, "quests.offer")
		if #M.sent > before and sent then return sent.l, sent.e end
	end
	if mode == "srv_world" then
		check(offer(1) == "south", "a regular faction gets the restricted pool")
		check(probed ~= nil and probed ~= probe_cache and e.xr_effects.setup_probe_task() == probe_cache,
			"a cache of the common list is the requester's during his offer and the vendor's after it")
		check(offer(2) == "north", "a Monolith request uses its transport peer and bypasses the cached south pick")
		M.factions[2] = "stalker"
		check(offer(2) == "south", "changing the requester's faction invalidates its previous north pick")
		M.infos.yan_labx16_switcher_primary_off = true
		check(offer(1) == "north", "unlocking the north also invalidates the restricted cache")
		M.infos.yan_labx16_switcher_primary_off = nil
		check(helper.ShouldBlacklistNorth() == true, "the requester context is cleared when the offer returns")
	elseif mode == "srv_map" then
		local _, reason = offer(2)
		check(generated == 0 and reason == "faction", "the map waits for the requester's world-published faction")
		roster.set({ l01_escape = { [501] = "stalker", [502] = false }, jupiter = { [502] = "monolith" } })
		check(offer(1) == "south", "a known stalker uses the local map's south pool")
		_, reason = offer(2)
		check(generated == 1 and reason == "faction", "an unknown faction on this map cannot use another map's roster")
		roster.set({ l01_escape = { [501] = "stalker", [502] = "monolith" } })
		check(offer(2) == "north", "Monolith uses the north pool on the same NPC after the stalker")
		check(offer(1) == "south", "the next stalker request cannot reuse the Monolith picker or blacklist cache")
		M.infos.yan_labx16_switcher_primary_off = true
		check(offer(1) == "north", "unlocking the north invalidates the scoped map caches")
		M.infos.yan_labx16_switcher_primary_off = nil
		check(helper.TaskBlacklist == stock_blacklist and next(stock_blacklist) == nil and next(bounty_cache) == nil
			and helper.ShouldBlacklistNorth(), "the map restores the stock caches and faction after generation")
		fire(M, "coop_world_back")
		_, reason = offer(2)
		check(generated == 4 and reason == "faction", "after world restart the map waits for the replacement roster")
	elseif mode == "hostplay" then
		check(offer(1) == "south" and offer(2) == "south", "co-op offers still use the host's stock north filter")
	else
		check(helper.ShouldBlacklistNorth() and e.xr_effects.setup_bounty_task() == "south", "single player still uses the original picker")
	end
end

local function stock_lifecycle(mode)
	local M = base(mode)
	M.map = "k01_darkscape"
	M.isg, M.infos[STARTED] = true, true
	local lost = vendor(M, "dialogs_lostzone")
	local stock = M.env.coop_mods_core.find_local(lost, "actor_on_first_update")
	local d = vendor(M, "tasks_defense")
	local stock_defense = d.actor_on_first_update
	boot(M)
	check(M.env.coop_mods_core.find_local(lost, "actor_on_first_update") == stock and d.actor_on_first_update == stock_defense,
		mode .. " keeps both original first-update callbacks")
	check(M.events["cycle:isg_stash"] ~= nil and M.world_level_reads == 1, mode .. " starts the stock timer from the loaded map")
	advance(M, 7, 1)
	check(M.rolls() == 0 and defense_packets(M, false) == 0, mode .. " does not run the server's periodic defense checks")
end

-- Review A-REV-E-2 finding 4: the world server prepares a given task again (coop_quests_offer host_after_give: its on_job_descr) when
-- his give brought no task var. The map server of his map made the offer (A-S5S-offer), so the world's vendor caches are empty or
-- stale: before that run the task's entry is filled from the offer he was made (prime_rerun), as a co-op host's own cache holds it.
local function vendor_fill(mode)
	print("== A-REV-E-2 F4: vendor caches before a task is prepared again, " .. mode)
	local M = base(mode, mode == "srv_map")
	local e = M.env
	-- the vendors keep these caches in their setup effects' closures (tasks_assault.script cache_assault, tasks_stash.script cache_stash)
	local cache_assault, cache_stash, picked = {}, {}, {}
	e.tasks_assault, e.tasks_stash = {}, {}
	e.xr_effects.setup_assault_task = function(_, _, p)
		local c = cache_assault[p[1]]
		if c then
			picked[p[1]] = c.squad_id
			e.save_var(e.db.actor, p[1], { squad_id = c.squad_id, smart_id = c.smart_id, is_enemy = c.is_enemy, scripted = c.scripted })
		end
	end
	e.xr_effects.drx_sl_create_quest_stash = function(_, _, p)
		if not cache_stash[p[1]] then cache_stash[p[1]] = 4444 end -- the stock rolls one when its cache is empty
		picked[p[1]] = cache_stash[p[1]]
		e.save_var(e.db.actor, p[1], { target_id = cache_stash[p[1]], stash_type = tonumber(p[2]) })
	end
	M.ini.as_t = { on_job_descr = "%=setup_assault_task(as_t)%" }
	M.ini.st_t = { on_job_descr = "%=drx_sl_create_quest_stash(st_t:2)%" }
	M.ini.plain_t = { on_job_descr = "%=other_effect(plain_t)%" }
	local giver = M.new_obj(700, "quest_giver", vec(0, 0, 0), { _stalker = true })
	e.db.storage[700] = { object = giver, pstor = {} }
	load_script(M, "coop_quests_core")
	local offers = load_script(M, "coop_quests_offer")
	offers.on_game_start()
	boot(M)
	local as_vars = { as_t = { squad_id = 900, smart_id = 901, is_enemy = true, scripted = false } }
	local st_vars = { st_t = { target_id = 950, stash_type = 2 } }
	check(type(offers.prime_rerun) == "function", mode .. ": the Core asks before a task is prepared again (prime_rerun)")
	if type(offers.prime_rerun) ~= "function" then return end
	offers.prime_rerun("as_t", as_vars)
	offers.prime_rerun("st_t", st_vars)
	if mode == "srv_world" then
		local c = cache_assault.as_t
		check(c and c.squad_id == 900 and c.smart_id == 901 and c.is_enemy == true and c.scripted == false,
			"world server: the assault cache holds the squad the offer named")
		check(cache_stash.st_t == 950, "world server: the stash cache holds the stash the offer named")
		cache_assault.as_t, cache_stash.st_t = { squad_id = 1 }, 1 -- stale: an older run's
		offers.prime_rerun("as_t", as_vars)
		offers.prime_rerun("st_t", st_vars)
		check(cache_assault.as_t.squad_id == 900 and cache_stash.st_t == 950, "world server: a stale entry is replaced by the offer's")
		cache_assault.as_t, cache_stash.st_t = nil, nil
		for _, junk in ipairs({ { as_t = { squad_id = 1.5, smart_id = 901 } }, { as_t = { squad_id = 900 } },
			{ as_t = { squad_id = 900, smart_id = 65535 } }, { as_t = "900" }, {}, { st_t = { target_id = 950 } } }) do
			offers.prime_rerun("as_t", junk)
		end
		offers.prime_rerun("st_t", { st_t = { target_id = -1 } })
		offers.prime_rerun("plain_t", { plain_t = { squad_id = 900, smart_id = 901, target_id = 950 } })
		offers.prime_rerun(nil, as_vars)
		check(cache_assault.as_t == nil and cache_stash.st_t == nil and next(cache_assault) == nil and next(cache_stash) == nil,
			"world server: junk ids, another task's vars, a task whose on_job_descr names neither vendor: nothing filled")
		-- the Core path: his give brought no task var, the offer of his giver is known here; the run of its on_job_descr finds the
		-- offer's pick (before: an empty cache, no squad held, another stash)
		M.new_obj(900, "squad_assault_target", vec(0, 0, 0))
		load_script(M, "coop_tasks").on_game_start()
		offers.note_offer(1, 700, "as_t", as_vars, nil)
		offers.note_offer(1, 700, "st_t", st_vars, nil)
		offers.note_offer(1, 701, "as_t", { as_t = { squad_id = 777, smart_id = 778 } }, nil) -- another NPC's offer of it
		M.handlers.coop_tq("op=sgive;i=sas_t;g=n700", 1)
		M.handlers.coop_tq("op=sgive;i=sst_t;g=n700", 1)
		check(picked.as_t == 900 and picked.st_t == 950, "world server: the task prepared again takes the offer of his giver ("
			.. tostring(picked.as_t) .. ", " .. tostring(picked.st_t) .. ")")
		local var = e.load_var(e.db.actor, "as_t")
		check(var and var.squad_id == 900 and e.sim_offline_combat.task_squads[900] == true,
			"world server: the squad the offer named is the task's and is held")
		check(offers.offers_of(1, "as_t") == nil and offers.offers_of(1, "st_t") == nil,
			"world server: the gives spend both tasks' offers after preparing them")
	else
		check(next(cache_assault) == nil and next(cache_stash) == nil,
			mode .. ": nothing filled (a co-op host's cache holds its own offer; a map server runs no give)")
	end
end

-- A plain install carries no adapter of a build's mod: with the vendor's blacklist_helper present (another mod's file of
-- that name), the north picker stays off, and the offers keep their talk scope and readiness.
local function no_north(mode)
	print("== a plain install has no north picker, " .. mode)
	local M = base(mode, mode == "srv_map")
	M.env.blacklist_helper = { TaskBlacklist = {}, ShouldBlacklistNorth = function() return true end }
	local should = M.env.blacklist_helper.ShouldBlacklistNorth
	load_script(M, "coop_quests_core")
	local offers = load_script(M, "coop_quests_offer")
	offers.on_game_start()
	local talk, ready = offers.with_talk, offers.request_ready
	boot(M)
	check(offers.with_talk == talk and offers.request_ready == ready and M.env.blacklist_helper.ShouldBlacklistNorth == should,
		mode .. ": the offers keep their talk scope and their readiness, the vendor's lookup is its own")
	check(M.env.coop_quests_core.shared().down[ROSTER_SHARE] == nil,
		mode .. ": no reader asks for the map rosters, so the servers share none")
end

print("== variant " .. VARIANT)
for _, mode in ipairs(modes.names()) do
	if mode == "srv_world" then
		lost_zone(); defense(); defense_daily_roll()
		if PLAIN then no_north(mode) else north(mode) end
	end
	if mode == "srv_map" then
		darkscape_map()
		if PLAIN then no_north(mode) else north(mode, "before"); north(mode, "after"); north(mode, "absent") end
	end
	if mode == "hostplay" or mode == "none" then
		if not PLAIN then north(mode) end
		stock_lifecycle(mode)
	end
	vendor_fill(mode)
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
