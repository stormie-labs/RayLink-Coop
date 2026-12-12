-- The adapter of 125- New Safe Zones - Tweaki_Breeki (coop_mods_tb_safe_zones): the co-op cover check (coop_env_cover)
-- reads the mod's safe zone boxes as module names, tbSZ_<set> and tb_ug_maps. A release of the mod that keeps them in file
-- locals (level_safe_zones by level name, tb_ug_maps) would leave every TB safe house without cover in a session: the
-- adapter puts them under the module names, and says so when it finds neither shape. Run: tools\test_lua.cmd tb_safe_zones
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

load_script("coop_mods_core")

local ADAPTER = "coop_mods_tb_safe_zones"
local LABEL = "tb_safe_zones.level_safe_zones"
local SETS = { l09_deadcity = "DC", k00_marsh = "GS", y04_pole = "ME", jupiter = "JU", zaton = "ZA",
	l05_bar = "RO", l11_pripyat = "PR", pripyat = "OU", l10_radar = "RA", l04_darkvalley = "DV" }

local function load_mod(name, src)
	local this = setmetatable({}, { __index = _G })
	rawset(_G, name, this)
	local f = assert(loadstring(src, "@" .. name .. ".script"))
	setfenv(f, this)
	f()
	return this
end

local function unattached(label)
	for _, e in ipairs(coop_mods_core.unattached) do
		if e.label == label then return e end
	end
end

local A = load_script(ADAPTER)
check(type(A._test.expose_zones) == "function", "the adapter has its zone step")

print("== the release with public tables: nothing to do")
local old = load_mod("tb_coordinate_based_safe_zones", [[
tbSZ_DC = { { 1, 2, 3, 4, 5, 6 } }
tb_ug_maps = { labx8 = true }
function actor_on_update() end
]])
local dc = old.tbSZ_DC
check(A._test.expose_zones(old, "tb_coordinate_based_safe_zones") == true, "public tables: the step succeeds")
check(old.tbSZ_DC == dc and old.tb_ug_maps.labx8 == true, "public tables: left as they are")
check(unattached(LABEL) == nil, "public tables: nothing is reported")

print("== the release with file locals: the module names come from them")
local new = load_mod("tb_coordinate_based_safe_zones", [[
local level_safe_zones = {
	["l09_deadcity"] = { { -178, 7, -221, -169, 10, -229 } },
	["zaton"] = { { 1, 2, 3, 4, 5, 6 }, { 7, 8, 9, 10, 11, 12 } },
}
local tb_ug_maps = { ["labx8"] = true }
function update_safe_bounds() return level_safe_zones[level.name()] end
function actor_on_update() return tb_ug_maps end
]])
check(new.tbSZ_DC == nil, "file locals: the module names are not there before the step")
check(A._test.expose_zones(new, "tb_coordinate_based_safe_zones") == true, "file locals: the step succeeds")
check(new.tbSZ_DC ~= nil and new.tbSZ_DC[1][1] == -178, "file locals: Dead City's boxes under tbSZ_DC")
check(new.tbSZ_ZA ~= nil and #new.tbSZ_ZA == 2, "file locals: Zaton's boxes under tbSZ_ZA")
check(new.tbSZ_GS == nil, "file locals: a level the mod has no zones for stays without boxes")
check(new.tb_ug_maps ~= nil and new.tb_ug_maps.labx8 == true, "file locals: the underground list under tb_ug_maps")
check(unattached(LABEL) == nil, "file locals: nothing is reported")

print("== neither shape: the adapter says so")
local changed = load_mod("tb_coordinate_based_safe_zones", [[
function actor_on_update() end
]])
check(A._test.expose_zones(changed, "tb_coordinate_based_safe_zones") == false, "changed mod: the step fails")
local e = unattached(LABEL)
check(e ~= nil and type(e.message) == "string" and e.message:find("tb_safe_zones.level_safe_zones", 1, true) ~= nil,
	"changed mod: a not-attached line for coop_status and the log (" .. tostring(e and e.message) .. ")")

print("== the real script of the build")
do
	local path = build_script("gamma", "TB_Coordinate_Based_Safe_Zones")
	local fh = assert(io.open(path, "rb"))
	local src = fh:read("*a")
	fh:close()
	ini_file = function() return {} end
	utils_data = { collect_section = function() return {} end }
	local real = load_mod("tb_coordinate_based_safe_zones", src)
	check(A._test.expose_zones(real, "tb_coordinate_based_safe_zones") == true, "real script: the step succeeds")
	for level_name, set in pairs(SETS) do
		local boxes = real["tbSZ_" .. set]
		check(type(boxes) == "table" and type(boxes[1]) == "table" and #boxes[1] == 6,
			"real script: " .. level_name .. " has its boxes under tbSZ_" .. set)
	end
	check(type(real.tb_ug_maps) == "table" and real.tb_ug_maps.labx8 == true, "real script: the underground list")
end

done("mods_tb_safe_zones")
