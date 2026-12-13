-- Anomaly Coop Lua test: a build's values of a player's own MCM options, two games on one machine (a host and its
-- client on one PC, or two of any kind the facade answers for): one settings folder, two Lua states. A game puts a value
-- only on unmarked paths where every existing line matches the mod's default; the marks of the other game stay
-- (tests/lua/support/harness_option_defaults.lua: the machines, the engine's ini objects, the menu). The windows no lock
-- covers (the other game saving inside this one's save) and the build's stock save of a whole store are checked as the
-- limits the module states. Each answer set on its own (OWN-2). Not shipped.
local H = dofile("tests/lua/support/harness_option_defaults.lua")
local modes, decls, oc, logged, OWN, ltx_write = H.modes, H.decls, H.oc, H.logged, H.OWN, H.ltx_write
local OPENED, machine, restart, disk, mark, memory = H.OPENED, H.machine, H.restart, H.disk, H.mark, H.memory
local accept, session, keep_game, to_game, status = H.accept, H.session, H.keep_game, H.to_game, H.status
local PLAYS, SWITCH, OPACITY, GAMMA_ENTRIES, enabled = H.PLAYS, H.SWITCH, H.OPACITY, H.GAMMA_ENTRIES, H.enabled
print("== option defaults: two games")

for _, set_name in ipairs(modes.names()) do
	decls.use(oc, { "gamedata", "gamedata_gamma" })
	local rows = PLAYS[set_name]
	local pairs_ = #rows == 2 and { { rows[1], rows[2] }, { rows[2], rows[1] } } or { { rows[1], rows[1] } }
	for _, pair in ipairs(pairs_) do
		local pa, pb = pair[1], pair[2]
		local both = "two games / " .. set_name .. " / A " .. pa[2] .. ", B " .. pb[2]
		-- a game starts on the machine's files as the disk has them (from nil: a new machine); fault: its own file's
		-- fault while it starts (H.MARKS_FAIL)
		local function start(p, from, before, fault)
			MODE = p[3]
			local cfg = from and restart(from) or machine({ mcm = { [OPACITY] = "5" } })
			H.MARKS_FAIL = fault
			session(set_name, cfg, GAMMA_ENTRIES, p[1], before, false)
			H.MARKS_FAIL = nil
			return cfg, keep_game()
		end
		for _, way in ipairs({ "menu", "set" }) do
			local function choose(cfg, v)
				if way == "menu" then accept(cfg, { [SWITCH] = v }) else ui_mcm.set(SWITCH, v) end
			end
			local how = "G.A.M.M.A. / " .. both .. " / " .. way

			-- B put the value, its player switched it on; A starts later: B's mark keeps it, A opens nothing
			LOG = {}
			local b = start(pb)
			choose(b, true)
			local opened = #OPENED
			local a = start(pa, b)
			check(enabled() == true and a.saves == 0 and #OPENED == opened and status(0, 1, 0, 0, 0),
				how .. ": B's player's choice after B's value: A keeps it, opens nothing")

			-- Without a mark the player's true is indistinguishable from the mod's default.
			LOG = {}
			b = start(pb, nil, nil, "refuse")
			choose(b, true)
			a = start(pa, b)
			check(enabled() == false and disk(a, "mcm", SWITCH) == "false" and mark(SWITCH) == "applied" and a.saves == 1
				and status(1, 0, 0, 0, 0), how .. ": unmarked true is replaced once")

			-- A reads the disk again: B's non-default choice stays, with a mark and no write of A's store.
			LOG = {}
			local gb
			b, gb = start(pb, nil, nil, "open")
			local ga
			a, ga = start(pa, b, function()
				local here = keep_game()
				to_game(gb)
				choose(b, false)
				to_game(here)
			end)
			check(disk(a, "mcm", SWITCH) == "false" and mark(SWITCH) == "player" and memory(a, "mcm", SWITCH) == nil
				and a.saves == 0 and a.writes == 0, how .. ": B's choice saved before A's: A only marks it")
			a = start(pa, a)
			check(enabled() == false, how .. ": A reads B's choice on restart")

			-- B's player saves his choice inside A's save of the values (no lock across the engine calls): A's save
			-- writes over it; B's own store keeps its true, and B's next save of the store writes it back (a limit)
			LOG = {}
			b, gb = start(pb, nil, nil, "open")
			local inside = false
			a, ga = start(pa, b, function()
				axr_main.config.meanwhile = function()
					if inside then return end
					inside = true
					local here = keep_game()
					to_game(gb)
					choose(b, true)
					to_game(here)
				end
			end)
			a.meanwhile = nil
			check(inside and disk(a, "mcm", SWITCH) == "false" and mark(SWITCH) == "applied",
				how .. ": B's save inside A's save: A's value written over it (a limit the module states)")
			to_game(gb)
			b:w_value("mcm", OPACITY, 6)
			b:save()
			check(disk(b, "mcm", SWITCH) == "true" and mark(SWITCH) == "applied",
				how .. ": B's next save of its store writes its player's true back, and it stays")
			a = start(pa, b)
			check(enabled() == true and a.saves == 0, how .. ": after a restart A keeps B's true")
		end

		-- A's save of the value refused: no mark, nothing in A's store, no other try in A's load; B starts and puts it
		LOG = {}
		MODE = pa[3]
		local a = machine({ mcm = { [OPACITY] = "5" } })
		a.fail = "refuse"
		session(set_name, a, GAMMA_ENTRIES, pa[1], nil, false)
		local ga = keep_game()
		check(mark(SWITCH) == nil and memory(a, "mcm", SWITCH) == nil and disk(a, "mcm", SWITCH) == nil and a.saves == 1,
			"G.A.M.M.A. / " .. both .. ": A's save refused: no mark, nothing in A's store, one try")
		a.fail = nil
		local b, gb = start(pb, a)
		check(disk(b, "mcm", SWITCH) == "false" and mark(SWITCH) == "applied" and enabled() == false,
			"G.A.M.M.A. / " .. both .. ": B starts after A's refused save and puts the value")
		to_game(ga)
		local opened = #OPENED
		a:w_value("mcm", OPACITY, 6)
		a:save()
		check(#OPENED == opened and mark(SWITCH) == "applied",
			"G.A.M.M.A. / " .. both .. ": A's later save in that load opens nothing of the module's")
		-- A's store has no line of the switcher: A's own first read of it stores the mod's default and the build's stock
		-- save writes A's whole store over B's value (the limit of the stock save, the module does not save A's store)
		enabled()
		check(disk(a, "mcm", SWITCH) == "true", "G.A.M.M.A. / " .. both .. ": A's stock save of its store writes the mod's"
			.. " default over B's value (a limit)")
		to_game(gb)

		-- another game marks the path between this game's first read of the marks and its write of them: its mark stays;
		-- a mark of a path this build does not declare stays too
		LOG = {}
		MODE = pa[3]
		a = machine({ mcm = { [OPACITY] = "5" } })
		ltx_write(H.GAME_CONFIG .. OWN, { paths = { ["other/mod/option"] = "applied" } })
		local reads = 0
		H.OWN_READ_HOOK = function()
			reads = reads + 1
			if reads == 2 then ltx_write(H.GAME_CONFIG .. OWN, { paths = { ["other/mod/option"] = "applied", [SWITCH] = "b's" } }) end
		end
		session(set_name, a, GAMMA_ENTRIES, pa[1], nil, false)
		H.OWN_READ_HOOK = nil
		check(mark(SWITCH) == "b's" and mark("other/mod/option") == "applied" and status(0, 1, 0, 0, 0)
			and logged(SWITCH, "another game on these settings marked it meanwhile"),
			"G.A.M.M.A. / " .. both .. ": a mark another game wrote meanwhile stays, the build's value counts as kept")
		a = machine({ mcm = { [OPACITY] = "5" } })
		ltx_write(H.GAME_CONFIG .. OWN, { paths = { ["other/mod/option"] = "applied" } })
		session(set_name, a, GAMMA_ENTRIES, pa[1], nil, false)
		check(mark(SWITCH) == "applied" and mark("other/mod/option") == "applied" and H.NATIVE_STOPS == 0,
			"G.A.M.M.A. / " .. both .. ": the marks are written beside the other ones")
	end

	-- the world server or a map server and a player's game on one machine: the server process reads nothing, the player's
	-- game puts the value
	if not modes.set(set_name).actor_is_player() then
		LOG = {}
		MODE = "host"
		local srv = machine({ mcm = { [OPACITY] = "5" } })
		local opened = #OPENED
		session(set_name, srv, GAMMA_ENTRIES, nil, nil, false)
		check(#OPENED == opened and mark(SWITCH) == nil and srv.saves == 0, set_name .. ": the server process reads nothing")
		MODE = rows[1][3]
		local p = restart(srv)
		session(set_name, p, GAMMA_ENTRIES, rows[1][1], nil, false)
		check(enabled() == false and mark(SWITCH) == "applied", set_name .. ": the player's game beside it puts the value")
	end
end
MODE = "host"

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
