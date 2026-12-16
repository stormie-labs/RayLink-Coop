-- Transition checks over the same isolated worlds and real settings modules as test_settings.
return function(name, path, pair, receiver, tick, share, F, ready)
	-- Loading the same world twice must not compound its gameplay difficulty on either machine.
	do
		local own = { g = { actor_immunities = 1, hit_power = 2 }, e = {} }
		local host, client = pair({}, {}, { g = { actor_immunities = 1, hit_power = 2 }, e = {} }, nil, own)
		local record = { g = { actor_immunities = 3, hit_power = 1 } }
		for pass = 1, 3 do
			local changes = host.coop_settings.apply_factor_table(record, "record")
			share(host, client, 3000)
			check(changes == (pass == 1 and 2 or 0) and #host.CMDS == 2,
				name .. " difficulty setters only run for changed values on load " .. pass)
			check(client.game_difficulties.get_game_factor("actor_immunities") == 3
				and client.game_difficulties.get_game_factor("hit_power") == 1
				and own.g.actor_immunities == 1 and own.g.hit_power == 2 and #client.CMDS == 0,
				name .. " difficulty reads remain absolute and leave local options intact on load " .. pass)
		end
	end

	local function initial()
		local own, factors = { g = { weight = 25 }, e = { buy = 1 } }, { g = { weight = 50 }, e = { buy = 4 } }
		local values = { [path] = "8" }
		local host, client, h = pair(values, {}, factors, nil, own)
		local function send(target, a)
			if a then values[path], factors.g.weight, factors.e.buy = "8", 50, 4
			else values[path], factors.g.weight, factors.e.buy = "9", 30, 3 end
			share(host, target, 3000)
		end
		return client, own, send, h, host, factors
	end

	local function state(c, own, value, weight, buy, fired)
		return c.ui_options.get(path) == value and c.game_difficulties.get_game_factor("weight") == weight
			and c.game_difficulties.get_eco_factor("buy") == buy and own.e.buy == 1 and #c.CMDS == 0
			and (c.FIRED or 0) == fired
	end

	local function status(c)
		local first = #c.lines + 1
		c.coop_settings.print_status()
		return table.concat(c.lines, "\n", first)
	end

	for _, issue in ipairs({ "missing", "silent", "actor", "ready" }) do
		local _, own, send = initial()
		send(nil, true)
		local actor
		local c = receiver(F.join(), own, function(w)
			actor = w.db.actor
			if issue == "missing" then w.game_difficulties.set_eco_factor = nil
			elseif issue == "silent" then w.game_difficulties.set_eco_factor = function() end
			elseif issue == "actor" then w.db.actor = nil end
		end)
		check(state(c, own, 8, 50, 4, 0), name .. " late complete at load " .. issue)
		send(c, false)
		if issue == "actor" then
			check(state(c, own, 9, 30, 3, 0), name .. " actor pending shows latest")
			send(c, true)
			c.db.actor = actor
			tick(c)
			check(state(c, own, 8, 50, 4, 1), name .. " late ABA before actor")
		else
			check(state(c, own, 9, 30, 3, 1), name .. " late B before first tick " .. issue)
		end
		c.ROLE = "off"
		tick(c)
		check(state(c, own, 6, 25, 1, 2), name .. " late exit " .. issue)
	end

	do
		local c, own, _, h, host, factors = initial()
		local gd = host.game_difficulties
		local set = gd.set_eco_factor
		gd.set_eco_factor = function() end
		host.coop_settings.apply_factor_table({ g = { weight = 30 }, e = { buy = 3 } }, "record")
		share(host, c)
		check(h.stats.lua_sets == 0 and state(c, own, 6, 25, 1, 0), name .. " restart before publication blocked")
		host.ROLE = "off"
		tick(host)
		gd.set_eco_factor, host.ROLE = set, "host"
		factors.g.weight, factors.e.buy = 45, 2
		share(host, c, 3000)
		check(factors.g.weight == 45 and factors.e.buy == 2 and state(c, own, 8, 45, 2, 1),
			name .. " restart before publication clears record")
	end

	for _, issue in ipairs({ "wrapper", "no dump", "transform" }) do
		local values = { [path] = "8" }
		local host, c, h = pair(values, {}, nil, function(w)
			if issue == "no dump" then
				w.string = setmetatable({ dump = false }, { __index = string })
			else
				local collect = w.ini_file_ex.collect_section
				w.ini_file_ex.collect_section = function(self, section)
					local rows = collect(self, section)
					if issue == "transform" and rows[path] then rows[path] = tostring(tonumber(rows[path]) + 2) end
					return rows
				end
			end
		end)
		share(host, c)
		local cfg, sets = host.axr_main.config, h.stats.lua_sets
		local read, calls = cfg.r_line, 0
		values[path] = "9"
		cfg.r_line = function(self, ...)
			calls = calls + 1
			if calls == 1 then return false, "", "" end
			return read(self, ...)
		end
		share(host, c, 3000)
		check(calls == 1 and sets == h.stats.lua_sets and c.FIRED == 1
			and c.ui_options.get(path) == (issue == "transform" and 10 or 8), name .. " fallback row " .. issue)
		share(host, c, 3000)
		check(c.FIRED == 2 and c.ui_options.get(path) == (issue == "transform" and 11 or 9),
			name .. " fallback row recovered " .. issue)
	end

	for _, issue in ipairs({ "ready=false", "next tick", "unavailable", "exception", "explicit" }) do
		local c, own, send, h = initial()
		send(c, true)
		local sync = c.coop.sync
		local keys = sync.keys
		assert(h.sync.set("session", "settings.g.all.1", { weight = 30 }))
		local barrier = issue == "ready=false" or issue == "next tick"
		if not barrier then
			sync.keys = function(scope, prefix)
				if prefix ~= "settings." then return keys(scope, prefix) end
				if issue == "exception" then error("busy") end
				if issue == "explicit" then return keys(scope, prefix), "busy" end
				return nil, "busy"
			end
		end
		assert(h.sync.set("session", ready, barrier and { ready = false } or { ready = true, generation = 2 }))
		F.pump()
		if issue == "next tick" then tick(c) end
		local ok = pcall(tick, c)
		if ok then for _ = 1, 20 do tick(c) end end
		check(ok and state(c, own, 8, 50, 4, 1), name .. " pending barrier " .. issue)
		sync.keys = keys
		assert(h.sync.set("session", "settings.g.all.1", { weight = 50 }))
		assert(h.sync.set("session", ready, { ready = true }))
		F.pump()
		tick(c)
		check(state(c, own, 8, 50, 4, 1), name .. " pending barrier returns A " .. issue)
	end

	do
		local c, own, send, h = initial()
		send(c, true)
		assert(h.sync.set("session", ready, { ready = false }))
		F.pump()
		tick(c)
		own.g.weight = 99
		c.SendScriptCallback("on_option_change")
		assert(h.sync.set("session", ready, { ready = true }))
		F.pump()
		tick(c)
		check(state(c, own, 8, 50, 4, 2), name .. " local repair after barrier")
	end

	do
		local c, own, _, h, host = initial()
		local keys, calls, available = h.sync.keys, 0, false
		h.sync.keys = function(scope, prefix)
			if prefix == "settings." and not available then calls = calls + 1 return nil, "busy" end
			return keys(scope, prefix)
		end
		for _ = 1, 100 do share(host, c, 3000) end
		check(calls == 6 and h.stats.lua_sets == 0 and state(c, own, 6, 25, 1, 0), name .. " publisher source retry bounded")
		available = true
		host.SendScriptCallback("on_option_change")
		share(host, c)
		check(state(c, own, 8, 50, 4, 1), name .. " publisher source retry recovered")
	end

	for _, wake in ipairs({ "method", "event", "snapshot" }) do
		local c, own, send = initial()
		send(c, true)
		local sync, calls, available = c.coop.sync, 0, false
		local keys = sync.keys
		sync.keys = function(scope, prefix)
			if prefix == "settings." and not available then calls = calls + 1 return nil, "busy" end
			return keys(scope, prefix)
		end
		send(c, false)
		for _ = 1, 100 do tick(c) end
		local line = status(c)
		check(calls == 6 and state(c, own, 8, 50, 4, 1) and line:find("errors 6") and line:find("waiting 1")
			and line:find("busy"), name .. " source retry bounded " .. wake)
		available = true
		if wake == "method" then sync.keys = keys
		elseif wake == "event" then c.SendScriptCallback("on_option_change")
		else send(c, true) end
		tick(c)
		check((wake == "snapshot" and state(c, own, 8, 50, 4, 1) or wake ~= "snapshot"
			and state(c, own, 9, 30, 3, wake == "event" and 3 or 2)) and not status(c):find("waiting 1"),
			name .. " source retry recovered " .. wake)
	end

	do
		local c, own, send = initial()
		send(c, true)
		local gd, core = c.game_difficulties, c.coop_mods_core
		local n, set = #core.wrapped, gd.set_game_factor
		for i = 1, 100 do
			gd.set_game_factor = function(...) return set(...) end
			send(c, i % 2 == 0)
		end
		gd.set_game_factor("weight", 99)
		check(#core.wrapped == n and state(c, own, 8, 50, 4, 101), name .. " bounded wrap")
	end
end
