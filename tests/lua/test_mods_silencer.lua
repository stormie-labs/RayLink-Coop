MODE = "client"
dofile("tests/lua/support/stubs_mods.lua")
make_actor()
local store = { version = 1, section = "wpn_sil_tgpv", condition = 0.37 }
function se_load_var() return store end
function se_save_var(id, section, key, value)
	check(id == 880 and key == "3dss_silencer_condition", "only the detached weapon's wear state is changed")
	store = value
end
utils_item = { get_attached_silencer = function() return "wpn_sil_tgpv" end }
local gamma = os.getenv("GAMMA_SCRIPTS")
local path = gamma and gamma .. "/z_3dss_silencer_condition.script"
local source = path and io.open(path, "r")
if source then
	dofile("tests/lua/support/script_sets.lua") -- load_build_libraries
	local text = source:read("*a")
	source:close()
	load_build_libraries(_G, path, text)
	local module = setmetatable({}, { __index = _G })
	z_3dss_silencer_condition = module
	setfenv(assert(loadstring(text, "@z_3dss_silencer_condition.script")), module)()
else
	z_3dss_silencer_condition = { get_attached_silencer_condition = function() return store.condition end }
end
start_all()
check(HOOKS.silencer_condition == "coop_mods_items.native_silencer_state", "the items adapter binds the silencer point")
local _, gun = spawn("wpn_svds", vec3(0, 0, 0), 0, { id = 880, kind = "weapon" })
check(coop_mods_items.native_silencer_state(gun, false) == 0.37, "native request captures worn silencer condition")
check(store.condition == 0.37, "pending or refused detach preserves attached wear state")
coop_mods_items.native_silencer_state(gun, true)
check(store == nil, "accepted detach clears old attached state")
z_3dss_silencer_condition = nil
check(coop_mods_items.native_silencer_state(gun, false) == 1, "Anomaly without 3DSS uses a full-condition addon")
done("SILENCER METADATA")
