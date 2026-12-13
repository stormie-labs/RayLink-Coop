-- Fault checks of settings publication and application over the same isolated worlds and real modules as test_settings.
return function(name, path, pair, receiver, tick, share, F, ready, load_module)
	do
		local values = { [path] = "8" }
		local host, client = pair(values, {}, { g = { weight = 50 }, e = { buy = 4 } })
		share(host, client)
		local calls = 0
		host.game_difficulties.set_eco_factor = function()
			calls = calls + 1
			host.SendScriptCallback("on_option_change")
			return false, "busy"
		end
		host.coop_settings.apply_factor_table({ g = { weight = 30 }, e = { buy = 3 } }, "record")
		for _ = 1, 100 do share(host, client, 3000) end
		check(calls == 6 and client.game_difficulties.get_game_factor("weight") == 50,
			name .. " own event publisher limit (" .. calls .. ")")
	end
	-- A collector bound to the real config reads the file again; a failure of any pass of the poll is no deletion.
	for fail_at = 1, 3 do
		local values = { [path] = "8" }
		local host, c, h = pair(values, {})
		share(host, c)
		local cfg, sets = host.axr_main.config, h.stats.lua_sets
		local stock = cfg.collect_section
		cfg.collect_section = function(_, section) return stock(cfg, section) end
		local read, passes, failed = cfg.r_line, 0, false
		cfg.r_line = function(self, section, i, ...)
			local ok, k, v = read(self, section, i, ...)
			if section == "options" and i == 0 and not failed then
				passes = passes + 1
				if passes == fail_at then
					failed = true
					return false, "", ""
				end
			end
			return ok, k, v
		end
		values[path] = "9"
		share(host, c, 3000)
		if failed then
			check(h.stats.lua_sets == sets and c.ui_options.get(path) == 8 and c.FIRED == 1,
				name .. " bound collector failure " .. fail_at .. " is no deletion (" .. tostring(c.ui_options.get(path)) .. ")")
		else
			check(c.ui_options.get(path) == 9, name .. " bound collector without failure " .. fail_at)
		end
		share(host, c, 3000)
		check(c.ui_options.get(path) == 9 and c.FIRED == 2, name .. " bound collector recovered " .. fail_at)
	end

	-- A collector that recognises its own config object keeps its transformation.
	do
		local values = { [path] = "8" }
		local host, c = pair(values, {})
		local cfg = host.axr_main.config
		local stock = cfg.collect_section
		cfg.collect_section = function(self, section)
			local rows = stock(self, section)
			if rawequal(self, host.axr_main.config) and section == "options" and rows[path] then
				rows[path] = tostring(tonumber(rows[path]) + 2)
			end
			return rows
		end
		share(host, c)
		check(c.ui_options.get(path) == 10, name .. " collector identity (" .. tostring(c.ui_options.get(path)) .. ")")
		values[path] = "9"
		share(host, c, 3000)
		check(c.ui_options.get(path) == 11, name .. " collector identity on change")
		-- the addon is gone, the file is unchanged: the stock reading is published, not the addon's last result
		cfg.collect_section = stock
		share(host, c, 3000)
		check(c.ui_options.get(path) == 9, name .. " collector removed (" .. tostring(c.ui_options.get(path)) .. ")")
	end

	-- active() answers with an error: the poll is cancelled, the active record stays published.
	do
		local values = { [path] = "8" }
		local host, client, h = pair(values, {})
		host.level = { present = function() return true end }
		local encoded
		host.marshal = { encode = function(t) encoded = t return "record" end, decode = function() return encoded end }
		load_module(host, "coop_game_record")
		local game = load_module(host, "coop_game_settings")
		game.load_state({ coop_game = { v = 1, id = "test", values = { ["o|" .. path] = "11" } } })
		share(host, client)
		local writes, active = h.stats.lua_sets, game.active
		values[path] = "9"
		game.active = function() return { values = {} }, "busy" end
		share(host, client, 3000)
		check(h.stats.lua_sets == writes and client.ui_options.get(path) == 11 and client.FIRED == 1,
			name .. " active error holds the record (" .. tostring(client.ui_options.get(path)) .. ")")
		game.active = active
		active().values["o|" .. path] = "12"
		share(host, client, 3000)
		check(client.ui_options.get(path) == 12 and client.FIRED == 2, name .. " active error recovered")
	end

	-- The publisher's record arrives without an actor: it stays the target and holds publication.
	do
		local values = { [path] = "8" }
		local host, client, h = pair(values, {}, { g = { weight = 50 }, e = { buy = 4 } })
		share(host, client)
		local actor, writes = host.db.actor, h.stats.lua_sets
		host.db.actor = nil
		values[path] = "9"
		host.coop_settings.apply_factor_table({ g = { weight = 30 }, e = { buy = 3 } }, "record")
		share(host, client, 3000)
		local cg = client.game_difficulties
		check(h.stats.lua_sets == writes and client.ui_options.get(path) == 8 and cg.get_game_factor("weight") == 50
			and client.FIRED == 1, name .. " record without actor holds publication")
		host.db.actor = actor
		share(host, client, 3000)
		check(client.ui_options.get(path) == 9 and cg.get_game_factor("weight") == 30 and cg.get_eco_factor("buy") == 3
			and client.FIRED == 2, name .. " record without actor applied later")
	end
	do
		local factors = { g = { weight = 50 }, e = { buy = 4 } }
		local host, client = pair({ [path] = "8" }, {}, factors)
		share(host, client)
		local gd, actor = host.game_difficulties, host.db.actor
		local eco = gd.set_eco_factor
		gd.set_eco_factor = function() end
		host.coop_settings.apply_factor_table({ g = { weight = 30 }, e = { buy = 3 } }, "record")
		host.db.actor = nil
		host.coop_settings.apply_factor_table({ g = { weight = 45 }, e = { buy = 2 } }, "record")
		gd.set_eco_factor, host.db.actor = eco, actor
		for _ = 1, 3 do share(host, client, 3000) end
		local cg = client.game_difficulties
		check(factors.g.weight == 45 and factors.e.buy == 2 and cg.get_game_factor("weight") == 45
			and cg.get_eco_factor("buy") == 2, name .. " newer record without actor wins (" .. tostring(factors.g.weight) .. ")")
	end

	-- The rollback of the publisher's record could not finish; the session ends and starts again.
	do
		local factors = { g = { weight = 50 }, e = { buy = 4 } }
		local host, client, h = pair({ [path] = "8" }, {}, factors)
		share(host, client)
		local gd = host.game_difficulties
		local set, eco = gd.set_game_factor, gd.set_eco_factor
		gd.set_game_factor = function(k, v)
			if v == 50 then return false, "busy" end
			return set(k, v)
		end
		gd.set_eco_factor = function() return false, "busy" end
		host.coop_settings.apply_factor_table({ g = { weight = 30 }, e = { buy = 3 } }, "record")
		local mixed = factors.g.weight == 30 and factors.e.buy == 4
		gd.set_game_factor, gd.set_eco_factor = set, eco
		host.ROLE = "off"
		tick(host)
		host.ROLE = "host"
		for _ = 1, 3 do share(host, client, 3000) end
		local cg = client.game_difficulties
		check(mixed and factors.g.weight == 50 and factors.e.buy == 4 and cg.get_game_factor("weight") == 50
			and cg.get_eco_factor("buy") == 4 and client.FIRED == 1,
			name .. " debt survives session (" .. tostring(factors.g.weight) .. "/" .. tostring(factors.e.buy) .. ")")
	end

	-- A snapshot of options alone needs no actor: the late joiner reads it from the first read.
	do
		local host, client = pair({ [path] = "8" }, {}, { g = {}, e = {} }, nil, { g = {}, e = {} })
		share(host, client)
		local late = receiver(F.join(), { g = {}, e = {} }, function(w) w.db.actor = nil end)
		check(late.ui_options.get(path) == 8 and (late.FIRED or 0) == 0,
			name .. " options without actor (" .. tostring(late.ui_options.get(path)) .. ")")
		late.db.actor = {}
		tick(late)
		check(late.FIRED == 1, name .. " options without actor notified on the first update")
	end

	-- A new publisher state inherits factor groups without s while neither difficulty reader nor save exists.
	do
		local stored_gd, stored_state
		local function restart(host, store)
			assert(store.sync.set("session", "settings.g.all.1", { weight = 5 }))
			assert(store.sync.set("session", "settings.e.all.1", { buy = 4 }))
			assert(store.sync.set("session", ready, { ready = true }))
			F.pump()
			stored_gd, stored_state = host.game_difficulties, host.alife_storage_manager.get_state
			host.game_difficulties, host.alife_storage_manager.get_state = false, nil
		end
		local own = { g = { weight = 1 }, e = { buy = 1 } }
		local host, client, h = pair({ [path] = "9" }, {}, nil, restart, own)
		local writes = h.stats.lua_sets
		for _ = 1, 2 do share(host, client, 3000) end
		check(h.stats.lua_sets == writes and client.game_difficulties.get_game_factor("weight") == 5 and client.game_difficulties.get_eco_factor("buy") == 4,
			name .. " inherited g/e without readers (" .. tostring(own.g.weight) .. ")")
		host.game_difficulties, host.alife_storage_manager.get_state = stored_gd, stored_state
		share(host, client, 3000)
		check(client.ui_options.get(path) == 9 and client.game_difficulties.get_game_factor("weight") == 1
			and client.game_difficulties.get_eco_factor("buy") == 1 and own.g.weight == 1 and own.e.buy == 1,
			name .. " inherited g/e readers recovered")
	end
end
