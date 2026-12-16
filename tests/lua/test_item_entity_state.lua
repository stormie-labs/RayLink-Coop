-- Run the enabled G.A.M.M.A. ItemProcessor without starting the game.
MODE = "host"
dofile("tests/lua/support/stubs.lua")

local gamma = assert(os.getenv("GAMMA_SCRIPTS"), "set GAMMA_SCRIPTS to the read-only game-dev script directory")
local file = assert(io.open(gamma .. "/itms_manager.script", "rb"))
local src = file:read("*a")
file:close()
local first = assert(src:find("local c_instance", 1, true))
local last = assert(src:find("\n-- DEBUG", first, true))

local entities, objects, seen, pending_spawns = {}, {}, {}, {}
local next_id = 4000
local function create(_, section, _, _, _, parent, ammo)
	next_id = next_id + 1
	local owner = entities[parent]
	local online = owner ~= nil and owner.online and not owner.elsewhere
	local entity = { online = online, condition = 1, uses = 3 }
	entities[next_id] = entity
	-- Process_spawn serializes the item before Create_Item queues its roll.
	if online then pending_spawns[next_id] = { cond = entity.condition, uses = entity.uses } end
	-- alife():create returns CSE_Abstract. The typed alife():object lookup exposes online.
	return { id = next_id, section = section, parent_id = parent, ammo = ammo }
end
local owner = { {}, 2, 3, 500 }
local PE = setmetatable({
	ini_sys = { section_exist = function() return true end, r_u32 = function() return 10 end },
	IsItem = function(kind, section)
		return (kind == "multiuse" and section == "kit") or (kind == "ammo" and section == "ammo")
	end,
	utils_item = { is_degradable = function(_, section) return section == "part" end },
	alife = function()
		return { create = create, create_ammo = create, object = function(_, id) return entities[id] end }
	end,
	alife_record = function() end,
	alife_object = function(id) return entities[id] end,
	level_object_by_id = function(id) return objects[id] end,
	string_find = string.find,
	clamp = function(v, low, high) return math.max(low, math.min(high, v)) end, -- stock _g.clamp
	-- a release that also writes the condition into the server entity, through its state packet when the exe does not
	-- bind cse_abstract.condition: the packet of the record this harness keeps
	utils_stpk = {
		get_object_data = function(se) local e = entities[se.id] return e and { condition = e.condition } end,
		set_object_data = function(data, se) entities[se.id].condition = data.condition end,
	},
}, { __index = _G })
PE.class = function(name)
	local c = {}
	c.__index = c
	setmetatable(c, { __call = function(cls)
		local obj = setmetatable({}, cls)
		obj:__init()
		return obj
	end })
	PE[name] = c
end
setfenv(assert(loadstring(src:sub(first, last), "@itms_manager.script")), PE)()
itms_manager = PE
alife = PE.alife
level = { object_by_id = PE.level_object_by_id }
local frame = { frame = 1 }
device = function() return frame end
local accept = true
coop.items = { set_initial = function(id, state)
	assert(entities[id], "the creation must precede staging")
	if not accept then return false, "not written here" end
	seen[id] = { uses = state.uses, condition = state.condition, ammo = state.ammo } -- a caller may reuse its table
	if state.condition ~= nil then entities[id].condition = state.condition end
	if state.uses ~= nil then entities[id].uses = state.uses end
	return true
end }

-- the tick service: the test runs a tick by hand, a tick that returns true leaves it
local ticks = {}
coop_route = { every = function(ms, fn) ticks[fn] = ms return true end }
local function run_ticks()
	for fn in pairs(ticks) do
		if fn() == true then ticks[fn] = nil end
	end
end
local function ticking() return next(ticks) ~= nil end
local IES = load_script_file("coop_item_entity_state")
IES.on_game_start()
local T = IES._test
local processor = PE.get_item_processor()

local kit = PE.create_item("kit", owner)
PE.process_item("kit", kit.id, { uses = 1 })
check(seen[kit.id] and seen[kit.id].uses == 1 and processor.Uses[kit.id] == nil,
	"the post-create uses are staged synchronously and the stock queue is consumed")

local defined = PE.create_item("kit__2", owner, { uses = 3 })
check(seen[defined.id] and seen[defined.id].uses == 2, "stock's section suffix wins over the supplied uses")

local part = PE.create_item("part", owner, { cond_r = { 40, 40 } })
check(seen[part.id] and seen[part.id].condition == 0.4 and processor.Cond[part.id] == nil,
	"the stock condition roll uses the engine's condition field")

