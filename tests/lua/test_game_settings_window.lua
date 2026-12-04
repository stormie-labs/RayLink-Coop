-- Anomaly Coop test: the window of an existing game's settings (gamedata\scripts\coop_game_settings_window.script), opened by the
-- gear of the Co-op window. It lists the games, reads the card of one into the tabs of coop_game_settings_view (and the save's
-- difficulty factors from the stock option pages), and Save writes only what changed through coop_game_settings.save_edits.
-- A world's settings are changed only where the world is decided: a process that follows another one's world cannot.
-- The engine's UI classes are stand-ins; the node names the script asks for are checked against its two layouts.
-- Not shipped. Run: tools\test_lua.cmd game_settings_window
dofile("tests/lua/support/menu_stubs.lua")

-- ------------------------------------------------------------------------------------------------ strings
local function load_strings(lang, file, into)
	local fh = assert(io.open(ROOT .. "configs/text/" .. lang .. "/" .. file, "rb"))
	local src = fh:read("*a")
	fh:close()
	for id, text in src:gmatch('<string id="([^"]+)">%s*<text>(.-)</text>') do into[id] = text end
	return into
end
STRINGS = {}
for _, file in ipairs({ "st_coop_game.xml", "st_coop_newgame.xml", "st_coop_menu.xml" }) do load_strings("eng", file, STRINGS) end
STRINGS.st_faction_stalker, STRINGS.st_faction_dolg = "Loners", "Duty"
STRINGS.ui_mm_gameplay_gameplay_diff_hit_power = "Hit power"
STRINGS.ui_mm_gameplay_gameplay_diff_hit_power_desc = "How hard the hits are."
STRINGS.ui_mm_lst_off, STRINGS.ui_mm_lst_progressive, STRINGS.ui_mm_lst_full = "Off", "Progressive", "Full"
game = { translate_string = function(id) return STRINGS[id] or id end }
local function tr(id) return STRINGS[id] or id end

