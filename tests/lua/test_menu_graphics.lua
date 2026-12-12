-- Exercise the actual Anomaly / build options tree and Apply path without a device or network.
dofile("tests/lua/support/menu_stubs.lua")
load_module("coop_mods_core")
local stock = game_script("ui_options")
local function noop() end
function ini_file() return { r_float_ex = noop } end
ini_file_ex = ini_file
utils_xml = { is_widescreen = noop }
GetARGB = noop
random_choice = noop
function copy_table(dst, src) for k, v in pairs(src) do dst[k] = v end end
function empty_table(t) for k in pairs(t) do t[k] = nil end end
function str_explode(s) local t = {} for part in s:gmatch("[^/]+") do t[#t+1] = part end return t end
function clamp(v, lo, hi) return math.max(lo, math.min(v, hi)) end
function round_idp(v) return v end
level = { present = noop }
game = { translate_string = function(id) return id end }
Unregister_UI = noop
local commands, vars = {}, {}
function get_console_cmd(_, cmd) return vars[cmd] end
function exec_console_cmd(line) commands[#commands+1] = line end
axr_main = { config = { r_value = noop, w_value = noop, save = noop } }
local translations = {}
for _, lang in ipairs({"eng", "rus"}) do
	local f = assert(io.open("gamedata/configs/text/" .. lang .. "/st_coop_menu.xml", "rb"))
	translations[lang] = f:read("*a")
	f:close()
	check(not translations[lang]:find("NVIDIA", 1, true), "standard strings omit optional branding")
	local extra = assert(io.open("packaging/nvidia/gamedata/configs/text/" .. lang .. "/st_coop_graphics_nv.xml", "rb"))
	translations[lang] = translations[lang] .. extra:read("*a")
	extra:close()
end
local function translated(id)
	for lang, xml in pairs(translations) do
		check(xml:find('<string id="' .. id .. '">', 1, true), lang .. " missing " .. id)
	end
end
local function setup(active, early, overrides)
	vars = { renderer = "renderer_r4", r__graphics_api_active = active, r__graphics_api = active == "dx12" and "dx11" or "dx12",
		r4_upscaler = "off", r4_upscaler_quality = "quality", r4_upscaler_sharpness = "0.2", r4_framegen = "off",
		r4_upscaler_active = "off", r4_framegen_active = "off", r4_reflex = "off", r4_reflex_active = "off", r4_dlss_multiplier = "2" }
	for cmd, value in pairs(overrides or {}) do vars[cmd] = value end
	ui_options = setmetatable({}, {__index = _G})
	setfenv(assert(loadfile(stock)), ui_options)()
	if early then ui_options.init_opt_base() end
	local menu = setmetatable({}, {__index = _G})
	setfenv(assert(loadfile("gamedata/scripts/coop_menu_options.script")), menu)()
	menu.install()
	menu.install()
	if not early then ui_options.init_opt_base() end
end
CUIScriptWnd = { Update = noop }
function vector2() return { set = noop } end
local function window()
	local rows = {}
	local function clear() rows = {} end
	local function record(_, _, _, path, id, row)
		local key = row.cmd or id
		assert(not rows[key], "duplicate " .. key)
		rows[key] = row
		return 10
	end
	local function note(self, _, _, row)
		rows[row.id] = row
		if row.type ~= "desc" then return 10 end
		local xml = { InitTextWnd = function()
			return {
				SetText = function(_, text) row.displayed = text end,
				GetWidth = function() return 512 end, GetHeight = function() return 20 end,
				SetWndSize = noop, AdjustHeightToText = noop, SetTextColor = noop,
			}
		end }
		return ui_options.UIOptions.Register_Desc(self, xml, nil, row)
	end
	local function clone(t)
		if type(t) ~= "table" then return t end
		local copy = {}
		for k, v in pairs(t) do copy[k] = clone(v) end
		return copy
	end
	local win = setmetatable({
		xml = {InitStatic = function() return {SetWndSize=noop, GetWidth=function() return 10 end, SetAutoDelete=noop} end},
		scroll_opt = {Clear=clear, AddWindow=noop}, dlg_controls = {Show=noop}, hint_wnd = {Update=noop},
		_Cap={}, _Check={}, _List={}, _Input={}, _Track={}, _Radio={},
		Register_Preset=noop, Register_Desc=note, Register_Title=note, Register_Slide=note, Register_Line=note,
		Register_List=record, Register_Check=record, Register_Track=record, Register_Button=record,
		Register_Radio=record, Register_Input=record, UpdatePending=noop, On_Cancel=noop,
		last_path="video/basic", last_curr_tree=clone(ui_options.options[1].gr[1]),
	}, {__index = ui_options.UIOptions})
	win:Reset_opt(win.last_curr_tree, win.last_path)
	return win, function() return rows end
end
local function visible()
	local _, read = window()
	check(ui_options.get_opt_table("video/basic/resolution").cmd == "vid_mode", "stock index preserved")
	return read()
end
local function apply(row, before, after, restart)
	local dialog, shown
	local win = setmetatable({
		_Cap = {}, _Input = {}, UpdatePending = noop, HideDialog = noop,
		owner = { ShowDialog = noop, Show = noop, SetMsg = noop },
		message_box = {
			InitMessageBox = function(_, name) dialog = name end,
			ShowDialog = function(_, show) shown = show end,
		},
	}, {__index = ui_options.UIOptions})
	check(win:GetCurrentValue("video/basic", row.id, row) == before, "read requested " .. row.id)
	commands = {}
	if row.type == "list" then
		local index
		for i, pair in ipairs(row.content) do if pair[1] == after then index = i end end
		win:Callback_List({CurrentID = function() return index end}, "video/basic", row.id, row)
	else
		win:Callback_Track({SetText = noop}, "video/basic", row.id, row, after)
	end
	check(#commands == 0, "pending until Apply")
	win:On_Accept()
	check(table.concat(commands, "|") == row.cmd .. " " .. after .. "|cfg_save", "persist " .. row.cmd)
	check((dialog == "message_box_restart_game" and shown) == restart, "restart dialog " .. row.id)
end
local function choices(row, tokens, def)
	check(row and row.type == "list" and row.no_str and row.def == def, "list " .. tokens)
	local values = {}
	for i, pair in ipairs(row.content) do values[i] = pair[1] translated(pair[2]) end
	check(table.concat(values, ",") == tokens, tokens)
end
setup(nil, false)
local legacy = visible()
check(legacy.renderer and not legacy.r__graphics_api, "legacy engine retains stock menu")
for _, early in ipairs({false, true}) do
	setup("dx11", early)
	local rows = visible()
	choices(rows.r__graphics_api, "dx11,dx12", "dx11")
	check(not rows.renderer and rows.r4_upscaler and rows.r4_upscaler_quality and rows.r4_framegen and rows.r4_upscaler_sharpness, "DX11 can prepare all FSR controls for requested DX12")
	check(rows.coop_api_active.text == "st_coop_dx11_requested_dx12", "fallback is visible")
	translated(rows.coop_api_active.text)
	check(not rows.coop_rtx_mark and not rows.coop_graphics_credits and not rows.coop_graphics_notice, "no vendor credits in standard build")
	apply(rows.r__graphics_api, "dx12", "dx11", true)
	setup("dx12", early)
	for build = 1, 2 do
		if build == 2 then ui_options.init_opt_base() end
		rows = visible()
		check(rows.coop_api_active.text == "st_coop_dx12_requested_dx11", "active DX12")
		apply(rows.r__graphics_api, "dx11", "dx12", true)
		translated(rows.coop_api_active.text)
		choices(rows.r4_upscaler, "off,fsr", "off")
		choices(rows.r4_framegen, "off,fsr", "off")
		choices(rows.r4_upscaler_quality, "native_aa,quality,balanced,performance,ultra_performance", "quality")
		local sharp = rows.r4_upscaler_sharpness
		check(sharp.type == "track" and sharp.val == 2 and sharp.min == 0 and sharp.max == 1 and sharp.def == 0.2, "sharpness range")
		for _, cmd in ipairs({"r__graphics_api", "r4_upscaler", "r4_framegen", "r4_upscaler_quality", "r4_upscaler_sharpness"}) do
			local id = "ui_mm_video_basic_" .. rows[cmd].id
			translated(id)
			translated(id .. "_desc")
		end
		apply(rows.r4_upscaler, "off", "fsr", true)
		apply(rows.r4_framegen, "off", "fsr", true)
		apply(rows.r4_upscaler_quality, "quality", "native_aa", true)
		apply(sharp, 0.2, 0.65, false)
		for _, up in ipairs({"off", "fsr"}) do
			for _, fg in ipairs({"off", "fsr"}) do
				vars.r4_upscaler_active, vars.r4_framegen_active = up, fg
				local status = visible()
				check(status.coop_up_active.text == "st_coop_up_active_" .. up, "live upscaling status")
				local expected = fg == "off" and "st_coop_fg_active_off" or "st_coop_fg_menu"
				check(status.coop_fg_active.text == expected, "menu cannot confirm gameplay generation")
				translated(status.coop_up_active.text)
				translated(status.coop_fg_active.text)
			end
		end
	end
end
-- Capabilities are independent. The menu never infers support from the GPU name
-- or a saved request. Runtime status can change after the options tree was built.
for _, fg in ipairs({"off", "on"}) do
	setup("dx12", false, { r4_nvidia_build = "1", r4_dlss_available = "1", r4_dlss_fg_max = fg == "on" and "2" or "0" })
	local rows = visible()
	choices(rows.r4_upscaler, "off,fsr,dlss", "off")
	choices(rows.r4_framegen, fg == "on" and "off,fsr,dlss" or "off,fsr", "off")
	check(not rows.r4_dlss_multiplier and not rows.r4_reflex, "no unavailable MFG or Reflex controls")
	check(rows.r4_upscaler_quality.content[1][2] == "st_coop_graphics_dlaa", "native mode explains DLAA")
	translated(rows.r4_upscaler_quality.content[1][2])
	apply(rows.r4_upscaler, "off", "dlss", true)
	if fg == "on" then apply(rows.r4_framegen, "off", "dlss", true) end
	vars.r4_upscaler_active = "dlss"
	vars.r4_framegen_active = fg == "on" and "dlss" or "off"
	rows = visible()
	check(rows.coop_up_active.text == "st_coop_up_active_dlss", "actual DLSS")
	check(rows.coop_fg_active.text == (fg == "on" and "st_coop_fg_menu" or "st_coop_fg_active_off"), "generation pauses in menu")
	translated(rows.coop_up_active.text)
	translated(rows.coop_fg_active.text)
end
setup("dx12", false, { r4_xess_available = "1" })
local intel = visible()
choices(intel.r4_upscaler, "off,fsr,xess", "off")
choices(intel.r4_framegen, "off,fsr", "off")
apply(intel.r4_upscaler, "off", "xess", true)
vars.r4_upscaler, vars.r4_upscaler_active = "xess", "xess"
vars.r4_xess_available = "0"
intel = visible()
choices(intel.r4_upscaler, "off,fsr,xess", "off")
check(intel.r4_upscaler.content[3][2] == "st_coop_graphics_xess_unavailable", "saved unsupported XeSS can be cleared")
check(intel.coop_up_active.text == "st_coop_up_active_xess", "actual XeSS status")
vars.r4_xess_fg_available = "1"
intel = visible()
choices(intel.r4_framegen, "off,fsr,xess", "off")
apply(intel.r4_framegen, "off", "xess", true)
vars.r4_framegen, vars.r4_xess_fg_available = "xess", "0"
intel = visible()
choices(intel.r4_framegen, "off,fsr,xess", "off")
check(intel.r4_framegen.content[3][2] == "st_coop_graphics_xess_unavailable", "saved unsupported XeSS FG can be cleared")
for _, key in ipairs({"st_coop_graphics_xess", "st_coop_graphics_xess_unavailable", "st_coop_up_active_xess"}) do translated(key) end
setup("dx12", false, {r4_nvidia_build = "1", r4_dlss_available = "1", r4_xess_available = "1"})
choices(visible().r4_upscaler, "off,fsr,dlss,xess", "off")

setup("dx11", false, { r__graphics_api = "dx11" })
local win, read = window()
check(not read().r4_upscaler and not read().r4_framegen, "DX11 hides unrequested DX12 features")
translated(read().coop_api_active.text)
local function select_index(row, index)
	win:Callback_List({CurrentID = function() return index end}, win.last_path, row.id, row)
	win:Update()
end
commands = {}
select_index(read().r__graphics_api, 2)
check(read().r4_upscaler and read().r4_framegen and not commands[1], "reveal options before Apply")
check(read().coop_api_active.displayed == "st_coop_dx11_requested_dx12", "explain mismatch before restart")
select_index(read().r__graphics_api, 1)
check(not read().r4_upscaler, "switching back hides options")
select_index(read().r__graphics_api, 2)
select_index(read().r4_upscaler, 2)
win:On_Accept()
check(commands[3] == "cfg_save", "one config save for both pending choices")
for i = 1, 2 do
	local cmd, value = commands[i]:match("^(%S+) (%S+)$")
	vars[cmd] = value
end
local reopened = visible()
check(vars.r__graphics_api == "dx12" and vars.r4_upscaler == "fsr", "saved together")
check(reopened.r4_upscaler and reopened.coop_api_active.displayed == "st_coop_dx11_requested_dx12", "reopened while DX11 still active")
setup("dx12", false, { r__graphics_api = "dx12" })
translated(visible().coop_api_active.text)
setup("dx12", true, {r4_nvidia_build = "1"})
check(not visible().r4_reflex, "no Reflex without capability")
vars.r4_reflex_available, vars.r4_dlss_fg_max = "1", "4"
local supported = visible()
translated(supported.coop_graphics_credits.text)
translated(supported.coop_rtx_mark.text)
translated(supported.coop_graphics_notice.text)
choices(supported.r4_reflex, "off,on,boost", "off")
choices(supported.r4_dlss_multiplier, "2,3,4", "2")
apply(supported.r4_reflex, "off", "boost", true)
apply(supported.r4_dlss_multiplier, "2", "4", true)
for _, row in ipairs({supported.r4_reflex, supported.r4_dlss_multiplier}) do
	translated("ui_mm_video_basic_" .. row.id)
	translated("ui_mm_video_basic_" .. row.id .. "_desc")
end
vars.r4_dlss_fg_max = "6"
choices(visible().r4_dlss_multiplier, "2,3,4,5,6", "2")
for _, token in ipairs({"off", "on", "boost"}) do
	vars.r4_reflex_active = token
	local status = visible().coop_reflex_active
	check(status.text == "st_coop_reflex_active_" .. token, "Reflex status")
	translated(status.text)
end
setup("dx12", false, {r4_nvidia_build = "1", r4_upscaler = "dlss"})
local saved = visible().r4_upscaler
check(saved.content[3][2] == "st_coop_graphics_dlss_unavailable", "explain unsupported saved request")
translated(saved.content[3][2])
apply(saved, "dlss", "off", true)
setup("dx12", false, { r4_nvidia_build = "1", r4_dlss_available = "1", r4_dlss_fg_max = "4" })
win, read = window()
select_index(read().r4_upscaler, 3)
select_index(read().r4_framegen, 2)
check(read().coop_mixed and read().coop_mixed.displayed == "st_coop_mixed", "warn about incompatible pending providers")
translated(read().coop_mixed.text)
select_index(read().r4_framegen, 3)
check(not read().coop_mixed, "clear warning for matching providers")
check(read().coop_fg_active.displayed == "st_coop_fg_menu", "pending DLSS generation cannot confirm activity")
setup("dx12", false, {r__graphics_api = "dx12", r4_framegen = "fsr", r4_upscaler_active = "fsr"})
win, read = window()
check(read().coop_fg_active.displayed == "st_coop_fg_menu", "selected FSR with inactive generation explains menu pause")
check(read().coop_up_active.displayed == "st_coop_up_active_fsr", "upscaler keeps its independent engine status")
translated("st_coop_fg_menu")
select_index(read().r4_framegen, 1)
check(read().coop_fg_active.displayed == "st_coop_fg_active_off", "pending Off removes pause hint")
select_index(read().r4_framegen, 2)
check(read().coop_fg_active.displayed == "st_coop_fg_menu", "pending FSR restores pause hint")
setup("dx11", false, {r__graphics_api = "dx12", r4_framegen = "fsr"})
check(visible().coop_fg_active.displayed == "st_coop_fg_active_off", "DX11 cannot generate frames")
setup("dx12", false, {r4_nvidia_build = "0", r4_dlss_available = "1", r4_dlss_fg_max = "6", r4_reflex_available = "1"})
local standard = visible()
choices(standard.r4_upscaler, "off,fsr", "off")
choices(standard.r4_framegen, "off,fsr", "off")
check(not standard.coop_rtx_mark and not standard.r4_reflex and not standard.r4_dlss_multiplier, "standard build stays vendor-neutral")
print(string.format("%d passed, %d failed", PASSES, FAILS))
