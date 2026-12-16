-- Exercise the host menu and a client edit against the same active game record.
return function(gs, dialog, class, machine, host)
	local pulse = "SMR/smr_anomalies/pulse"
	local wear = "perk_based_artefacts/timed_degradation"
	local schema = coop_game_schema
	if not our_file("scripts", "coop_mods_pba_less_artys.script") then
		check(not schema.item("m|" .. wear) and not schema.item("m|" .. pulse), "no add-on rows in the base game")
		return
	end
	if host then
		smr_anomalies_mcm = { get_config = function() return true end }
		load_script_file("coop_mods_gamma_zcp").on_game_start()
		check(schema.item("m|" .. pulse) and schema.to_raw("m|" .. pulse, "bogus") == nil, "ZCP exposes a world switch")
		local pba = load_script_file("coop_mods_pba_less_artys")
		pba.on_game_start()
		check(not schema.item("m|" .. wear), "no control without the PBA menu")
		perk_based_artefacts_mcm = {}
		load_script_file("coop_mods_gamma_artefacts_reinvention").on_game_start()
		check(not schema.item("m|" .. wear), "the separate reinvention adapter leaves PBA settings alone")
		pba.on_game_start()
		local item = schema.item("m|" .. wear)
		check(item and item.def == 1 and item.tab == "world", "PBA exposes its default on the world tab")
		pba.on_game_start()
		local count = 0
		for _, option in ipairs(schema.items("world")) do
			if option.key == "m|" .. wear then count = count + 1 end
		end
		check(count == 1 and schema.item("m|" .. wear) == item, "repeated starts keep one world control")
		check(schema.to_raw("m|" .. wear, -0.1) == nil and schema.to_raw("m|" .. wear, 5.1) == nil,
			"the degradation factor is bounded")
		check(schema.to_raw("m|" .. wear, 5) == "5",
			"the upper bound is valid")
	end
	local rev = gs.active().rev
	local m = dialog(class)
	local entry = { id = "timed_degradation", type = "track" }
	m:Reset_opt({ gr = { entry } }, "perk_based_artefacts")
	check(m._Track[wear].ctrl.enabled == host, "only the playing host can move the degradation slider")
	if host then
		m:CacheValue("perk_based_artefacts", entry.id, 0, entry)
		check(gs.value("m", wear) == "0", "the host can disable degradation")
		ui_mcm.set(pulse, false)
		check(gs.value("m", pulse) == "false", "the host can disable the pulse")
		ui_mcm.set(pulse, true)
		ui_mcm.set(wear, 0.3)
		ui_mcm.set(wear, 10)
		check(gs.active().rev == rev + 4, "four actual changes, one rejected")
	else
		ui_mcm.set(wear, 0)
		ui_mcm.set(pulse, false)
		check(gs.active().rev == rev, "the guest cannot revise the world")
	end
	check(gs.value("m", wear) == "0.3" and gs.value("m", pulse) == "true", "the world keeps the host's values")
	check(machine.mcm[wear] == nil and machine.mcm[pulse] == nil, "the local file is unchanged")
end
