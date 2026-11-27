-- Anomaly Coop F3 task 16 test: tasks when the whole group is dead (scripts\coop_wipe.script, configs\coop_wipe_tasks.ltx)
-- and the F3 script domains (configs\coop_domains_checkpoints.ltx). Not shipped.
-- Stand-ins: task_manager (task_info, set_task_cancelled / set_task_failed like the stock CRandomTask, the task ini) and "the
-- engine" (engine_poll() does what the engine and task_manager.task_callback do after a forced status: on_cancel for a task
-- cancelled by the actor, else on_fail, then stage 255 or the record is dropped), xr_logic (a condlist is its source text),
-- coop_settings (the world rule wipe_tasks).
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")

-- ------------------------------------------------------------------ stand-ins
TM = { task_info = {} }
FAILED = {}     -- ids set_task_failed was called for (a wipe must never call it)
CANCELLED = {}  -- ids set_task_cancelled was called for, in order
ON_FAIL = {}    -- ids the stock fail branch (on_fail, statistic tasks_failed) ran for
ON_CANCEL = {}  -- ids the stock cancel branch (on_cancel, statistic tasks_cancelled) ran for
RAN = {}        -- id -> the condlist source the stock callback ran for it
STATS = {}      -- game_statistics stand-in: name -> count
WAIVED = {}     -- id -> coop_wipe.wipe_cancel_running(id) at its statistic tasks_cancelled
ENGINE = {}     -- id -> true while the engine's own task object is still in progress
INI = {}        -- id -> { key = value } of the task ini (misc\task\*.ltx)
RULE = {}       -- coop_settings.rule answers
function TM:set_task_failed(id)
	FAILED[#FAILED + 1] = id
	if self.task_info[id] then self.task_info[id].forced_status = "fail" end
end
function TM:set_task_cancelled(id)
	CANCELLED[#CANCELLED + 1] = id
	if self.task_info[id] then
		self.task_info[id].forced_status = "fail"
		self.task_info[id].cancelled_by_actor = true
	end
end
STAGE_COMPLETE = {} -- id -> stage_complete of the task ini stub (stock: task_manager.task_ini, misc\task\task_manager.ltx)
task_manager = {
	get_task_manager = function() return TM end,
	task_ini = {
		r_float_ex = function(_, id, key) if key == "stage_complete" then return STAGE_COMPLETE[id] end end,
		r_string_ex = function(_, id, key) return INI[id] and INI[id][key] end,
	},
}
xr_logic = {
	parse_condlist = function(npc, sec, field, src) return { src = src } end,
	pick_section_from_condlist = function(a, b, cl) return "" end,
}
coop_settings = { rule = function(key) return RULE[key] end }
db.actor = { get_task = function(_, id, only_active) return (only_active and ENGINE[id]) and {} or nil end }

-- extra.on_fail / extra.on_cancel: the ini text; the task object gets it parsed, as CGeneralTask does
local function task(id, functor, extra)
	local t = { id = id, status_functor = functor, status = "selected", stage = 0, repeat_timeout = 86400 }
	INI[id] = {}
	for k, v in pairs(extra or {}) do
		if k == "on_fail" or k == "on_cancel" then
			INI[id][k] = v
			t[k] = xr_logic.parse_condlist(nil, id, k, v)
		else
			t[k] = v
		end
	end
	TM.task_info[id] = t
	return t
end

-- task_manager.task_callback(fail) as the stock code runs it: on_cancel when the actor cancelled it, else on_fail, then the
-- repeat-timeout record (stage 255) or no record at all
local function engine_poll()
	local ids = {}
	for id in pairs(TM.task_info) do ids[#ids + 1] = id end
	table.sort(ids)
	for _, id in ipairs(ids) do
		local tsk = TM.task_info[id]
		if tsk.forced_status == "fail" then
			tsk.status = "fail"
			if tsk.cancelled_by_actor then
				STATS.tasks_cancelled = (STATS.tasks_cancelled or 0) + 1
				-- what coop_tasks_rewards asks at this statistic: is this the wipe's own cancel (no price)?
				local q = coop_wipe.wipe_cancel_running
				WAIVED[id] = type(q) == "function" and q(id) == true
				STATS.tasks_cancelled_rept = (STATS.tasks_cancelled_rept or 0) + (WAIVED[id] and 0 or -25)
				ON_CANCEL[#ON_CANCEL + 1] = id
				if tsk.on_cancel then RAN[id] = tsk.on_cancel.src end
			else
				STATS.tasks_failed = (STATS.tasks_failed or 0) + 1
				ON_FAIL[#ON_FAIL + 1] = id
				if tsk.on_fail then RAN[id] = tsk.on_fail.src end
			end
			if tsk.repeat_timeout then
				tsk.cancelled_by_actor = nil
				tsk.forced_status = nil
				tsk.t = nil
				tsk.stage = 255
			else
				TM.task_info[id] = nil
			end
		end
	end
end

local function cancelled_ids()
	local copy = {}
	for i, id in ipairs(CANCELLED) do copy[i] = id end
	table.sort(copy)
	return table.concat(copy, ",")
end

local function reset()
	TM.task_info = {}
	FAILED, CANCELLED, ON_FAIL, ON_CANCEL, RAN, STATS, ENGINE, STAGE_COMPLETE, INI, RULE, WAIVED = {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, {}
	MODE = "host"
	coop_wipe.reload()
end

local function wipe() SendScriptCallback("coop_group_wipe") end
local function update() SendScriptCallback("actor_on_update") end

-- a table-backed ini with the calls coop_wipe uses: sections = { name = { {key, value}, ... } }
local function mini_ini(sections)
	local o = {}
	function o:section_exist(s) return sections[s] ~= nil end
	function o:line_count(s) return sections[s] and #sections[s] or 0 end
	function o:r_line(s, i) local kv = sections[s][i + 1]; return true, kv[1], kv[2] end
	function o:line_exist(s, k) for _, kv in ipairs(sections[s] or {}) do if kv[1] == k then return true end end return false end
	function o:r_string(s, k) for _, kv in ipairs(sections[s] or {}) do if kv[1] == k then return kv[2] end end end
	return o
end

local modes = dofile("tests/lua/support/modes.lua")
modes.live(load_script("coop_mode"), load_script)
coop_wipe.on_game_start()

-- ------------------------------------------------------------------ the shipped table
print("== assault_bounty_hostage_cancel")
reset()
task("sim_default_stalker_task_1", "assault_task_status_functor")
task("sim_default_bandit_task_2", "bounty_task")
task("simulation_task_26", "hostage_task")
wipe()
check(cancelled_ids() == "sim_default_bandit_task_2,sim_default_stalker_task_1,simulation_task_26",
	"set_task_cancelled for the assault, bounty and hostage tasks (got " .. cancelled_ids() .. ")")
check(TM.task_info.simulation_task_26.forced_status == "fail", "the stock forced status is what the engine polls")
check(coop_wipe.pending_count() == 3, "the cancelled ids are remembered for the retake")
check(#FAILED == 0 and TM.task_info.simulation_task_26.cancelled_by_actor == true, "by the stock cancel (cancelled_by_actor), never set_task_failed")

print("== defense_rescue_cancel")
reset()
task("mar_smart_terrain_base_stalker_leader_marsh_task_4", "gd_task_status_functor")
task("bar_dolg_leader_task_4", "spy_task_status_functor")
wipe()
check(cancelled_ids() == "bar_dolg_leader_task_4,mar_smart_terrain_base_stalker_leader_marsh_task_4",
	"the pump station defence and the agent rescue are cancelled (got " .. cancelled_ids() .. ")")

print("== escort_by_id_cancel")
reset()
local escorts = { "jup_b6_scientist_tech_task_1", "mar_base_owl_stalker_trader_task_3", "sim_default_bandit_trader_task_4",
	"sim_default_csky_trader_task_3", "sim_default_ecolog_trader_task_1", "val_smart_terrain_7_4_bandit_trader_stalker_task_3" }
for _, id in ipairs(escorts) do
	check(coop_wipe.action_for(id, nil) == "cancel", "action_for: stock escort task " .. id .. " (no functor) -> cancel")
	task(id, nil)
end
task("barrier_defense_monolith", nil, { repeat_timeout = false })
task("barrier_defense_zombie", nil, { repeat_timeout = false })
check(coop_wipe.action_for("barrier_defense_monolith", nil) == "keep" and coop_wipe.action_for("barrier_defense_zombie", nil) == "keep",
	"action_for: the barrier defence stays")
wipe()
check(cancelled_ids() == table.concat(escorts, ","), "the six escort tasks are cancelled, the barrier defence is not (got " .. cancelled_ids() .. ")")
engine_poll()
update()
check(TM.task_info.sim_default_bandit_trader_task_4 == nil and TM.task_info.barrier_defense_zombie ~= nil, "escorts are retaken at once, the barrier is untouched")

print("== ready_to_turn_in_keep")
reset()
STAGE_COMPLETE.order_done = 1
STAGE_COMPLETE.order_hunting = 1
STAGE_COMPLETE.sweep_done = 3
STAGE_COMPLETE.sweep_midway = 3
task("order_done", "bounty_task", { stage = 1 })           -- target killed, waits for the turn-in dialog
task("order_hunting", "bounty_task", { stage = 0 })        -- still hunting
task("sweep_done", "assault_task_status_functor", { stage = 3 })
task("sweep_midway", "assault_task_status_functor", { stage = 2 })
task("plain_ready", "assault_task_status_functor", { stage = 254 }) -- no stage_complete key: 254
task("plain_hunting", "assault_task_status_functor", { stage = 1 })
local function log_line(id, pat)
	for i = #LOG, 1, -1 do
		if LOG[i]:find(id, 1, true) and LOG[i]:find(pat, 1, true) then return LOG[i] end
	end
end
LOG = {}
wipe()
check(cancelled_ids() == "order_hunting,plain_hunting,sweep_midway", "only the tasks short of stage_complete are cancelled (got " .. cancelled_ids() .. ")")
check(TM.task_info.order_done.forced_status == nil and TM.task_info.sweep_done.forced_status == nil
	and TM.task_info.plain_ready.forced_status == nil, "the tasks ready to turn in get no forced status")
check(coop_wipe.pending_count() == 3, "and are not remembered for the retake")
check(log_line("order_done", "ready to turn in") ~= nil, "a ready task is logged as 'ready to turn in'")
check(log_line("plain_ready", "ready to turn in") ~= nil, "stage 254 without a stage_complete key is ready too")
check(log_line("order_hunting", "ready to turn in") == nil and log_line("order_hunting", "cancel") ~= nil, "a task short of the stage is logged as cancel")
check(log_line("group wipe", "3 ready to turn in") ~= nil and log_line("group wipe", "3 cancelled") ~= nil, "the summary counts them apart")

print("== fetch_keep")
reset()
task("esc_fetch_1", "actor_has_fetch_item")
task("bar_delivery_1", "delivery_task")
task("jup_measure_1", "measure_task")
wipe()
check(#CANCELLED == 0, "fetch, delivery and measure tasks are not touched")
check(coop_wipe.pending_count() == 0 and TM.task_info.esc_fetch_1.forced_status == nil, "nothing is remembered and no status is forced")
check(coop_wipe.action_for("esc_fetch_1", "actor_has_fetch_item") == "keep", "action_for: fetch -> keep")
check(coop_wipe.action_for("x", "assault_task_status_functor") == "cancel", "action_for: assault -> cancel")

print("== lttz_prefix_wins")
reset()
task("lttz_hb_x", "assault_task_status_functor")
task("plain_assault", "assault_task_status_functor")
check(coop_wipe.action_for("lttz_hb_x", "assault_task_status_functor") == "keep", "action_for: lttz_ prefix beats the functor")
check(coop_wipe.action_for("LTTZ_hb_x", "bounty_task") == "keep", "prefix and id match without regard to case")
wipe()
check(cancelled_ids() == "plain_assault", "Lost to the Zone task is left alone, the same functor elsewhere fails (got " .. cancelled_ids() .. ")")

print("== by_id_wins")
reset()
coop_wipe.reload(mini_ini({
	settings = { { "default", "keep" } },
	by_functor = { { "assault_task_status_functor", "cancel" } },
	by_prefix = { { "lttz_", "keep" }, { "lttz_hb_", "cancel" } },
	by_id = { { "lttz_hb_force", "keep" }, { "never_assault", "keep" }, { "force_fail", "cancel" } },
}))
check(coop_wipe.action_for("never_assault", "assault_task_status_functor") == "keep", "[by_id] keep beats [by_functor] cancel")
check(coop_wipe.action_for("force_fail", "fetch_nothing") == "cancel", "[by_id] cancel beats the default")
check(coop_wipe.action_for("lttz_hb_force", "bounty_task") == "keep", "[by_id] beats [by_prefix]")
check(coop_wipe.action_for("lttz_hb_other", nil) == "cancel", "the longest matching prefix wins")
check(coop_wipe.action_for("lttz_ll_other", nil) == "keep", "a shorter prefix still applies elsewhere")
check(coop_wipe.action_for("other", "assault_task_status_functor") == "cancel", "[by_functor] when nothing above matches")
task("never_assault", "assault_task_status_functor")
task("force_fail", "")
task("another", "assault_task_status_functor")
wipe()
check(cancelled_ids() == "another,force_fail", "the wipe pass follows the same precedence (got " .. cancelled_ids() .. ")")
coop_wipe.reload()
check(coop_wipe.action_for("never_assault", "assault_task_status_functor") == "cancel", "reload() without an ini reads the shipped table again")

print("== unknown_keep")
reset()
task("drx_sl_main_1", "drx_sl_quest_item_task_status")
task("lostzone_x", "special_steps_for_lostzone_tasks")
task("no_functor_1", nil)
task("empty_functor_1", "")
task("dominance_1", "dominance_task_status_functor")
wipe()
check(#CANCELLED == 0, "unlisted functors and tasks without a functor are not touched")
check(coop_wipe.action_for(nil, nil) == "keep" and coop_wipe.action_for(42, 7) == "keep", "garbage arguments -> keep")
coop_wipe.reload(mini_ini({
	settings = { { "default", "perhaps" } },
	by_functor = { { "bounty_task", "cancell" }, { "hostage_task", "CANCEL" }, { "spy_task_status_functor", "fail" } },
}))
check(coop_wipe.action_for("a", "bounty_task") == "keep", "a misspelled action is read as keep")
check(coop_wipe.action_for("a", "hostage_task") == "cancel", "the action is read without regard to case")
check(coop_wipe.action_for("a", "spy_task_status_functor") == "keep", "fail is no action of the table: a wipe never fails a task")
check(coop_wipe.action_for("a", "nothing") == "keep", "a bad default is keep")
check(log_has("cancell") ~= nil, "the bad line is logged")
coop_wipe.reload(mini_ini({}))
check(coop_wipe.action_for("a", "assault_task_status_functor") == "keep", "an ini without sections touches nothing")
coop_wipe.reload()

print("== retake_at_once")
reset()
local hunt = task("hunt_1", "assault_task_status_functor")
wipe()
update()
check(TM.task_info.hunt_1 == hunt, "the record stays until the stock callback has run")
engine_poll()
check(#ON_CANCEL == 1 and ON_CANCEL[1] == "hunt_1" and #ON_FAIL == 0, "the stock cancel path ran once, the fail path never")
check(hunt.stage == 255 and TM.task_info.hunt_1 == hunt, "stock leaves a repeat-timeout record at stage 255")
update()
check(TM.task_info.hunt_1 == nil, "the record is gone on the next update: the task can be taken again at once")
check(coop_wipe.pending_count() == 0, "nothing is remembered any more")
update()
check(TM.task_info.hunt_1 == nil, "a further update changes nothing")

print("== retake_waits_for_engine_task")
reset()
local waiting = task("hunt_2", "bounty_task")
wipe()
engine_poll()
ENGINE.hunt_2 = true
update()
check(TM.task_info.hunt_2 == waiting, "the record stays while the engine's own task is still in progress")
ENGINE.hunt_2 = nil
update()
check(TM.task_info.hunt_2 == nil, "and goes once the engine task is over")
reset()
local never_ends = task("hunt_2b", "bounty_task")
wipe()
engine_poll()
ENGINE.hunt_2b = true
NOW = NOW + 200000
update()
check(TM.task_info.hunt_2b == never_ends and coop_wipe.pending_count() == 0, "an engine task that never ends is given up on after two minutes")

print("== retake_no_timeout_or_replaced")
reset()
task("hunt_3", "bounty_task", { repeat_timeout = false })
wipe()
engine_poll()
check(TM.task_info.hunt_3 == nil, "stock drops a task without repeat_timeout itself")
check(coop_wipe.pending_count() == 1, "and the id is still remembered")
local again = task("hunt_3", "bounty_task", { repeat_timeout = false })
update()
check(TM.task_info.hunt_3 == again and coop_wipe.pending_count() == 0, "a task given again meanwhile is not removed")

print("== retake_gives_up")
reset()
local stuck = task("hunt_4", "assault_task_status_functor")
wipe()
NOW = NOW + 60000
update()
check(coop_wipe.pending_count() == 1, "still waiting a minute after the wipe")
NOW = NOW + 120000
update()
check(coop_wipe.pending_count() == 0 and TM.task_info.hunt_4 == stuck, "forgotten after two minutes, the record is left to stock")

print("== finished_untouched")
reset()
local done_task = task("done_1", "assault_task_status_functor", { status = "completed", stage = 255, timeout = 5 })
local timer_task = task("timer_1", "bounty_task", { status = "fail", stage = 255, timeout = 5 })
local cancelled = task("cancel_1", "assault_task_status_functor", { forced_status = "fail", cancelled_by_actor = true })
local completing = task("complete_1", "hostage_task", { forced_status = "complete" })
local live = task("live_1", "assault_task_status_functor")
wipe()
check(cancelled_ids() == "live_1", "only the task in progress is cancelled (got " .. cancelled_ids() .. ")")
engine_poll()
update()
check(TM.task_info.done_1 == done_task and TM.task_info.timer_1 == timer_task, "finished tasks keep their repeat timer")
check(TM.task_info.cancel_1 == cancelled and TM.task_info.complete_1 == completing, "a status somebody else forced is not overridden")
check(TM.task_info.live_1 == nil, "the cancelled one is retaken at once")

print("== log_every_decision")
reset()
task("log_a", "assault_task_status_functor")
task("log_b", "actor_has_fetch_item")
task("log_c", "mystery_functor")
task("log_d", "bounty_task", { status = "completed", stage = 255 })
LOG = {}
wipe()
check(log_has("log_a") and log_has("log_a"):find("cancel", 1, true), "a cancel decision is logged with the task id")
check(log_has("log_b") and log_has("log_b"):find("keep", 1, true), "a keep decision is logged")
check(log_has("log_c") and log_has("log_c"):find("default", 1, true), "an unknown task is logged as the default rule")
check(log_has("1 cancelled") ~= nil, "one summary line with the counts")

print("== client_ignores")
reset()
task("c_1", "assault_task_status_functor")
MODE = "client"
wipe()
update()
check(#CANCELLED == 0 and TM.task_info.c_1.forced_status == nil and coop_wipe.pending_count() == 0, "a client does nothing")
MODE = "sp"
wipe()
check(#CANCELLED == 0 and coop_wipe.pending_count() == 0, "outside a session nothing happens either")
MODE = "host"
wipe()
check(cancelled_ids() == "c_1", "the same wipe on the host cancels the task")
MODE = "client"
update()
engine_poll()
update()
check(TM.task_info.c_1 ~= nil, "a client does not remove records either")
MODE = "host"

print("== cancel_cleans_without_penalties")
-- The stock cancel runs on_cancel; none of the tasks of the table has one, while their on_fail cleans the world (the giver, the
-- stored task, the escorted squad, the hostage's smart, the faction leader's next task). A wipe gives such a task its on_fail
-- as the cancel's cleanup, without the penalties of a failure ([penalties] of the table).
reset()
task("drx_sl_x_task_1", "assault_task_status_functor", { on_fail = "%=fail_task_dec_goodwill(25:army) =drx_sl_meet_random_honcho() "
	.. "=drx_sl_decrease_sl_tasks_count =drx_sl_unregister_task_giver(drx_sl_x_task_1)%" })
task("drx_sl_y_task_2", "spy_task_status_functor", { on_fail = "%=fail_task_dec_goodwill(25:bandit) -spy_task_active "
	.. "=drx_sl_meet_random_honcho() =drx_sl_decrease_sl_tasks_count() =drx_sl_unregister_task_giver(drx_sl_y_task_2)%" })
task("simulation_task_26", "hostage_task", { on_fail = "%=unlock_smart(simulation_task_26) =fail_task_dec_goodwill(25:stalker) "
	.. "-hostage_companion_task_1_hostage_rescued =drx_sl_reset_stored_task(simulation_task_26)%" })
task("mar_base_owl_stalker_trader_task_3", nil, { on_fail = "%=remove_special_task_squad(mar_base_owl_stalker_trader_task_3) "
	.. "=fail_task_dec_goodwill(25:csky) =drx_sl_unregister_task_giver(mar_base_owl_stalker_trader_task_3)%" })
task("own_cancel_1", "bounty_task", { on_fail = "%=fail_task_dec_goodwill(25:dolg) =x_cleanup%", on_cancel = "%=x_own_cancel%" })
task("penalty_only_1", "bounty_task", { on_fail = "%=fail_task_dec_goodwill(50:dolg)%" })
task("plain_1", "assault_task_status_functor")
local own = TM.task_info.own_cancel_1.on_cancel
wipe()
engine_poll()
check(#ON_FAIL == 0 and STATS.tasks_failed == nil, "no task takes the stock fail path (no tasks_failed, no on_fail)")
check(#ON_CANCEL == 7 and STATS.tasks_cancelled == 7, "every one takes the stock cancel path (tasks_cancelled)")
local function ran(id) return RAN[id] or "" end
local any_goodwill = false
for _, src in pairs(RAN) do if src:find("fail_task_dec_goodwill", 1, true) then any_goodwill = true end end
check(not any_goodwill, "no goodwill penalty runs for any task")
check(ran("drx_sl_x_task_1"):find("=drx_sl_meet_random_honcho()", 1, true) and ran("drx_sl_x_task_1"):find("=drx_sl_unregister_task_giver(drx_sl_x_task_1)", 1, true),
	"a leader's task: the next leader and the giver's release run (" .. ran("drx_sl_x_task_1") .. ")")
check(not ran("drx_sl_x_task_1"):find("drx_sl_decrease_sl_tasks_count", 1, true) and not ran("drx_sl_y_task_2"):find("drx_sl_decrease_sl_tasks_count", 1, true),
	"the leaders' progress is not taken back, with or without ()")
check(ran("drx_sl_y_task_2"):find("-spy_task_active", 1, true) ~= nil, "an info the failure takes away is taken away")
check(ran("simulation_task_26"):find("=unlock_smart(simulation_task_26)", 1, true) and ran("simulation_task_26"):find("=drx_sl_reset_stored_task(simulation_task_26)", 1, true)
	and ran("simulation_task_26"):find("-hostage_companion_task_1_hostage_rescued", 1, true), "a hostage task frees its smart and its giver")
check(ran("mar_base_owl_stalker_trader_task_3"):find("=remove_special_task_squad(mar_base_owl_stalker_trader_task_3)", 1, true) ~= nil,
	"an escort removes its squad")
check(TM.task_info.own_cancel_1.on_cancel == own and ran("own_cancel_1") == "%=x_own_cancel%", "a task with its own on_cancel keeps it")
check(RAN.penalty_only_1 == nil, "an on_fail of penalties only leaves nothing to run")
check(RAN.plain_1 == nil, "a task without on_fail is cancelled with nothing to run, as stock")
update()
check(TM.task_info.drx_sl_x_task_1 == nil and TM.task_info.plain_1 == nil and coop_wipe.pending_count() == 0,
	"each is free to be taken again at once")

print("== wipe_cancel_has_no_price")
-- The stock cancel branch counts tasks_cancelled, whose stock price is -25 reputation. A task the wipe cancels costs
-- nothing: coop_wipe answers wipe_cancel_running(id) while the stock callback of its own cancel runs, and only then.
-- A task the player cancelled himself keeps the stock price.
reset()
task("wiped_1", "assault_task_status_functor")
task("wiped_2", "bounty_task").repeat_timeout = nil
task("own_1", "actor_has_fetch_item")
wipe()
TM:set_task_cancelled("own_1") -- the player's own cancel, after the wipe (fetch is kept by the table)
local q = coop_wipe.wipe_cancel_running
check(type(q) == "function", "coop_wipe.wipe_cancel_running is the question")
check(type(q) == "function" and q("wiped_1") == true and q("own_1") == false and q("nope") == false,
	"before the callback: true for the wipe's own cancel only")
engine_poll()
check(STATS.tasks_cancelled == 3, "every cancel still counts tasks_cancelled (got " .. tostring(STATS.tasks_cancelled) .. ")")
check(WAIVED.wiped_1 == true and WAIVED.wiped_2 == true, "the wipe's cancels: no price, with or without a repeat timer")
check(WAIVED.own_1 == false, "the player's own cancel keeps the stock price")
check(STATS.tasks_cancelled_rept == -25, "reputation: -25 for the player's own cancel only (got " .. tostring(STATS.tasks_cancelled_rept) .. ")")
check(type(q) == "function" and q("wiped_1") == false and q("wiped_2") == false, "after the callback the answer is false")
update()

print("== world_rule_wipe_tasks")
reset()
RULE["core/wipe_tasks"] = "keep"
task("rule_1", "assault_task_status_functor")
LOG = {}
wipe()
check(#CANCELLED == 0 and #FAILED == 0 and TM.task_info.rule_1.forced_status == nil and coop_wipe.pending_count() == 0,
	"rule keep: the wipe touches no task")
check(log_has("wipe_tasks") ~= nil, "and says so in the log")
RULE["core/wipe_tasks"] = "cancel"
wipe()
check(cancelled_ids() == "rule_1", "rule cancel: the task is cancelled")
reset()
RULE["core/wipe_tasks"] = "perhaps"
task("rule_2", "bounty_task")
wipe()
check(cancelled_ids() == "rule_2", "a value the catalog does not know reads as the default, cancel")
reset()
task("rule_3", "bounty_task")
wipe()
check(cancelled_ids() == "rule_3", "no value at all: the default, cancel")

do
	local sc = load_script("coop_game_schema")
	local it = sc.item("o|coop/coop_session/wipe_tasks")
	check(it ~= nil and it.def == "cancel" and it.tab == "death" and #it.values == 2 and it.values[1][1] == "cancel" and it.values[2][1] == "keep",
		"the world rule is a catalog item: cancel (default) / keep, on the death tab")
end

print("== each_mode")
-- Co-op: the host's process holds the group's journal. Server: the world server does (its actor is a ghost, the engine fires the
-- wipe there); a map server holds no group journal and does nothing.
for _, name in ipairs({ "hostplay", "srv_world", "srv_map" }) do
	reset()
	modes.install(coop_mode, name)
	local t = task("mode_1", "assault_task_status_functor", { on_fail = "%=fail_task_dec_goodwill(25:army) =drx_sl_reset_stored_task(mode_1)%" })
	task("mode_kept", "actor_has_fetch_item")
	wipe()
	engine_poll()
	update()
	if name == "srv_map" then
		check(#CANCELLED == 0 and t.forced_status == nil and t.stage == 0 and TM.task_info.mode_1 == t, name .. ": does nothing")
	else
		check(cancelled_ids() == "mode_1" and #ON_FAIL == 0 and RAN.mode_1 == "%=drx_sl_reset_stored_task(mode_1)%",
			name .. ": cancels by the stock path, cleans without the penalty")
		check(TM.task_info.mode_1 == nil and TM.task_info.mode_kept ~= nil, name .. ": the task is free again at once, a fetch task stays")
		local dynamic = "simulation_task_47"
		task(dynamic, "hostage_task", { on_fail = "%-simulation_task_47_quest_item_received =decrease_rep(50) "
			.. "=dec_goodwill_by_tasker_id(simulation_task_47:25) =pstor_reset(simulation_task_47)%" })
		wipe()
		engine_poll()
		check(ON_CANCEL[2] == dynamic and #ON_FAIL == 0, name .. ": the task with stock reputation effects is cancelled")
		check(not ran(dynamic):find("=decrease_rep", 1, true), name .. ": wipe skips decrease_rep")
		check(not ran(dynamic):find("=dec_goodwill_by_tasker_id", 1, true), name .. ": wipe skips dec_goodwill_by_tasker_id")
		check(ran(dynamic):find("-simulation_task_47_quest_item_received", 1, true)
			and ran(dynamic):find("=pstor_reset(simulation_task_47)", 1, true), name .. ": wipe still runs both cleanup effects")
		reset()
		modes.install(coop_mode, name)
		RULE["core/wipe_tasks"] = "keep"
		task("mode_2", "bounty_task")
		wipe()
		check(#CANCELLED == 0, name .. ": the rule keep is obeyed")
	end
end
modes.live(coop_mode, load_script)

print("== callbacks_registered")
check(axr_main.count("coop_group_wipe") == 1, "coop_group_wipe has one subscriber")
check(axr_main.count("actor_on_update") >= 1, "actor_on_update is subscribed for the retake")

-- ------------------------------------------------------------------ the F3 script domains
print("== domains_listed")
local dom = ini_file("coop_domains_checkpoints.ltx")
local function names(sec)
	local out = {}
	if dom:section_exist(sec) then
		for i = 0, dom:line_count(sec) - 1 do
			local _, key = dom:r_line(sec, i, "", "")
			out[#out + 1] = key
		end
	end
	table.sort(out)
	return table.concat(out, ",")
end
check(names("view") == "coop_checkpoints,coop_saves", "view: checkpoints and saves (got " .. names("view") .. ")")
check(names("owner") == "coop_death,coop_rest", "owner: rest and death (got " .. names("owner") .. ")")
check(names("host") == "coop_wipe", "host: wipe (got " .. names("host") .. ")")
check(names("blocked") == "", "nothing blocked")

print("== domains_route_client")
do
	local base_getFS = getFS
	function getFS() -- the stub lists a fixed set of coop_domains_*.ltx; add this file
		local fs = base_getFS()
		local base_list = fs.file_list_open
		fs.file_list_open = function(self, alias, path, flags)
			local list = base_list(self, alias, path, flags)
			if alias == "$game_config$" and type(path) == "number" then
				local found = {}
				for i = 0, list:Size() - 1 do found[#found + 1] = list:GetAt(i) end
				found[#found + 1] = "coop_domains_checkpoints.ltx"
				return { Size = function() return #found end, GetAt = function(_, i) return found[i + 1] end, Free = function() end }
			end
			return list
		end
		return fs
	end
end
MODE = "client"
SELF = 1
make_actor()
load_script("coop_main")
coop_main.on_game_start()
RAN = {}
for _, n in ipairs({ "coop_checkpoints", "coop_saves", "coop_rest", "coop_death", "coop_wipe" }) do
	RegisterScriptCallback("actor_on_update", from_script(n, "return function() RAN['" .. n .. "'] = true end"))
end
update()
check(RAN.coop_checkpoints and RAN.coop_saves, "coop_checkpoints and coop_saves run on a client (view)")
check(RAN.coop_rest and RAN.coop_death, "coop_rest and coop_death run on a client (owner)")
check(RAN.coop_wipe == nil, "coop_wipe is skipped on a client (host)")
MODE = "host"
RAN = {}
update()
check(RAN.coop_wipe == true, "coop_wipe runs on the host")

done("WIPE")