local box = PE.create_item("ammo", owner)
PE.process_item("ammo", box.id, { ammo = 0 })
check(seen[box.id] and seen[box.id].ammo == 0 and processor.Ammo[box.id] == nil,
	"zero rounds survive the mapping")
local stack = PE.create_item("ammo", owner, { ammo = 13 })
check(#stack == 2 and stack[1].ammo == 10 and stack[2].ammo == 3,
	"stock creates ammo boxes with their amounts already on the entities")

local later = PE.create_item("kit", owner)
frame.frame = frame.frame + 1
PE.process_item("kit", later.id, { uses = 2 })
check(seen[later.id] == nil and processor.Uses[later.id] == 2,
	"a later update to an existing item is not its initial spawn state")

local online = PE.create_item("kit", owner)
objects[online.id] = {
	set_remaining_uses = function(self, n) self.uses = n end,
	get_remaining_uses = function(self) return self.uses end,
}
PE.process_item("kit", online.id, { uses = 2 })
processor:update()
check(seen[online.id] == nil and objects[online.id].uses == 2, "an online item uses the stock setter")

accept = false
local foreign = PE.create_item("kit", owner)
PE.process_item("kit", foreign.id, { uses = 1 })
check(seen[foreign.id] == nil and processor.Uses[foreign.id] == 1, "an engine refusal leaves the stock order pending")

local function next_frame()
	frame.frame = frame.frame + 1
	for id, spawn in pairs(pending_spawns) do
		objects[id] = {
			cond = spawn.cond,
			uses = spawn.uses,
			set_condition = function(self, value) self.cond = value end,
			condition = function(self) return self.cond end,
			set_remaining_uses = function(self, value) self.uses = value end,
			get_remaining_uses = function(self) return self.uses end,
		}
		pending_spawns[id] = nil
	end
end

local modes = dofile("tests/lua/support/modes.lua")
local facade = load_script_file("coop_mode")
accept = true
modes.each(facade, function(name)
	coop.is_active = function() return name ~= "none" end
	if facade.leads_here() then
		-- Both local deciders see the corpse's child marked online before its game object exists.
		local corpse = { {}, 2, 3, 700 }
		entities[corpse[4]] = { online = true }
		local pda = PE.create_item("part", corpse, { cond_r = { 40, 40 } })
		local supplies = PE.create_item("kit__2", corpse)
		check(not objects[pda.id] and not objects[supplies.id], name .. ": corpse loot has only queued spawns this frame")
		check(seen[pda.id] == nil and processor.Cond[pda.id] == 0.4,
			name .. ": the corpse PDA condition stays queued for ItemProcessor")
		check(seen[supplies.id] == nil and processor.Uses[supplies.id] == 2,
			name .. ": the corpse supplies' uses stay queued for ItemProcessor")
		PE.process_item("kit", supplies.id, { uses = 1 })
		check(seen[supplies.id] == nil and processor.Uses[supplies.id] == 1,
			name .. ": a same-frame uses override stays queued too")
		next_frame()
		check(objects[pda.id]:condition() == 1 and objects[supplies.id]:get_remaining_uses() == 3,
			name .. ": queued spawn packets still carry the default values")
		processor:update()
		check(objects[pda.id]:condition() == 0.4 and processor.Cond[pda.id] == nil,
			name .. ": ItemProcessor applies the roll to the online corpse PDA")
		check(objects[supplies.id]:get_remaining_uses() == 1 and processor.Uses[supplies.id] == nil,
			name .. ": ItemProcessor applies the remaining uses to the online corpse supplies")
	end

	local parent = { {}, 2, 3, 701 }
	local elsewhere = name == "srv_world"
	entities[parent[4]] = { online = elsewhere, elsewhere = elsewhere }
	local offline = PE.create_item("part", parent, { cond_r = { 40, 40 } })
	local offline_kit = PE.create_item("kit", parent)
	PE.process_item("kit", offline_kit.id, { uses = 1 })
	if name == "none" then
		check(seen[offline.id] == nil and processor.Cond[offline.id] == 0.4 and
			seen[offline_kit.id] == nil and processor.Uses[offline_kit.id] == 1,
			"outside a co-op session, stock keeps its queue")
	else
		check(not pending_spawns[offline.id] and entities[offline.id].condition == 0.4 and processor.Cond[offline.id] == nil,
			name .. ": an offline item's condition is staged on the entity")
		check(not pending_spawns[offline_kit.id] and entities[offline_kit.id].uses == 1 and processor.Uses[offline_kit.id] == nil,
			name .. ": an offline item's uses are staged on the entity")
	end
end)

