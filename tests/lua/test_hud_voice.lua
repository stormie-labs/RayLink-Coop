dofile("tests/lua/support/menu_stubs.lua")
coop = { voice_devices = function(input)
	return { { id = -1, name = "default" }, { id = 3, name = input and "Mic" or "Headset" } }
end }
local page = load_module("coop_menu_options").build_page()
local opts = {}
for _, group in ipairs(page.gr) do
	for _, opt in ipairs(group.gr) do opts[opt.id] = opt end
end
local player_commands = {
	coop_nick = true, coop_nametags = true, coop_nametags_dist = true,
	coop_voice = true, coop_voice_mute = true, coop_voice_loopback = true, coop_voice_mode = true,
	coop_voice_input = true, coop_voice_output = true, coop_voice_volume = true, coop_voice_threshold = true,
	coop_voice_occlusion = true, coop_voice_reverb = true, coop_voice_radio_volume = true, coop_voice_radio_noise = true,
}
local cmds = {}
for _, g in ipairs(page.gr) do
	for _, o in ipairs(g.gr) do
		if o.cmd and not player_commands[o.cmd] then cmds[#cmds + 1] = o.cmd end
	end
end
check(#cmds == 0, "no console rule of the host is offered (" .. table.concat(cmds, ",") .. ")")
check(opts.voice_hud and opts.voice_hud.def and not opts.voice_hud.cmd, "personal HUD preference")
local inputs = opts.voice_input.content[1](opts.voice_input.content[2])
local outputs = opts.voice_output.content[1](opts.voice_output.content[2])
check(opts.voice_input.cmd == "coop_voice_input" and inputs[2][1] == "3"
	and inputs[2][2] == "Mic" and outputs[2][2] == "Headset", "device ids survive gaps")
check(opts.voice_mode and opts.voice_mode.cmd == "coop_voice_mode" and opts.voice_mode.content[1][1] == "0", "push to talk first")
check(opts.voice_enabled and opts.voice_enabled.bool_to_num and opts.voice_mute.bool_to_num, "numeric switches")
coop_hud_kit = { clean_nick = function(s) return s end }
class = function(name)
	local env = getfenv(2)
	return function() env[name] = {} end
end
local v = load_module("coop_hud_voice")
for _, kx in ipairs({ 1, 0.75, 0.5625 }) do
	local map = { l = 800, r = 1000, t = 530, b = 720 }
	local x, y = v.place(map, 158 * kx, 72, 8 * kx)
	check(x + 158 * kx < map.l and y + 72 == map.b, "left of GAMMA minimap, bottom aligned")
	x, y = v.place({ l = 0, r = 210, t = 0, b = 190 }, 158 * kx, 72, 8 * kx)
	check(x > 210 and y >= 0 and x + 158 * kx <= 1024, "left-hand vanilla minimap")
	x, y = v.place(nil, 158 * kx, 72, 8 * kx)
	check(x > 512 and x + 158 * kx <= 1024 and y > 384 and y + 72 <= 768, "hidden minimap")
end
local peers = { { avatar = 7, nick = "Nora" }, { avatar = 8, nick = "Sasha" } }
for _, role in ipairs({ "host", "guest", "map client" }) do
	local rows = v.lines("transmitting", { 0, 8, 7 }, peers)
	check(#rows == 3 and rows[1].id == "st_coop_voice_self" and rows[2].nick == "Nora"
		and rows[3].nick == "Sasha", role .. " uses one self indicator and stable speaker order")
	check(#v.lines("idle", {}, peers) == 0, "silence is invisible")
	check(#v.lines("off", { 7 }, peers) == 0, "disabled clears stale speakers")
	check(#v.lines("idle", { 0, 99 }, peers) == 0, "no stale name or false self transmission")
	check(v.lines("transport_error", {}, peers)[1].id == "st_coop_voice_transport_error", "failure is distinct from speech")
	check(v.lines("muted", { 8 }, peers)[1].nick == "Sasha", "outgoing mute allows listening")
	check(v.lines("transmitting", {}, peers, true)[1].id == "st_coop_radio_hud_tx", role .. " sees that he speaks into the radio")
end
check(opts.voice_radio_volume.max == 200 and opts.voice_reverb.cmd == "coop_voice_reverb", "the radio and the room are the player's")
-- A second XML read must not add either key twice. The mod can already provide the ping entry.
local xml = load_module("modxml_coop_hud")
for _, existing in ipairs({ false, true }) do
	local bindings = {}
	if existing then bindings.kb_coop_ping = "chat_team" end
	local x = {
		query = function(_, q)
			if q == "group[name=kb_grp_common]" then return { { kids = {} } } end
			local key = q:match("^command%[id=([%w_]+)%]$")
			return bindings[key] and { bindings[key] } or {}
		end,
		insertFromXMLString = function(_, text)
			local key, action = text:match('id="([^"]+)" exe="([^"]+)"')
			check(not bindings[key], "one entry per action")
			bindings[key] = action
		end,
	}
	for i = 1, 2 do xml.inject_keybinding([[ui\ui_keybinding.xml]], x) end
	check(bindings.kb_coop_ping == "chat_team" and bindings.kb_coop_voice == "coop_voice_ptt"
		and bindings.kb_coop_radio_talk == "coop_radio_talk" and bindings.kb_coop_radio_panel == "coop_radio_panel", "independent bindings")
end

check(opts.voice_test and opts.voice_test.cmd == "coop_voice_loopback", "hear the return stream on request")
-- Drive the real window refresh and its session lifecycle against a recording widget tree.
local events, visible, revision, status, ids, reads = {}, true, 0, "idle", {}, 0
local metrics = { kx = 0.75, px = 1, py = 1 }
local k = coop_hud_kit
k.hud_visible = function() return visible end
k.metrics = function() return metrics end
k.el = function(e) return { e = e } end
k.show = function(w, on) w.on = not not on end
k.put = function(w, x, y, width, height) w.x, w.y, w.w, w.h = x, y, width, height end
k.tint = function(w, _, rgb) w.color = rgb end
k.new_text = function() return { tx = { e = { AdjustWidthToText = function() end, GetWidth = function() return 75 end } } } end
k.text_set = function(w, text) w.text = text end
k.text_place = function() end
coop.voice_revision = function() return revision end
coop.voice_status = function() return status end
coop.voice_speakers = function() reads = reads + 1; return ids end
game = { translate_string = function(id) return id end }
coop_core_hud = {
	register_voice_overlay = function(o) events.overlay = o end,
	visible_minimap = function() return { l = 800, r = 1010, t = 520, b = 740 } end,
	shared_views = function() return peers end,
}
db = { actor = {} }
local human = true
coop_mode = { actor_is_player = function() return human end }
get_hud = function() return {
	AddDialogToRender = function(_, w) assert(not events.win); events.win = w end,
	RemoveDialogToRender = function(_, w) assert(w == events.win); events.win = nil end,
} end
CScriptXmlInit = function() return { ParseFile = function() end, InitStatic = function() return {} end } end
super = function() end
setmetatable(v.UICoopVoice, { __call = function(c)
	local w = setmetatable({}, { __index = c })
	w:__init()
	return w
end })
v.on_game_start()
check(events.overlay == v, "registered with the common player HUD")
human = false
v.open()
check(not events.win, "no window for a dedicated server")
human = true
v.open()
v.open()
local win = assert(events.win)
win:Refresh(0)
win:Refresh(100)
check(not win.root.on and reads == 1, "no idle plate or repeated allocation of speaker lists")
status, revision = "missing_key", 1
win:Refresh(200)
check(win.root.on and win.rows[1].warn.on, "show unbound key once")
win:Refresh(7300)
check(not win.root.on, "key hint expires without another packet")
status, ids, revision = "transmitting", { 0, 7 }, 2
win:Refresh(7400)
check(win.rows[1].mic.on and not win.rows[1].warn.on and win.rows[2].label.text == "Nora", "local and remote together")
check(win.root.x + win.root.w < 800 and win.root.y + win.root.h == 740, "real window follows minimap")
visible = false
win:Refresh(7500)
check(not win.root.on, "inventory hides overlay")
visible, status, ids, revision = true, "idle", { 8 }, 3
win:Refresh(7600)
check(win.root.on and win.rows[1].label.text == "Sasha" and not win.rows[2].bg.on, "refresh after returning")
v.set_enabled(false)
v.open()
check(not events.win, "turning off removes window and prevents recreation")
v.set_enabled(true)
v.open()
v.close()
check(not events.win, "session exit unregisters the window")
print(("== %d passed, %d failed"):format(PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
