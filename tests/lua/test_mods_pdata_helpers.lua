-- The homes coop_mods_pdata keeps for the adapters: personal_state (a value a mod keeps in its own locals is the player's
-- own after a load; a save loaded before the session is restored by pdata's own frame handler, no callback waits for it),
-- register_saved (the keys a mod's own save function writes), bounded_number, the codec of the personal PDA state (pda_*:
-- always-on guards counted under their labels) and the per-key correction hook register(key, { fix }).
-- Runs under every answer set, each of its roles in a fresh state: Co-op cooph (the host: its session starts after its
-- level and its save are up) and coopc (a client: his load has the session), Server srvw (the world server: its actor is
-- no player), srvm (a map server: its actor is a ghost) and srvc (a player on a map: his load has the session), single
-- player sp (no session ever). Run: tools\test_lua.cmd mods_pdata_helpers
local native_loadstring, native_loadfile = loadstring, loadfile
local modes = dofile("tests/lua/support/modes.lua")
local ROLES = { hostplay = { "cooph", "coopc" }, srv_world = { "srvw" }, srv_map = { "srvm", "srvc" }, none = { "sp" } }
local SET = { cooph = "hostplay", coopc = "hostplay", srvw = "srv_world", srvm = "srv_map", srvc = "srv_map", sp = "none" }
-- a player's machine whose world is decided elsewhere: it loads the world's save and gets the world's corrections
local MIRROR = { coopc = true, srvc = true }
-- the one role whose save writes the personal values: its actor is a player and it saves the world (the route runs
-- save_state on the world's process only, coop_route.ltx; a player's mirror never saves)
local WRITES = { cooph = true }
local total_passed, total_failed = 0, 0

local function scenario(role)
	local mirror = MIRROR[role]
	MODE = role == "sp" and "sp" or (mirror or role == "srvm") and "client" or "host"
	dofile("tests/lua/support/stubs_mods.lua")
	-- a Co-op host has no session while its level and its save load; single player never has one
	local session = role ~= "cooph" and role ~= "sp"
	coop.is_active = function() return session end
	if role == "srvw" then coop.is_dedicated = function() return true end end
	if role == "srvm" then coop.is_map_server = function() return true end end
	make_actor()
	MODS_FILES = { "coop_mods_core", "coop_mods_pdata" }
	start_all(function(facade)
		modes.install(facade, SET[role], mirror and {
			actor_is_player = function() return true end, is_player_mirror = function() return true end,
			leads_here = function() return false end, decides_world = function() return false end,
			decider = function() return "other" end,
		} or nil)
	end)
	local C, P = coop_mods_core, coop_mods_pdata
	local label = role .. ": "
	-- each part runs on its own: a missing home fails its part with the reason, the other parts still run
	local function part(name, fn)
		local ok, e = pcall(fn)
		check(ok, label .. name .. " runs (" .. tostring(e) .. ")")
	end

	part("bounded_number", function()
		local b = P.bounded_number
		check(b(5, 0, 1, 0.5) == 1 and b(-2, 0, 1, 0.5) == 0 and b(0.25, 0, 1, 0.5) == 0.25,
			label .. "bounded_number clamps a number to [low, high]")
		check(b(0 / 0, 0, 1, 0.5) == 0.5 and b("1", 0, 1, 0.5) == 0.5 and b(nil, 0, 1, 0.5) == 0.5,
			label .. "bounded_number answers the fallback for NaN, a string and nil")
	end)

	part("personal_state", function()
		local f = function() end
		check(P.personal_state("t", nil, f, f) == false and P.personal_state("t", "x", nil, f) == false
			and P.personal_state("t", "x", f, "no") == false and not P.owns("x"),
			label .. "personal_state refuses a bad argument and registers nothing")
		-- two records of one adapter and, on the host, a third whose restore raises
		local live = { test_a = "default_a", test_b = "default_b" }
		local restored = {}
		for _, key in ipairs({ "test_a", "test_b" }) do
			check(P.personal_state("test", key, function() return live[key] end, function(v)
				restored[#restored + 1] = key
				live[key] = v
			end) == true and P.owns(key), label .. "personal_state registers " .. key)
		end
		if role == "cooph" then
			P.personal_state("other_tag", "test_c", function() return "c" end, function() error("restore broke", 0) end)
		end
		local function save(a, b)
			return { test_a = a, test_b = b, test_c = "saved_c",
				coop_mods_pdata = { ["500"] = { t = "tok", d = { test_a = "own_" .. a, test_b = "own_" .. b } } } }
		end
		local updates = axr_main.count("actor_on_update")
		local function frame() SendScriptCallback("actor_on_update") end

		alife_storage_manager.CALifeStorageManager_load(save("first_a", "first_b"))
		check(axr_main.count("actor_on_update") == updates, label .. "the load registers no frame callback ("
			.. (axr_main.count("actor_on_update") - updates) .. " more)")
		if mirror then
			check(#restored == 2 and live.test_a == "own_first_a" and live.test_b == "own_first_b",
				label .. "a player's load with the session restores his own records at once, never the world's")
		else
			check(#restored == 0 and live.test_a == "default_a",
				label .. "the load restores nothing yet (" .. #restored .. ")")
		end
		frame()
		if role == "cooph" then
			check(#restored == 0, label .. "no session yet: the first frames restore nothing")
			session = true
			frame()
			check(#restored == 2 and live.test_a == "first_a" and live.test_b == "first_b",
				label .. "the first frame with the session restores every record of the save loaded before it")
			local line = log_has("late restore test_c")
			check(line ~= nil and line:find("[other_tag]", 1, true) ~= nil and line:find("restore broke", 1, true) ~= nil,
				label .. "a raising restore is reported under its adapter's tag, the others still come back: " .. tostring(line))
			frame()
			check(#restored == 2 and axr_main.count("actor_on_update") == updates,
				label .. "restored once; still no frame callback of its own")
			-- a save in the session that comes before the first frame writes the kept records, never the defaults
			session = false
			live.test_a, live.test_b = "default_a", "default_b"
			alife_storage_manager.CALifeStorageManager_load(save("second_a", "second_b"))
			session = true
			local out = {}
			SendScriptCallback("save_state", out)
			check(out.test_a == "second_a" and out.test_b == "second_b" and #restored == 4,
				label .. "a save before the first frame restores the kept records first and writes them")
			frame()
			check(#restored == 4, label .. "the frame after that save restores nothing again")
		elseif not mirror then
			frame()
			check(#restored == 0 and live.test_a == "default_a",
				label .. "no player's actor here (or no session): nothing is restored, at the load or later")
			check(axr_main.count("actor_on_update") == updates, label .. "the frames leave the callbacks as they were")
		end
		local out = {}
		SendScriptCallback("save_state", out)
		if WRITES[role] then
			check(out.test_a == live.test_a and out.test_b == live.test_b,
				label .. "a save writes the player's live values (" .. tostring(out.test_a) .. "/" .. tostring(live.test_a)
				.. ", " .. tostring(out.test_b) .. "/" .. tostring(live.test_b) .. ")")
		else
			check(out.test_a == nil and out.test_b == nil,
				label .. "a save here writes no personal value (no player's actor, no session, or no save on a mirror)")
		end
	end)

	part("register_saved", function()
		local writes = 0
		test_field_mod = { save_state = function(m)
			writes = writes + 1
			m.k_field = { writes }
			m.k_unlisted = true
		end }
		local loader = assert(native_loadstring([[
			local gain = 7
			local function save_state(m) m.k_local, m.k_local2 = gain, gain * 2 end
			function set_gain(v) gain = v end
			function touch(m) save_state(m) end
		]]))
		test_local_mod = setmetatable({}, { __index = _G })
		setfenv(loader, test_local_mod)
		loader()
		test_no_save_mod = { other = function() end }
		check(P.register_saved("test_field_mod", "save_state", { "k_field" }, "test.prefs.field") == 1
			and P.owns("k_field") and not P.owns("k_unlisted"),
			label .. "register_saved registers the listed key of a module's save function")
		check(P.register_saved("test_local_mod", "save_state", { "k_local", "k_local2" }, "test.prefs.local") == 2
			and P.owns("k_local") and P.owns("k_local2"), label .. "register_saved finds a save function kept as a file local")
		local keys = C.upvalue(P.register, "keys") or {}
		local field, local1 = keys.k_field, keys.k_local
		check(field and field.get and type(field.get()) == "table" and field.get()[1] == writes,
			label .. "the key's value is what the mod's save writes, read through that save each time")
		test_local_mod.set_gain(9)
		check(local1 and local1.get and local1.get() == 9 and keys.k_local2.get() == 18,
			label .. "a file-local save reads the mod's live local")
		check(P.register_saved("test_no_save_mod", "save_state", { "k_none" }, "test.prefs.none") == 0
			and not P.owns("k_none") and log_has("test.prefs.none") ~= nil,
			label .. "a module without the save function registers nothing and says so under the label")
		check(P.register_saved("test_absent_mod", "save_state", { "k_absent" }, "test.prefs.absent") == 0
			and not P.owns("k_absent") and log_has("test.prefs.absent") == nil,
			label .. "an absent module registers nothing and stays quiet")
	end)

	part("the PDA codec", function()
		local T = coop_trust
		local function count(name)
			local c = T.status()[name]
			return c and c.checked or 0, c and c.failed or 0
		end
		local function counts_failed(name, f)
			local checked, failed = count(name)
			local r = f()
			local checked2, failed2 = count(name)
			return r, checked2 - checked, failed2 - failed
		end
		local r, c, fl = counts_failed("pda_id", function() return P.pda_online("x") end)
		check(r == nil and c == 1 and fl == 1, label .. "pda_online of a non-id answers nil and counts pda_id")
		r, c, fl = counts_failed("pda_id", function() return P.pda_id(-1) end)
		check(r == nil and fl == 1, label .. "pda_id drops a negative id under pda_id")
		r, c, fl = counts_failed("pda_id", function() return P.pda_id(0) end)
		check(r == 0 and c == 1 and fl == 0, label .. "pda_id keeps the actor's id 0")
		r, c, fl = counts_failed("pda_number", function() return P.pda_number(0 / 0) end)
		check(r == nil and fl == 1, label .. "pda_number drops NaN under pda_number")
		r, c, fl = counts_failed("pda_number", function() return P.pda_number(1e13) end)
		check(r == nil and fl == 1, label .. "pda_number drops a number beyond 1e12")
		r, c, fl = counts_failed("pda_number", function() return P.pda_number(nil) end)
		check(r == nil and c == 0, label .. "pda_number of nil answers nil and counts nothing")
		r, c, fl = counts_failed("pda_text", function() return P.pda_copy(string.rep("x", 4097)) end)
		check(r == nil and fl == 1, label .. "pda_copy drops an oversized text under pda_text")
		local big = {}
		for i = 1, 4097 do big[i] = true end
		r, c, fl = counts_failed("pda_table", function() return P.pda_copy(big) end)
		local n = 0
		for _ in pairs(r or {}) do n = n + 1 end
		check(n == 4096 and fl == 1, label .. "pda_copy stops a table at 4096 entries under pda_table (" .. n .. ")")
		local copied = P.pda_copy({ a = { b = 1, [2] = "two" }, f = function() end, [true] = 1 })
		check(copied and copied.a and copied.a.b == 1 and copied.a[2] == "two" and copied.f == nil and copied[true] == nil,
			label .. "pda_copy copies numbers, texts and tables under string and number keys only")
		local deep = { { { { { { { 1 } } } } } } }
		local d = P.pda_copy(deep)
		for _ = 1, 5 do d = d and d[1] end
		check(type(d) == "table" and d[1] == nil, label .. "pda_copy stops six tables down")
		r, c, fl = counts_failed("pda_table", function() return P.pda_table("x") end)
		check(r == nil and fl == 1, label .. "pda_table drops a non-table under pda_table")
		r, c, fl = counts_failed("pda_table", function() return P.pda_table(nil) end)
		check(r == nil and c == 0, label .. "pda_table of nil answers nil and counts nothing")
		local lines = #LOG
		r, c, fl = counts_failed("pda_identity", function() return P.pda_same_name("a", "b") end)
		check(r == false and fl == 1 and #LOG == lines, label .. "pda_same_name counts pda_identity with no line")
		local _, obj = spawn("bread", vec3(0, 0, 0))
		function obj:name() return "bread_1" end
		check(P.pda_online(obj:id()) == obj and P.pda_object_name(obj:id()) == "bread_1",
			label .. "pda_online and pda_object_name answer an online object")
		check(P.pda_same_object(obj:id(), "bread_1") == true and P.pda_same_object(obj:id(), "other") == false
			and P.pda_same_object(65000, "anything") == true,
			label .. "pda_same_object: the same name, another name, an object that is not online")
		local by_id = level.object_by_id
		level.object_by_id = function() error("stale object", 0) end
		check(P.pda_online(obj:id()) == nil and P.pda_object_name(obj:id()) == nil,
			label .. "a raising engine lookup answers nil")
		level.object_by_id = by_id
		local own = MODE == "client" and PROXY or 0
		check(P.pda_translate(0, true) == own and P.pda_translate(own, false) == 0,
			label .. "pda_translate: this machine's actor and the world's numbering (" .. tostring(P.pda_translate(0, true)) .. ")")
		r, c, fl = counts_failed("pda_id", function() return P.pda_translate(1.5, true) end)
		check(r == nil and fl == 1, label .. "pda_translate drops a non-id under pda_id")
	end)

	part("the correction hook", function()
		local calls = {}
		local function seen() return table.concat(calls, ",") end
		local function n_of(key)
			local v = alife_storage_manager.get_state()[key]
			return type(v) == "table" and v.n or nil
		end
		test_prime_fix = { load_state = function(m) calls[#calls + 1] = "load:" .. tostring(n_of("test_fix")) end }
		test_prime_plain = { load_state = function(m) calls[#calls + 1] = "plain:" .. tostring(n_of("test_plain")) end }
		P.register("test_fix", { prime = { "test_prime_fix" }, fix = function(value)
			calls[#calls + 1] = "fix:" .. tostring(type(value) == "table" and value.n) .. "/" .. tostring(n_of("test_fix"))
		end })
		P.register("test_plain", { prime = { "test_prime_plain" } })
		P.register("test_raise", { fix = function() error("fix broke", 0) end })
		local function correct(key, value)
			coop_main.on_event("mods.pd_fix", coop_main.encode({ k = key, v = C.ser(value) }), 0)
		end
		local function stashed(key)
			local s = STASH.coop_mods_pdata
			local d = s and C.deser(s:match("^[^|]*|(.*)$") or "")
			return type(d) == "table" and type(d[key]) == "table" and d[key].n or nil
		end
		correct("test_fix", { n = 7 })
		if mirror then
			check(seen() == "load:7,fix:7/7", label .. "a correction runs the prime loads, then fix(value) (" .. seen() .. ")")
		else
			check(seen() == "", label .. "a correction is a player's mirror's only: nothing runs here (" .. seen() .. ")")
		end
		calls = {}
		correct("test_plain", { n = 3 })
		if mirror then
			check(seen() == "plain:3" and stashed("test_plain") == 3,
				label .. "a key without fix takes the old path: its prime load, the stash patched (" .. seen() .. ")")
		else
			check(seen() == "" and n_of("test_plain") == nil, label .. "the key stays as it was here")
		end
		calls = {}
		correct("test_raise", { n = 5 })
		if mirror then
			local line = log_has("test_raise correction")
			check(line ~= nil and line:find("pdata", 1, true) ~= nil and line:find("fix broke", 1, true) ~= nil
				and stashed("test_raise") == 5,
				label .. "a raising fix is reported under pdata and the stash is still patched: " .. tostring(line))
		else
			check(log_has("test_raise correction") == nil, label .. "no correction ran, nothing reported")
		end
	end)
	return PASSES, FAILS
end

for _, set in ipairs(modes.names()) do
	for _, role in ipairs(ROLES[set]) do
		local env = {}
		for k, v in pairs(_G) do env[k] = v end
		env._G = env
		env.loadstring = function(...)
			local f, e = native_loadstring(...)
			if f then setfenv(f, env) end
			return f, e
		end
		env.dofile = function(path)
			local f = assert(native_loadfile(path)); setfenv(f, env); return f()
		end
		local ok, p, f = pcall(setfenv(scenario, env), role)
		if not ok then
			print("  FAIL " .. role .. " runtime: " .. tostring(p))
			p, f = 0, 1
		end
		total_passed, total_failed = total_passed + p, total_failed + f
	end
end
print(string.format("PDATA HELPERS: %d passed, %d failed", total_passed, total_failed))
if total_failed > 0 then error("PDATA HELPERS FAILED") end
