-- The callback only receives a code and the engine's text, including after a post-join rejection.
dofile("tests/lua/support/menu_stubs.lua")
XML_FILES["ui_coop_diff.xml"] = xml_paths(ROOT .. "configs/ui/ui_coop_diff.xml")
local ui = load_module("coop_ui")

local function read(path)
	local file = assert(io.open(path, "r"))
	local text = file:read("*a")
	file:close()
	return text
end

local codes = {}
local session = read("engine/src/xrCoop/coop_session.h")
for code in session:gmatch('kEnd[%w_]+%s*=%s*"([^"]+)"') do codes[code] = true end
local protocol = read("engine/src/xrCoop/coop_protocol.cpp")
local names = assert(protocol:match("reject_reason_name%s*%b()%s*(%b{})"))
for code in names:gmatch('return%s+"([^"]+)"') do codes[code] = true end
-- Checked answers only the Hello of rl-check (kHelloRoleCheck): no player's session ends with it, so it has no title.
local session_cpp = read("engine/src/xrCoop/coop_session.cpp")
local _, sent = session_cpp:gsub("RejectReason::Checked", "")
check(codes.Checked and sent == 1 and session_cpp:find("if %(h%.role == kHelloRoleCheck%)%s*{%s*reject_conn%(c, RejectReason::Checked"),
	"Checked is sent only to the check tool's Hello")
codes.Checked = nil
local bridge = read("engine/src/xrGame/coop/coop_script.cpp")
codes[assert(bridge:match('menu_error%s*%(%s*by_user%s*%?.-code%s*%?%s*code%s*:%s*"([^"]+)"'))] = true

local expected = {
	host_left = "st_coop_end_title_host_left", lost = "st_coop_end_title_lost", failed = "st_coop_end_title_failed",
	no_response = "st_coop_end_title_no_response", no_welcome = "st_coop_end_title_no_welcome",
	None = "st_coop_end_title_unspecified", Unknown = "st_coop_end_title_unknown",
	ContentMismatch = "st_coop_ui_mods_title", DuplicateKey = "st_coop_ui_key_title",
}
for _, code in ipairs({ "ProtocolMismatch", "BuildMismatch", "SessionFull", "HostNotReady", "Kicked", "Timeout", "Malformed" }) do
	expected[code] = "st_coop_ui_title_" .. code
end
for code in pairs(codes) do check(expected[code], "the engine's " .. code .. " has an expected title") end
for code in pairs(expected) do check(codes[code], code .. " is a current engine outcome") end

for _, lang in ipairs({ "eng", "rus" }) do
	local strings = {}
	for _, file in ipairs({ "st_coop_menu.xml", "st_coop_net.xml" }) do
		local xml = read(ROOT .. "configs/text/" .. lang .. "/" .. file)
		for id, value in xml:gmatch('<string id="([^"]+)">%s*<text>(.-)</text>') do strings[id] = value end
	end
	local used = {}
	game = { translate_string = function(id) used[id] = true; return strings[id] or id end }
	local function dialog(code, key)
		used = {}
		ui.on_session_end({ code = code, text = "engine detail" })
		local template = strings[key]
		check(template and template ~= "" and used[key], lang .. " " .. code .. " translates " .. key)
		check(template and ui.GUI.cap.text == template:gsub("%%s", function() return code end), lang .. " " .. code .. " title")
	end
	for code, key in pairs(expected) do dialog(code, key) end
	dialog("future%7", "st_coop_end_title_unknown")
	check(ui.GUI.summary.text == "engine detail", lang .. " unknown retains the diagnostic")
	for _, code in ipairs({ "no_response", "no_welcome" }) do
		dialog(code, expected[code])
		check(used["st_coop_menu_reason_" .. code] and strings["st_coop_menu_reason_" .. code] ~= nil, lang .. " " .. code .. " localized stage details")
		check(ui.GUI.summary.text == strings["st_coop_menu_reason_" .. code], lang .. " " .. code .. " shows stage details")
		check(ui.GUI.scroll.children[1] and ui.GUI.scroll.children[1].text == "engine detail", lang .. " " .. code .. " keeps engine detail")
	end
end

-- Both dispatch tables contribute codes to the same callback.
if ui._test then
	local mapped = {}
	for _, titles in ipairs({ ui._test.end_titles, ui._test.refusal_titles }) do
		for code in pairs(titles) do mapped[code] = true end
	end
	for code in pairs(codes) do check(mapped[code], code .. " is in the UI dispatch") end
	for code in pairs(mapped) do check(codes[code], code .. " is in the engine dispatch") end
else
	check(false, "the UI dispatch is available for comparison")
end
print(string.format("%d passed, %d failed", PASSES, FAILS))
