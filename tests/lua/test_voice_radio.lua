-- The radio in the player's hands (gamedata/scripts/coop_voice_radio.script): what it names to the engine, the walkie's own
-- frequency and power, the stock RF detector through its adapter, the tick only where a human plays, and the panel's layout.
dofile("tests/lua/support/menu_stubs.lua")
local tuned, every, eligible_of = {}, nil, nil
local status = { kind = 0, held = false, confirmed = false, tx = false, tuned_frequency = 0, effective_frequency = 0, event = 0 }
local active, player, panel = true, true, false
coop = {
	is_active = function() return active end,
	voice_tune_radio = function(id, freq)
		tuned[#tuned + 1] = { id = id, freq = freq }
		return id ~= nil and freq ~= nil and freq >= 1 and freq <= 999
	end,
	voice_radio_steps = function() return 0 end,
	voice_radio_status = function() return status end,
	voice_radio_panel_requested = function() local p = panel; panel = false; return p end,
	voice_microphone_db = function() return -30 end,
	voice_self_speaking = function() return true end,
}
coop_route = { every = function(ms, fn, ok) every, eligible_of = { ms = ms, fn = fn }, ok; return true end }
coop_mode = { actor_is_player = function() return player end }
local saved = {}
function load_var(item, key) return saved[item:id() .. key] end
function se_load_var(id, _, key) return saved[id .. key] end
function se_save_var(id, _, key, value) saved[id .. key] = value end
local rf = nil
coop_mods_radio = { voice_receiver = function() if rf then return rf, 77 end end }
function RegisterScriptCallback() end
local function item(id, section) return { id = function() return id end, section = function() return section end } end
local slot = nil
level = { object_by_id = function(id) if slot and slot:id() == id then return slot end end }
db = { actor = { alive = function() return true end, item_in_slot = function(_, n) return n == 9 and slot or nil end } }

local r = load_module("coop_voice_radio")
r.on_game_start()
check(every and every.ms == 150 and eligible_of == coop_mode.actor_is_player, "the scan is one tick of the route, for a player only")
local function last() return tuned[#tuned] end

every.fn()
check(last().id == nil, "nothing in the slot: no radio")
slot = item(4001, "coop_voice_walkie")
every.fn()
check(last().id == 4001 and last().freq == 106, "a new walkie starts on the normal frequency")
saved["4002coop_voice_tuning"] = { frequency = 433, power = true }
slot = item(4002, "coop_voice_walkie")
every.fn()
check(last().id == 4002 and last().freq == 433, "a walkie keeps its own frequency")
saved["4003coop_voice_tuning"] = { frequency = 433, power = false }
slot = item(4003, "coop_voice_walkie")
every.fn()
check(last().id == nil, "a walkie switched off names no radio")
saved["4004coop_voice_tuning"] = { frequency = 5000 }
slot = item(4004, "coop_voice_walkie")
every.fn()
check(last().freq == 106, "a broken saved frequency falls back to the normal one")
rf = item(4005, "detector_radio")
slot = rf
every.fn()
check(last().id == 4005 and last().freq == 77, "the RF detector on item_radio's frequency")
slot = item(4006, "detector_simple")
rf = nil
every.fn()
check(last().id == nil, "another detector is no radio")
check(r._test.frequency("12") == 12 and r._test.frequency(1.5) == 106 and r._test.frequency(0) == 106, "frequency bounds")

local count = #tuned
active = false
every.fn()
check(#tuned == count, "outside a session with nothing held: no call")
slot = item(4001, "coop_voice_walkie")
active = true
every.fn()
active = false
every.fn()
check(last().id == nil, "the session ends: the radio is forgotten")

local paths = xml_paths("gamedata/configs/ui/ui_coop_voice_radio.xml")
for _, key in ipairs({ "radio", "radio:frequency", "radio:signal", "radio:mic", "radio:close", "radio:minus", "radio:plus",
	"radio:power", "radio:calibrate" }) do
	check(paths[key], "the panel has " .. key)
end
print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
