-- Exercise the real save callback while the server actor has moved and the client is still on the previous level.
return function(gs, check)
	local d, sim, life, util, who = db, SIMBOARD, alife, coop_util, coop_mode.actor_is_player
	db = { actor = { position = function() return { x = 1, z = 2 } end } }
	coop_mode.actor_is_player = function() return true end
	local pos = { x = -51, z = 199, distance_to_sqr = function(_, p) return p.d end }
	alife = function() return { actor = function() return { m_game_vertex_id = 42, position = pos } end } end
	coop_util = { level_of_gvid = function(id, name)
		if id == 42 then return name and "jupiter" or 5 end
		return name and "k00_marsh" or 1
	end }
	SIMBOARD = { smarts_by_names = {
		jup_a6 = { m_game_vertex_id = 42, position = { d = 2 } },
		other = { m_game_vertex_id = 42, position = { d = 18 } },
		old = { m_game_vertex_id = 1, position = { d = 0 } },
	} }
	local trip = {}
	gs.save_state(trip)
	local at = trip.coop_game.at
	check(at.level == "jupiter" and at.x == -51 and at.z == 199 and at.poi == "jup_a6", "a level-change save restores the destination, not the old client actor")
	coop_mode.actor_is_player = function() return false end
	gs.save_state(trip)
	check(not trip.coop_game.at.poi and not trip.coop_game.at.x, "a world server does not invent a player location")
	db, SIMBOARD, alife, coop_util, coop_mode.actor_is_player = d, sim, life, util, who
end
