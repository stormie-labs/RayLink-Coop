-- The forced companion key still sends a request after a late FFT rebind when the zone version binding is unavailable.
MODE = "client"
dofile("tests/lua/support/stubs_mods.lua")

local function noop() end
local requests = 0
coop_npc_players = { live_player_mirror = function() return true end }
coop_npc_companions = {
	set_travel_rule = noop,
	bring_now = function() requests = requests + 1 end,
}
axr_companions = { companion_squads = {} }
game_fast_travel = { spawn_fast_travel_zones = noop, bring_companions_to_actor = noop }
coop_mods_pdata = { register = noop }

load_script("coop_mods_core")
load_script("coop_route").on_game_start()
load_script("coop_mods_fair_fast_travel").on_game_start()
game_fast_travel.bring_companions_to_actor = function() end

NOW = 110
SendScriptCallback("actor_on_update")
game_fast_travel.bring_companions_to_actor(true)
check(requests == 1, "Co-op client: forced FFT companion key sends one request after late rebind (got " .. requests .. ")")
done("FFT rebind")
