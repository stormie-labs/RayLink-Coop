-- The voice activity HUD follows live local / peer transmission state and hides when idle.
local FAILS, PASSES = 0, 0
local function check(ok, label)
	if ok then
		PASSES = PASSES + 1
		print("  ok   " .. label)
	else
		FAILS = FAILS + 1
		print("  FAIL " .. label)
	end
end

local now, callbacks, rendered = 1000, {}, {}
local local_speaking, peer_speaking, voice_on, voice_mode = true, false, true, 0
local radio_tx, radio_rx = false, false

local function window(path)
	local w = { path = path, visible = true, text = "", width = 0 }
	function w:Show(on) self.visible = on end
	function w:SetWndPos(pos) self.x, self.y = pos.x, pos.y end
	function w:SetWndSize(size) self.width, self.height = size.x, size.y end
	function w:SetTextureColor(color) self.color = color end
	function w:SetText(text) self.text = text end
	function w:SetTextColor(color) self.text_color = color end
	function w:GetWidth() return self.width end
	function w:AdjustWidthToText() self.width = #self.text * 7 end
	return w
end

function class(name)
	return function(base)
		local cls = {}
		cls.__index = cls
		setmetatable(cls, {
			__index = base,
			__call = function(c, ...)
				local instance = setmetatable({}, c)
				instance:__init(...)
				return instance
			end,
		})
		_G[name] = cls
	end
end
function super() end
CUIScriptWnd = { Update = function() end }

CScriptXmlInit = function()
	return {
		ParseFile = function(_, path) check(path == "ui_coop_voice.xml", "loads the dedicated voice HUD layout") end,
		InitStatic = function(_, path) return window(path) end,
		InitTextWnd = function(_, path) return window(path) end,
	}
end

coop_hud_kit = {
	clean_nick = function(nick) return (tostring(nick or "?"):gsub("%%", "")) end,
	el = function(e) return { e = e } end,
	show = function(w, on) w.shown = on; w.e:Show(on) end,
	put = function(w, x, y, width, height)
		w.x, w.y, w.w, w.h = x, y, width or w.w, height or w.h
		w.e:SetWndPos({ x = x, y = y })
		if width then w.e:SetWndSize({ x = width, y = height }) end
	end,
	tint = function(w, alpha, color) w.alpha, w.color = alpha, color end,
	metrics = function() return { W = 1920, H = 1080, kx = 0.75, px = 1024 / 1920, py = 768 / 1080 } end,
	hud_visible = function() return true end,
	zone_map = function() return nil end,
	minimap_rect = function() return nil end,
	new_text = function(xml, parent, node)
		return { tx = { e = xml:InitTextWnd(node, parent) }, sh = { e = xml:InitTextWnd(node, parent) } }
	end,
	text_set = function(label, text, _, color)
		label.text, label.color = text, color
		label.tx.e:SetText(text)
		label.sh.e:SetText(text)
	end,
	text_place = function(label, x, y, width, height)
		coop_hud_kit.put(label.tx, x, y, width, height)
		coop_hud_kit.put(label.sh, x + 1, y + 1, width, height)
	end,
}

coop = {
	is_active = function() return true end,
	is_live = function() return true end,
	voice_self_speaking = function() return local_speaking end,
	voice_peer_speaking = function(id) return id == 2 and peer_speaking end,
	voice_radio_status = function() return { tx = radio_tx } end,
	voice_peer_radio_speaking = function(id) return id == 2 and radio_rx end,
	players = function()
		return {
			{ id = 1, nick = "Me", is_self = true },
			{ id = 2, nick = "Peer%Nick", is_self = false },
		}
	end,
}
coop_mode = { decides_world = function() return false end }
db = { actor = {} }
game = { translate_string = function(id)
	if id == "st_coop_voice_hud_self_ptt" then return "PTT: YOU" end
	if id == "st_coop_voice_hud_self_vad" then return "VAD: YOU" end
	return id
end }
get_console_cmd = function(_, name)
	if name == "coop_voice" then return voice_on and "1" or "0" end
	if name == "coop_voice_mode" then return tostring(voice_mode) end
	return "0"
end
time_global = function() return now end
printf = function() end
RegisterScriptCallback = function(name, callback) callbacks[name] = callback end
local hud = {
	AddDialogToRender = function(_, dialog) rendered[#rendered + 1] = dialog end,
	RemoveDialogToRender = function(_, dialog)
		for i, item in ipairs(rendered) do if item == dialog then table.remove(rendered, i); break end end
	end,
}
get_hud = function() return hud end

local script_env = setmetatable({
	_G = false,
	coop = coop,
	coop_hud_kit = coop_hud_kit,
	get_console_cmd = get_console_cmd,
	printf = printf,
}, { __index = _G })
script_env._G = script_env
setfenv(assert(loadfile("gamedata/scripts/coop_hud_voice.script")), script_env)()
script_env.on_game_start()
callbacks.actor_on_update()
local overlay = script_env.get_window()
check(overlay ~= nil and #rendered == 1, "opens the overlay during a live co-op session")

overlay:Update()
check(overlay.root.shown and overlay.rows[1].label.text == "PTT: YOU", "shows the local transmit state")

voice_mode, now = 1, now + 100
overlay:Update()
check(overlay.rows[1].label.text == "VAD: YOU", "reflects the active voice mode while transmitting")

radio_tx, now = true, now + 100
overlay:Update()
check(overlay.rows[1].label.text == "RADIO TX", "identifies local radio transmission")
radio_tx, now = false, now + 100
overlay:Update()
check(overlay.rows[1].label.text == "VAD: YOU", "restores the spoken voice label after radio transmission")

voice_mode, local_speaking, peer_speaking, now = 0, false, true, now + 100
overlay:Update()
check(overlay.rows[1].label.text == "PeerNick", "shows a speaking peer with a cleaned nickname")

radio_rx, now = true, now + 100
overlay:Update()
check(overlay.rows[1].label.text == "RADIO RX  PeerNick", "identifies radio reception and its speaker")

radio_rx, peer_speaking, now = false, false, now + 100
overlay:Update()
check(not overlay.root.shown, "hides the panel when nobody is transmitting")

voice_on, local_speaking, now = false, true, now + 100
overlay:Update()
check(not overlay.root.shown, "hides the panel when voice chat is disabled")

script_env.set_enabled(false)
callbacks.actor_on_update()
check(script_env.get_window() == nil and #rendered == 0, "removes the overlay when its HUD option is disabled")

print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
