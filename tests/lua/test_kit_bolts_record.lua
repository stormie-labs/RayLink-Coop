-- Anomaly Coop test: a character made before his world (coop_menu_char host_make_character) and his bolts record
-- (coop_economy_mdata record_kit_bolts) when a step refuses, and a kit of several bolts.
--   The money first. The ledger (coop.money_set) takes his money before anything else is done: a refusal there leaves no
--   item made and no record written, the engine releases the character and asks again, and the next make is whole.
--   No record, no character. A record that cannot be written refuses the make: the kit's bolts have no other carrier (a
--   bolt cannot be saved), and a record that tells no bolts lets his machine make the host's own counts of the save.
--   Several bolts. The first bolt of the kit takes the slot, as the stock's first bolt takes the empty slot; every other bolt
--   is a count; every other section is made into his server object in the kit's order. His machine makes the slot's bolt
--   first, then the counts, under the leased ids of his decider.
-- Co-op: the host makes the character and decides for him. Server: the world server makes the character, the map server of
-- his level hands him his ids. The kit is the build's (new_game_loadouts.ltx of the run's variant). Not shipped.
-- Run: tools\test_lua.cmd kit_bolts_record
dofile("tests/lua/support/menu_stubs.lua") -- ini_over: an LTX file as the engine's CInifile reads it
dofile("tests/lua/support/harness_economy.lua")

local LOADOUTS = "items\\settings\\new_game_loadouts.ltx"
local BUILD = variant_input_dir() -- a build's scripts, its configs beside them; nil: a plain install
local KIT_FILE = (BUILD and (BUILD .. "\\..\\") or REF) .. "configs\\items\\settings\\new_game_loadouts.ltx"
do
	local fh = io.open(KIT_FILE, "r")
	assert(fh, "the loadouts of the variant are missing: " .. KIT_FILE)
	fh:close()
end
local BOLTS = { bolt = true, bolt_bullet = true } -- the sections of the stock bolt class (itms_manager.save_state)
local HOST_BOLTS = { bolt = 40 } -- the host's own counts on top level of the save (his slot's bolt besides)
local PEER, PROXY = 1, 501 -- anna and her character (bolts_session)
local NEW_VAR, HOOK_VAR = "coop_new_char", "coop_new_char_hook" -- coop_menu_char's marks of a new character
local REFUSAL = "the ledger is busy"
local MONEY = 500 -- the creator's money of the several-bolt loadouts
local WINDOW = 3000 -- live, and his decider still counts him joining: no leased id

