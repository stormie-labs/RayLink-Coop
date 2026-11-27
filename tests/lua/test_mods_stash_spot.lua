-- A client's backpack stash takes the map spot type of the item_backpack that runs (the stock script's "treasure" in a plain
-- install; a build's own as its set declares it in [coop_backpack_stash]), and an emptied stash loses every spot type a stash
-- may carry (its own maker's and the stock one, which the authority's own stock-made stash has). The player's process
-- decides nothing here: it asks the authority of its level, which is the Co-op host or the Server's map server; the
-- player's side is the same mirror in both modes, so one client run covers it, and coop_mods_items' authority checks the
-- spot against the same table (tests\lua\test_mods_deploy.lua, tests\lua\mods_deploy_fixture.lua).
MODE = "client"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")
dofile("tests/lua/support/set_ini.lua")
local BS = string.char(92)
local variant = script_variant()
print("== stash spot (client, " .. variant .. ")")

local actor = make_actor(vec3(20, 0, 0))
local GO = getmetatable(actor).__index
function GO:character_name() return "joiner" end
function GO:item_in_slot(n) return self._slots and self._slots[n] end
function GO:is_on_belt() return false end

SPOTS, SPOTS_GONE = {}, {}
level.map_add_object_spot_ser = function(id, spot, text) SPOTS[#SPOTS + 1] = { id = id, spot = spot, text = text } end
level.map_remove_object_spot = function(id, spot) SPOTS_GONE[#SPOTS_GONE + 1] = { id = id, spot = spot } end
function hide_hud_inventory() end
utils_data = { collect_section = function() return {} end }
function CUIScriptWnd() end
_G.class = function(name)
	local env = getfenv(2)
	env[name] = {}
	return function() end
end
for _, name in ipairs({ "actor_on_item_use", "actor_on_item_take_from_box", "actor_on_stash_create", "actor_on_stash_remove" }) do
	AddScriptCallback(name)
end

-- the system.ltx of this install: our sections of its sets
for section, keys in pairs(set_ini(variant).sections) do INI[section] = keys end

local path = game_script("item_backpack")
local fh = assert(io.open(path, "rb"))
local source = fh:read("*a")
fh:close()
-- the spot type the script itself gives a stash it makes, and the one it removes
local made = assert(source:match('map_add_object_spot_ser%(se_obj%.id,%s*"([%w_]+)"'), "the script's stash spot")
local removed = assert(source:match('map_remove_object_spot%(id,%s*"([%w_]+)"'), "the script's removed spot")
local header = "local this = {} item_backpack = this setmetatable(this, {__index = _G}) setfenv(1, this) "
assert(loadstring(header .. source, "@" .. path))()

start_all()
item_backpack.on_game_start()
INI.itm_backpack = { class = "EQ_BAKPK", kind = "i_backpack" }
INI.itm_actor_backpack = {}

print("-- the stash window and the backpack in the slot ask with the script's spot type")
local _, pack = spawn("itm_backpack", vec3(20, 0, 0), 0)
SENT = {}
item_backpack.UICreateStash.OnAccept({ id = pack:id(), section = "itm_backpack", input = { GetText = function() return "mine" end },
	Close = function() end })
local q = sent("mods.stash_make")
check(q ~= nil and q.p == made, "OK in the window: spot " .. tostring(q and q.p) .. ", the script makes " .. made)
local _, tool = spawn("itm_actor_backpack", vec3(20, 0, 0), 0)
actor._slots = { [13] = pack }
SENT = {}
SendScriptCallback("actor_on_item_use", tool)
q = sent("mods.stash_make")
check(q ~= nil and q.p == made, "the backpack of the slot: spot " .. tostring(q and q.p) .. ", the script makes " .. made)

print("-- a stash emptied loses every spot a stash may carry")
local function from_host(name, t) coop_main.on_event("mods." .. name, coop_main.encode(t), 0) end
from_host("stash_made", { b = 7001, s = "itm_backpack", p = made, t = "mine" })
local _, box = spawn("inv_backpack", vec3(20, 0, 1), nil, { id = 7001 })
box._kind = "box"
run_time_events(100)
check(#SPOTS == 1 and SPOTS[1].spot == made, "the answer marks it with that type")
SENT, SPOTS_GONE = {}, {}
SendScriptCallback("actor_on_item_take_from_box", box, nil)
run_time_events(300)
check(sent("mods.stash_free") ~= nil, "the last item taken: the authority is asked")
local gone = {}
for _, s in ipairs(SPOTS_GONE) do if s.id == 7001 then gone[s.spot] = true end end
check(gone[made] and gone[removed] and gone.treasure, "its spot goes, whichever maker's: the script's own (" .. made ..
	") and the stock one")

done("STASH SPOT " .. variant)
