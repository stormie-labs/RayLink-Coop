-- coop_trust.script: a failed check of a client's request is counted and logged; "log" lets it through, "refuse" refuses,
-- "off" does not run it (TZ v2 section 6.4: a new check runs one Dev build in "log"). Run: tools\test_lua.cmd trust
setfenv(assert(loadfile("tests/lua/support/stubs.lua")), getfenv(1))("shared") -- our_file
PASSES, FAILS = 0, 0
local function check(cond, text)
	if cond then
		PASSES = PASSES + 1
		print("  ok   " .. text)
	else
		FAILS = FAILS + 1
		print("  FAIL " .. text)
	end
end

local lines = {}
printf = function(fmt, ...) lines[#lines + 1] = string.format(fmt, ...) end

local function load_module(ini)
	ini_sys = ini
	local env = setmetatable({}, { __index = _G })
	local chunk = assert(loadfile(assert(our_file("scripts", "coop_trust.script"))))
	setfenv(chunk, env)
	chunk()
	return env
end

local function fake_ini(rows)
	return {
		section_exist = function(_, s) return rows ~= nil and s == "coop_trust" end,
		line_count = function() return #rows end,
		r_line_ex = function(_, _, i) return true, rows[i + 1][1], rows[i + 1][2] end,
	}
end

-- no ini section at all: the default is "log"
do
	lines = {}
	local t = load_module(fake_ini(nil))
	check(t.mode_of("anything") == "log", "without settings a check logs")
	check(t.pass("task_complete", true, "fine") == true, "a check that holds lets the request through")
	check(#lines == 0, "a check that holds writes nothing")
	check(t.pass("task_complete", false, "player %s, task %s", "tester", "t1") == true, "log: a failed check lets the request through")
	check(#lines == 1 and lines[1]:find("would be refused", 1, true) ~= nil and lines[1]:find("tester", 1, true) ~= nil,
		"log: it says what it would have refused and for whom")
	local c = t.status().task_complete
	check(c.checked == 2 and c.failed == 1 and c.refused == 0, "the counters: 2 checked, 1 failed, 0 refused")
end

-- Map facts keep the trust log and counter while rejecting invalid data.
do
	lines = {}
	local t = load_module(fake_ini(nil))
	local verb = "map_fact"
	check(t.check_fact and t.check_fact(verb, false, 7) == false, "check_fact: log mode rejects an invalid map fact")
	local c = t.status()[verb]
	check(c and c.checked == 1 and c.failed == 1 and c.refused == 0, "check_fact: one failure is counted under the verb")
	check(#lines == 1 and lines[1]:find("invalid map fact from peer 7", 1, true) ~= nil,
		"check_fact: the log identifies the peer")
	check(t.check_fact and t.check_fact(verb, "x", 7) == "x", "check_fact: a valid map fact keeps its value")
	for _, adapter in ipairs({ "coop_mods_gamma_economy", "coop_mods_nta" }) do
		local fh = assert(io.open(assert(our_file("scripts", adapter .. ".script")), "r"))
		local source = fh:read("*a")
		fh:close()
		check(not source:find("function%s+check_fact%s*%("), adapter .. ": uses the shared map fact check")
	end
end

-- refuse and off, per check
do
	lines = {}
	local t = load_module(fake_ini({ { "default", "log" }, { "mine", "refuse" }, { "take", "off" }, { "bad", "sometimes" } }))
	check(t.pass("mine", false, "no item") == false, "refuse: a failed check refuses")
	check(t.pass("mine", true, "has it") == true, "refuse: a check that holds still passes")
	check(t.status().mine.refused == 1, "refuse is counted")
	check(t.pass("take", false, "anything") == true and t.status().take == nil, "off: the check does not run and counts nothing")
	check(t.mode_of("bad") == "log", "a word that is no mode falls back to the default")
	check(#lines == 1 and lines[1]:find("refused", 1, true) ~= nil, "refuse writes one line")
end

-- a text that is no format, and a flood
do
	lines = {}
	local t = load_module(fake_ini(nil))
	check(t.pass("x", false, "100%% of %s", nil) == true, "a nil argument does not break the log line")
	check(t.pass("y", false, "bad %d", "not a number") == true, "a wrong format argument does not break the check")
	lines = {}
	for _ = 1, 200 do t.pass("flood", false, "again") end
	check(#lines == 8 + 3, "a check that fails 200 times writes 8 lines and then every 64th")
	lines = {}
	t.print_status()
	check(#lines == 3, "print_status: one line per check that ran")
end

-- round 6 (S5 of the round 5 review): an always-on guard of data drops what fails in every mode; its line says "dropped", never
-- "would be refused: let through", and a guard without a text only counts
do
	lines = {}
	local t = load_module(fake_ini({ { "default", "log" }, { "g_off", "off" }, { "g_ref", "refuse" } }))
	check(t.guard("pda_id", true, "bad id") == true and #lines == 0, "guard: what holds passes, no line")
	check(t.guard("pda_id", false, "bad id %s", "x") == false, "guard, log mode: what fails is dropped")
	check(#lines == 1 and lines[1]:find("dropped", 1, true) ~= nil and lines[1]:find("would be refused", 1, true) == nil,
		"guard: the line says dropped: " .. tostring(lines[1]))
	check(t.guard("g_ref", false, "bad") == false, "guard, refuse mode: dropped the same")
	check(t.guard("g_off", false, "bad") == false and t.status().g_off == nil, "guard, off: not counted, still dropped")
	lines = {}
	for _ = 1, 50 do t.guard("pda_identity", false) end
	check(#lines == 0 and t.status().pda_identity.failed == 50, "guard without a text (an id reused in honest play): counted, no line")
	lines = {}
	t.print_status()
	local found = false
	for _, l in ipairs(lines) do if l:find("pda_identity [guard]", 1, true) and l:find("dropped 50", 1, true) then found = true end end
	check(found, "coop_status names a guard as one")
	-- the data guards of the personal PDA state live in the codec of coop_mods_pdata (pda_*), which the adapters of Milspec
	-- PDA and of the dot marks call; the helmet id's are FDDA's adapter's (its former name only while the new one is not on
	-- disk). They use guard, never pass: a file marked true holds its guards, every listed file passes none of this data
	-- through coop_trust.pass. A missing file fails.
	local fdda = our_file("scripts", "coop_mods_fdda.script") and "coop_mods_fdda" or "coop_mods_xchg_fdda"
	for _, g in ipairs({ { "coop_mods_pdata", "pda_", true }, { "coop_mods_milspec_pda", "pda_" }, { "coop_mods_dotmarks", "pda_" },
		{ fdda, "mods_misc_helmet_id", true } }) do
		local f, event, holds = g[1], g[2], g[3]
		local fh = assert(io.open(assert(our_file("scripts", f .. ".script"), f), "r"))
		local text = fh:read("*a")
		fh:close()
		local no_pass = not text:find('coop_trust.pass("pda_', 1, true) and not text:find('coop_trust.pass("mods_misc_helmet_id"', 1, true)
		if holds then
			check(no_pass and text:find('coop_trust.guard("' .. event, 1, true) ~= nil,
				f .. ": its data guards (" .. event .. ") are coop_trust.guard")
		else
			check(no_pass, f .. ": its PDA data never goes through coop_trust.pass")
		end
	end
end

-- the shipped settings: a new check starts in "log"
do
	local path = our_file("configs", "mod_system_coop_trust.ltx")
	local fh = path and io.open(path, "r")
	check(fh ~= nil, "the settings file is shipped")
	if fh then
		local text = fh:read("*a")
		fh:close()
		check(text:find("%[coop_trust%]") ~= nil, "it has the section [coop_trust]")
		check(text:match("\ndefault%s*=%s*(%w+)") == "log", "the shipped default is log")
	end
end

print(string.format("trust: %d passed, %d failed", PASSES, FAILS))