-- The process that decides the world runs the real coop_menu_char over the build's loadouts. What it creates is listed in
-- H.CREATED with its owner (a server object: his character is offline there). H.CREATOR is the record's creator (the exact
-- path). His character carries the engine's new mark.
local function decider(H)
	H.ini_file = function(name)
		assert(name == LOADOUTS, name)
		return ini_over(KIT_FILE)
	end
	H.ini_sys = {
		section_exist = function(_, s) return s ~= "cash" end,
		r_string_ex = function() return nil end,
		r_float_ex = function() return nil end,
	}
	H.coop_game_settings = {
		world_faction = function() return "stalker" end,
		creator = function() return H.CREATOR end,
	}
	H.coop_menu = { tr = function(id) return id end }
	H.CREATED = {}
	H.alife_create_item = function(sec, owner)
		H.CREATED[#H.CREATED + 1] = { sec = sec, owner = owner }
		return { id = 9000 + #H.CREATED }
	end
	H.se_save_var(PROXY, nil, NEW_VAR, true)
	return load_script(H, "coop_menu_char")
end

-- his entry in the world's m_data (coop_peer_mdata[<character id>]), nil when none was written
local function record_of(H)
	local root = H.MDATA.coop_peer_mdata
	return root and root[PROXY]
end

local function keys_of(H) return (record_of(H) or {}).keys or {} end

local function bolts_created(H)
	local n = 0
	for _, c in ipairs(H.CREATED) do
		if BOLTS[c.sec] then n = n + 1 end
	end
	return n
end

-- the sections H made, in their order, and whether every one went into his server object
local function made(H)
	local t, his = {}, true
	for _, c in ipairs(H.CREATED) do
		t[#t + 1] = c.sec
		his = his and c.owner == H.SE[PROXY]
	end
	return t, his
end

local function same_list(a, b)
	if #a ~= #b then return false end
	for i = 1, #a do
		if a[i] ~= b[i] then return false end
	end
	return true
end

local function same_counts(a, b)
	if type(a) ~= "table" then return false end
	for k, v in pairs(a) do
		if b[k] ~= v then return false end
	end
	for k, v in pairs(b) do
		if a[k] ~= v then return false end
	end
	return true
end

local function counts_text(t)
	if type(t) ~= "table" then return tostring(t) end
	local out = {}
	for k, v in pairs(t) do out[#out + 1] = k .. "=" .. tostring(v) end
	table.sort(out)
	return "{" .. table.concat(out, ",") .. "}"
end

-- the free kit of the world's faction without its bolt, in the kit's order
local function kit_items(mc)
	local out = {}
	for _, s in ipairs(mc.read_kit("stalker", 1).free) do
		if not BOLTS[s] then out[#out + 1] = s end
	end
	return out
end

-- a loadout of the creator: the kit's first item, the first bolt, the kit's other items, then `tail`
local function around(items, first, tail)
	local t = { items[1], first }
	for i = 2, #items do t[#t + 1] = items[i] end
	for _, s in ipairs(tail) do t[#t + 1] = s end
	return t
end

local function creator(loadout) return { loadout = loadout, money = MONEY, map = "", bare = false, used = false } end

-- His machine loads the save the decider wrote right after the make: the decider's records, the host's own bolts on top
-- level, and the stock's first update while he loads.
local function load_his_world(H, A)
	A.LIVE = false
	A.MDATA = { se_object = {}, bolts = H.coop_economy_core.copy(HOST_BOLTS), bolt_slot = "bolt",
		coop_peer_mdata = H.coop_economy_core.copy(H.MDATA.coop_peer_mdata) }
	A.alife_storage_manager.on_before_load_state()
	stock_bolts_first_update(A)
	A.LIVE = true
end

local MODES = {
	{ tag = "co-op", server = false, decider = "the host makes his character" },
	{ tag = "server", server = true, decider = "the world server makes his character" },
}
local KITS = { { kit = true, what = "a kit" }, { kit = false, what = "a bare character" } }

for _, mode in ipairs(MODES) do
	local tag = mode.tag

	section(tag .. ": " .. mode.decider .. "; a refused money_set leaves nothing made and no record written")
	do
		local H = bolts_session(mode.server)
		check(H.coop_mode.decides_world() == true and H.coop_mode.leads_here() == (not mode.server),
			tag .. ": the process that makes the character decides the world" ..
			(mode.server and " and has no player's map" or " and has his map"))
		local mc = decider(H)
		for _, k in ipairs(KITS) do
			local what = tag .. ": " .. k.what
			H.MONEY_REFUSE, H.CREATED, H.MDATA.coop_peer_mdata = REFUSAL, {}, nil
			H.se_save_var(PROXY, nil, NEW_VAR, true)
			local logged = log_count(H, "money of player #1 not set: " .. REFUSAL)
			local ok, why = mc.host_make_character(PEER, PROXY, "stalker", "", k.kit)
			check(ok == false and why == "busy", what .. ": the ledger refuses, the make is refused (" .. tostring(why) .. ")")
			check(#H.CREATED == 0, what .. ": nothing is made into his character (" .. #H.CREATED .. " made)")
			check(record_of(H) == nil, what .. ": no bolts record is written under his id (" ..
				(record_of(H) and ("one, slot " .. tostring(keys_of(H).bolt_slot)) or "none") .. ")")
			check(H.se_load_var(PROXY, nil, NEW_VAR) == true and H.se_load_var(PROXY, nil, HOOK_VAR) == nil,
				what .. ": his character stays new, for the engine to release")
			check(log_count(H, "money of player #1 not set: " .. REFUSAL) == logged + 1, what .. ": a log line names the refusal")
		end
		H.MONEY_REFUSE, H.CREATED = nil, {}
		local ok = mc.host_make_character(PEER, PROXY, "stalker", "", true)
		local keys = keys_of(H)
		check(ok == true and #H.CREATED > 0 and bolts_created(H) == 0 and BOLTS[keys.bolt_slot] and type(keys.bolts) == "table",
			tag .. ": asked again with the ledger answering, the make is whole: his kit, and its bolt in his record")
	end

	section(tag .. ": a make that succeeds sets his money before it writes his record or makes an item")
	do
		local H = bolts_session(mode.server)
		local mc = decider(H)
		local set, seen = H.coop.money_set, {}
		H.coop.money_set = function(peer, n)
			seen[#seen + 1] = { record = record_of(H) ~= nil, made = #H.CREATED }
			return set(peer, n)
		end
		for _, k in ipairs(KITS) do
			local what = tag .. ": " .. k.what
			H.CREATED, H.MDATA.coop_peer_mdata, seen = {}, nil, {}
			check(mc.host_make_character(PEER, PROXY, "stalker", "", k.kit) == true, what .. ": the character is made")
			local at = seen[1] or {}
			check(#seen == 1 and at.record == false and at.made == 0,
				what .. ": the ledger is set once, before his record is written and before any item is made (" .. #seen ..
				" set(s), record " .. tostring(at.record) .. ", " .. tostring(at.made) .. " made)")
			check(record_of(H) ~= nil and (#H.CREATED > 0) == k.kit, what .. ": then his record, then his kit")
		end
	end

	section(tag .. ": a bolts record that cannot be written refuses the make; his character stays new")
	do
		local H = bolts_session(mode.server)
		local mc = decider(H)
		local state = H.alife_storage_manager.get_state
		H.alife_storage_manager.get_state = function() return nil end -- the world's m_data is not there
		for _, k in ipairs(KITS) do
			local what = tag .. ": " .. k.what
			H.CREATED = {}
			H.se_save_var(PROXY, nil, NEW_VAR, true)
			local line = "the bolts record of character " .. PROXY .. " cannot be written"
			local logged = log_count(H, line)
			local ok, why = mc.host_make_character(PEER, PROXY, "stalker", "", k.kit)
			check(ok == false and why == "busy", what .. ": the make is refused (" .. tostring(ok) .. ", " .. tostring(why) .. ")")
			check(#H.CREATED == 0,
				what .. ": nothing is made into his offline character (" .. #H.CREATED .. " made, " .. bolts_created(H) .. " bolt(s))")
			check(H.se_load_var(PROXY, nil, NEW_VAR) == true and H.se_load_var(PROXY, nil, HOOK_VAR) == nil,
				what .. ": his character stays new, for the engine to release")
			check(log_count(H, line) == logged + 1, what .. ": a log line says his record cannot be written")
		end
		H.alife_storage_manager.get_state = state
		H.CREATED = {}
		check(mc.host_make_character(PEER, PROXY, "stalker", "", true) == true and bolts_created(H) == 0
			and BOLTS[keys_of(H).bolt_slot],
			tag .. ": with the world's m_data there again, the next make is whole")
	end

	section(tag .. ": a loadout of several bolts: the first takes the slot, every other bolt is a count")
	do
		local H = bolts_session(mode.server)
		local mc = decider(H)
		local items = kit_items(mc)
		check(#items >= 2, tag .. ": the build's kit has items to put around the bolts (" .. #items .. ")")
		local CASES = {
			{ what = "the slot's section among the counts", list = around(items, "bolt", { "bolt_bullet", "bolt", "bolt_bullet" }),
				slot = "bolt", counts = { bolt = 1, bolt_bullet = 2 } },
			{ what = "the other section first", list = around(items, "bolt_bullet", { "bolt", "bolt" }),
				slot = "bolt_bullet", counts = { bolt = 2 } },
		}
		for _, c in ipairs(CASES) do
			local what = tag .. ": " .. c.what
			H.CREATOR, H.CREATED, H.MDATA.coop_peer_mdata = creator(c.list), {}, nil
			local ok, money, given = mc.host_make_character(PEER, PROXY, "stalker", "", true, true)
			check(ok == true and money == MONEY, what .. ": the creator's character is made, with his money")
			local keys = keys_of(H)
			check(keys.bolt_slot == c.slot,
				what .. ": the first bolt of his loadout takes the slot (" .. tostring(keys.bolt_slot) .. ")")
			check(same_counts(keys.bolts, c.counts),
				what .. ": every other bolt is a count (" .. counts_text(keys.bolts) .. ", wanted " .. counts_text(c.counts) .. ")")
			local list, his = made(H)
			check(same_list(list, items) and his and given == #items,
				what .. ": every other section is made into his server object, in the order of his loadout (" .. #list .. " of " ..
				#items .. ")")
			local bolts = #c.list - #items
			check(log_count(H, ", " .. bolts .. " bolt%(s%) in his record") == 1, what .. ": the make tells his " .. bolts .. " bolts")
		end
	end

	section(tag .. ": his machine makes the slot's bolt first, then the counts, under leased ids")
	do
		local H, A = bolts_session(mode.server)
		local mc = decider(H)
		H.CREATOR = creator(around(kit_items(mc), "bolt_bullet", { "bolt", "bolt" }))
		check(mc.host_make_character(PEER, PROXY, "stalker", "", true, true) == true, tag .. ": his character is made before his world")
		local D = lease_engines(A)
		local leased, order = A.alife_create_item, {}
		A.alife_create_item = function(sec, to)
			if A.LIVE and to == A.db.actor and BOLTS[sec] then order[#order + 1] = sec end
			return leased(sec, to)
		end
		load_his_world(H, A)
		check(A.NOT_LIVE == 0, tag .. ": the stock's first update while he loads makes nothing (" .. A.NOT_LIVE .. " creates)")
		run_frames(A, WINDOW)
		D.join_end()
		run_frames(A, 3000)
		check(order[1] == "bolt_bullet" and #order == 3,
			tag .. ": the slot's bolt is made first, as the stock's first bolt takes the empty slot (" .. table.concat(order, ",") .. ")")
		check(A.LEASED.bolt_bullet == 1 and A.LEASED.bolt == 2 and count_sum(A.LEASED) == 3 and count_sum(A.PLAIN) == 0,
			tag .. ": every bolt of his loadout arrives under a leased id, none of the host's (" .. counts_text(A.LEASED) .. ")")
		check(log_count(A, "own bolts made again after the join: 3") == 1, tag .. ": the make is told once")
	end
end

print(string.format("kit_bolts_record: %d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then os.exit(1) end
