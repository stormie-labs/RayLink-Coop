local modes = dofile("tests/lua/support/modes.lua")
local mode = modes.names()[1]
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
modes.install(load_script("coop_mode"), mode, {
	actor_is_player = function() return mode ~= "srv_world" end,
})
load_script("coop_main").on_game_start()
local C = load_script("coop_mods_core")
C.on_game_start()
local P = load_script("coop_mods_pdata")
P.on_game_start()

local function log_count(lines, needle)
	local n = 0
	for _, line in ipairs(lines) do
		if line:find(needle, 1, true) then n = n + 1 end
	end
	return n
end

local function entry_count(label, key)
	local n = 0
	for _, point in ipairs(C.unattached) do
		if point.label == label and point.key == key then n = n + 1 end
	end
	return n
end

-- A status line ends with the label of its point ("(label/key)", or "(label)" for a changed mod): several adapters may
-- probe one script, each point under its own label.
local function point_line_count(lines, marker, label, key)
	local full, short = "(" .. label .. "/" .. key .. ")", "(" .. label .. ")"
	local n = 0
	for _, line in ipairs(lines) do
		if line:find(marker, 1, true) and (line:find(full, 1, true) or line:find(short, 1, true)) then n = n + 1 end
	end
	return n
end

local function points_with(marker)
	local n = 0
	for _, point in ipairs(C.unattached) do
		if point.message and point.message:find(marker, 1, true) then n = n + 1 end
	end
	return n
end

local function status(label, key, marker, startup)
	check(entry_count(label, key) == 1, label .. "/" .. key .. " has one attachment entry")
	-- A point that is only inactive in this build has no log line of its own: the start sums such points up in one line.
	local expected_logs = (not startup and marker:find(" optional in this build", 1, true)) and 0 or 1
	check(log_count(LOG, startup or marker) == expected_logs, label .. "/" .. key .. " logs the expected attachment outcome")
	local play_log = LOG
	LOG = {}
	C.print_status()
	-- This point has one line, and every point of the same mod has exactly one line too (no point is listed twice).
	check(point_line_count(LOG, marker, label, key) == 1 and log_count(LOG, marker) == points_with(marker),
		label .. "/" .. key .. " is visible in coop_status once")
	LOG = play_log
end

local function noop() end
check(P.register_module("fixture_addon") == 0, "absent addon discovers no save keys")
status("pdata.fixture_addon.save_state", "save_state", "mod fixture_addon optional in this build")
check(P.register_module("fixture_stock", true) == 0, "absent explicit stock module discovers no save keys")
status("pdata.fixture_stock.save_state", "save_state", "! mod fixture_stock changed: script absent for save_state")
fixture_export_missing = {}
check(P.register_module("fixture_export_missing") == 0, "missing export discovers no save keys")
status("pdata.fixture_export_missing.save_state", "save_state", "! mod fixture_export_missing changed: no function for save_state")
fixture_export_missing.save_state = function(m) m.probed_value = true end
check(P.register_module("fixture_export_missing") == 1 and P.owns("probed_value")
	and entry_count("pdata.fixture_export_missing.save_state", "save_state") == 0, "callable export registers keys and clears the miss")
fixture_save_error = { save_state = function(m) m.partial = true; error("fixture exception", 0) end }
check(P.register_module("fixture_save_error") == 0 and not P.owns("partial"), "failed call leaves partial discovery untouched")
status("pdata.fixture_save_error.save_state", "save_state", "! mod fixture_save_error changed: fixture exception for save_state",
	"fixture_save_error.save_state probe failed")
check(log_count(LOG, "! mod fixture_save_error changed") == 0, "protected failure logs only through install")
fixture_save_error.save_state = function(m) m.recovered = true end
check(P.register_module("fixture_save_error") == 1 and P.owns("recovered")
	and entry_count("pdata.fixture_save_error.save_state", "save_state") == 0, "successful retry clears the protected failure")

