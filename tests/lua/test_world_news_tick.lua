-- Anomaly Coop: the 500 ms tick of the world's news (gamedata\scripts\coop_core_world_news.script) runs on the router's
-- tick service (coop_route.every): the script registers no actor_on_update of its own. On that tick the process that
-- decides in the session wraps the stock news senders again, because a mod may replace one in play.
-- coop_core_world_news is Core: the cases run under every answer set of the facade coop_mode (docs\MODES.md section 4).
-- Not shipped. Run: tools\test_lua.cmd world_news_tick
local modes = dofile("tests/lua/support/modes.lua")

-- the answer sets whose process decides something in a session: the world, or the map it has loaded
local DECIDES = { hostplay = true, srv_world = true, srv_map = true, none = false }

local function stock_tip() return true end

local run_hostplay = false
for _, set in ipairs(modes.names()) do
	run_hostplay = run_hostplay or set == "hostplay"
	MODE = "host"
	local passes, fails = PASSES or 0, FAILS or 0
	dofile("tests/lua/support/stubs.lua")
	PASSES, FAILS = passes, fails
	dynamic_news_helper = { send_tip = stock_tip }
	load_script_file("coop_mode")
	modes.install(coop_mode, set)
	load_coop_main()
	load_script_file("coop_trust")
	local news = load_script_file("coop_core_world_news")
	check(dynamic_news_helper.send_tip ~= stock_tip, set .. ": the sender is wrapped when the script loads")

	print("== world_news_tick_registration " .. set)
	local asked = {}
	local real_every = coop_route.every
	coop_route.every = function(ms, fn)
		asked[#asked + 1] = { ms = ms, fn = fn }
		return real_every(ms, fn)
	end
	local before = axr_main.count("actor_on_update")
	news.on_game_start()
	coop_route.every = real_every
	check(axr_main.count("actor_on_update") == before, set .. ": the news register no actor_on_update of their own")
	check(#asked == 1 and asked[1].ms == 500, set .. ": one tick of 500 ms on the router's tick service")
	local tick = asked[1] and asked[1].fn
	check(tick ~= nil and coop_route.script_of(tick) == "coop_core_world_news" and coop_route.handler_domain(tick) == "view",
		set .. ": the tick is routed as the news script's own handler: its script, its domain (view)")
	coop_route.on_game_start()
	check(axr_main.count("actor_on_update") == before + 1, set .. ": the tick service's one actor_on_update runs it")

	print("== world_news_tick_period " .. set)
	NOW = 200000
	SendScriptCallback("actor_on_update") -- the first frame: the tick runs
	local later = function() return true end
	dynamic_news_helper.send_tip = later -- a mod replaces the sender in play
	NOW = NOW + 499
	SendScriptCallback("actor_on_update")
	check(dynamic_news_helper.send_tip == later, set .. ": nothing before the 500 ms are over")
	NOW = NOW + 1
	SendScriptCallback("actor_on_update")
	if DECIDES[set] then
		check(dynamic_news_helper.send_tip ~= later, set .. ": at 500 ms the deciding process wraps the replaced sender again")
	else
		check(dynamic_news_helper.send_tip == later, set .. ": nobody decides here: the replaced sender is left alone")
	end

	-- outside a session the stock game is left alone, whatever the layer answers
	local is_active = coop.is_active
	coop.is_active = function() return false end
	local offline = function() return true end
	dynamic_news_helper.send_tip = offline
	NOW = NOW + 500
	SendScriptCallback("actor_on_update")
	check(dynamic_news_helper.send_tip == offline, set .. ": no session: the tick wraps nothing")
	coop.is_active = is_active
	NOW = NOW + 500
	SendScriptCallback("actor_on_update")
	check((dynamic_news_helper.send_tip ~= offline) == DECIDES[set], set .. ": the session's next tick takes it over where it is decided")
end

if run_hostplay then
	local passes, fails = PASSES or 0, FAILS or 0
	dofile("tests/lua/support/stubs.lua")
	PASSES, FAILS = passes, fails
	dofile("tests/lua/support/script_sets.lua")
	coop.players = function()
		return { { id = 0, is_self = true }, { id = 1 } }
	end
	level.name = function() return "l01_escape" end
	level.present = function() return false end
	local community = "zombied"
	local npc = {
		alive = function() return true end, clsid = function() return 1 end, best_enemy = function() return nil end,
		id = function() return 42 end,
		character_community = function() return community end, character_name = function() return "Cordon" end,
		character_icon = function() return "icon_cordon" end,
		section = function() return "sim_default_stalker" end,
	}
	db.OnlineStalkers, db.storage = { 42 }, { [42] = { object = npc } }
	local shown = {}
	dynamic_news_helper = {
		IsInvalidMap = function() return false end,
		list_actor_squad_by_id = function() return {} end,
		GetTimePharseAsString = function() return "morning" end,
		GetCommunityDescription = function() return "Loner" end,
		send_tip = function(message) shown[#shown + 1] = message end,
	}
	local mod = setmetatable({}, { __index = _G })
	mod.class = function(name) mod[name] = {} end
	mod.get_actor_true_community = function() return "stalker" end
	mod.IsStalker = function() return true end
	mod.get_object_story_id = function() end
	mod.character_community = function(speaker) return speaker:character_community() end
	mod.strformat = string.format
	mod.utils_data = { collect_translations = function(key) return { key } end }
	mod.device = function() return { is_paused = function() return false end } end
	mod.xr_conditions = { surge_started = function() return false end, surge_complete = function() return true end }
	mod.has_alife_info = function() return true end
	mod.ResetTimeEvent = function() end
	mod.item_device = { is_pda_charged = function() return true end }
	mod.ui_options = { get = function(key)
		if key == "alife/dynamic_news/message_duration" then return 7 end
		return key == "alife/dynamic_news/time_news"
	end }
	local path = game_script("dynamic_news_manager")
	local file = assert(io.open(path, "rb"))
	local body = file:read("*a")
	file:close()
	setfenv(assert(loadstring(body, "@" .. path)), mod)()
	dynamic_news_manager = mod

	load_script_file("coop_mode")
	modes.install(coop_mode, "hostplay")
	load_coop_main()
	load_script_file("coop_trust")
	load_script_file("coop_core_world_news").on_game_start()
	local manager = setmetatable({}, { __index = mod.DynamicNewsManager })
	manager:__init()
	mod.update_settings()

	check(manager.queue.zombied == nil and manager:DumbZombie(), "hostplay: the zombie generator runs for an absent channel")
	manager:TickNews()
	check(#shown == 0 and #SENT == 0, "hostplay: an absent zombie channel produces no display or relay")

	community = "stalker"
	manager:GossipTime()
	manager:TickNews()
	local news = SENT[1]
	local fields = news and coop_main.decode(news.payload)
	check(#shown == 1 and shown[1] == "st_dyn_news_time_morning_" and #SENT == 1
		and news.name == "core.news" and news.target == -1 and fields.m == shown[1] and fields.h == "Cordon, Loner",
		"hostplay: stalker gossip from the host map is displayed and relayed")
end

if run_hostplay then
	local passes, fails = PASSES, FAILS
	MODE = "host"
	dofile("tests/lua/support/stubs.lua")
	PASSES, FAILS = passes, fails
	local shown = {}
	news_manager = { send_tip = function(_, text) shown[#shown + 1] = text end }
	local host, guest = db.actor, { id = function() return 303 end }
	host.id = function() return 0 end
	host.is_talking = function() return false end
	guest.is_talking = host.is_talking
	coop.players = function() return { { id = 0, is_self = true }, { id = 1 }, { id = 2 } } end
	coop.peer_of_avatar = function(id) if id == 303 then return 2 end end
	load_script_file("coop_mode")
	modes.install(coop_mode, "hostplay")
	load_coop_main()
	load_script_file("coop_trust")
	local mods = load_script_file("coop_mods_core")
	local news = load_script_file("coop_core_world_news")
	news.on_game_start()
	local show = from_script("zzzz_arti_jamming_repairs",
		'return function(text) news_manager.send_tip(db.actor, text, nil, "swiss_knife", 6000) end')
	local ok = mods.as_player(guest, show, "container result")
	local first = SENT[1]
	local payload = first and coop_main.decode(first.payload)
	check(ok and db.actor == host and #shown == 0, "guest inventory result stays off the host HUD")
	check(#SENT == 1 and first.name == "core.news" and first.target == 2 and payload.k == "tip"
		and payload.id == "container result" and payload.s == "swiss_knife" and tonumber(payload.st) == 6000,
		"guest receives the original message once, the observer receives nothing")
	mods.as_player(guest, show, "container result")
	check(#SENT == 1 and #shown == 0, "a repeated personal tip is not sent twice or shown on the host")
	local mt = { __eq = function() error("actor objects cannot be compared") end }
	local other = setmetatable({}, mt)
	setmetatable(guest, mt)
	local ran, value = mods.as_player(guest, function()
		news_manager.send_tip(other, "unrelated tip")
		return 17
	end)
	check(ran and value == 17 and shown[1] == "unrelated tip", "a different actor does not inherit the guest's private route")
	SENT, shown = {}, {}
	mods.as_player(guest, news.in_world_scope, show, "world update")
	check(#SENT == 1 and SENT[1].target == -1 and shown[1] == "world update", "world scope still reaches everyone")
	local success = mods.as_player(guest, function() error("interrupted") end)
	check(not success and db.actor == host and not mods.identity_peer(), "a failed action restores the host")
	SENT = {}
	actor_menu.is_hud_free = function() return false end -- host has opened the inventory window
	show("host result")
	check(shown[#shown] == "host result" and #SENT == 0, "the next inventory tip stays with its local owner")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
