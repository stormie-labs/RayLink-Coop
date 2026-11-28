-- Anomaly Coop test: the bolt of a new character's kit travels in his bolts record and nowhere else (coop_menu_char
-- host_make_character -> coop_economy_mdata record_kit_bolts, on the process that decides the world). A bolt cannot be saved
-- (CSE_ALifeItemBolt::can_save is false): one created into his character while it is offline there stays in that process's
-- registry only, and no join save, map server world or roster carries it. His machine makes the bolt from the record under
-- the leased ids of the process that decides for him (apply_surrogate, bolts_make), as for a returning player, and never
-- makes the host's own counts that the save carries on top level, whenever the stock's first update runs.
--   Co-op   the host makes the character and decides for him.
--   Server  the world server makes the character; the map server of his level decides for him and hands him his ids.
-- The kit is the build's: new_game_loadouts.ltx of the run's variant (the stock data, or the build's own configs). Not shipped.
-- Run: tools\test_lua.cmd new_character_bolt_record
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
local PROXY = 501 -- his character (bolts_session)
local WINDOW = 3000 -- live, and his decider still counts him joining: no leased id

-- The process that decides the world runs the real coop_menu_char over the build's loadouts. What it creates is listed in
-- H.CREATED with its owner (a server object: his character is offline there, it was made before his world).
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
	H.FACTION = "stalker"
	H.coop_game_settings = { world_faction = function() return H.FACTION end }
	H.coop_menu = { tr = function(id) return id end }
	H.CREATED = {}
	H.alife_create_item = function(sec, owner)
		H.CREATED[#H.CREATED + 1] = { sec = sec, owner = owner }
		return { id = 9000 + #H.CREATED }
	end
	return load_script(H, "coop_menu_char")
end

local function created_bolts(H)
	local n = 0
	for _, c in ipairs(H.CREATED) do
		if BOLTS[c.sec] then n = n + 1 end
	end
	return n
end

local function record_of(H)
	local root = H.MDATA.coop_peer_mdata
	return root and root[PROXY]
end

-- His machine loads the save the decider wrote right after the make: the decider's records, and the host's own bolts on top
-- level. `first_update` "loading": the stock's first update runs while he loads; nil: it has not run yet.
local function load_his_world(H, A, first_update)
	A.LIVE = false
	A.MDATA = { se_object = {}, bolts = H.coop_economy_core.copy(HOST_BOLTS), bolt_slot = "bolt",
		coop_peer_mdata = H.coop_economy_core.copy(H.MDATA.coop_peer_mdata) }
	A.alife_storage_manager.on_before_load_state()
	if first_update == "loading" then stock_bolts_first_update(A) end
	A.LIVE = true
end

local MODES = {
	{ tag = "co-op", server = false, decider = "the host makes his character and decides for him" },
	{ tag = "server", server = true,
		decider = "the world server makes his character, the map server of his level hands him his ids" },
}

for _, mode in ipairs(MODES) do
	local tag = mode.tag

	section(tag .. ": " .. mode.decider .. " (the kit of every faction of this build)")
	do
		local H = bolts_session(mode.server)
		check(H.coop_mode.decides_world() == true and H.coop_mode.leads_here() == (not mode.server),
			tag .. ": the process that makes the character decides the world" ..
			(mode.server and " and has no player's map" or " and has his map"))
		local mc = decider(H)
		for _, f in ipairs(mc.FACTIONS) do
			local kit = mc.read_kit(f, 1)
			check(kit ~= nil, tag .. ": the build has a kit of " .. f)
			local free, first, rest = 0, nil, {}
			for _, s in ipairs(kit and kit.free or {}) do
				if not BOLTS[s] then
					free = free + 1
				elseif first == nil then
					first = s
				else
					rest[s] = (rest[s] or 0) + 1
				end
			end
			check(first ~= nil, tag .. ": the free kit of " .. f .. " has a bolt, as the stock new game gives one")
			H.FACTION, H.CREATED = f, {}
			H.MDATA.coop_peer_mdata = { [PROXY] = { name = "coop_player_avatar" .. PROXY, keys = { sleep = 7, bolts = { bolt = 3 } } } }
			local ok, _, given = mc.host_make_character(1, PROXY, f, "", true)
			check(ok == true, tag .. ": the character of " .. f .. " is made before the world")
			check(created_bolts(H) == 0,
				tag .. ": " .. f .. ": no bolt is made into his offline character (" .. created_bolts(H) .. " made)")
			check(#H.CREATED == free and given == free and (H.CREATED[1] and H.CREATED[1].owner == H.SE[PROXY]),
				tag .. ": " .. f .. ": every other item of the kit is made into his server object (" .. #H.CREATED .. " of " .. free .. ")")
			local e = record_of(H)
			local keys = e and e.keys or {}
			local told = type(keys.bolts) == "table"
			local same = told
			for s, c in pairs(rest) do same = same and keys.bolts[s] == c end
			for s, c in pairs(told and keys.bolts or {}) do same = same and rest[s] == c end
			check(keys.bolt_slot == first and same,
				tag .. ": " .. f .. ": his record carries the kit's bolt in the slot, as the stock's first bolt takes it, the rest as counts")
			check(keys.sleep == nil, tag .. ": " .. f .. ": his record starts new: what an earlier character under his id told is not his")
		end
		check(log_count(H, "bolt%(s%) in his record") == #mc.FACTIONS, tag .. ": the make tells the bolts it put in his record")
	end

	section(tag .. ": his machine, the stock's first update while he loads")
	do
		local H, A = bolts_session(mode.server)
		local mc = decider(H)
		check(mc.host_make_character(1, PROXY, "stalker", "", true) == true, tag .. ": his character is made before his world")
		local D = lease_engines(A)
		load_his_world(H, A, "loading")
		check(A.NOT_LIVE == 0, tag .. ": the stock's first update while he loads makes nothing (" .. A.NOT_LIVE .. " creates)")
		run_frames(A, WINDOW)
		check(bolts_arrived(A, "bolt") == 0 and D.dropped == 0, tag .. ": no bolt before his first leased id")
		D.join_end()
		run_frames(A, 3000)
		check(bolts_arrived(A, "bolt") == 1 and A.LEASED.bolt == 1 and count_sum(A.PLAIN) == 0,
			tag .. ": his kit's one bolt arrives under a leased id once his decider hands them (" .. bolts_arrived(A, "bolt") .. ")")
		check(log_count(A, "own bolts made again after the join: 1") == 1, tag .. ": the make is told once")
		run_frames(A, 30000, function() D.top_up(BOLT_LEASE) end)
		check(count_sum(A.LEASED) == 1 and count_sum(A.PLAIN) == 0, tag .. ": nothing more later, none of the host's bolts")
		check(log_count(H, "own bolts") == 0, tag .. ": the decider of the world makes nothing of his")
	end

	section(tag .. ": his machine, the stock's first update after his first lease")
	do
		local H, A = bolts_session(mode.server)
		local mc = decider(H)
		mc.host_make_character(1, PROXY, "stalker", "", true)
		local D = lease_engines(A)
		load_his_world(H, A)
		run_frames(A, WINDOW)
		D.join_end()
		stock_bolts_first_update(A) -- the latest it can run: his creates are taken now
		run_frames(A, 3000)
		check(bolts_arrived(A, "bolt") == 1 and count_sum(A.LEASED) == 1 and count_sum(A.PLAIN) == 0,
			tag .. ": one bolt, his kit's; never the host's " .. HOST_BOLTS.bolt .. " and the host's slot bolt (" ..
			count_sum(A.LEASED) + count_sum(A.PLAIN) .. " made)")
	end

	section(tag .. ": a second save reaches him before he is live")
	do
		local H, A = bolts_session(mode.server)
		local mc = decider(H)
		mc.host_make_character(1, PROXY, "stalker", "", true)
		local D = lease_engines(A)
		load_his_world(H, A, "loading")
		run_frames(A, 1000)
		D.new_world() -- another save of the world goes to him first: it carries his record too
		load_his_world(H, A, "loading")
		run_frames(A, WINDOW)
		D.join_end()
		run_frames(A, 3000)
		check(bolts_arrived(A, "bolt") == 1 and count_sum(A.PLAIN) == 0 and D.dropped == 0,
			tag .. ": his kit's bolt arrives once, from the save he plays (" .. bolts_arrived(A, "bolt") .. ")")
	end

	section(tag .. ": a bare character (a retired key) gets no bolt, and none of the host's")
	do
		local H, A = bolts_session(mode.server)
		local mc = decider(H)
		check(mc.host_make_character(1, PROXY, "stalker", "", false) == true and #H.CREATED == 0,
			tag .. ": nothing of a kit is made")
		local keys = (record_of(H) or {}).keys or {}
		check(type(keys.bolts) == "table" and next(keys.bolts) == nil and keys.bolt_slot == nil,
			tag .. ": his record says he has no bolt (told, so the host's counts are not his)")
		local D = lease_engines(A)
		load_his_world(H, A)
		run_frames(A, WINDOW)
		D.join_end()
		stock_bolts_first_update(A)
		run_frames(A, 3000)
		check(count_sum(A.LEASED) == 0 and count_sum(A.PLAIN) == 0 and A.NOT_LIVE == 0,
			tag .. ": his machine makes no bolt at all (" .. count_sum(A.LEASED) + count_sum(A.PLAIN) .. " made)")
	end
end

print(string.format("%d passed, %d failed", CHECKS - FAILS, FAILS))
if FAILS > 0 then os.exit(1) end
