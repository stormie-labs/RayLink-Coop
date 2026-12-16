-- Anomaly Coop Lua test: a build's values of a player's own MCM options (section [options_player_default] of the
-- declarations configs\coop_content_<mod>.ltx, read by coop_option_class, applied by coop_option_defaults).
-- An unmarked option gets the build's value if all existing lines match the declared mod default. Otherwise only
-- a player mark is saved. The values go into a fresh object, then into memory after a successful save, then the
-- marks. A refused save leaves the affected paths unmarked and the store unchanged, with no retry in that load.
-- Both files are kept in memory and on the disk apart; a restart reads the disk. The menu is the real ui_mcm.get / set of
-- the build. Each answer set of the facade on its own (OWN-2): the co-op host and its clients, single player and a
-- player's machine of a server world apply it; the world server and a map server (their actor is a ghost, nobody looks)
-- read nothing. The machines, the engine's ini objects and the menu: tests/lua/support/harness_option_defaults.lua; two
-- games on one machine: test_option_defaults_games.lua; each build's declaration against the mod's menu source:
-- test_option_declarations.lua. Not shipped.
local H = dofile("tests/lua/support/harness_option_defaults.lua")
local modes, decls, oc, ov, logged = H.modes, H.decls, H.oc, H.ov, H.logged
local A, B, A2, T, REFUSED, ltx_read, ltx_write = H.A, H.B, H.A2, H.T, H.REFUSED, H.ltx_read, H.ltx_write
local OWN, OPENED, machine, restart, disk, mark = H.OWN, H.OPENED, H.machine, H.restart, H.disk, H.mark
local own_exists, drop_section, memory, accept, ENTRIES = H.own_exists, H.drop_section, H.memory, H.accept, H.ENTRIES
local session, status, applied_on_disk, no_marks, untouched = H.session, H.status, H.applied_on_disk, H.no_marks,
	H.untouched
local PLAYS, N_APPLIED, SHINE, SWITCH, OPACITY = H.PLAYS, H.N_APPLIED, H.SHINE, H.SWITCH, H.OPACITY
local GAMMA_ENTRIES, enabled = H.GAMMA_ENTRIES, H.enabled
print("== option defaults")

-------------------------------------------------------------------------------
-- 1. The declaration: exact paths of the player's own options, a value with its type and bounds
-------------------------------------------------------------------------------
LOG = {}
oc._test.reset({ A, B })
local got = {}
for _, d in ipairs(oc.declared_defaults()) do got[d.path] = d end
check(got[SHINE] and got[SHINE].raw == "false" and got[SHINE].value == false and got[SHINE].entry.val == 1 and got[SHINE].entry.def == true
	and got[SHINE].file == A, "bool false: the text false, the value false, a check")
check(got["tdef/look/glow"] and got["tdef/look/glow"].raw == "3" and got["tdef/look/glow"].value == 3
	and got["tdef/look/glow"].entry.min == 1 and got["tdef/look/glow"].entry.max == 10, "a number with its bounds")
check(got["tdef/look/level"] and got["tdef/look/level"].raw == "2" and got["tdef/look/level"].value == 2,
	"a number of a number list: written as the menu writes the number")
check(got["tdef/look/mode"] and got["tdef/look/mode"].raw == "1" and got["tdef/look/mode"].value == "1",
	"a text of a text list")
local n = 0
for _ in pairs(got) do n = n + 1 end
check(n == N_APPLIED, "only the lines of the scheme are kept (" .. n .. ")")
for _, r in ipairs(REFUSED) do
	check((r[1] == SHINE or got[r[1]] == nil) and logged(r[1], "refused", r[2]),
		"declaration " .. r[1] .. " refused at the load with a log line: " .. r[2])