-- A condition entry ItemProcessor keeps for an item with no game object here: the item's spawn made none here, so
-- ItemProcessor would keep it for good. It waits a while, is handed to the engine's setter like a birth (into the entity),
-- leaves with its item and with the session, and the waiting list has a limit that counts what it pushes out.
local function stuck_item(roll)
	entities[900] = { online = true }
	local item = PE.create_item("part", { {}, 2, 3, 900 }, { cond_r = { roll, roll } })
	pending_spawns[item.id] = nil -- its spawn makes no game object here
	return item.id
end
local function object_with(cond)
	return {
		cond = cond,
		set_condition = function(self, value) self.cond = value end,
		condition = function(self) return self.cond end,
	}
end
local function log_count(text)
	local n = 0
	for _, line in ipairs(LOG) do
		if line:find(text, 1, true) then n = n + 1 end
	end
	return n
end

modes.each(facade, function(name)
	local live = name ~= "none"
	coop.is_active = function() return live end
	accept = true
	run_ticks() -- the entries of the births above are done: the watch lets them go

	-- waits, then goes to the engine's setter
	local stale = stuck_item(40)
	if src:find("set_server_condition", 1, true) then
		check(entities[stale].condition == 0.4, name .. ": the release stores the roll on the server entity at once")
	else
		check(entities[stale].condition == 1, name .. ": the release keeps the roll for the game object only")
	end
	check(processor.Cond[stale] == 0.4 and T.waiting() == (live and 1 or 0) and ticking() == live,
		name .. (live and ": the entry is watched and the sweep ticks" or ": outside a session nothing is watched"))
	NOW = NOW + T.WAIT_MS - 1
	run_ticks()
	check(processor.Cond[stale] == 0.4 and seen[stale] == nil, name .. ": a young entry is left to ItemProcessor")
	NOW = NOW + 2
	run_ticks()
	if not live then
		check(processor.Cond[stale] == 0.4, "outside a co-op session, stock keeps its queue")
		processor.Cond[stale], processor.Remove[stale] = nil, nil
		return
	end
	check(processor.Cond[stale] == nil and processor.Remove[stale] == nil and seen[stale] and seen[stale].condition == 0.4,
		name .. ": a stale entry goes to the engine's setter and leaves ItemProcessor")
	check(T.stats.stale == 1 and T.waiting() == 0 and ticking(), name .. ": counted, and the sweep stays to reset the count")
	check(log_count("waited") == 1, name .. ": the first stale entry is written to the log")

	-- the item goes away
	local gone = stuck_item(40)
	entities[gone] = nil
	run_ticks()
	check(processor.Cond[gone] == nil and seen[gone] == nil and T.stats.left == 1 and T.waiting() == 0,
		name .. ": an entry leaves with its item, nothing is set")

	-- the game object comes: ItemProcessor applies it, the watch lets go
	local late = stuck_item(60)
	next_frame()
	objects[late] = object_with(1)
	run_ticks()
	check(T.waiting() == 0 and processor.Cond[late] == 0.6 and seen[late] == nil, name .. ": a game object here ends the watch")
	processor:update()
	check(objects[late]:condition() == 0.6 and processor.Cond[late] == nil, name .. ": ItemProcessor sets it on the object")

	-- a process that does not write the item (a co-op client's mirror): the setter refuses, the entry stays for the game
	-- object as in stock, and nothing is counted
	accept = false
	local foreign = stuck_item(40)
	NOW = NOW + T.WAIT_MS + 1
	run_ticks()
	check(processor.Cond[foreign] == 0.4 and T.waiting() == 1 and T.stats.stale == 1 and T.stats.lost == 0,
		name .. ": a refused entry stays in ItemProcessor, uncounted")
	check(log_count("stays for its game object here: not written here") == 1, name .. ": the first refusal is written")
	NOW = NOW + 4000
	seen[foreign] = nil
	run_ticks()
	check(seen[foreign] == nil and processor.Cond[foreign] == 0.4, name .. ": a refused entry is not offered again")
	objects[foreign] = object_with(1)
	run_ticks()
	check(T.waiting() == 0, name .. ": the game object that comes after 15 s ends the watch")
	processor:update()
	check(objects[foreign]:condition() == 0.4 and processor.Cond[foreign] == nil,
		name .. ": ItemProcessor sets the kept condition on it")

	-- the limit drops a refused entry as lost, with a line
	local refused = stuck_item(40)
	NOW = NOW + T.WAIT_MS + 1
	run_ticks()
	accept = true
	local ids = {}
	for i = 1, T.WAIT_MAX do ids[i] = stuck_item(40) end
	check(processor.Cond[refused] == nil and seen[refused] == nil and T.stats.lost == 1 and T.stats.over == 0
		and T.waiting() == T.WAIT_MAX, name .. ": the limit drops the oldest, a refused entry, as lost")
	check(log_count("could not be set: not written here") == 1, name .. ": the loss is written")

	-- before the limit hands an entry over, the oldest that are settled leave uncounted
	processor.Cond[ids[1]] = nil -- done
	ids[#ids + 1] = stuck_item(40)
	check(T.waiting() == T.WAIT_MAX and T.stats.over == 0 and seen[ids[1]] == nil,
		name .. ": an entry already done leaves the full list uncounted")
	objects[ids[2]] = object_with(1) -- its game object is here
	ids[#ids + 1] = stuck_item(40)
	check(T.waiting() == T.WAIT_MAX and T.stats.over == 0 and seen[ids[2]] == nil and processor.Cond[ids[2]] == 0.4,
		name .. ": an entry whose game object is here leaves the list for ItemProcessor")
	ids[#ids + 1] = stuck_item(40) -- the oldest: its entity is online, no game object
	check(T.waiting() == T.WAIT_MAX and T.stats.over == 1 and processor.Cond[ids[3]] == nil
		and seen[ids[3]] and seen[ids[3]].condition == 0.4, name .. ": a waiting entry is handed over early, counted")
	ids[#ids + 1] = stuck_item(40)
	ids[#ids + 1] = stuck_item(40)
	check(T.stats.over == 3 and T.stats.lost == 1 and processor.Cond[ids[#ids]] == 0.4 and seen[ids[#ids]] == nil,
		name .. ": the newest entry stays, each early hand-over counted once")
	check(log_count("here (over the limit") == 1, name .. ": only the first early hand-over is written")

	-- the session ends: every watched entry leaves ItemProcessor in one reset
	live = false
	run_ticks()
	local left = 0
	for i = 4, #ids do
		if processor.Cond[ids[i]] ~= nil then left = left + 1 end
	end
	check(left == 0 and T.waiting() == 0 and not ticking(), name .. ": the end of the session takes every watched entry")
	check(T.stats.stale == 0 and T.stats.over == 0 and T.stats.lost == 0,
		name .. ": the counters start again with the next session")
	processor.Cond[ids[2]] = nil
	for i = 1, #LOG do LOG[i] = nil end
end)

-- a session that ends with nothing waiting still resets its counters
coop.is_active = function() return true end
NOW = NOW + 1
stuck_item(40)
NOW = NOW + T.WAIT_MS
run_ticks()
check(T.waiting() == 0 and T.stats.stale == 1 and ticking(), "a handed-over entry leaves a count to reset")
coop.is_active = function() return false end
run_ticks()
check(T.stats.stale == 0 and not ticking(), "the end of the session resets the count and the sweep leaves")

-- a client whose load continues this world drops what it watched in the same reset
coop.is_active = function() return true end
local kept = stuck_item(40)
T.on_world_leaving()
check(processor.Cond[kept] == nil and T.waiting() == 0, "a world left takes the watched entries")

-- the stock reward effect rolls its own entity: a copy with the primary's id is that entity, even as another instance
do
	local rolled = {}
	local saved = { alife_process_item = alife_process_item, IsItem = IsItem, ini_sys = ini_sys }
	alife_process_item = function(_, id) rolled[#rolled + 1] = id end
	IsItem = function(kind, section) return kind == "multiuse" and section == "kit" end
	ini_sys = { r_float_ex = function() return 1 end }
	local primary = { id = 7001 }
	IES.roll_group("kit", { { id = 7001 }, { id = 7002 }, primary, { id = 7003 } }, primary, nil, "kit")
	check(#rolled == 2 and rolled[1] == 7002 and rolled[2] == 7003,
		"a copy sharing the primary's id gets no second roll, the others still do")
	alife_process_item, IsItem, ini_sys = saved.alife_process_item, saved.IsItem, saved.ini_sys
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
