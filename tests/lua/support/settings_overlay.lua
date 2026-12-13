-- One complete observation per transition, including the values seen by real subscribers.
return function(role, path, pair, receiver, tick, share, F, ready, load, modes)
	local function sample()
		local own = { g = { weight = 25 }, e = { buy = 1 }, tbco = 17 }
		local values, factors = { [path] = "8" }, { g = { weight = 50 }, e = { buy = 4 }, tbco = 40 }
		local h, c, store = pair(values, {}, factors, nil, own)
		local function send(value, weight, price)
			values[path], factors.g.weight, factors.e.buy = tostring(value), weight, price
			share(h, c, 3000)
		end
		return h, c, store, send, own
	end
	local function is(c, v, w, b)
		local gd = c.game_difficulties
		return c.ui_options.get(path) == v and gd.get_game_factor("weight") == w and gd.get_eco_factor("buy") == b
	end
	local function expect(ok, label)
		check(ok, role .. " " .. label)
	end
	do
		local h, c, _, send, own = sample()
		local actor, gd = c.db.actor, c.game_difficulties
		function actor:set_actor_max_weight(n) self.weight = n end
		function actor:set_actor_max_walk_weight(n) self.walk = n end
		local weight = setmetatable({}, { __index = c })
		setfenv(assert(loadfile((build_script("gamma", "weight")))), weight)()
		weight.on_game_start()
		c.SendScriptCallback("actor_on_first_update")
		send(8, 50, 4)
		local set, calls, whole = gd.set_game_factor, 0, true
		gd.set_game_factor = function(...)
			set(...)
			c.SendScriptCallback("on_option_change")
		end
		gd.set_eco_factor = function() return false, "busy" end
		c.RegisterScriptCallback("on_option_change", function()
			calls = calls + 1
			whole = whole and is(c, 9, 30, 3) and c.coop_settings.host_value("g", "weight") == 30
		end)
		local read = h.game_difficulties.get_eco_factor
		h.game_difficulties.get_eco_factor = function() return nil, "busy" end
		send(9, 30, 3)
		weight.add_weight("extra", 1, true)
		expect(is(c, 8, 50, 4) and actor.weight == 51 and calls == 0, "source failure keeps cached A")
		h.game_difficulties.get_eco_factor = read
		send(9, 30, 3)
		weight.add_weight("extra", 1, true)
		expect(is(c, 9, 30, 3) and actor.weight == 31 and calls == 1 and whole and c.FIRED == 2
			and own.g.weight == 25 and #c.CMDS == 0, "P2.1 P3.3 weight whole B once")
	end
	do
		local _, c, _, send = sample()
		send(8, 50, 4)
		local seen, calls = false, 0
		c.coop_trade_window = { on_factors = function()
			calls = calls + 1
			seen = is(c, 9, 30, 3) and c.coop_settings.host_value("e", "buy") == 3
			c.SendScriptCallback("on_option_change")
		end }
		send(9, 30, 3)
		expect(seen and calls == 1 and is(c, 9, 30, 3) and c.FIRED == 3, "P2.2 trade reentry after commit")
	end
	do
		local h, c, store = pair({ [path] = "8" }, {}, { g = { addon_factor = 7 }, e = {} })
		local get = h.alife_storage_manager.get_state
		h.alife_storage_manager.get_state = nil
		share(h, c)
		expect(store.stats.lua_sets == 0 and not c.FIRED, "P2.3 first missing state")
		h.alife_storage_manager.get_state = get
		share(h, c, 3000)
		expect(c.game_difficulties.get_game_factor("addon_factor") == 7 and c.coop_settings.read_factors(true).g.addon_factor == 7,
			"first state recovered")
	end
	for _, partial in ipairs({ false, true }) do
		local h, c, store, send = sample()
		if partial then
			send(8, 50, 4)
			local put = store.sync.set
			store.sync.set = function(scope, key, v)
				if key == ready and v.ready then return false, "busy" end
				return put(scope, key, v)
			end
			send(9, nil, 3)
			store.sync.set = put
		else
			send(8, nil, 4)
		end
		local get, writes = h.game_difficulties.get_game_factor, store.stats.lua_sets
		h.game_difficulties.get_game_factor = nil
		send(9, 30, 3)
		expect(store.stats.lua_sets == writes and is(c, 8, partial and 50 or 25, 4) and c.FIRED == 1,
			partial and "P2.3 refused ready keeps dependency" or "P2.3 empty family needs getter")
		h.game_difficulties.get_game_factor = get
		send(9, 30, 3)
		expect(is(c, 9, 30, 3) and c.FIRED == 2, "source recovered after missing getter")
	end
	do
		local _, c, _, send, own = sample()
		send(8, 50, 4)
		local gd, available, calls = c.game_difficulties, false, 0
		local g, e = gd.set_game_factor, gd.set_eco_factor
		gd.set_game_factor = function(k, v)
			calls = calls + 1
			if available or v ~= 50 then return g(k, v) end
		end
		gd.set_eco_factor = function(...) if available then return e(...) end end
		send(9, 30, 3)
		for _ = 1, 100 do tick(c, 3000) end
		available = true
		send(10, 40, 2)
		for _ = 1, 100 do tick(c, 3000) end
		expect(is(c, 10, 40, 2) and c.FIRED == 3 and calls == 0 and own.g.weight == 25, "P2.4 same methods new snapshot")
		c.ROLE = "off"
		tick(c)
		c.coop_settings.print_status()
		expect(not table.concat(c.lines):find("waiting 1") and is(c, 6, 25, 1), "P3.2 exit no wait")
	end
	do
		local _, c, store, send, own = sample()
		send(8, 50, 4)
		local gd, reads = c.game_difficulties, 0
		local get = gd.get_game_factor
		gd.get_game_factor = function(k) reads = reads + 1 return get(k) end
		gd.set_eco_factor = function() return false, "busy" end
		for i = 1, 40 do
			assert(store.sync.set("session", "settings.g.all.1", { ["extra" .. i] = i }))
			assert(store.sync.set("session", "settings.e.all.1", { buy = 3 }))
			F.pump()
			reads = 0
			tick(c)
		end
		own.g.extra1 = 777
		local bounded = reads < 10
		c.ROLE = "off"
		tick(c)
		expect(bounded and own.g.extra1 == 777 and #c.CMDS == 0, "P2.5 discarded keys keep local edits")
	end
	do
		local h, c, _, send = sample()
		send(8, 50, 4)
		local gd, cs = h.game_difficulties, h.coop_settings
		local set, nested = gd.set_game_factor, false
		gd.set_game_factor = function(k, v)
			set(k, v)
			if not nested then
				nested = true
				cs.apply_factor_table({ g = { weight = 45 }, e = { buy = 2 } }, "inner")
			end
		end
		cs.apply_factor_table({ g = { weight = 30 }, e = { buy = 3 } }, "outer")
		for _ = 1, 10 do share(h, c, 3000) end
		expect(nested and is(c, 8, 45, 2) and c.FIRED == 2, "P2.6 nested target wins")
	end
	for _, prestart in ipairs({ false, true }) do
		local h, c, store, send = sample()
		local world = role ~= "hostplay"
		local active = not prestart
		h.coop.is_dedicated = function() return world end
		h.coop.is_active = function() return active end
		modes.live(h.coop_mode, function(n) return load(h, n) end)
		if not prestart then send(8, 50, 4) end
		local gd, writes = h.game_difficulties, store.stats.lua_sets
		local set = gd.set_eco_factor
		gd.set_eco_factor = function() return false, "busy" end
		h.coop_settings.apply_factor_table({ g = { weight = 30 }, e = { buy = 3 } }, "deferred")
		local layer = (world and h.coop_srv_mode or h.coop_hostplay_mode).LAYER
		local decide = layer.decides_world
		if not prestart then layer.decides_world = function() error("unknown role") end end
		tick(h, 3000)
		local held = store.stats.lua_sets == writes
		layer.decides_world, gd.set_eco_factor, active = decide, set, true
		for _ = 1, 4 do share(h, c, 3000) end
		expect(held and is(c, 8, 30, 3), prestart and "P2.7 prestart" or "P2.10 unknown role")
	end
	for _, fallback in ipairs({ "value", "index" }) do
		local h, c, store, send = sample()
		send(8, 50, 4)
		local cfg, writes = h.axr_main.config, store.stats.lua_sets
		local collect, read, calls = cfg.collect_section, cfg.r_line, 0
		cfg.collect_section = function(self, section)
			local rows = collect(self, section)
			if section == "options" and not rows[path] then
				if fallback == "value" then rows[path] = "7"
				else setmetatable(rows, { __index = { [path] = "7" } }) end
			end
			return rows
		end
		cfg.r_line = function(self, section, ...)
			calls = calls + 1
			if calls == 2 then return false, "", "" end
			return read(self, section, ...)
		end
		h.SendScriptCallback("on_option_change")
		send(9, 30, 3)
		expect(calls == 2 and store.stats.lua_sets == writes and is(c, 8, 50, 4) and c.FIRED == 1,
			"P2.9 hidden failed row " .. fallback)
		send(9, 30, 3)
		expect(is(c, 9, 30, 3), "collector recovered " .. fallback)
	end
	do
		local h, c, store, send = sample()
		send(8, 50, 4)
		local set = store.sync.set
		store.sync.set = function(scope, key, v)
			if key == ready and v.ready then return false, "busy" end
			return set(scope, key, v)
		end
		h.STATE.trader_buy_condition_override = nil
		send(9, nil, nil)
		local writes = store.stats.lua_sets
		store.sync.set = set
		h.game_difficulties, h.alife_storage_manager = false, false
		share(h, c, 3000)
		expect(store.stats.lua_sets == writes and is(c, 8, 50, 4) and c.FIRED == 1, "journal cannot erase confirmed sources")
	end
	do
		local h, c, _, send = sample()
		send(8, 50, 4)
		local actor = h.db.actor
		h.db.actor = nil
		h.coop_settings.apply_factor_table({ g = { weight = 30 }, e = { buy = 3 } }, "before handover")
		h.ROLE = "client"
		tick(h, 3000)
		h.ROLE, h.db.actor = "host", actor
		share(h, c, 3000)
		expect(is(c, 8, 50, 4) and c.FIRED == 1, "handover cancels pending record")
	end
	do
		local h, c, store, send = sample()
		send(8, 50, 4)
		local cfg, writes = h.axr_main.config, store.stats.lua_sets
		local original = cfg.collect_section
		cfg.collect_section = function(self, section) return self.data[section] end
		send(9, 30, 3)
		expect(store.stats.lua_sets == writes and is(c, 8, 50, 4), "unverifiable collector rejected")
		cfg.collect_section = function(self, section)
			local rows = original(self, section)
			if section == "options" then return setmetatable({}, { __index = rows }) end
			return rows
		end
		send(9, 30, 3)
		expect(store.stats.lua_sets == writes and is(c, 8, 50, 4), "inherited key rejected")
	end
	do
		local _, c, _, send, own = sample()
		send(8, 50, 4)
		local calls = 0
		c.game_difficulties.set_eco_factor = function() calls = calls + 1 return false end
		send(9, 30, 3)
		local reads, gd = 0, c.game_difficulties
		local get = gd.get_game_factor
		gd.get_game_factor = function(k) reads = reads + 1 return get(k) end
		for _ = 1, 1000 do tick(c) end
		expect(calls == 0 and reads == 0 and own.g.weight == 25 and c.FIRED == 2, "P3.1 idle receiver no factor work")
		c.ROLE = "off"
		tick(c)
		c.ROLE = "client"
		send(10, 40, 2)
		expect(is(c, 10, 40, 2) and c.FIRED == 4 and own.g.weight == 25, "rejoin after release")
	end
	-- Only the publisher still writes physical factors. Re-read all keys after a later setter.
	for _, issue in ipairs({ "side effect", "getter", "state" }) do
		local h, c, store, send = sample()
		send(8, 50, 4)
		local gd, writes = h.game_difficulties, store.stats.lua_sets
		local set, read = gd.set_eco_factor, gd.get_game_factor
		local changed = false
		gd.set_eco_factor = function(k, v)
			set(k, v)
			if not changed then
				changed = true
				if issue == "state" then
					h.STATE = { diff_game = {}, diff_eco = {}, trader_buy_condition_override = 12 }
				else
					gd.set_game_factor("weight", 99)
					if issue == "getter" then gd.get_game_factor = function() return nil, "busy" end end
				end
			end
		end
		local n = h.coop_settings.apply_factor_table({ g = { weight = 30 }, e = { buy = 3 },
			s = { trader_buy_condition_override = 22 } }, "record")
		if issue == "state" then
			share(h, c, 3000)
			expect(changed and n == 3 and h.STATE.trader_buy_condition_override == 22
				and c.alife_storage_manager.get_state().trader_buy_condition_override == 22, "record replaces storage")
		else
			expect(changed and n == 0 and read("weight") == 50 and gd.get_eco_factor("buy") == 4
				and store.stats.lua_sets == writes and is(c, 8, 50, 4), "record rollback " .. issue)
			gd.get_game_factor = read
			for _ = 1, 3 do share(h, c, 3000) end
			expect(is(c, 8, 30, 3) and c.FIRED == 2, "record rollback recovered " .. issue)
		end
	end
	-- Load both actual storage implementations. Stop at marshal.encode, before any file I/O.
	for _, variant in ipairs({ "stock", "gamma" }) do
		local factors = { g = { type = 3, weight = 50, thirst = false }, e = { type = 2, buy = 4 }, tbco = 40 }
		local host = pair({ [path] = "8" }, {}, factors)
		share(host)
		local cached, physical, encoded, callback, thirst
		local c = receiver(F.join(), nil, function(w)
			local file = variant == "stock" and stock_script("alife_storage_manager") or build_script("gamma", "alife_storage_manager")
			local asm = setmetatable({}, { __index = w })
			setfenv(assert(loadfile(file)), asm)()
			w.alife_storage_manager = asm
			physical = asm.get_state()
			physical.diff_game = { type = 1, weight = 25, thirst = true }
			physical.diff_eco = { type = 1, buy = 1 }
			physical.trader_buy_condition_override = 17
			w.USE_MARSHAL, w.db.storage = true, {}
			w.marshal = { encode = function(state) encoded = state end }
			w.RegisterScriptCallback("save_state", function(state) callback = state end)
			local function empty() end
			w.ini_file = function() return { section_exist = function() return false end, r_float_ex = empty, r_bool_ex = empty } end
			w.exec_console_cmd, w.printdbg = empty, empty
			w.actor_status_sleep = { toggle_feature = empty }
			w.actor_status_thirst = { toggle_feature = function(v) thirst = v end }
			w.item_artefact = { toggle_feature_arty_degradation = empty }
			local actor = w.db.actor
			function actor:get_actor_max_weight() return self.weight end
			function actor:set_actor_max_weight(n) self.weight = n end
			function actor:set_actor_max_walk_weight(n) self.walk = n end
			local gd = load(w, "game_difficulties")
			cached = gd.get_game_factor
			gd.on_game_start()
		end)
		c.SendScriptCallback("on_game_load")
		tick(c)
		local view = c.alife_storage_manager.get_state()
		local retained = view.diff_game
		expect(cached("weight") == 50 and cached("thirst") == false and thirst == false and c.db.actor.weight == 50
			and retained.type == 3 and view.diff_eco.type == 2 and view.trader_buy_condition_override == 40,
			"early getter and direct readers " .. variant)
		factors.g.type, factors.g.weight, factors.g.thirst = 2, 30, true
		share(host, c, 3000)
		expect(retained.type == 2 and cached("weight") == 30 and c.db.actor.weight == 30 and thirst,
			"retained tables and live effects " .. variant)
		view.unrelated = 12
		local settings = c.coop_settings
		settings.apply_factor_table({ g = { weight = 90 }, s = { trader_buy_condition_override = 70 } }, "client")
		expect(cached("weight") == 30 and physical.diff_game.weight == 25, "receiver cannot apply a game record")
		c.alife_storage_manager.CALifeStorageManager_before_save("player.scop")
		expect(encoded == physical and callback == physical and encoded.diff_game.type == 1 and encoded.diff_game.weight == 25
			and encoded.diff_eco.buy == 1 and encoded.trader_buy_condition_override == 17 and encoded.unrelated == 12,
			"save uses local data " .. variant)
		c.ROLE = "off"
		tick(c)
		expect(cached("weight") == 25 and c.db.actor.weight == 25 and retained.type == 1 and c.alife_storage_manager.get_state() == physical,
			"stock defaults survive exit " .. variant)
	end
end
