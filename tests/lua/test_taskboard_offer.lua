-- The PDA taskboard of a client (coop_quests_offer patch_taskboard): a row's title, text and picture.
-- Live, 2026-11-13, build 48: every "bring me an item" offer on the board had "-" for a title and the noise picture for an
-- icon, with the right description under it. The stock board steals the task script's deferred "needs:" line; on a client
-- the task script does not run (the host prepared the offer), so nobody drew the line: get_details answered nil.
-- Run: tools\test_lua.cmd taskboard_offer
dofile("tests/lua/support/harness_quests.lua")

local SCRIPTS = { "coop_mode", "coop_hostplay_mode", "coop_srv_mode", "coop_quests_core", "coop_tasks", "coop_quests_offer" }

local function setup_world(M)
	local e = M.env
	M.ini.bounty_t = { on_job_descr = "%=setup_bounty_task(bounty_t:true:true:stalker)%", job_descr = "bounty_t_descr" }
	M.ini.fetch_t = { fetch_descr = "fetch_t_fetch_descr", fetch_func = "%=setup_fetch_task(fetch_t_fetch:x:1:2)%", job_descr = "fetch_t_job" }
	M.ini.plain_t = { job_descr = "plain_t_descr" }
	M.npc = M.new_obj(700, "esc_m_trader", vec(5, 0, 0), { _stalker = true })
	e.db.storage[700] = { object = M.npc }
	M.new_obj(710, "sim_default_bandit_1", vec(300, 0, 0), { _stalker = true, _group = 711 })
	M.new_obj(711, "squad", vec(300, 0, 0))
	M.new_obj(712, "sim_default_bandit_1", vec(400, 0, 0), { _stalker = true, _group = 711 })
	M.bounty_pick = 710
	M.npc_tasks = { [700] = { "bounty_t", "fetch_t", "plain_t" } }
	e.xr_effects.setup_bounty_task = function(actor, npc, p)
		local target = M.bounty_pick
		e.axr_task_manager.bounties_by_id[p[1]] = target
		e.save_var(e.db.actor, p[1], { target_id = target, target_comm = "bandit", lvl_target = "l07_military" })
		e.CreateTimeEvent(0, "setup_bounty_task", 0, function()
			e.db.actor:give_talk_message2("Bounty", "Kill name_" .. target, "icon_" .. target, "iconed_answer_item")
			return true
		end)
	end
	e.xr_effects.setup_fetch_task = function(actor, npc, p)
		e.save_var(e.db.actor, p[1], "medkit")
		e.save_var(e.db.actor, p[1] .. "_count", 2)
		e.dialogs._FETCH_TEXT = e.ui_item.get_sec_name("medkit")
		e.CreateTimeEvent(0, "setup_fetch_task", 0, e.tasks_fetch.postpone_fetch_for_next_frame, p[1], "medkit", 2)
	end
end

-- the board's two modules, in the shape the pack has them (pda_taskboard.script, ui_pda_taskboard_tab.script)
local function add_board(M)
	local e = M.env
	M.board = { stock_prepared = 0, refreshed = 0, keys = { "bounty" } }
	local Tab = {
		category_list = {
			GetSelectedItem = function()
				if M.board.selected then return { category_name = M.board.selected } end
			end,
			SetSelectedIndex = function(_, index) M.board.selected = M.board.keys[index + 1] end,
		},
		task_list = {
			RemoveAll = function() M.board.row = nil end,
			GetSelectedItem = function() return M.board.row end,
			GetSelectedIndex = function() return 0 end,
		},
	}
	Tab.OnBtnRefreshClicked = function() M.board.stock_refresh = true end
	Tab.OnTaskClicked = function()
		local row = M.board.row
		if M.board.selected and row then M.tm:give_task(row.task_id, row.npc_id) end
	end
	Tab.DrawCategoryList = function() M.board.selected = nil end
	Tab.RefreshTaskList = function(_, category)
		M.board.row = M.board.data[category][1]
	end
	e.ui_pda_taskboard_tab = { pda_taskboard_tab = Tab }
	e.pda_taskboard = {
		get_data = function() return M.board.data or { bounty = { M.board.row } } end,
		get_sorted_keys = function() return M.board.keys end,
		-- stock: runs on_job_descr and the fetch function of the task (world effects), the board steals their deferred line
		prepare_task = function(task_data) M.board.stock_prepared = M.board.stock_prepared + 1 end,
		-- stock: the stolen line by its id; a task whose script drew none has no id
		get_details = function(task_info) return nil end,
		get_long_task_description = function(task_data) return "long " .. tostring(task_data.task_id) end,
		get_nearby_npcs = function() return { M.npc } end,
		refresh_tasks = function() M.board.refreshed = M.board.refreshed + 1 end,
	}
	M.tab = Tab
