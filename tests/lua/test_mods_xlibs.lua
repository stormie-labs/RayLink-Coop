-- xlibs (482- Xlib - damian_sirbu) xinventory: the family's NPC inventory policies (AlifeBalance's inventory balance,
-- AlifeGuard's inventory guard, AlifePlus trade and barter) remove items with release_item / release_item_id and move them
-- with transfer_item. They skip only db.actor, so on the deciding process another player's character (a stalker of
-- section coop_player_avatar) is one more NPC: his PDA, backpack and food over the caps are released and the client loses
-- them. coop_mods_xlibs leaves what another player's character holds alone and hands that character nothing; NPCs and this
-- machine's own actor keep the single player behaviour. The mod's own functions run here, taken from the real file.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/mod_source.lua")

local XINV = GAMMA_DIR .. "/xinventory.script"
if not have_file(XINV) then
	print("SKIP mods_xlibs requires GAMMA_SCRIPTS with xinventory.script of the mod 482- Xlib - damian_sirbu")
	print("0 passed, 0 failed")
	return
end
local r = { mod_chunk(XINV, { "function transfer_item(from_npc, item, to_npc)", "function release_item(item)",
	"function release_item_id(id)" }, "xinventory") }
assert(r[2] == nil, r[2])
r = { mod_chunk(GAMMA_DIR .. "/xobject.script", { "function release(se_obj)" }, "xobject") }
assert(r[2] == nil, r[2])

MODS_FILES = listed_present({ "coop_mods_core", "coop_mods_xlibs" })
make_actor(vec3(0, 0, 0))
start_all(ROLE_INSTALL.cooph)
local function missed()
	for _, line in ipairs(LOG) do
		if line:find("! ", 1, true) and (line:find("xinventory", 1, true) or line:find("xlibs", 1, true)) then return line end
	end
end
check(missed() == nil, "the adapter attaches to xinventory without a miss (" .. tostring(missed() or "none") .. ")")
local adapter = rawget(_G, "coop_mods_xlibs")
check(adapter ~= nil and #adapter._test.points() == 4, "every release and move of xinventory and xobject is guarded")

local AVATAR = "coop_player_avatar"

-- The engine's peer of a character in a role: its own actor is this process's peer, a seated player's character is his,
-- a parked character (its player is away) has none.
local function play_as(role)
	ROLE_INSTALL[role](coop_mode)
	local a = ROLE_ANSWERS[role]
	coop.peer_of_avatar = function(id)
		if id == 0 then return a.self end
		for _, row in ipairs(a.rows) do
			if row.avatar_id == id and not row.is_self then return row.id end
		end
		return nil
	end
end

local function world(guest)
	SE, OBJ, RELEASED, LOG = {}, {}, {}, {}
	NEXT_ID = 1000
	make_actor(vec3(0, 0, 0))
	local w = {}
	w.guest = select(2, spawn(AVATAR, vec3(5, 0, 0), nil, { id = guest, kind = "stalker" }))
	w.pda = spawn("device_pda_1", nil, guest).id
	w.backpack = spawn("itm_backpack", nil, guest).id
	w.bread = spawn("bread", nil, guest).id
	spawn(AVATAR, vec3(6, 0, 0), nil, { id = 501, offline = true }) -- a parked character: its player is away
	w.parked_pack = spawn("itm_backpack", nil, 501).id
	w.npc = select(2, spawn("sim_default_stalker_0", vec3(7, 0, 0), nil, { id = 600, kind = "stalker" }))
	w.npc_pda = spawn("device_pda_2", nil, 600).id
	w.npc_bread = spawn("bread", nil, 600).id
	w.npc_kit = spawn("medkit", nil, 600).id
	w.npc2 = select(2, spawn("sim_default_stalker_1", vec3(8, 0, 0), nil, { id = 601, kind = "stalker" }))
	w.own_pda = spawn("device_pda_3", nil, 0).id
	return w
end

-- AlifeBalance's inventory balance: every online stalker but db.actor, every bag item over its caps released.
local function balance_scan()
	local doomed = {}
	for id, o in pairs(OBJ) do
		if IsStalker(o) and id ~= db.actor:id() then
			o:iterate_inventory(function(_, item) doomed[#doomed + 1] = item end)
		end
	end
	for _, item in ipairs(doomed) do xinventory.release_item(item) end
end

local function holder(id) return SE[id] and SE[id].parent_id end

-- the other player's character in each role: a seated one (cooph, coopc, srvm), one the world server keeps without a seat (srvw)
local GUEST = { cooph = 500, coopc = 500, srvm = 700, srvw = 700 }
for _, role in ipairs({ "cooph", "coopc", "srvw", "srvm" }) do
	play_as(role)
	local w = world(GUEST[role])
	local tag = role .. ": "
	balance_scan()
	check(SE[w.pda] and SE[w.backpack] and SE[w.bread], tag .. "the player's character keeps his PDA, backpack and food")
	check(SE[w.npc_pda] == nil and SE[w.npc_bread] == nil, tag .. "an NPC's bag is balanced as in single player")
	check(SE[w.own_pda] ~= nil, tag .. "this process's actor is left to the mod as in single player")
	if role == "cooph" then check(log_has("device_pda_1") ~= nil, tag .. "a kept item is named in the log") end

	check(xinventory.release_item_id(w.parked_pack) == false and SE[w.parked_pack] ~= nil,
		tag .. "a parked character's things are not released by id")
	check(xinventory.release_item_id(w.npc_kit) == true and SE[w.npc_kit] == nil, tag .. "an NPC's item is released by id")
	xobject.release(SE[w.parked_pack])
	xobject.release(SE[GUEST[role]])
	check(SE[w.parked_pack] ~= nil and SE[GUEST[role]] ~= nil,
		tag .. "a player's character and his things are not released as server objects")
	local npc_ammo = spawn("ammo_5.45x39_fmj", nil, 600).id
	xobject.release(SE[npc_ammo])
	check(SE[npc_ammo] == nil, tag .. "an NPC's item is released as a server object")

	local npc_item = spawn("ammo_9x18_fmj", nil, 600).id
	check(xinventory.transfer_item(w.npc, OBJ[npc_item], w.guest) == false and holder(npc_item) == 600,
		tag .. "nothing is handed to the player's character")
	check(xinventory.transfer_item(w.guest, OBJ[w.bread], w.npc) == false and holder(w.bread) == GUEST[role],
		tag .. "nothing is taken from the player's character")
	check(xinventory.transfer_item(w.npc, OBJ[npc_item], w.npc2) == true and holder(npc_item) == 601,
		tag .. "NPCs still barter with each other")

	check(xinventory.release_item(OBJ[w.own_pda]) == true and SE[w.own_pda] == nil,
		tag .. "this process's actor's item is released when the mod asks, as in single player")
end

-- Outside a session a co-op save still holds the other players' characters: they keep their things too.
MODE = "sp"
coop.is_active = function() return false end
coop.peer_of_avatar = function() return nil end
local w = world(500)
balance_scan()
check(SE[w.pda] and SE[w.backpack] and SE[w.bread], "outside a session: a player's character in the save keeps his things")
check(SE[w.npc_pda] == nil, "outside a session: an NPC's bag is balanced as in single player")

done("mods xlibs")
