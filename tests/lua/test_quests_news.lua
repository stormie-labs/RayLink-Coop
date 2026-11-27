-- Wipe cancellations use the shared task-news carrier with a distinct caption.
dofile("tests/lua/support/harness_quests.lua")
local modes = dofile("tests/lua/support/modes.lua")
local WIPE_CAPTION = "st_coop_news_task_wipe_cancel"
local TITLE, ICON = "Quest title", "quest_icon"
local ID = "wipe_bounty"

local player_answers = {
	decides_world = function() return false end,
	leads_here = function() return false end,
	actor_is_player = function() return true end,
	is_player_mirror = function() return true end,
}

local function setup(M, authority, answer_set)
	local e = M.env
	M.feed, M.stock = {}, {}
	e.game.translate_string = function(id)
		if id == WIPE_CAPTION then return "translated " .. id end
		if id == "quest_title" then return TITLE end
		if id == "st_coop_news_task_cancel_by" then return "%s cancelled a task" end
		return id
	end
	M.actor.give_game_news = function(_, caption, title, icon)
		M.feed[#M.feed + 1] = { caption = caption, title = title, icon = icon }
	end
	e.news_manager.send_task = function(_, kind, tsk)
		M.stock[#M.stock + 1] = { kind = kind, id = tsk:get_id() }
	end
	function e.task_manager.CRandomTask:set_task_cancelled(id)
		local tsk = self.task_info[id]
		tsk.forced_status, tsk.cancelled_by_actor = "fail", true
	end
	local original_callback = e.task_manager.task_callback
	e.task_manager.task_callback = function(tsk, state)
		if state == e.task.fail then e.news_manager.send_task(M.actor, "fail", tsk) end
		return original_callback(tsk, state)
	end
	modes.install(load_script(M, "coop_mode"), answer_set, M ~= authority and player_answers or nil)
	load_script(M, "coop_quests_news").on_game_start()
	load_script(M, "coop_tasks").on_game_start()
end

local function grant(M)
	M.ini[ID] = { status_functor = "bounty_task" }
	M.env.task_manager.get_task_manager():give_task(ID, 700)
	local engine_task = M.engine_tasks[ID]
	engine_task.get_title = function() return "quest_title" end
	engine_task.get_icon_name = function() return ICON end
end

local function deliver(M)
	local e = M.env
	check(e.task_manager.task_fail(ID), "the engine polls the forced end")
	e.task_manager.task_callback(M.engine_tasks[ID], e.task.fail)
	pump()
end

local function wipe_line(M, recipient)
	local line = M.feed[1]
	check(#M.feed == 1 and #M.stock == 0 and line and line.caption == "translated " .. WIPE_CAPTION
		and line.title == TITLE .. "." and line.icon == ICON, recipient .. " reads one wipe cancellation with the task title")
end

for _, answer_set in ipairs(modes.names()) do
	if answer_set == "hostplay" or answer_set == "srv_world" then
		local authority, requester, teammate = machine("host", 0), machine("client", 1), machine("client", 2)
		local players = { { id = 1, nick = "requester", avatar_id = 501 }, { id = 2, nick = "teammate", avatar_id = 502 } }
		if answer_set == "hostplay" then players[#players + 1] = { id = 0, nick = "host", is_self = true } end
		authority.players = players
		authority.new_obj(501, "coop_player_avatar", vec(), { _stalker = true })
		authority.new_obj(502, "coop_player_avatar", vec(), { _stalker = true })
		local machines = { authority, requester, teammate }
		for _, M in ipairs(machines) do setup(M, authority, answer_set) end
		local wipe = load_script(authority, "coop_wipe")
		wipe.reload({
			section_exist = function(_, section) return section == "by_functor" end,
			line_count = function() return 1 end,
			r_line = function() return true, "bounty_task", "cancel" end,
		})
		grant(authority)
		wipe.on_group_wipe()
		deliver(authority)
		wipe_line(requester, "the first player")
		wipe_line(teammate, "the second player")
		if answer_set == "hostplay" then
			wipe_line(authority, "the deciding player")
		else
			check(#authority.stock == 0 and #authority.feed == 0, "the world server has no player-facing line")
		end

		NOW = NOW + 2000
		for _, M in ipairs(machines) do M.stock, M.feed = {}, {} end
		grant(authority)
		requester.env.task_manager.get_task_manager():set_task_cancelled(ID)
		pump()
		deliver(authority)
		check(#requester.stock == 1 and requester.stock[1].kind == "fail" and #requester.feed == 0,
			"the player who cancels reads the stock line")
		check(#teammate.stock == 0 and #teammate.feed == 1 and teammate.feed[1].caption == "requester cancelled a task",
			"the teammate reads the existing named cancellation line")
		if answer_set == "hostplay" then
			check(#authority.stock == 0 and #authority.feed == 1 and authority.feed[1].caption == "requester cancelled a task",
				"the host reads the existing named cancellation line")
		end

		NOW = NOW + 2000
		for _, M in ipairs(machines) do M.stock, M.feed = {}, {} end
		grant(authority)
		authority.env.task_manager.get_task_manager():set_task_failed(ID)
		deliver(authority)
		for _, M in ipairs({ requester, teammate }) do
			check(#M.stock == 1 and M.stock[1].kind == "fail" and #M.feed == 0, "a real failure keeps the stock line")
		end
		if answer_set == "hostplay" then
			check(#authority.stock == 1 and authority.stock[1].kind == "fail" and #authority.feed == 0,
				"a real failure keeps the host's stock line")
			NOW = NOW + 2000
			authority.players = { { id = 0, nick = "host", is_self = true } }
			authority.stock, authority.feed = {}, {}
			local sent = count_sent(authority, "coop_tn")
			grant(authority)
			wipe.on_group_wipe()
			deliver(authority)
			wipe_line(authority, "the host playing alone")
			check(count_sent(authority, "coop_tn") == sent, "the host playing alone sends no event")
		end
	else
		local M = machine("client", 1)
		modes.install(load_script(M, "coop_mode"), answer_set)
		M.env.task_manager.get_task_manager = function() error("this process does not own the journal") end
		local wipe = load_script(M, "coop_wipe")
		check(pcall(wipe.on_group_wipe) and wipe.pending_count() == 0, answer_set .. " does not mark or cancel tasks")
	end
end

print(string.format("== %d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then error("task news failures") end
