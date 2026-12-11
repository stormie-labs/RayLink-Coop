local passed, failed = 0, 0
local function check(ok, label)
	if ok then
		passed = passed + 1
		print("  ok   " .. label)
	else
		failed = failed + 1
		print("  FAIL " .. label)
	end
end

local callbacks, saved = {}, {}
local stale_saved
local text_wnd_inits, static_text_misuse = 0, false
local now, detector_frequency = 1000, 126
local alive, online, radio_panel, calibrating = true, true, false, false
local mic_level, tuned_id, tuned_frequency, effective_frequency = -65, nil, nil, 0
local mic_live, calibration_levels, rf_charge = true, nil, 1
local detector = {
	id = function() return 4 end,
	is_valid = function() return true end,
	section = function() return "detector_radio" end,
	condition = function() return rf_charge end,
	power_critical = function() return 0.05 end,
}
local walkie_valid = true
local walkie = {
	id = function() return 9 end,
	is_valid = function() return walkie_valid end,
	section = function() return "coop_voice_walkie" end,
}
local equipped
local held, wheel_steps = nil, 0
local actor = {
	alive = function() return alive end,
	active_detector = function() return held end,
	item_in_slot = function(_, slot)
		assert(slot == 9, "walkie must use the RF detector slot")
		return equipped
	end,
}
local env = setmetatable({}, { __index = _G })
env._G = env
env.CUIScriptWnd = { Update = function() end }
env.super = function() end
local function widget()
	return {
		SetText = function(self, text) self.text = text end,
		Enable = function(self, enabled) self.enabled = enabled end,
		Show = function(self, shown) self.shown = shown end,
		InitTextureEx = function(self, texture, shader) self.texture, self.shader = texture, shader end,
	}
end
env.CScriptXmlInit = function()
	return {
		ParseFile = function(_, name) assert(name == "ui_detector_rf.xml" or name == "ui_coop_voice_radio.xml") end,
		InitWindow = function() end,
		InitStatic = function(_, path)
			if path == "radio:frequency" or path == "radio:signal" or path == "radio:mic" then
				static_text_misuse = true
			end
			return widget()
		end,
		InitTextWnd = function() text_wnd_inits = text_wnd_inits + 1; return widget() end,
		Init3tButton = function() return widget() end,
	}
end
env.class = function(name)
	return function()
		local cls = {}
		cls.__index = cls
		setmetatable(cls, {
			__call = function()
				local instance = {
					ShowDialog = function(self) self.shown = true end,
					HideDialog = function(self) self.shown = false end,
					IsShown = function(self) return self.shown end,
					Register = function() end,
					AddCallback = function() end,
				}
				for _, field in ipairs({ "frequency", "signal", "mic", "minus", "plus", "power" }) do
					instance[field] = widget()
				end
				setmetatable(instance, cls)
				if name == "UICoopVoiceRadioDisplay" then
					instance.Show, instance.Enable = widget().Show, widget().Enable
				end
				instance:__init()
				return instance
			end,
		})
		env[name] = cls
	end
end
env.RegisterScriptCallback = function(name, callback) callbacks[name] = callback end
env.game = { translate_string = function(key) return key end }
env.time_global = function() return now end
env.ui_events = { BUTTON_CLICKED = 1 }
env.db = { actor = actor }
env.load_var = function(item) return stale_saved or saved[item:id()] end
env.save_var = function(item, _, value) saved[item:id()] = value end
env.coop_mods_radio = {
	voice_receiver = function()
		if equipped == detector and detector_frequency then return detector, detector_frequency end
	end,
}
env.coop = {
	is_active = function() return online end,
	voice_tune_radio = function(id, freq)
		tuned_id, tuned_frequency = id, freq
		return true
	end,
	voice_radio_panel_requested = function()
		local toggle = radio_panel
		radio_panel = false
		return toggle
	end,
	voice_radio_steps = function()
		local steps = wheel_steps
		wheel_steps = 0
		return steps
	end,
	voice_radio_status = function()
		return { level = mic_level, mic_live = mic_live and calibrating,
			range = 3 + mic_level + 65, effective_frequency = effective_frequency }
	end,
	voice_calibration_capture = function(value) calibrating = value end,
	voice_apply_calibration = function(...)
		calibration_levels = { ... }
		return true
	end,
}

local adapter = setmetatable({
	coop_mods_core = { mod = function()
		return {
			get_freq = function() return detector_frequency end,
			actor_has_valid_device = function() return false end,
		}
	end },
}, { __index = _G })
setfenv(assert(loadfile("gamedata/scripts/coop_mods_radio.script")), adapter)()
equipped = detector
local receiver, channel = adapter.voice_receiver(actor)
check(receiver == detector and channel == 126, "an equipped RF uses its frequency even when the stock UI gate is closed")
rf_charge = 0.01
check(adapter.voice_receiver(actor) == nil, "a depleted RF has no voice route")
rf_charge, equipped = 1, nil

setfenv(assert(loadfile("gamedata/scripts/coop_voice_radio.script")), env)()
env.on_game_start()
callbacks.actor_on_first_update()
check(tuned_id == 65535, "clears stale radio on a new actor")
radio_panel = true
callbacks.actor_on_update()
check(env.GUI and tuned_id == 65535, "opens the panel without tuning a walkie in the backpack")
check(env.GUI.frequency.text == "st_coop_radio_no_device" and not env.GUI.plus.enabled,
	"shows an empty detector slot and disables frequency controls")