-- ------------------------------------------------------------------------------------------------ windows
local function rich_window(path)
	local w = window(path)
	w.items = {}
	function w:ClearList() self.items = {}; self.cur = nil end
	function w:AddItem(text, id) self.items[#self.items + 1] = { text = text, id = id } end
	function w:CurrentID() return self.cur or -1 end
	function w:SetCurrentID(id) self.cur = id end
	return w
end

local LAYOUT, LAYOUT16 = "ui_coop_game_settings.xml", "ui_coop_game_settings_16.xml"
local HAVE_LAYOUT = io.open(ROOT .. "configs/ui/" .. LAYOUT, "r") ~= nil
local function layout_boxes(file)
	local fh = io.open(file, "r")
	if not fh then return {} end
	local src = fh:read("*a"):gsub("<!%-%-.-%-%->", "")
	fh:close()
	local out = {}
	for name, x, y, w, h in src:gmatch('<([%w_]+)%s+x="(%-?%d+)"%s+y="(%-?%d+)"%s+width="(%d+)"%s+height="(%d+)"') do
		out[name] = { x = tonumber(x), y = tonumber(y), w = tonumber(w), h = tonumber(h) }
	end
	return out
end
local BOXES = {}
for _, f in ipairs({ LAYOUT, LAYOUT16 }) do
	XML_FILES[f] = HAVE_LAYOUT and xml_paths(ROOT .. "configs/ui/" .. f) or {}
	BOXES[f] = layout_boxes(ROOT .. "configs/ui/" .. f)
end
XML_FILES["ui_coop_chronicle.xml"] = xml_paths(ROOT .. "configs/ui/ui_coop_chronicle.xml")

local PARSE = LAYOUT -- the engine reads the _16 twin on a wide screen; the test says which one
local base_xml = CScriptXmlInit
function CScriptXmlInit()
	local x = base_xml()
	local parse = x.ParseFile
	function x:ParseFile(f)
		if f == LAYOUT then f = PARSE end
		return parse(self, f)
	end
	local function init(self, path, parent)
		if not self.paths[path] then MISSING_PATHS[#MISSING_PATHS + 1] = self.file .. ": " .. path end
		local w = rich_window(path)
		w.parent = parent
		local box = BOXES[self.file] and BOXES[self.file][path:match("([^:]+)$")]
		if box then w.pos, w.w, w.h = { x = box.x, y = box.y }, box.w, box.h end
		return w
	end
	for _, n in ipairs({ "InitFrame", "InitStatic", "InitTextWnd", "Init3tButton", "InitEditBox", "InitScrollView",
		"InitCheck", "InitComboBox" }) do
		x[n] = init
	end
	return x
end

-- ------------------------------------------------------------------------------------------------ the engine and the games
ACTIVE = false
coop = { is_active = function() return ACTIVE end }
local modes = dofile("tests/lua/support/modes.lua")
local coop_mode_m = load_module("coop_mode")
modes.install(coop_mode_m, "none")

local sc = load_module("coop_game_schema")
local R = load_module("coop_game_record")
load_module("coop_game_settings_view")

local function card(id, over)
	local c = {
		v = 1, id = id, name = "Strelok", created = "2026-10-24 10:00", faction = "stalker", rev = 2,
		world = { story = true, routes = false, difficulty = 2, economy = 3 },
		values = {
			["c|coop_death_mode"] = "hardcore",
			["c|coop_respawn_delay"] = "60",
			["o|coop/coop_session/sleep_rule"] = "host",
			["c|coop_autosave_interval"] = "25",
			["o|some/other/option"] = "1", ["o|some/other/two"] = "2", ["m|addon/x"] = "2",
			["g|hit_power"] = 1.5, ["g|thirst"] = false, ["e|goodwill"] = 0.8, ["e|outfit_drops"] = 2,
			["s|trader_buy_condition_override"] = 40,
		},
		last_played = "2026-10-27 22:10", machine_snapshot_at = "2026-10-24 10:00",
	}
	for k, v in pairs(over or {}) do c[k] = v end
	return c
end

CARDS, ORDER, SAVED, TAKEN, RUNNING = {}, {}, {}, {}, nil
local function standard_cards()
	CARDS = {
		g1 = card("g1", { title = "With Kent", created = "2026-10-29 20:31", last_played = "2026-10-29 23:38" }),
		g2 = card("g2", { faction = "dolg" }),
	}
	CARDS.g2.values["c|coop_respawn_delay"] = "15"
	CARDS.g2.values["g|hit_power"] = nil
	ORDER = { "g1", "g2" }
	SAVED, TAKEN, RUNNING = {}, {}, nil
end
coop_game_settings = {
	list_games = function()
		local out = {}
		for _, id in ipairs(ORDER) do
			local c = CARDS[id]
			out[#out + 1] = { id = c.id, name = c.name, title = c.title, faction = c.faction, created = c.created,
				last_save = c.last_save, last_played = c.last_played, rev = c.rev }
		end
		return out
	end,
	load_card = function(id) return CARDS[id] and R.clone(CARDS[id]) or nil end,
	running_id = function() return RUNNING end,
	-- the real rule of the record decides what a write may hold
	save_edits = function(id, changes)
		SAVED[#SAVED + 1] = { id = id, changes = changes }
		local c = CARDS[id]
		if not c then return false, "no such game" end
		local new, refused, n = R.apply(c, changes)
		if #refused > 0 then return false, "refused: " .. table.concat(refused, ", ") end
		if n == 0 then return true, "unchanged" end
		CARDS[id] = new
		return true, nil, new.rev
	end,
	take_machine = function(id)
		TAKEN[#TAKEN + 1] = id
		local c = CARDS[id]
		if not c then return false, 0 end
		c.values["o|some/other/three"] = "3"
		c.rev = c.rev + 1
		c.machine_snapshot_at = "2026-12-04 12:00"
		return true, 3
	end,
}

-- the stock option pages of the difficulty and the economy (ui_options builds them on first use)
INIT_OPT = 0
ui_options = { options = {} }
function ui_options.init_opt_base()
	INIT_OPT = INIT_OPT + 1
	ui_options.options = {
		{ id = "video", gr = {} },
		{ id = "gameplay", gr = {
			{ id = "general", gr = { { id = "x", type = "check" } } },
			{ id = "economy_diff", gr = {
				{ id = "slide_economy_diff", type = "slide" },
				{ id = "desc_ingame_only", type = "desc" },
				{ id = "condition_buy_override", type = "track", min = 0, max = 100, step = 1 },
				{ id = "goodwill", type = "track", min = 0.5, max = 3, step = 0.1 },
				{ id = "limited_bolts", type = "check" },
				{ id = "outfit_drops", type = "list", content = { { 1, "off" }, { 2, "progressive" }, { 3, "full" } } },
				{ id = "made_up", type = "input" },
			} },
			{ id = "gameplay_diff", gr = {
				{ id = "hit_power", type = "track", min = 0.5, max = 3, step = 0.1 },
				{ id = "thirst", type = "check" },
				{ id = "weight", type = "track", min = 10, max = 50, step = 1, hint = "carry" },
			} },
		} },
	}
end

-- the Co-op window under it
OWNER = { shown = true, visible = true }
function OWNER:Show(b) self.visible = b end
function OWNER:IsShown() return self.shown end

local function call_cb(dlg, name, event)
	local cb = dlg.callbacks[name .. "#" .. event]
	assert(cb, "no callback for " .. tostring(name))
	return cb.f(cb.obj)
end
local function pick(view, dlg, key, index)
	local r = assert(view:row(key), "no row for " .. key)
	r.list.cur = index
	return call_cb(dlg, r.name, ui_events.LIST_ITEM_SELECT)
end
local function index_of(rec, value)
	for i, e in ipairs(rec.entries) do if e[1] == value then return i end end
end
local function texts(list)
	local t = {}
	for _, it in ipairs(list.items) do t[#t + 1] = it.text end
	return table.concat(t, "|")
end

-- ------------------------------------------------------------------------------------------------ the module
print("== the module")
local ok_load, W = pcall(load_module, "coop_game_settings_window")
check(ok_load and type(W) == "table", "coop_game_settings_window loads (" .. tostring(not ok_load and W or "") .. ")")
if not ok_load or type(W) ~= "table" then
	print(string.format("%d passed, %d failed", PASSES, FAILS))
	return
end
check(type(W.open) == "function" and type(W.can_open) == "function" and type(W.may_edit) == "function", "open, can_open, may_edit")
check(HAVE_LAYOUT, "the layout ui_coop_game_settings.xml and its _16 twin are there")
local first_line = io.open(ROOT .. "scripts/coop_game_settings_window.script", "r"):read("*l")
check(first_line == "-- \208\175\208\180\209\128\208\190: \208\177\208\181\208\183 \208\191\209\128\208\190\208\178\208\181\209\128\208\190\208\186 \209\128\208\181\208\182\208\184\208\188\208\176 (docs/MODES.md)"
	or first_line:find("docs/MODES.md", 1, true) ~= nil, "the layer label is the first line")

-- ------------------------------------------------------------------------------------------------ who may
print("== who may change a world's settings")
standard_cards()
check(W.may_edit() and W.can_open({ id = "g1" }), "no session: the player's own games")
check(not W.can_open(nil) and not W.can_open({}) and not W.can_open({ id = 5 }), "no game, no id: no")
ACTIVE = true
modes.install(coop_mode_m, "hostplay")
check(W.may_edit() and W.can_open({ id = "g1" }), "Co-op host in a session: he decides the world")
-- a client: its actor plays, the world is decided by another process (the co-op host, the world server)
local CLIENT = { actor_is_player = function() return true end, decides_world = function() return false end }
modes.install(coop_mode_m, "srv_map", CLIENT)
check(not W.may_edit() and not W.can_open({ id = "g1" }), "a client (of either mode, the operator of a world server too): no")
check(W.open(OWNER, "g1") == nil and OWNER.visible == true and log_has("follows another"),
	"open() refuses a client, says so in the log")
modes.install(coop_mode_m, "srv_map")
check(not W.may_edit(), "a map server: no")
modes.install(coop_mode_m, "srv_world")
check(not W.may_edit(), "the world server has no player and no window")
check(W.open(OWNER, "g1") == nil and OWNER.visible == true and log_has("has no player"), "and open() refuses there")
ACTIVE = false
modes.install(coop_mode_m, "none")

-- ------------------------------------------------------------------------------------------------ opening
print("== opening on a game")
MISSING_PATHS = {}
local w = W.open(OWNER, "g2")
check(w ~= nil and w.shown == true and OWNER.visible == false, "the window is shown, the Co-op window under it is hidden")
check(#MISSING_PATHS == 0, "every node is in " .. LAYOUT .. " (" .. table.concat(MISSING_PATHS, ", ") .. ")")
check(w.id == "g2" and w.view ~= nil, "it opens on the game of the tile")
check(w.title.text == tr("st_coop_game_title"), "the title")
check(w.game_cap.text == tr("st_coop_game_game") and #w.game_list.items == 2 and w.game_list.items[1].text == "With Kent"
	and w.game_list.text == w.game_list.items[2].text, "Game: the list of the cards, the one opened shown")
check(w.info.text:find("Duty", 1, true) ~= nil and w.info.text:find("24 Oct", 1, true) ~= nil, "under it: the faction and the dates")
local v = w.view
check(#v.tabs == 6 and v.tabs[4] == "difficulty" and v.buttons.difficulty.text == tr("st_coop_game_tab_difficulty"),
	"six tabs with the game's labels")
check(v.existing == true, "an existing game")
check(v:row("c|coop_respawn_delay").list.text == "15 s" or v:get("c|coop_respawn_delay") == 15, "a value of the card is shown")
check(v:get("o|coop/coop_session/sleep_rule") == "host", "a string value")
check(v:get("c|coop_autosave_interval") == 25, "a machine value outside the list stays")
check(v:row("c|coop_death_mode").list.enabled == false and v:row("c|coop_death_mode").cap.text:find(tr("st_coop_game_created_only"), 1, true) ~= nil,
	"what is set when the game is created is disabled and says so")
check(v:get("w|story") == true and v:get("w|routes") == false and v:get("w|difficulty") == 2 and v:get("w|economy") == 3,
	"the world's flags and presets from the card")
check(v:row("w|difficulty").list.enabled == false, "the presets cannot be changed")
check(v:row("c|coop_respawn_delay").list.enabled == true, "a session rule can")

print("== the save's difficulty factors")
check(INIT_OPT == 1, "the stock pages are built once when they are not")
local hp, th, cb = v:row("g|hit_power"), v:row("g|thirst"), v:row("s|trader_buy_condition_override")
check(hp ~= nil and th ~= nil and cb ~= nil and v:row("e|goodwill") ~= nil and v:row("e|outfit_drops") ~= nil
	and v:row("e|limited_bolts") ~= nil and v:row("g|weight") ~= nil, "a row per factor of the pages")
check(v:row("e|made_up") == nil and v:row("e|slide_economy_diff") == nil, "no row for a slider, a text or a kind it cannot show")
local order = {}
for _, rec in ipairs(v.rows.difficulty) do order[#order + 1] = rec.key end
check(order[1] == "w|difficulty" and order[2] == "w|economy" and order[3] == "g|hit_power" and order[5] == "g|weight"
	and order[6] == "s|trader_buy_condition_override", "the presets, then the game's factors, then the economy's, in the pages' order")
check(hp.cap.text == "Hit power", "the stock caption of the option")
check(v:row("g|weight").cap.text == "ui_mm_carry", "an option with its own name (hint) keeps it")
check(#hp.entries == 26 and hp.entries[1][1] == 0.5 and hp.entries[26][1] == 3, "a slider becomes its steps (0.5 .. 3 by 0.1)")
check(hp.list.text == "", "g2 has no value of it: blank")
check(hp.list.enabled == false, "and it cannot be changed")
check(th.list.text == tr("st_coop_game_off") and th.list.enabled == true, "a flag")
check(v:row("e|outfit_drops").list.text == "Progressive", "a list of the stock page")
check(v:row("e|goodwill").list.text == "0.8", "a number")
check(cb.list.text == "40" and #cb.entries == 101, "the trader's condition 0..100")

print("== description of the row under the cursor")
v:select("difficulty")
v.scrolls.difficulty.hot = true
v:row("g|hit_power").row.hot = true
w:Update()
check(w.desc.text == "How hard the hits are.", "the description line shows the stock description")
v:row("g|hit_power").row.hot = false
v.scrolls.difficulty.hot = false
v:select("death")
w:Update()
check(w.desc.text == tr("st_coop_game_desc_hint"), "no row: the hint")

-- ------------------------------------------------------------------------------------------------ saving
print("== Save writes only what changed")
local before = R.clone(CARDS.g2)
pick(v, w, "c|coop_respawn_delay", index_of(v:row("c|coop_respawn_delay"), 120))
pick(v, w, "g|thirst", index_of(th, true))
pick(v, w, "e|goodwill", index_of(v:row("e|goodwill"), 1.5))
click(w, "btn_gs_save")
local s = SAVED[#SAVED]
local n = 0
for _ in pairs(s and s.changes or {}) do n = n + 1 end
check(s and s.id == "g2" and n == 3, "save_edits of this game with the three changed keys (" .. n .. ")")
check(s.changes["c|coop_respawn_delay"] == "120" and s.changes["g|thirst"] == true and s.changes["e|goodwill"] == 1.5,
	"a session rule as the record keeps it, a factor as the save keeps it")
check(CARDS.g2.rev == before.rev + 1 and CARDS.g2.values["c|coop_respawn_delay"] == "120", "the card has them (rev + 1)")
check(CARDS.g2.values["o|some/other/option"] == "1" and CARDS.g2.world.difficulty == 2, "nothing else moved")
check(w.status.text == tr("st_coop_game_saved"), "it says when they apply")
click(w, "btn_gs_save")
check(#SAVED == 1 and w.status.text == tr("st_coop_game_unchanged"), "nothing changed since: nothing is written")
RUNNING = "g2"
pick(v, w, "c|coop_respawn_delay", index_of(v:row("c|coop_respawn_delay"), 30))
click(w, "btn_gs_save")
check(#SAVED == 2 and w.status.text == tr("st_coop_game_running"), "the game that runs now: the variant text")
RUNNING = nil
local real_save = coop_game_settings.save_edits
coop_game_settings.save_edits = function() return false, "the card cannot be written" end
pick(v, w, "c|coop_respawn_delay", index_of(v:row("c|coop_respawn_delay"), 60))
click(w, "btn_gs_save")
check(w.status.text:find("the card cannot be written", 1, true) ~= nil, "a failed write says why")
coop_game_settings.save_edits = real_save

print("== a guest cannot write a world's settings")
local saved_n = #SAVED
ACTIVE = true
modes.install(coop_mode_m, "srv_map", CLIENT)
pick(v, w, "c|coop_respawn_delay", index_of(v:row("c|coop_respawn_delay"), 300))
click(w, "btn_gs_save")
check(#SAVED == saved_n and w.status.text == tr("st_coop_game_host_only"),
	"a window left open while this player joined someone's session: Save refuses, nothing is written")
v:select("other")
w:Update()
click(w, "btn_gs_take")
check(#TAKEN == 0 and w.status.text == tr("st_coop_game_host_only"), "and the machine's options are not taken")
v:select("death")
w:Update()
ACTIVE = false
modes.install(coop_mode_m, "none")

print("== another game in the list")
w.game_list.cur = 1
call_cb(w, "list_gs_game", ui_events.LIST_ITEM_SELECT)
check(w.id == "g1" and v:get("c|coop_respawn_delay") == 60 and v:row("g|hit_power").list.text == "1.5", "the window shows that game")
check(v.values["c|coop_respawn_delay"] == "60", "its own values, not the other's edit")
check(w.status.text == "", "the old status is gone")

print("== take the current ones from this machine")
v:select("other")
w:Update()
check(w.take.btn.shown and w.other_shown, "the button is on the Other tab")
check(v.page_text.other.text:find("2", 1, true) ~= nil and v.page_text.other.text:find("2026-10-24 10:00", 1, true) ~= nil,
	"the page: how many options the game keeps and when they were taken")
click(w, "btn_gs_take")
check(#TAKEN == 0 and w.status.text == tr("st_coop_game_take_machine_confirm"), "the first click asks")
click(w, "btn_gs_take")
check(TAKEN[1] == "g1" and w.status.text:find("3", 1, true) ~= nil, "the second one takes them and says how many")
check(v.page_text.other.text:find("2026-12-04 12:00", 1, true) ~= nil, "the page shows the new date")
v:select("death")
w:Update()
check(not w.take.btn.shown, "other tabs: no button")
click(w, "btn_gs_take")
click(w, "btn_gs_take")
check(#TAKEN == 1, "a hidden button does nothing")

print("== Cancel, Esc")
click(w, "btn_gs_cancel")
check(w.shown == false and OWNER.visible == true, "Cancel closes the window and shows the Co-op window again")
local w2 = W.open(OWNER, "g1")
check(w2 == w and w.shown == true and w.id == "g1", "opening again reuses the window and reads the card again")
check(INIT_OPT == 1, "the stock pages are not built again")
w:OnKeyboard(DIK_keys.DIK_ESCAPE, ui_events.WINDOW_KEY_PRESSED)
check(w.shown == false and OWNER.visible == true, "Esc closes it too")
check(W.open(OWNER, "nope") == nil and OWNER.visible == true, "a game without a card: nothing opens")

print("== the wide layout")
PARSE = LAYOUT16
MISSING_PATHS = {}
local owner16 = { shown = true, visible = true, Show = OWNER.Show, IsShown = OWNER.IsShown }
local w16 = W.open(owner16, "g1")
check(w16 ~= nil and #MISSING_PATHS == 0, "every node is in " .. LAYOUT16 .. " (" .. table.concat(MISSING_PATHS, ", ") .. ")")
PARSE = LAYOUT
do
	-- the two layouts hold the same nodes; the wide one is the 4:3 one at 0.75 of its widths (the glyphs are that much
	-- narrower in the 1024 units of a wide screen); the backdrop covers the screen in both
	local a, b = BOXES[LAYOUT], BOXES[LAYOUT16]
	local bad = {}
	for name, box in pairs(a) do
		local o = b[name]
		if not o then
			bad[#bad + 1] = name .. " missing"
		elseif o.y ~= box.y or o.h ~= box.h then
			bad[#bad + 1] = name .. " y/h"
		elseif box.w > 2 and box.w < 1024 and math.abs(o.w - box.w * 0.75) > 1 then
			bad[#bad + 1] = name .. " w"
		end
	end
	check(#bad == 0, "the 16:9 layout is the 4:3 one at 0.75 of the widths (" .. table.concat(bad, ", ") .. ")")
end

print("== the texts fit")
do
	local font = dofile("tests/lua/support/font_letterica.lua")
	local g = BOXES[LAYOUT]
	local RUS = load_strings("rus", "st_coop_game.xml", {})
	load_strings("rus", "st_coop_menu.xml", RUS)
	for _, lang in ipairs({ { "eng", STRINGS }, { "rus", RUS } }) do
		local t = lang[2]
		local bad = {}
		for i, tab in ipairs(sc.TABS) do
			local label = t["st_coop_game_tab_" .. tab]
			local box = g["btn_gs_tab_" .. i] and g["btn_gs_tab_" .. i].w - 12
			if not (label and box and font.width(font.W16, label) <= box) then bad[#bad + 1] = tab end
		end
		check(#bad == 0, lang[1] .. ": the tab labels fit their buttons (" .. table.concat(bad, ", ") .. ")")
		for _, pair in ipairs({ { "st_coop_game_save", "cap_gs_save" }, { "st_coop_menu_btn_cancel", "cap_gs_cancel" },
			{ "st_coop_game_take_machine", "cap_gs_take" }, { "st_coop_game_take_machine_yes", "cap_gs_take" },
			{ "st_coop_game_game", "cap_gs_game" } }) do
			local text, box = t[pair[1]], g[pair[2]]
			check(text ~= nil and box ~= nil and font.width(font.W16, text) <= box.w - 8,
				lang[1] .. ": " .. pair[1] .. " fits " .. pair[2])
		end
		local caps = {}
		for _, tab in ipairs(sc.TABS) do
			for _, it in ipairs(sc.items(tab)) do
				local cap = t[it.text]
				if cap and it.when == "create" then cap = cap .. " (" .. t.st_coop_game_created_only .. ")" end
				if cap and font.width(font.W16, cap) > g.cap_gs_row.w then caps[#caps + 1] = cap end
			end
		end
		check(#caps == 0, lang[1] .. ": the captions fit (" .. table.concat(caps, " | ") .. ")")
		local lines = font.lines(font.W16, t.st_coop_game_running, g.text_gs_status.w)
		check(lines * 18 <= g.text_gs_status.h, lang[1] .. ": the longest status fits its box (" .. lines .. " lines)")
		local q = font.lines(font.W16, t.st_coop_game_take_machine_confirm, g.text_gs_status.w)
		check(q * 18 <= g.text_gs_status.h, lang[1] .. ": the question fits too (" .. q .. " lines)")
	end
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
