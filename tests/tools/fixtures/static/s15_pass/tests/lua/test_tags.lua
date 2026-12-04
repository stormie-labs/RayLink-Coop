local CALLS = {}
local function set(k) CALLS[#CALLS + 1] = "g:" .. k end
local f = assert(loadstring("return 1", "@D:\\Games\\Anomaly\\gamedata\\scripts\\x.script"))
local shown = ui.key_text({ key_path = "D:\\Anomaly\\appdata\\coop_player.key" })
