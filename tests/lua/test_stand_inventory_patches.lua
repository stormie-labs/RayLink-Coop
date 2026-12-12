-- Exercise the stand's real script with fake engine exports and a deterministic frame clock.
local function run(fixture, fail)
	local time, frame, visible, updates = 0, 0, false, nil
	local wall_us, toggle_next_frame = 0, false
	local items, lines = { [1] = "bread" }, {}
	local id, toggles = 1, 0
	local actor = { id = function() return 71 end }
	local custom = fail == "lua_menu" or fail == "lua_loot"
	local inventory = (custom or fail == "closed_lua") and {} or nil
	local lookups, released = 0, {}
	if fail == "cascade" then items[2] = "water" end
	if fail == "level_bolt" or fail == "foreign_bolt" then items[1] = "bolt" end
	function actor:iterate_inventory(callback, context)
		assert(context == self, "iterate_inventory requires the callback context")
		for key, section in pairs(items) do
			assert(callback(context, { id = function() return key end, section = function() return section end }) == false)
		end
	end
	local env = setmetatable({
		command_line = function() return "-zz_inventory_patches " .. fixture end,
		db = { actor = actor },
		ActorMenu = {
			get_actor_menu = function() return { IsShown = function() return not custom and visible end } end,
			get_menu_mode = function() return visible and 1 or 0 end,
		},
		device = function() return { frame = frame, time_continual = function() return time end } end,
		system_ini = function() return { section_exist = function() return fail ~= "section" end } end,
		alife = function() return { object = function(_, key)
			lookups = lookups + 1
			if not items[key] or items[key] == "bolt" or fail == "missing" or
				(fail == "late_object" and lookups < 4) then return nil end
			return { id = key, parent_id = fail == "foreign" and 72 or 71 }
		end } end,
		alife_release = function(object)
			local key = object.id
			assert(not released[key] and object.parent_id == actor:id(), "invalid release")
			released[key] = true
			if fail == "cascade" then items = {} end
			if fail == "release" then return false end
			if fail ~= "clear_timeout" then items[key] = nil end
			return true
		end,
		profile_timer = function()
			local started, elapsed = nil, 0
			return {
				start = function() assert(not started); started = wall_us end,
				stop = function() elapsed = elapsed + wall_us - assert(started); started = nil end,
				time = function() assert(not started); return elapsed end,
			}
		end,
		alife_create_item = function(section)
			if fail == "spawn" then return end
			id = id + 1
			items[id] = section
		end,
		level = {
			object_by_id = function(key)
				assert(items[key] == "bolt")
				return {
					section = function() return items[key] end,
					parent = function() return fail == "foreign_bolt" and { id = function() return 72 end } or actor end,
					destroy_object = function()
						assert(fail == "level_bolt")
						items[key] = nil
					end,
				}
			end,
			press_action = function()
				if inventory then
					inventory.GUI = {
						mode = fail == "lua_loot" and "loot" or "inventory",
						IsShown = function() return fail ~= "closed_lua" and visible end,
					}
				end
				toggles = toggles + 1
				wall_us = wall_us + 125000
				if fail == "late" then toggle_next_frame = true
				elseif fail ~= "menu" then visible = not visible end
			end,
			release_action = function() end,
		},
		bind_to_dik = function() return 23 end,
		dik_to_bind = function() return 7 end,
		key_bindings = { kINVENTORY = 7 },
		printf = function(fmt, ...) lines[#lines + 1] = string.format(fmt, ...) end,
		get_console = function() return { execute = function() end } end,
		RegisterScriptCallback = function(_, fn) updates = fn end,
		UnregisterScriptCallback = function() updates = nil end,
	}, { __index = _G })
	env._G = env
	env.ui_inventory = inventory
	local script = assert(loadfile("tools/stand/coop_zz_inventory_patches.script"))
	setfenv(script, env)()
	env.on_game_start()
	for _ = 1, 2500 do
		if not updates then break end
		frame = frame + ((fail == "gaps" and frame % 3 == 0) and 2 or 1)
		time = time + 20
		wall_us = wall_us + 20000
		if toggle_next_frame then visible, toggle_next_frame = not visible, false end
		updates()
	end
	return table.concat(lines, "\n"), toggles, visible
end

local function contains(log, text)
	assert(log:find(text, 1, true), text .. " missing in:\n" .. log)
end

for _, expected in ipairs({{"empty", 0, 0}, {"same", 300, 1}, {"mixed", 300, 4}}) do
	local fixture, count, sections = unpack(expected)
	local log, toggles, visible = run(fixture)
	assert(toggles == 4 and not visible)
	for _, action in ipairs({"first_open", "first_close", "repeat_open", "repeat_close"}) do
		contains(log, "transition=" .. action .. " input_ms=125.000 detection_ms=125.000")
	end
	contains(log, "window=first_open")
	contains(log, "window=repeat_close")
	contains(log, string.format("done fixture=%s items=%d sections=%d", fixture, count, sections))
end

for failure, reason in pairs({
	section = "missing section", spawn = "population timeout", menu = "inventory did not respond",
	release = "inventory item could not be released", clear_timeout = "inventory failed to clear",
	missing = "section=bread", foreign = "section=bread", foreign_bolt = "section=bolt",
	lua_loot = "unexpected actor menu mode",
}) do
	local log = run("mixed", failure)
	contains(log, "error=")
	contains(log, reason)
	assert(not log:find("done fixture=", 1, true))
end
for _, scenario in ipairs({"cascade", "late_object", "level_bolt", "lua_menu", "closed_lua"}) do
	contains(run("empty", scenario), "done fixture=empty items=0 sections=0")
end
local deferred = run("empty", "late")
contains(deferred, "transition=first_open input_ms=125.000 detection_ms=145.000")
local sparse = run("empty", "gaps")
contains(sparse, "coverage=partial")
contains(sparse, "done fixture=empty items=0 sections=0")
print("19 passed, 0 failed")