check(text_wnd_inits == 3 and not static_text_misuse,
	"initializes radio text labels with text-window controls")
equipped, now = walkie, now + 150
callbacks.actor_on_update()
check(tuned_id == 9 and tuned_frequency == 106, "equipping the walkie in the detector slot enables tuning")
check(env.GUI.frequency.text:find("106 MHz", 1, true) and env.GUI.plus.enabled,
	"displays the equipped walkie's frequency and enables its controls")
effective_frequency = 321
now = now + 150
callbacks.actor_on_update()
check(env.GUI.frequency.text:find("106/321 MHz", 1, true),
	"shows the event's effective frequency without overwriting the saved dial")
effective_frequency = 0
now = now + 150
callbacks.actor_on_update()
env.GUI:Step(1)
check(tuned_frequency == 107 and saved[9].frequency == 107, "retunes and persists the radio's frequency")
stale_saved = { frequency = 106, power = true }
now = now + 150
callbacks.actor_on_update()
check(tuned_frequency == 107 and env.GUI.frequency.text:find("107 MHz", 1, true),
	"keeps the active tuning when a periodic scan reads stale saved data")
stale_saved = nil
env.GUI:Power()
check(tuned_id == 65535 and saved[9].power == false, "powering off removes the radio from routing")
check(env.GUI.signal.text == "st_coop_radio_off", "shows that the equipped walkie is switched off")
equipped, now = detector, now + 150
callbacks.actor_on_update()
check(tuned_id == 4 and tuned_frequency == 126, "uses the detector's native frequency")
check(env.GUI.frequency.text:find("126 MHz", 1, true) and not env.GUI.plus.enabled,
	"displays the native detector frequency with read-only controls")
env.GUI:Step(1)
check(tuned_frequency == 126, "the co-op panel leaves the RF detector's dial alone")
detector_frequency, now = 143, now + 150
callbacks.actor_on_update()
check(tuned_frequency == 143, "tracks native RF retuning")
equipped, now = walkie, now + 150
callbacks.actor_on_update()
check(tuned_id == 65535 and saved[9].frequency == 107, "each device retains its own tuning")
env.GUI:Power()
check(tuned_id == 9 and tuned_frequency == 107, "powering on restores the saved frequency")
wheel_steps = 10
callbacks.actor_on_update()
check(tuned_id == 9 and tuned_frequency == 107, "holstered walkie keeps receiving without wheel retuning")
held, wheel_steps = walkie, 10
callbacks.actor_on_update()
check(tuned_frequency == 117 and saved[9].frequency == 117, "a drawn walkie applies Shift-wheel tuning")
wheel_steps = -1
callbacks.actor_on_update()
check(tuned_frequency == 116, "ordinary wheel changes frequency by one")
local display = env.get_device_ui()
display:Update()
check(display.digits[1].texture == "green_1" and display.digits[2].texture == "green_1" and
	display.digits[3].texture == "green_6" and display.digits[3].shader == [[hud\p3d]],
	"the RF model's display shows the independently tuned walkie frequency")
equipped, now = nil, now + 150
callbacks.actor_on_update()
check(tuned_id == 65535, "moving a powered walkie to the backpack clears its tuning")
check(env.frequency(-20) == 1 and env.frequency(1000) == 999 and env.frequency("invalid") == 106,
	"round-trips only valid radio frequencies")

env.GUI:Calibrate()
check(calibrating, "calibration opens local microphone capture")
for _, stage in ipairs({ { -65, 16 }, { -47, 25 }, { -28, 25 }, { -12, 25 } }) do
	mic_level = stage[1]
	for _ = 1, stage[2] do
		now = now + 100
		callbacks.actor_on_update()
	end
end
check(not calibrating and calibration_levels and table.concat(calibration_levels, ",") == "-59,-47,-28,-12",
	"saves the complete silence, whisper, voice and loud profile")
mic_live = false
calibration_levels = nil
env.GUI:Calibrate()
for _ = 1, 16 do
	now = now + 100
	callbacks.actor_on_update()
end
check(not calibrating and not calibration_levels and env.GUI.mic.text == "st_coop_radio_mic_unavailable",
	"calibration ends without saving when capture produces no new samples")
alive, now = false, now + 150
callbacks.actor_on_update()
check(env.GUI == nil and tuned_id == 65535, "death closes the panel and removes radio tuning")
alive, equipped, detector_frequency, now = true, nil, nil, now + 150
callbacks.actor_on_update()
check(tuned_id == 65535, "an empty inventory cannot claim a radio")
alive, equipped, radio_panel, now = true, walkie, true, now + 150
callbacks.actor_on_update()
walkie_valid = false
local replacement_walkie = {
	id = function() return 9 end,
	is_valid = function() return true end,
	section = function() return "coop_voice_walkie" end,
}
saved[9] = { frequency = 145, power = true }
equipped, now = replacement_walkie, now + 150
callbacks.actor_on_update()
check(tuned_frequency == 145, "a replacement object with a reused runtime id loads its own tuning")
callbacks.actor_on_net_destroy()
check(env.GUI == nil and tuned_id == 65535 and not calibrating, "map exit clears tuning and closes the panel")
saved[9] = { frequency = 1000, power = true }
equipped, now = replacement_walkie, now + 150
callbacks.actor_on_update()
check(tuned_frequency == 106 and saved[9].frequency == 1000,
	"invalid legacy tuning falls back without writing the default over saved data")

print(string.format("%d passed, %d failed", passed, failed))
if failed > 0 then os.exit(1) end
