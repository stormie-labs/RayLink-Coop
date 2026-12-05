-- Compare a teammate's revive on the patient with a normal dose on the same limb.
MODE = "client"
dofile("tests/lua/support/stubs_mods.lua")
dofile("tests/lua/support/script_sets.lua")

local actor = make_actor()
local saved = {}
utils_obj = { save_var = function(owner, key, value)
	assert(owner == actor)
	saved[key] = value
end }
zzz_player_injuries_mcm = { get_config = function() return false end }
dialogs, DIK_keys = {}, {}
level.remove_pp_effector = function() end

local bhs = load_script("zzz_player_injuries", build_script("gamma", "zzz_player_injuries"))
local binder = load_script("bind_stalker_ext", stock_script("bind_stalker_ext"))
MODS_FILES = { "coop_mods_core", "coop_mods_pdata", "coop_mods_voiced_actor_refined" }
start_all(ROLE_INSTALL.coopc)
AddScriptCallback("actor_on_item_use")
bhs.on_game_start()
local uses = 0
RegisterScriptCallback("actor_on_item_use", function() uses = uses + 1 end)
local section = "stimpack_scientic"
local _, stimpack = spawn(section, vec3(0, 0, 0), actor:id())

for _, role in ipairs({ "coopc", "srvc", "cooph" }) do
	ROLE_INSTALL[role](coop_mode)
	bhs.health.leftarm, bhs.timedhp.leftarm = 1, 0
	binder.actor_on_item_use(nil, stimpack)
	local hp, timed, normal_uses = bhs.health.leftarm, bhs.timedhp.leftarm, uses
	check(hp == 5 and timed == 3, role .. " normal scientific stimpack leaves 2 permanent HP")

	bhs.health.head, bhs.health.torso = 0, 0
	bhs.timedhp.head, bhs.timedhp.torso = 0, 0
	bhs.health.leftarm, bhs.timedhp.leftarm = 1, 0
	if role ~= "cooph" then
		coop_mods_pdata.report_now() -- the owner's last report describes the wound
		SENT = {}
	end
	SendScriptCallback("coop_actor_revived", 1, section)
	check(bhs.health.leftarm == hp and bhs.timedhp.leftarm == timed,
		role .. " revive matches normal treatment, got " .. bhs.health.leftarm .. "/" .. bhs.timedhp.leftarm)
	check(saved["health.leftarm"] == hp and saved["timedhp.leftarm"] == timed,
		role .. " the patient's saved limb includes the permanent heal")
	check(bhs.health.head == 7 and bhs.health.torso == 10, role .. " the vital floor precedes the dose")
	if role ~= "cooph" then
		coop_mods_pdata.report_now()
		local packet = sent("mods.pd")
		local parts = packet and coop_mods_core.deser(packet.d).coop_bhs_parts
		check(parts and parts.h.leftarm == hp and parts.t.leftarm == timed,
			role .. " the owner reports the treated limb")
	end
	check(uses == normal_uses, role .. " the patient did not consume another item")

	bhs.health.head, bhs.health.torso = 0, 0
	SendScriptCallback("coop_actor_revived", 1, nil)
	check(saved["health.head"] == 1 and saved["health.torso"] == 1, role .. " unaided revive saves the vital floor")
end

coop.is_active = function() return false end
bhs.health.leftarm, bhs.timedhp.leftarm = 1, 0
binder.actor_on_item_use(nil, stimpack)
check(bhs.health.leftarm == 5 and bhs.timedhp.leftarm == 3, "single player keeps GAMMA's normal dose")
SendScriptCallback("coop_actor_revived", 1, section)
check(bhs.health.leftarm == 5 and bhs.timedhp.leftarm == 3, "the multiplayer revive handler is inactive in single player")
done("BHS SCIENTIFIC STIMPACK")