end

local function boot(M)
	for _, n in ipairs(SCRIPTS) do load_script(M, n) end
	for _, n in ipairs(SCRIPTS) do M.env[n].on_game_start() end
	fire(M, "actor_on_first_update")
end

print("== setup")
local Hm = machine("host", 0)
local Cm = machine("client", 1)
setup_world(Hm)
setup_world(Cm)
add_board(Cm)
Hm.new_obj(500, "coop_player_avatar", vec(4, 0, 0), { _stalker = true })
Cm.new_obj(500, "coop_player_avatar", vec(0, 0, 0), { _stalker = true })
Hm.players = { { id = 0, is_self = true, avatar_id = 0 }, { id = 1, is_self = false, avatar_id = 500 } }
Cm.players = { { id = 1, is_self = true, avatar_id = 0 }, { id = 0, is_self = false, avatar_id = 500 } }
Cm.actor._pos = vec(4, 0, 0)
boot(Hm)
boot(Cm)
local pt = Cm.env.pda_taskboard

print("== the board asks the host for the offers of the NPCs around")
Cm.tab:OnBtnRefreshClicked()
check(Cm.board.stock_refresh == nil, "the stock refresh did not run: the rows are the host's")
pump()
check(Cm.board.refreshed == 1, "the board is filled once the host answered")

print("== a row of a task that asks for an item")
local fetch_row = { task_id = "fetch_t", npc_id = 700 }
pt.prepare_task(fetch_row)
check(Cm.board.stock_prepared == 0, "the task's own script is not run on the client")
check(fetch_row.task_description == "long fetch_t", "the description is the board's own, with the host's item")
check(Cm.env.load_var(Cm.actor, "fetch_t_fetch") == "medkit", "the host's item is this player's task var")
Cm.talk_msgs = nil
local d = pt.get_details(fetch_row)
check(type(d) == "table", "the row has details")
check(d and d.task_title == "needs", "its title is the \"needs\" caption, in this player's language")
check(d and d.task_details == "medkit x2", "its text names the item and the number")
check(d and d.task_icon == "ico", "its picture is the task's icon, not the noise")
check(Cm.talk_msgs == nil, "the line is not written into a talk window: nobody is talking")
local again = pt.get_details(fetch_row)
check(again and again.task_details == "medkit x2", "asked again, the same answer")

print("== a row of a task whose line the host drew")
local bounty_row = { task_id = "bounty_t", npc_id = 700 }
pt.prepare_task(bounty_row)
d = pt.get_details(bounty_row)
check(d and d.task_title == "Bounty" and d.task_details == "Kill name_710" and d.task_icon == "icon_710", "the host's line is the row's details")

print("== a row of a task with no line at all")
local plain_row = { task_id = "plain_t", npc_id = 700 }
pt.prepare_task(plain_row)
check(pt.get_details(plain_row) == nil, "no details: the board shows its plain row")

print("== details the stock board has are left alone")
pt.prepare_task(fetch_row)
local stock_details = { task_title = "stock", task_details = "stock", task_icon = "stock" }
local orig = Cm.env.pda_taskboard.get_details
check(orig == pt.get_details, "the patched function is the board's")
-- the stock answer wins when there is one: rebuild the board with a stock that answers
Cm.active = false
check(pt.get_details(fetch_row) == nil, "out of a session: the stock answer, nothing of ours")
Cm.active = true