end
check(logged(N_APPLIED .. " default value(s), " .. #REFUSED .. " refused"), "the load counts the refused lines")
check(oc.class_of("m", SHINE) == "player", "the defaults section adds no class pattern")

-- the scheme itself
local e, v, raw = ov.declared('"text x y mod original text"')
check(e and e.val == 0 and v == "x y" and raw == "x y" and e.def == "original text", "a text keeps its blanks")
e, v = ov.declared("number -0.5 mod 0 in -1..1")
check(e and v == -0.5 and e.min == -1 and e.max == 1, "a negative number within its bounds")
e, v = ov.declared("number 2 mod 1 in 1 | 2 | 3")
check(e and v == 2 and #e.content == 3, "a number list with blanks")
check(not ov.declared("number nan mod 1 in 1..2") and not ov.declared("number inf mod 1 in 1|2"), "not a finite number")
check(not ov.declared("text 3 mod 1 in 1|2") and not ov.declared("bool") and not ov.declared(""), "refused: out of list, no value")
check(not ov.declared("number 1 mod 1 in 1..x") and not ov.declared("number 1 mod 1 in 1|"), "refused: bounds or list not readable")

check(not ov.declared("bool false") and not ov.declared("text x mod ") and not ov.declared("text a mod b mod c"),
	"missing, empty or repeated mod default refused")
check(not ov.declared("bool true mod maybe") and not ov.declared("text 1 mod 01 in 1|2")
	and not ov.declared("number 1 mod nan in 1..2"), "the mod default must fit the declared type and limits")
check(not ov.declared("number 1 mod bad in 1|bad"), "a text item cannot make a nonnumeric mod default valid")
e, v = ov.declared('"bool true mod false"')
check(e and v == true and e.def == false, "quoted declaration keeps its spaces through the engine's ini parser")

-- What an option allows when a value comes from outside the menu (coop_option_choice): both kinds of list, a list a
-- function makes
local text_list = ov.rule_of({ val = 0, content = { { "2" }, { "1" } } })
check(ov.allows(text_list, "1") == true and ov.allows(text_list, "01") == false and ov.allows(text_list, "1.0") == false,
	"a text list compares the text")
local number_list = ov.rule_of({ val = 2, content = { { 1, "low" }, { 2, "high" } } })
check(ov.allows(number_list, "2") == true and ov.allows(number_list, "2.0") == true and ov.allows(number_list, "3") == false,
	"a number list compares the number")
local made = ov.rule_of({ val = 0, content = { function() return { { "ok" } } end } })
check(made.dynamic == true and made.raws == nil and ov.allows(made, "anything") == true,
	"a list a function makes: the type only")


-------------------------------------------------------------------------------
-- 2. Each answer set: who puts the values, and the rule
-------------------------------------------------------------------------------
local reversed = H.declaration("coop_content_reversed.ltx", {
	"[options_player]", "tdef/look/*",
	"[options_player_default]", 'tdef/look/shine = "bool true mod false"',
})

local function nothing_read(cfg, opened, reads)
	return #OPENED == opened and H.OWN_READS == reads and cfg.writes == 0 and cfg.saves == 0 and not own_exists()
end

for _, set_name in ipairs(modes.names()) do
	oc._test.reset({ A, B })
	local set = modes.set(set_name)
	if not set.actor_is_player() then
		-- the world server, a map server: no person looks at this process; it reads neither file
		LOG = {}
		local cfg = machine()
		local opened, reads = #OPENED, H.OWN_READS
		session(set_name, cfg, ENTRIES)
		check(nothing_read(cfg, opened, reads) and logged("not a player's machine"),
			set_name .. ": a process without a player opens neither file, writes nothing")
		ui_mcm.set(SHINE, true)
		check(disk(cfg, "mcm", SHINE) == "true" and not own_exists() and #OPENED == opened,
			set_name .. ": a script's set there writes the option, the module does nothing")
	end
	for _, play in ipairs(PLAYS[set_name]) do
		oc._test.reset({ A, B })
		local overrides, who = play[1], set_name .. " / " .. play[2]
		MODE = play[3]
		local function start(cfg, before, built, last)
			LOG = {}
			return session(set_name, cfg, ENTRIES, overrides, before, built, last)
		end

		local glow = "tdef/look/glow"
		local chosen = machine({ mcm = { [glow] = "7" } })
		start(chosen)
		check(disk(chosen, "mcm", glow) == "7" and memory(chosen, "mcm", glow) == "7" and mark(glow) == "player"
			and chosen.writes == N_APPLIED - 1 and chosen.saves == 1 and H.OWN_SAVES == 1
			and status(N_APPLIED - 1, 0, 1, 0, 0), who .. ": player chose 7, neither the mod's 5 nor the build's 3")

		oc._test.reset({ reversed })
		local reversed_cfg = machine({ mcm = { [SHINE] = "false" } })
		start(reversed_cfg)
		check(disk(reversed_cfg, "mcm", SHINE) == "true" and memory(reversed_cfg, "mcm", SHINE) == "true"
			and mark(SHINE) == "applied", who .. ": declared false overrides the live menu's true as the comparison value")
		oc._test.reset({ A, B })

		-- a new install: the values into a fresh axr_options.ltx, one save, then the store in memory, then the marks
		local cfg = machine()
		local opened, reads = #OPENED, H.OWN_READS
		start(cfg)
		reads = H.OWN_READS - reads
		check(applied_on_disk(cfg, true) and cfg.saves == 1 and #OPENED == opened + 1 and H.OWN_SAVES == 1,
			who .. ": a new install: the values saved once, in the store, marked")
		check(reads == 2, who .. ": the own file is read before the values and before the marks")
		check(logged("build's value of an MCM option (" .. A .. "): " .. SHINE .. " = false") and status(N_APPLIED, 0, 0, 0, 0),
			who .. ": the log says what was applied")
		for _, r in ipairs(REFUSED) do
			if r[1] ~= SHINE then check(untouched(cfg, r[1]), who .. ": " .. r[1] .. " refused: nothing written anywhere") end
		end
		local saves = cfg.saves
		check(ui_mcm.get(SHINE) == false and ui_mcm.get("tdef/look/glow") == 3 and cfg.saves == saves,
			who .. ": the menu reads the build's values from the store, without a save of its own")
		opened = #OPENED
		axr_main.config:w_value("mcm", "tdef/look/name", "later")
		axr_main.config:save()
		check(#OPENED == opened and H.OWN_SAVES == 1 and disk(cfg, "mcm", "tdef/look/name") == "later"
			and applied_on_disk(cfg), who .. ": a later save of the game opens nothing of the module's")

		-- the next load: every path marked, nothing opened, nothing written
		cfg = restart(cfg)
		opened, reads = #OPENED, H.OWN_READS
		start(cfg)
		check(cfg.writes == 0 and cfg.saves == 0 and #OPENED == opened and H.OWN_READS == reads + 1
			and status(0, N_APPLIED, 0, 0, 0), who .. ": the next load reads the marks only, opens nothing else")

		-- [mcm] lost from axr_options.ltx: the marks say the work is done, nothing is put again
		drop_section(cfg, "mcm")
		cfg = restart(cfg)
		start(cfg)
		check(disk(cfg, "mcm", SHINE) == nil and cfg.saves == 0 and status(0, N_APPLIED, 0, 0, 0),
			who .. ": [mcm] lost: the marks stay, the values are not put again")

		-- Lost marks: check the lines again, including numeric spelling and exact text.
		os.remove(H.GAME_CONFIG .. OWN)
		local d = ltx_read(cfg.fname)
		d.mcm = { [SHINE] = "true", [glow] = "3", ["tdef/look/level"] = "1.0", ["tdef/look/mode"] = "02" }
		ltx_write(cfg.fname, d)
		cfg = restart(cfg)
		start(cfg)
		check(disk(cfg, "mcm", SHINE) == "false" and disk(cfg, "mcm", "tdef/look/level") == "2"
			and disk(cfg, "mcm", "tdef/look/mode") == "02" and mark("tdef/look/mode") == "player"
			and mark(glow) == "player" and cfg.saves == 1 and H.OWN_SAVES == 1 and status(2, 0, 2, 0, 0),
			who .. ": lost marks: replace mod defaults only, keep exact text")
		-- the own file lost, no line: the values are put again
		os.remove(H.GAME_CONFIG .. OWN)
		drop_section(cfg, "mcm")
		cfg = restart(cfg)
		start(cfg)
		check(applied_on_disk(cfg, true) and status(N_APPLIED, 0, 0, 0, 0), who .. ": the own file and the lines lost: put again")

		-- The declared mod default decides even when the menu entry is unavailable or has a different default.
		cfg = machine({ mcm = { [SHINE] = "true", [glow] = "5.0" } })
		session(set_name, cfg, { [glow] = { val = 2, def = 7 } }, overrides, nil, false)
		check(applied_on_disk(cfg, true) and cfg.saves == 1, who .. ": mod defaults come from declarations alone")

		for _, source in ipairs({ "disk", "memory" }) do
			local on_disk = source == "disk"
			cfg = machine({ mcm = { [glow] = "5" } })
			local side = on_disk and ltx_read(cfg.fname) or cfg.data
			side.mcm[SHINE] = "true"
			side.mcm[glow] = "7"
			if on_disk then ltx_write(cfg.fname, side) end
			cfg.data.mcm["tdef/look/name"] = "unsaved"
			start(cfg)
			check(disk(cfg, "mcm", SHINE) == "false" and memory(cfg, "mcm", SHINE) == "false"
				and mark(SHINE) == "applied", who .. ": default only in " .. source .. " replaced")
			check(disk(cfg, "mcm", glow) == (on_disk and "7" or "5") and memory(cfg, "mcm", glow) == (on_disk and "5" or "7")
				and mark(glow) == "player" and disk(cfg, "mcm", "tdef/look/name") == nil,
				who .. ": choice in " .. source .. " wins over a default in the other store, no unsaved lines flushed")
		end

		cfg = machine({ mcm = { [SHINE] = "true", [glow] = "7" } })
		cfg.fail = "refuse"
		start(cfg)
		check(cfg.saves == 1 and cfg.writes == 0 and disk(cfg, "mcm", SHINE) == "true"
			and memory(cfg, "mcm", SHINE) == "true" and mark(SHINE) == nil and mark(glow) == "player"
			and status(0, 0, 1, N_APPLIED - 1, 0), who .. ": refused replacement leaves only the player's mark")

		cfg = machine({ mcm = { [SHINE] = "true" } })
		cfg.raise_always = SHINE
		start(cfg)
		check(cfg.saves == 0 and cfg.writes == 0 and disk(cfg, "mcm", SHINE) == "true" and no_marks(),
			who .. ": failed replacement cannot save a snapshot missing the original line")

		-- the engine does not write axr_options.ltx: no mark, the store as it was, no other try in this load
		for _, fail in ipairs({ "refuse", "raise" }) do
			cfg = machine()
			cfg.fail = fail
			start(cfg)
			check(cfg.saves == 1 and no_marks() and memory(cfg, "mcm", SHINE) == nil and disk(cfg, "mcm", SHINE) == nil
				and H.OWN_SAVES == 0 and status(0, 0, 0, N_APPLIED, 0) and logged("no mark, the store as it was"),
				who .. ": save " .. fail .. ": no mark, nothing in memory, one try")
			cfg.fail = nil
			opened = #OPENED
			axr_main.config:save()
			check(#OPENED == opened and disk(cfg, "mcm", SHINE) == nil and no_marks(),
				who .. ": save " .. fail .. ": a later save of the game in this load puts nothing")
			cfg = restart(cfg)
			start(cfg)
			check(applied_on_disk(cfg, true), who .. ": save " .. fail .. ": the next load puts the values")
		end
		-- save_as wrote but answered nothing: no mark, the store as it was; the next load finds the lines and leaves them
		cfg = machine()
		cfg.fail = "silent"
		start(cfg)
		check(no_marks() and memory(cfg, "mcm", SHINE) == nil and disk(cfg, "mcm", SHINE) == "false",
			who .. ": no answer: no mark, nothing in memory")
		cfg.fail = nil
		cfg = restart(cfg)
		start(cfg)
		check(cfg.saves == 0 and mark(SHINE) == "player" and status(0, 0, N_APPLIED, 0, 0), who .. ": no answer: the next load leaves the lines")

		-- the marks not written: the values are on the disk and in the store; the next load leaves the lines
		cfg = machine()
		H.MARKS_FAIL = "refuse"
		start(cfg)
		H.MARKS_FAIL = nil
		check(disk(cfg, "mcm", SHINE) == "false" and memory(cfg, "mcm", SHINE) == "false" and no_marks()
			and status(0, 0, 0, N_APPLIED, 0) and logged(SHINE .. ": applied mark not saved"),
			who .. ": the marks refused: a log line each")
		cfg = restart(cfg)
		start(cfg)
		check(cfg.saves == 0 and mark(SHINE) == "player" and disk(cfg, "mcm", SHINE) == "false" and status(0, 0, N_APPLIED, 0, 0),
			who .. ": the marks refused: the next load leaves the lines")

		-- the own file cannot be opened, or its line cannot be read: nothing put, the next load tries
		for _, fault in ipairs({ "open", "read", "line" }) do
			cfg = machine()
			ltx_write(H.GAME_CONFIG .. OWN, { paths = { ["other/mod/option"] = "applied" } }) -- a section to read lines of
			H.MARKS_FAIL = fault
			start(cfg)
			H.MARKS_FAIL = nil
			check(cfg.saves == 0 and disk(cfg, "mcm", SHINE) == nil and memory(cfg, "mcm", SHINE) == nil
				and status(0, 0, 0, 0, N_APPLIED) and logged("tried at the next load"),
				who .. ": the own file " .. fault .. " fails: nothing put")
			cfg = restart(cfg)
			start(cfg)
			check(applied_on_disk(cfg, true), who .. ": the own file " .. fault .. " failed: the next load puts the values")
		end
		-- a line of the store in memory cannot be read; a write into the fresh object raises: that path only
		cfg = machine()
		cfg.read_raise_on = SHINE
		start(cfg)
		check(untouched(cfg, SHINE) and disk(cfg, "mcm", "tdef/look/glow") == "3" and status(N_APPLIED - 1, 0, 0, 0, 1),
			who .. ": the store's line unreadable: that path left, the others put")
		cfg = machine()
		cfg.raise_always = SHINE
		start(cfg)
		check(untouched(cfg, SHINE) and cfg.saves == 1 and mark("tdef/look/glow") == "applied"
			and status(N_APPLIED - 1, 0, 0, 0, 1), who .. ": a refused write: that path left, the others saved once")
		cfg.raise_always = nil

		-- a mark of any kind keeps the path (an older build marked the player's choice)
		cfg = machine()
		ltx_write(H.GAME_CONFIG .. OWN, { paths = { [SHINE] = "player" } })
		start(cfg)
		check(disk(cfg, "mcm", SHINE) == nil and mark(SHINE) == "player" and status(N_APPLIED - 1, 1, 0, 0, 0),
			who .. ": a marked path is kept whatever its mark")

		-- a text with blanks
		oc._test.reset({ T })
		cfg = machine()
		start(cfg)
		check(disk(cfg, "mcm", "tdef/look/name") == "x y" and memory(cfg, "mcm", "tdef/look/name") == "x y",
			who .. ": a text with blanks put as it is")
		-- nothing declared: neither file is read
		oc._test.reset({})
		cfg = machine()
		opened, reads = #OPENED, H.OWN_READS
		start(cfg)
		check(nothing_read(cfg, opened, reads) and logged("no value declared"), who .. ": nothing declared: nothing read")
		oc._test.reset({ A, B })
		-- no MCM on the machine: nothing read, a log line
		cfg = machine()
		opened, reads = #OPENED, H.OWN_READS
		local fine, why = pcall(session, set_name, cfg, nil, overrides)
		check(fine and nothing_read(cfg, opened, reads) and logged("no MCM"),
			who .. ": no MCM: a log line, nothing read" .. (fine and "" or (" (" .. tostring(why) .. ")")))

		-- the order of the game's start: a script reading the option before coop_settings' on_game_start makes MCM store
		-- the mod's default, and the build replaces it; the order of coop_option_defaults' own on_game_start does not matter
		cfg = machine()
		start(cfg, function() ui_mcm.get(SHINE) end, false)
		check(applied_on_disk(cfg, true) and ui_mcm.get(SHINE) == false,
			who .. ": a read before coop_settings stores the default, then the build replaces it")
		cfg = machine()
		start(cfg, nil, false, true)
		check(applied_on_disk(cfg, true) and ui_mcm.get(SHINE) == false,
			who .. ": coop_option_defaults' on_game_start after coop_settings': the values are put the same")

		-- the player's choice after the build's value, through the menu and through ui_mcm.set: it stays, the build's
		-- value changing later or not
		for _, way in ipairs({ "menu", "set" }) do
			cfg = machine()
			start(cfg)
			local before = ui_mcm.get(SHINE)
			if way == "menu" then accept(axr_main.config, { [SHINE] = true }) else ui_mcm.set(SHINE, true) end
			for _, later in ipairs({ { A, B }, { A2 } }) do
				oc._test.reset(later)
				cfg = restart(cfg)
				start(cfg)
				check(before == false and ui_mcm.get(SHINE) == true and cfg.writes == 0 and cfg.saves == 0,
					who .. " / " .. way .. ": false -> the player's true, kept with declaration " .. later[1])
			end
			oc._test.reset({ A, B })
		end

		if MODE == "client" then
			-- a write of the host's option is dropped (the client's write filter); the build's values go into the store in
			-- memory as values the file holds already, not as writes to save: a save after nothing but a dropped write is
			-- still skipped
			cfg = machine()
			start(cfg, function() axr_main.config:w_value("mcm", "tdef/rule/loot", 99) end)
			check(logged("write of host-owned mcm/tdef/rule/loot skipped") and disk(cfg, "mcm", "tdef/rule/loot") == nil
				and applied_on_disk(cfg, true), who .. ": the host's option is not written here, the build's values are")
			saves = cfg.saves
			axr_main.config:save()
			check(cfg.saves == saves, who .. ": a dropped write before the build's values: the save right after them is skipped")
			-- a write of his own before the build's values: the save right after them writes it
			cfg = machine()
			start(cfg, function()
				axr_main.config:w_value("mcm", "tdef/rule/loot", 99)
				axr_main.config:w_value("mcm", "tdef/look/name", "y")
			end)
			saves = cfg.saves
			axr_main.config:save()
			check(cfg.saves == saves + 1 and disk(cfg, "mcm", "tdef/look/name") == "y" and applied_on_disk(cfg),
				who .. ": a write of his own before the build's values: the save right after them writes it")
		end
	end
	MODE = "host"
	check(H.NATIVE_STOPS == 0, set_name .. ": no line was written over a name the file had (the engine would stop)")
	local saving = 0
	for _, ini in ipairs(OPENED) do
		if not ini.readonly and ini.at_end then saving = saving + 1 end
	end
	check(saving == 0, set_name .. ": no writable axr_options.ltx object saves at its end (" .. #OPENED .. " opened)")
	check(H.WRITABLE_SAVING == 0, set_name .. ": an axr_options.ltx object stops saving at its end before it is writable")
end


-------------------------------------------------------------------------------
-- 3. The G.A.M.M.A. declaration: 3DSS "Transparent sights" is off in our build, read through the mod's own functions
-------------------------------------------------------------------------------
decls.use(oc, { "gamedata", "gamedata_gamma" })
local found = nil
for _, d in ipairs(oc.declared_defaults()) do
	if d.path == SWITCH then found = d end
end
check(found ~= nil and found.raw == "false" and found.value == false and found.entry.def == true
	and found.file == "coop_content_gamma_3dss.ltx",
	"G.A.M.M.A.: " .. SWITCH .. " = bool false mod true in coop_content_gamma_3dss.ltx")
check(oc.class_of("m", SWITCH) == "player", "G.A.M.M.A.: the option is each player's own")
check(GAMMA_ENTRIES[SWITCH] ~= nil and GAMMA_ENTRIES[SWITCH].val == 1 and GAMMA_ENTRIES[SWITCH].def == true,
	"3DSS: the check shader_switcher, the mod's default on")
check(z_3d_scopes_mcm.defaults.shader_switcher == true, "3DSS: the mod's own default (no MCM) is on too")

for _, set_name in ipairs(modes.names()) do
	local set = modes.set(set_name)
	if not set.actor_is_player() then
		LOG = {}
		local existing = machine({ mcm = { [SWITCH] = "true" } })
		local opened, reads = #OPENED, H.OWN_READS
		session(set_name, existing, GAMMA_ENTRIES)
		check(nothing_read(existing, opened, reads) and disk(existing, "mcm", SWITCH) == "true",
			set_name .. ": no player, no migration of an existing line")
		local cfg = machine()
		session(set_name, cfg, GAMMA_ENTRIES)
		check(enabled() == true and not own_exists() and disk(cfg, "mcm", SWITCH) == "true",
			"G.A.M.M.A. / " .. set_name .. ": a process without a player keeps the mod's switcher on")
	end
	for _, play in ipairs(PLAYS[set_name]) do
		local overrides, who = play[1], "G.A.M.M.A. / " .. set_name .. " / " .. play[2]
		MODE = play[3]
		local existing = machine({ mcm = { [SWITCH] = "true" } })
		session(set_name, existing, GAMMA_ENTRIES, overrides, nil, false)
		check(disk(existing, "mcm", SWITCH) == "false" and memory(existing, "mcm", SWITCH) == "false"
			and mark(SWITCH) == "applied" and existing.saves == 1 and enabled() == false,
			who .. ": existing MCM default replaced once on disk and in memory")
		accept(existing, { [SWITCH] = true })
		local opened = #OPENED
		existing = restart(existing)
		session(set_name, existing, GAMMA_ENTRIES, overrides, nil, false)
		check(#OPENED == opened and existing.saves == 0 and existing.writes == 0 and mark(SWITCH) == "applied"
			and enabled() == true and disk(existing, "mcm", SWITCH) == "true",
			who .. ": true selected after migration survives restart")
		existing = machine({ mcm = { [SWITCH] = "false" } })
		LOG = {}
		H.MARKS_FAIL = "refuse"
		session(set_name, existing, GAMMA_ENTRIES, overrides)
		H.MARKS_FAIL = nil
		check(existing.saves == 0 and existing.writes == 0 and mark(SWITCH) == nil and H.OWN_SAVES == 1
			and status(0, 0, 0, 1, 0) and logged(SWITCH .. ": player mark not saved"),
			who .. ": failed player mark logged once, no options write")
		existing = restart(existing)
		session(set_name, existing, GAMMA_ENTRIES, overrides)
		check(existing.saves == 0 and existing.writes == 0 and H.OWN_SAVES == 1 and mark(SWITCH) == "player"
			and disk(existing, "mcm", SWITCH) == "false" and memory(existing, "mcm", SWITCH) == "false",
			who .. ": existing false marked without writing options")
		ui_mcm.set(SWITCH, true)
		existing = restart(existing)
		session(set_name, existing, GAMMA_ENTRIES, overrides)
		check(existing.saves == 0 and mark(SWITCH) == "player" and enabled() == true,
			who .. ": true after a player mark survives restart")
		for _, way in ipairs({ "menu", "set" }) do
			LOG = {}
			-- a clean install: the mod's on (no line yet) -> the build's off -> the player's on, kept after a restart
			local cfg = machine()
			local mod_default = GAMMA_ENTRIES[SWITCH].def
			session(set_name, cfg, GAMMA_ENTRIES, overrides, nil, false)
			local after = enabled()
			if way == "menu" then accept(axr_main.config, { [SWITCH] = true }) else ui_mcm.set(SWITCH, true) end
			local switched = enabled()
			cfg = restart(cfg)
			session(set_name, cfg, GAMMA_ENTRIES, overrides, nil, false)
			check(mod_default == true and after == false and switched == true and enabled() == true,
				who .. " / " .. way .. ": the switcher true (the mod's) -> false (the build's) -> true (the player's), after a"
				.. " restart too")
			check(disk(cfg, "mcm", SWITCH) == "true" and mark(SWITCH) == "applied" and cfg.writes == 0,
				who .. " / " .. way .. ": the player's true is on the disk, nothing written over it")
		end
		-- the store in memory holds the switcher (something wrote it before coop_settings' on_game_start): the default changes
		LOG = {}
		local cfg = machine({ mcm = { [OPACITY] = "5" } })
		cfg.data.mcm[SWITCH] = "true"
		session(set_name, cfg, GAMMA_ENTRIES, overrides)
		check(enabled() == false and disk(cfg, "mcm", SWITCH) == "false" and mark(SWITCH) == "applied",
			who .. ": a default in memory alone is replaced")
	end
end
MODE = "host"

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
