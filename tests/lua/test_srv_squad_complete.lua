MODE = "client"
dofile("tests/lua/support/stubs.lua")
coop_srv_roles = { split = function() return true end, map_server = function() return true end, world_server = function() return false end }
coop_mode = { when_srv = function(fn) fn() end, leads_here = function() return true end }
coop_quests_core = { set_part = function() end }
coop_main = { add_event_handler = function() end }
clsid = { online_offline_group_s = 7 }
local registered, assigned = 0, 0
local smart = { id = 40, npc_info = {}, arriving_npc = {} }
function smart:register_npc(obj)
	registered = registered + 1
	self.npc_info[obj.id] = obj
end
local member = { id = 301 }
local squad = { id = 300, smart_id = 40, clsid = function() return 7 end }
function squad:squad_members()
	local done = false
	return function()
		if done then return end
		done = true
		return member
	end
end
local objects = { [300] = squad, [301] = member }
alife_object = function(id) return objects[id] end
SIMBOARD = { smarts = { [40] = { smrt = smart, squads = { [300] = true } } } }
function SIMBOARD:assign_squad_to_smart(s, id)
	assigned = assigned + 1
	self.smarts[id].squads[s.id] = true
	smart:register_npc(member)
end
load_script_file("coop_srv_levels_brain")
coop_srv_levels_brain.on_game_start()
assert(axr_main.count("coop_squad_complete") == 1, "completion callback must be registered")
SendScriptCallback("coop_squad_complete", 300)
assert(registered == 1 and assigned == 0, "existing squad repairs only missing member")
SendScriptCallback("coop_squad_complete", 300)
assert(registered == 1 and assigned == 0, "repeat has no side effects")
smart.npc_info[301] = nil
smart.npc_to_register = { [301] = member }
SendScriptCallback("coop_squad_complete", 300)
assert(registered == 1, "a pending member is not queued again")
smart.npc_to_register = nil
SIMBOARD.smarts[40].squads[300] = nil
SendScriptCallback("coop_squad_complete", 300)
assert(assigned == 1, "missing board membership uses assignment")
coop_mode.leads_here = function() return false end
SendScriptCallback("coop_squad_complete", 300)
assert(assigned == 1, "world is a no-op")
print("6 passed, 0 failed")