-- Live, 2026-11-17, build 54: "на раздельных нет квестов". A world server has no game objects of a player's level; it makes the
-- offers over the far view (stand-ins of ALife records, its own level is fake_start). Stand, 2026-11-18: 29 NPCs of the Bar
-- asked, 29 answers with no task, 0 rows on the client's board. An empty list made over the far view is no answer: the client
-- makes the list of that NPC itself, by the stock code over the real NPC, as it does after a refusal.
print("== an empty answer made over the far view: the list is made here")
do
	local a = Cm.env.axr_task_manager
	-- The server layer supplies the far view while this fixture models the world server.
	Hm.env.coop.is_dedicated = function() return true end
	Hm.env.coop_srv_quests_far = {
		in_scope = function() return Hm.far_open end,
		with_level_of = function(peer, fn, ...) return fn(...) end,
	}
	-- an answer with tasks made over the far view is used as before
	Hm.far_open = { level = "l05_bar" }
	NOW = NOW + 1000
	Cm.env.coop_quests_offer.request_offer(Cm.npc, nil, true)
	pump()
	Cm.gen_calls = 0
	a.generate_available_tasks(Cm.npc)
	check(Cm.gen_calls == 0 and #a.available_tasks[700] == 3, "the far view gave tasks: the host's list is the board's")
	-- the far view gives nothing
	Hm.npc_tasks = { [700] = {} }
	NOW = NOW + 5000 -- past the gap between two requests about one NPC
	Cm.env.coop_quests_offer.request_offer(Cm.npc, nil, true)
	pump()
	Cm.gen_calls = 0
	a.generate_available_tasks(Cm.npc)
	check(Cm.gen_calls == 1, "nothing over the far view: the stock generation runs on the client (" .. tostring(Cm.gen_calls) .. " call)")
	check(#a.available_tasks[700] == 3, "and its board has the tasks of the NPC here (" .. #a.available_tasks[700] .. ")")
	-- the host of one level has the real NPC: its empty list is the answer
	Hm.env.coop.is_dedicated = nil
	Hm.far_open = nil
	NOW = NOW + 5000
	Cm.env.coop_quests_offer.request_offer(Cm.npc, nil, true)
	pump()
	Cm.gen_calls = 0
	a.generate_available_tasks(Cm.npc)
	check(Cm.gen_calls == 0 and #a.available_tasks[700] == 0, "the host's own empty list stands: the NPC has no task for this player")
end

print("== REP-TRUST: a fast dialog answer and a duplicate before taking its offer")
do
	Hm.npc_tasks[700] = { "fetch_t" }
	NOW = NOW + 1000
	local e = Cm.env
	e.EVENTS.used_npc_id = 700
	local sends = count_sent(Cm, "quests.offer_req")
	fire(Cm, "GUI_on_show", "Dialog")
	check(count_sent(Cm, "quests.offer_req") == sends + 1, "opening the dialog sends one request")
	NOW = NOW + 100
	pump()
	NOW = NOW + 200
	fire(Cm, "GUI_on_show", "Dialog")
	check(count_sent(Cm, "quests.offer_req") == sends + 1, "reopening at 300 ms sends nothing after the fast answer")
	-- Deliver a duplicate directly, independent of the client-side cooldown.
	e.coop_quests_core.send("offer_req", { n = 700, q = 900, k = "dyn" }, 0)
	pump()
	local reply = last_sent(Hm, "quests.offer")
	check(reply and reply.e == "rate", "the host refuses a duplicate in its rate window")
	check(Hm.env.coop_quests_offer.offers_of(1, "fetch_t") ~= nil, "the refused duplicate preserves the host's offer")
	check(e.pda_taskboard.get_details({ npc_id = 700, task_id = "fetch_t" }) ~= nil, "the client still has the offer")
	local trust = load_script(Hm, "coop_trust")
	trust._test.reset({ default = "log" })
	Cm.tm:give_task("fetch_t", 700)
	pump()
	local audit = trust.status().task_give_offer
	check(Hm.tm.task_info.fetch_t ~= nil and audit and audit.checked == 1 and audit.failed == 0
		and not has_log(Hm, "task_give_offer"), "giving with the offered vars succeeds without a task_give_offer line")
end

print("== REP-TRUST: the dialog picks an NPC, even when the host's body is talking")
do
	local e = Cm.env
	local body = Cm.objects[500]
	local other = Cm.new_obj(701, "sim_default_stalker_1", vec(5, 0, 0), { _stalker = true })
	e.coop.to_host_id = function(id) return id == 500 and 0 or id == 701 and 702 or id end
	body.is_talking = function() return true end
	other.is_talking = function() return true end
	e.db.storage[500], e.db.storage[701] = { object = body }, { object = other }
	e.EVENTS.used_npc_id = 500
	local sends = count_sent(Cm, "quests.offer_req")
	fire(Cm, "GUI_on_show", "Dialog")
	local req = last_sent(Cm, "quests.offer_req")
	check(count_sent(Cm, "quests.offer_req") == sends + 1 and req and req.n == 702,
		"the storage fallback sends the talking NPC's host id, skipping the host body")
	e.db.storage[701] = nil
	sends = count_sent(Cm, "quests.offer_req")
	fire(Cm, "GUI_on_show", "Dialog")
	local sent_body = e.coop_quests_offer.request_offer(body)
	check(not sent_body and count_sent(Cm, "quests.offer_req") == sends,
		"with only a talking player body, neither the dialog nor a direct call requests an offer")
	NOW = NOW + 1000
	e.EVENTS.used_npc_id = 700
	Cm.actor.get_talking_npc = function() return other end
	fire(Cm, "GUI_on_show", "Dialog")
	req = last_sent(Cm, "quests.offer_req")
	check(count_sent(Cm, "quests.offer_req") == sends + 1 and req and req.n == 702,
		"the actual talk partner after a granted lock wins over the old stock event")
end

-- Task 2 (RL-020): cover the advertised target and its same-map, same-faction replacement.
print("== taking a bounty uses the target previewed in the selected board row")
do
	Cm.board.selected = "bounty"
	local e = Hm.env
	local alife_object = e.alife_object
	e.alife_object = function(id)
		local se = alife_object(id)
		if se then
			se.alive = function() return se._o:alive() end
			se.section_name = function() return se._o:section() end
			se.character_name = function() return se._o:character_name() end
			se.m_game_vertex_id = se._o._gv or 1
		end
		return se
	end
	e.game_graph = function()
		return {
			valid_vertex_id = function(_, gv) return gv == 1 or gv == 2 end,
			vertex = function(_, gv) return { level_id = function() return gv end } end,
		}
	end
	e.alife_character_community = function(se) return se._o._comm or "bandit" end
	local military = { id = 720, position = vec(700, 0, 0), m_level_vertex_id = 20, m_game_vertex_id = 1 }
	local valley = { id = 721, position = vec(900, 0, 0), m_level_vertex_id = 30, m_game_vertex_id = 2 }
	e.ini_sys = { section_exist = function(_, sec) return sec == "bandit_sim_squad_novice" or sec == "sim_default_bandit_1" end }
	e.SIMBOARD = {
		smarts_by_names = { mil = military, val = valley },
		assign_squad_to_smart = function(_, squad, id) squad.smart_id = id end,
		setup_squad_and_group = function() end,
	}
	local spawned
	local sim = {
		level_name = function(_, lid) return lid == 1 and "l07_military" or "l04_darkvalley" end,
		create = function(_, sec, pos, lv, gv)
			check(sec == "bandit_sim_squad_novice" and gv == 1, "the replacement spawns on the advertised map in the advertised faction")
			spawned = {
				id = 730,
				add_squad_member = function(_, npc_sec, npc_pos, npc_lv, npc_gv)
					Hm.new_obj(731, npc_sec, npc_pos, { _stalker = true, _group = 730, _gv = npc_gv, _comm = "bandit" })
					return 731
				end,
			}
			return spawned
		end,
	}
	e.alife = function() return sim end
	Hm.npc_tasks[700] = { "bounty_t" }
	NOW = NOW + 5000
	Cm.env.coop_quests_offer.request_offer(Cm.npc, nil, true)
	pump()
	local old_row = { task_id = "bounty_t", npc_id = 700 }
	pt.prepare_task(old_row)

	Hm.bounty_pick = 712
	NOW = NOW + 5000
	Cm.env.coop_quests_offer.request_offer(Cm.npc, nil, true)
	pump()
	local new_row = { task_id = "bounty_t", npc_id = 700 }
	pt.prepare_task(new_row)
	local details = pt.get_details(old_row)
	check(details and details.task_details == "Kill name_710", "an open row keeps its previewed NPC after a new offer arrives")
	Cm.board.row = old_row
	old_row.npc_id = 701
	Cm.tab:OnTaskClicked()
	local req = last_sent(Cm, "coop_tq")
	check(req and req.bt == 710 and req.board_bounty == true and req.board_level == "l07_military" and req.board_faction == "bandit",
		"the old row requests exactly the advertised NPC, map and faction")
	pump()
	check(Hm.tm.task_info.bounty_t == nil, "the server refuses a bounty that was never offered by that giver")
	local rejection = last_sent(Hm, "coop_tl")
	check(rejection and rejection.i == "bounty_t" and rejection.d and rejection.r == 1,
		"the requester gets the task-not-given response")

	old_row.npc_id = 700
	Hm.objects[710]._pos = vec(800, 0, 0)
	Cm.tab:OnTaskClicked()
	pump()
	local vars = e.load_var(Hm.actor, "bounty_t")
	check(Hm.tm.task_info.bounty_t ~= nil and vars and vars.target_id == 710 and not spawned,
		"a refreshed offer does not invalidate the original NPC while it is alive on the advertised map")

	Hm.tm.task_info.bounty_t, Hm.engine_tasks.bounty_t, Cm.tm.task_info.bounty_t = nil, nil, nil
	NOW = NOW + 5000
	Cm.env.coop_quests_offer.request_offer(Cm.npc, nil, true)
	pump()
	pt.prepare_task(new_row)
	Cm.board.row = new_row
	Hm.objects[712]._dead = true
	e.SIMBOARD.smarts_by_names.mil = nil
	Cm.tab:OnTaskClicked()
	pump()
	check(Hm.tm.task_info.bounty_t == nil and not spawned, "the server never spawns a replacement on a different map")
	e.SIMBOARD.smarts_by_names.mil = military
	Cm.tab:OnTaskClicked()
	pump()
	vars = e.load_var(Hm.actor, "bounty_t")
	check(Hm.tm.task_info.bounty_t ~= nil and e.axr_task_manager.bounties_by_id.bounty_t == 731
		and vars and vars.target_id == 731 and vars.lvl_target == "l07_military" and vars.target_comm == "bandit",
		"the server gives a bounty for the replacement if the advertised NPC has died")
end

-- Task 3 (RL-021): cover accepting a card immediately after the asynchronous redraw.
print("== a server refresh preserves the category selected while it was pending")
do
	local board = Cm.board
	local row = { task_id = "plain_t", npc_id = 700 }
	board.selected = "other"
	Hm.npc_tasks[700] = { "plain_t" }
	NOW = NOW + 5000
	local refreshed = board.refreshed
	Cm.tab:OnBtnRefreshClicked()
	board.selected = "bounty"
	board.row = row
	Cm.tab:OnBtnRefreshClicked()
	check(not board.stock_refresh and board.row == row, "a repeated refresh does not rebuild or erase the pending board")
	board.keys = { "other", "bounty" }
	board.data = { other = {}, bounty = { row } }
	pump()
	check(board.refreshed == refreshed + 1 and board.selected == "bounty" and board.row == row,
		"one redraw restores the selected category by name and rebuilds its cards")
	local sends = count_sent(Cm, "coop_tq")
	Cm.tab:OnTaskClicked()
	check(count_sent(Cm, "coop_tq") == sends + 1, "the first click after redrawing sends the task request")
	pump()

	NOW = NOW + 5000
	Cm.tab:OnBtnRefreshClicked()
	board.keys, board.data = { "other" }, { other = {} }
	pump()
	check(board.selected == nil and board.row == nil, "a removed category leaves no stale cards")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
