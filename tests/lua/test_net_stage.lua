-- Anomaly Coop test: the co-op window's error line names the stage a failed connection reached (coop_menu.error_text with the
-- engine's end codes, Session::end_code: no_response = no transport, no_welcome = the handshake, lost = in game; a refusal names a
-- different version or build, or different files). The strings are the real tables. Not shipped. Run: tools\test_lua.cmd net_stage
dofile("tests/lua/support/menu_stubs.lua")

local function table_of(lang)
	local T = {}
	for _, file in ipairs({ "st_coop_menu.xml", "st_coop_net.xml" }) do
		local fh = assert(io.open(ROOT .. "configs/text/" .. lang .. "/" .. file, "rb"))
		for id, text in fh:read("*a"):gmatch('<string id="([^"]+)">%s*<text>(.-)</text>') do T[id] = text end
		fh:close()
	end
	return T
end
local RU, EN = table_of("rus"), table_of("eng")
local T = EN
game = { translate_string = function(id) return T[id] or id end }

local modes = dofile("tests/lua/support/modes.lua")
modes.live(load_module("coop_mode"), load_module)
local m = load_module("coop_menu")

local function line(code, text)
	return m.error_text({ active = false, last_error = text, last_error_code = code })
end

print("== every stage has its own words, in both languages")
local STAGES = {
	{ "no_response", "timeout: no response from host 1.2.3.4:27960 within 15000 ms" }, -- no transport
	{ "no_welcome", "timeout: no Welcome from host 1.2.3.4:27960 within 120000 ms; its transport last answered 300 ms ago" }, -- the handshake
	{ "BuildMismatch", "build differs" }, -- a different version
	{ "ProtocolMismatch", "protocol differs" },
	{ "ContentMismatch", "mod list differs" }, -- different files
	{ "lost", "connection to host lost: no answer from the host for 30 s; last heard: TimeSync 31 s ago" }, -- in game
}
for _, lang in ipairs({ "eng", "rus" }) do
	T = lang == "eng" and EN or RU
	local seen = {}
	for _, st in ipairs(STAGES) do
		local code, text = st[1], st[2]
		local reason = T["st_coop_menu_reason_" .. code]
		check(reason ~= nil, lang .. ": " .. code .. " has a reason string")
		local got = line(code, text)
		check(reason ~= nil and got:find(reason, 1, true) ~= nil, lang .. ": " .. code .. ": the stage in the line (" .. got .. ")")
		check(got:find(text, 1, true) ~= nil, lang .. ": " .. code .. ": the engine's own words follow it")
		check(reason ~= nil and not seen[reason], lang .. ": " .. code .. ": told apart from the other stages")
		if reason then seen[reason] = true end
	end
end
T = EN
check(line("no_response", "x") == "Error: no answer from the host's address - check the address, the port and the VPN (x)",
	"eng: the transport stage reads whole")

print("== the files")
local function uniform_line_ends(text)
	local _, crlf = text:gsub("\r\n", "")
	local _, lf = text:gsub("\n", "")
	return crlf == 0 or crlf == lf
end
local ids = {}
for _, lang in ipairs({ "eng", "rus" }) do
	local fh = assert(io.open(ROOT .. "configs/text/" .. lang .. "/st_coop_net.xml", "rb"))
	local src = fh:read("*a")
	fh:close()
	check(src:find('^<%?xml version="1.0" encoding="windows%-1251"%?>') ~= nil, lang .. ": windows-1251 header")
	check(uniform_line_ends(src), lang .. ": uniform line ends")
	local list = {}
	for id in src:gmatch('<string id="([^"]+)">') do list[#list + 1] = id end
	ids[lang] = table.concat(list, ",")
end
check(ids.eng ~= "" and ids.eng == ids.rus, "eng and rus have the same ids (" .. ids.eng .. " / " .. ids.rus .. ")")
print(string.format("%d passed, %d failed", PASSES, FAILS))
