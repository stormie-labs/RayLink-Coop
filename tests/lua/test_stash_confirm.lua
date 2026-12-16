local modes = dofile("tests/lua/support/modes.lua")
local name = modes.names()[1]
MODE = name == "none" and "sp" or "host"
dofile("tests/lua/support/stubs_mods.lua")
modes.install(load_script("coop_mode"), name)
local sent, removed = {}, 0
coop.session_identity = function() return 1, 4 end
coop.send_event = function(event, payload, peer)
	sent[#sent + 1] = { event, payload, peer }
	return true
end
treasure_manager = { caches = { [42] = true, [43] = true } }
level.map_has_object_spot = function() return 1 end
level.map_remove_object_spot = function() removed = removed + 1 end
load_script("coop_main").on_game_start()
load_script("coop_core_world_stash").on_game_start()
-- Only the player event is a source of remote credit. There is no
-- map receipt protocol. A delayed local notification must not claim a refilled box.
local function old_receipt(seq, generation)
	SendScriptCallback("coop_on_box_taken", 8, 42, seq, generation)
end
old_receipt(150, 4)
old_receipt(1, 4)
old_receipt(13, 4)
old_receipt(12, 4)
old_receipt(20, 3)
check(#sent == 0 and removed == 0 and treasure_manager.caches[42], name .. ": no credit or forwarding from abandoned receipts")
local function take()
	coop_main.on_event("core.box_take", coop_main.encode({ id = 43 }), 8)
end
treasure_manager.caches[43] = nil
take()
check(treasure_manager.caches[43] == nil, name .. ": an unfilled cache is untouched")
treasure_manager.caches[43] = true
take()
take()
if name == "hostplay" or name == "srv_world" then
	check(not treasure_manager.caches[43] and #sent == 1 and sent[1][3] == 8 and sent[1][1] == "core.stash_found",
		name .. ": the baseline world handler answers once after filling")
	treasure_manager.caches[43] = true
	take()
	check(#sent == 2 and not treasure_manager.caches[43], name .. ": no previous occupant's sequence blocks a new take")
else
	check(treasure_manager.caches[43] and #sent == 0, name .. ": no world decision here")
end
done("stash fallback " .. name)
