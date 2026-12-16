-- Actor menu infos survive in the world save, but their windows do not.
return function(H, C2, fire, check)
	for _, m in ipairs({ H, C2 }) do
		local env = m.env
		local previous = { env.actor_menu, env.pda, env.disable_info, m.actor.has_info }
		local flags, mode = { quest = true, unrelated_wnd_open = true }, 0
		local windows = { "inventory_wnd_open", "trade_wnd_open", "upgrade_wnd_open", "body_search_wnd_open", "dialog_wnd_open" }
		for _, name in ipairs(windows) do flags[name] = true end
		env.actor_menu = { get_last_mode = function() return mode end }
		env.pda = { dialog_closed = true }
		m.actor.has_info = function(_, name) return flags[name] end
		env.disable_info = function(name) flags[name] = nil end
		-- Hosting can start after the binder's first update.
		if m == H then m.active = false end
		fire(m, "actor_on_first_update")
		if m == H then
			check(flags.inventory_wnd_open, "offline updates leave stock window state alone")
			m.active = nil
		end
		fire(m, "actor_on_update")
		for _, name in ipairs(windows) do
			check(not flags[name], "a closed window no longer blocks interaction after load: " .. name)
		end
		check(flags.quest and flags.unrelated_wnd_open, "unrelated info survives the load")
		for i, name in ipairs(windows) do
			mode = i < 5 and i or 0
			env.pda.dialog_closed = i ~= 5
			flags[name] = true
			fire(m, "actor_on_first_update")
			fire(m, "actor_on_update")
			check(flags[name], "a window opened during the load keeps its info: " .. name)
			flags[name] = nil
		end
		env.actor_menu, env.pda, env.disable_info, m.actor.has_info = previous[1], previous[2], previous[3], previous[4]
	end
end
