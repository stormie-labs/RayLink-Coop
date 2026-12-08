dofile("tests/lua/support/harness_npc.lua")

local function machine_for(client)
	reset_world()
	local M = machine("host", 0, { [0] = 0 })
	local E = M.env
	local role = { mirror = false, decides_world = not client, leads_here = false }
	local masks = {
		stalker_terrain = "255,255,255,000",
		squad_terrain = "255,255,255,255",
	}
	local location_types = {
		["255,255,255,000"] = "255,255,255,000",
		["255,255,255,255"] = "255,255,255,255",
	}
	E.coop = {}
	E.coop_mode = {
		is_player_mirror = function() return role.mirror end,
		decides_world = function() return role.decides_world end,
		leads_here = function() return role.leads_here end,
		actor_is_player = function() return not client end,
	}
	E.coop_npc_players = {
		active = function() return true end,
		report = function(tag, what, err)
			M.log[#M.log + 1] = string.format("! [%s] %s: %s", tag, what, tostring(err))
		end,
		log = function() end,
		error_count = function() return 0 end,
		host_on = function() return false end,
		live_player_mirror = function() return client end,
	}
	E.coop_util = {
		add_status = function() end,
		module = function(name)
			if name == "sim_squad_scripted" then return E.sim_squad_scripted end
		end,
	}
	E.sim_squad_scripted = { location_types = location_types }
	local ini_reads = 0
	E.ini_file = function(path)
		check(path == "misc\\smart_terrain_masks.ltx", "client fix reads the terrain masks config")
		ini_reads = ini_reads + 1
		return {
			section_for_each = function(_, callback)
				for _, section in ipairs({ "stalker_terrain", "squad_terrain" }) do callback(section) end
			end,
			r_line_ex = function(_, section) return nil, masks[section], nil end,
		}
	end
	E.time_global = function() return NOW end
	local callbacks = {}
	E.RegisterScriptCallback = function(name, callback) callbacks[name] = callback end

	return M, E, location_types, callbacks, ini_reads, function()
		role.mirror = true
		role.decides_world = false
	end, function() return ini_reads end
end

local function run(client)
	local M, E, location_types, callbacks, _, become_client, ini_read_count = machine_for(client)
	local compat = load_script(M, "coop_npc_compat")
	compat.on_game_start()

	if client then
		check(location_types.stalker_terrain == nil, "client waits while the mode layer is still initializing")
		become_client()
		callbacks.actor_on_update()
		check(location_types.stalker_terrain == "255,255,255,000", "client location types use section-name keys")
		check(location_types.squad_terrain == "255,255,255,255", "client location types restore squad terrain mask")
		check(location_types["255,255,255,000"] == nil, "client location types discard malformed mask-string keys")
		NOW = NOW + 300
		callbacks.actor_on_update()
		check(ini_read_count() == 1, "client location types are repaired only once")
	else
		callbacks.actor_on_update()
		check(location_types.stalker_terrain == nil, "host location types remain untouched")
		check(location_types["255,255,255,000"] ~= nil, "host location types keep their existing values")
		check(ini_read_count() == 0, "host does not read client-only terrain masks")
	end

	for _, line in ipairs(M.log) do check(not line:find("! ", 1, true), "startup reports no compat error: " .. line) end
end

PASSES, FAILS = 0, 0
run(true)
run(false)
print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