bind_stalker, surge_manager = {}, {}
local actor = load_script("coop_mods_pdata_actor")
actor.on_game_start()
-- Each player's Lucifer is the build's adapter of G.A.M.M.A. Artefacts Reinvention (the build's set).
local artefacts = load_script("coop_mods_gamma_artefacts_reinvention")
artefacts.on_game_start()
status("pdata_actor.binder.load_state", "load_state", "! mod bind_stalker changed: script table unavailable for load_state,")
status("pdata_actor.binder.load", "load", "! mod bind_stalker changed: script table unavailable for load,")
status("pdata_actor.drug_protection", "hit_power", "! mod surge_manager changed: script table unavailable for hit_power")
status("pdata_actor.pba", "<script>", "mod perk_based_artefacts optional in this build")
bind_stalker.actor_binder = { load_state = noop, load = noop }
surge_manager.CSurgeManager = { hit_power = noop }
C.upvalue(actor.on_game_start, "install_stock")()
check(entry_count("pdata_actor.binder.load_state", "load_state") == 0 and bind_stalker.actor_binder.load_state ~= noop
	and entry_count("pdata_actor.binder.load", "load") == 0 and bind_stalker.actor_binder.load ~= noop,
	"binder methods attach when the class resolves")
check(entry_count("pdata_actor.drug_protection", "hit_power") == 0 and surge_manager.CSurgeManager.hit_power ~= noop,
	"surge hit_power attaches when the class resolves")
local lucifer = C.upvalue(artefacts.on_game_start, "install_lucifer")
perk_based_artefacts = { give_info = noop, disable_info = noop }
lucifer()
status("pdata_actor.pba.has_alife_info", "has_alife_info", "! mod perk_based_artefacts changed: no function has_alife_info")
status("pdata_actor.pba.fire_loop", "af_fire_loop", "! mod perk_based_artefacts changed: script table unavailable for af_fire_loop")
perk_based_artefacts.has_alife_info = function() return "export" end
perk_based_artefacts.artefact_on_equip_functions = { af_fire_loop = noop }
lucifer()
check(entry_count("pdata_actor.pba.has_alife_info", "has_alife_info") == 0
	and perk_based_artefacts.has_alife_info("other") == "export", "Lucifer fallback attaches and clears the named miss")
check(entry_count("pdata_actor.pba.fire_loop", "af_fire_loop") == 0
	and perk_based_artefacts.artefact_on_equip_functions.af_fire_loop ~= noop, "Lucifer fire loop attaches when the table is present")

-- The mods of the personal G.A.M.M.A. keys, one adapter each, in the file-name order axr_main starts them.
local gamma = {}
for _, name in ipairs({ "coop_mods_3dss", "coop_mods_campfires_on_map", "coop_mods_dao", "coop_mods_gamma_economy",
	"coop_mods_laser_settings", "coop_mods_trade_computer" }) do
	if our_file("scripts", name .. ".script") then gamma[#gamma + 1] = load_script(name) end
end
local function start_gamma()
	for _, adapter in ipairs(gamma) do adapter.on_game_start() end
end
start_gamma()
for _, script in ipairs({ "z_3dss_gamma_camo_system", "z_3dss_hide_bones", "z_3dss_reticle_profiles",
	"tb_rf_receiver_packages", "drx_da_main", "zzz_bas_laser_control", "campfires_on_map_mcm", "bind_trading_computer" }) do
	status("pdata_gamma." .. script, "<script>", "mod " .. script .. " optional in this build")
end

zzz_bas_laser_control, campfires_on_map_mcm = {}, {}
start_gamma()
status("pdata_gamma.saved_lasers", "saved_lasers", "! mod zzz_bas_laser_control changed: private table unavailable")
status("pdata_gamma.campfires.save_state", "save_state", "! mod campfires_on_map_mcm changed: no function save_state")
check(P.owns("saved_lasers_id") and P.owns("saved_lasers") and P.owns("visited_campfires"), "the original save keys remain registered")
if mode ~= "srv_world" then
	P.apply_loaded({})
	check(entry_count("pdata_gamma.saved_lasers", "saved_lasers") == 1, "restore without a holder reuses the laser attachment entry")
	local saved_lasers = {}
	local original_saved_lasers = saved_lasers
	zzz_bas_laser_control.peek = function() return saved_lasers end
	P.apply_loaded({})
	check(entry_count("pdata_gamma.saved_lasers", "saved_lasers") == 0
		and zzz_bas_laser_control.peek() ~= original_saved_lasers, "laser restore clears the miss and replaces the private table")
	zzz_bas_laser_control.peek = nil
	P.apply_loaded({})
	check(entry_count("pdata_gamma.saved_lasers", "saved_lasers") == 1
		and log_count(LOG, "private binding unavailable for saved_lasers") == 1, "a later missing holder is logged")
end
campfires_on_map_mcm.save_state = function(m) m.visited_campfires = { 123 } end
coop_mods_campfires_on_map._test.campfires(campfires_on_map_mcm)
check(entry_count("pdata_gamma.campfires.save_state", "save_state") == 0, "callable campfire export clears the miss")

if mode ~= "srv_world" then
	dotmarks_main = { is_invbox_found = noop, is_invbox_searched = noop, is_concealed_stash_marker = noop }
end
local pda = { load_script("coop_mods_dotmarks"), load_script("coop_mods_milspec_pda") }
local function start_pda()
	for _, adapter in ipairs(pda) do adapter.on_game_start() end
end
start_pda()
if mode == "srv_world" then
	status("pda.dotmarks.main", "<script>", "mod dotmarks_main optional in this build")
	status("pda.dotmarks.hud", "<script>", "mod ui_hud_dotmarks optional in this build")
	dotmarks_main = { is_invbox_found = noop, is_invbox_searched = noop, is_concealed_stash_marker = noop }
else
	status("pda.dotmarks.hud", "<script>", "! mod ui_hud_dotmarks changed: script absent")
	check(dotmarks_main.is_invbox_found == noop, "Dotmarks method stays untouched without its sibling")
end
status("pda.item_milpda", "<script>", "mod item_milpda optional in this build")
status("pda.ish_kill_tracker", "<script>", "mod ish_kill_tracker optional in this build")
ui_hud_dotmarks = { validate_object_tables = noop }
ish_kill_tracker = { save_state = noop, invalid_body_record = noop }
if mode == "srv_world" then item_milpda = {} end
start_pda()
check(entry_count("pda.dotmarks.main", "<script>") == 0 and entry_count("pda.dotmarks.hud", "<script>") == 0
	and dotmarks_main.is_invbox_found ~= noop and ui_hud_dotmarks.validate_object_tables ~= noop,
	"Dotmarks clears both points and wraps its methods once both scripts resolve")
check(entry_count("pda.ish_kill_tracker", "<script>") == 0
	and ish_kill_tracker.save_state ~= noop and ish_kill_tracker.invalid_body_record ~= noop,
	"Military PDA attaches the present tracker")
if mode == "srv_world" then
	status("pda.item_milpda.save_state", "save_state", "! mod item_milpda changed: no function save_state")
	status("pda.item_milpda.check_for_pda_progress", "check_for_pda_progress", "! mod item_milpda changed: no function check_for_pda_progress")
	status("pda.item_milpda.actor_on_first_update", "actor_on_first_update", "! mod item_milpda changed: no function actor_on_first_update")
else
	check(entry_count("pda.item_milpda", "<script>") == 1
		and log_count(LOG, "! mod item_milpda changed") == 0, "absent Military PDA side stays neutral")
end

done("pdata attachment " .. mode)
