-- Anomaly Coop Lua test: coop_option_class, whose an option is in a session (decider / player / player_choice), from the
-- general rules of configs\coop_settings.ltx and the mods' declarations configs\coop_content_<mod>.ltx (docs\COOP_API.md
-- 3.2). The class does not depend on the mode: the same answers in the co-op and on a server; the modes are in
-- test_option_choice.lua. Not shipped.
MODE = "host"
dofile("tests/lua/support/stubs.lua")
local decls = dofile("tests/lua/support/option_decls.lua")
print("== option class")

local function load_script(name)
	local path = "gamedata/scripts/" .. name .. ".script"
	local fh = assert(io.open(path, "r"))
	local src = fh:read("*a")
	fh:close()
	local m = setmetatable({}, { __index = _G })
	m.this = m
	_G[name] = m
	setfenv(assert(loadstring(src, "@" .. path)), m)()
	return m
end

local function read(path)
	local fh = assert(io.open(path, "rb"), path)
	local s = fh:read("*a")
	fh:close()
	return s
end

load_script("coop_util")
load_script("coop_option_values") -- the [options_player_default] values' scheme
local oc = load_script("coop_option_class")

-------------------------------------------------------------------------------
-- 1. A declaration of a test mod: patterns, precedence, refused lines
-------------------------------------------------------------------------------
local TEST_DECL = dofile("tests/lua/support/scratch.lua") .. "coop_content_test_mod.ltx"
do
	local fh = assert(io.open(TEST_DECL, "wb"))
	fh:write(table.concat({
		"[content]", "name = Test Mod",
		"[options_decider]", "tmod/*", "tmod/page/same", "tmod/bad = 1 ; a value is refused", "tmod/bad path",
		"[options_player]", "tmod/look/*", "tmod/page/same", "tmod/look/rule", "Mixed/Case/*",
		"[options_player_choice]", "tmod/mine/*", "tmod/look/rule/deeper*", "tmod/page/same",
	}, "\n"))
	fh:close()
end
local ini_file0 = ini_file
ini_file = function(name)
	if name == "coop_content_test_mod.ltx" then
		local real = our_file
		our_file = function(kind, n) if n == name then return TEST_DECL end return real(kind, n) end
		local ini = ini_file0(name)
		our_file = real
		return ini
	end
	return ini_file0(name)
end
oc._test.reset({ "coop_content_test_mod.ltx" })
local function cls(path) return (oc.class_of("m", path)) end
local function how(path) return select(2, oc.class_of("m", path)) end
check(cls("tmod/anything") == "decider" and how("tmod/anything") == "declared", "a prefix of [options_decider]")
check(cls("tmod/look/hud_scale") == "player", "the longer prefix wins: [options_player] tmod/look/*")
check(cls("tmod/look/rule") == "player" and how("tmod/look/rule") == "declared", "an exact path wins over the prefixes")
check(cls("tmod/mine/filter") == "player_choice", "a prefix of [options_player_choice]")
check(cls("tmod/page/same") == "decider", "the same exact path in three sections: the decider's (the safer class)")
check(cls("mixed/case/opt") == "player" and cls("MIXED/Case/Opt") == "player", "patterns and paths compare without case")
check(cls("tmod/bad") == "decider" and how("tmod/bad") == "declared", "a refused line adds nothing (the prefix answers)")
check(#oc._test.files() == 1 and oc._test.files()[1].name == "Test Mod" and oc._test.files()[1].n == 9,
	"the declaration is counted under its [content] name, refused lines are not")
local refused = 0
for _, line in ipairs(LOG) do
	if line:find("option declaration coop_content_test_mod.ltx", 1, true) and line:find("refused", 1, true) then refused = refused + 1 end
end
check(refused == 2, "the two refused lines are logged (" .. refused .. ")")
ini_file = ini_file0

-------------------------------------------------------------------------------
-- 2. The general rules: an option nobody declared
-------------------------------------------------------------------------------
oc._test.reset({})
check(cls("unknown_mod/general/loot_mult") == "decider" and how("unknown_mod/general/loot_mult") == "word",
	"not declared, a gameplay word: the decider's")
check(cls("unknown_mod/some_rule") == "decider" and how("unknown_mod/some_rule") == "default",
	"not declared, no word: the decider's by the default (the interface says \"not classified\")")
check(cls("unknown_mod/hud/show_icons") == "player" and how("unknown_mod/hud/show_icons") == "word",
	"not declared, only seen: the player's")
check(cls("unknown_mod/general/key_heal") == "player", "a key binding is the player's even with a gameplay word")
check(oc.class_of("options", "gameplay/general/max_tasks") == "decider" and oc.class_of("o", "video/basic/fov") == "player",
	"stock options: the lists of configs\\coop_settings.ltx")
check(select(2, oc.class_of("o", "gameplay/general/max_tasks")) == "declared", "a listed stock option counts as declared")
local general = read("gamedata/configs/coop_settings.ltx")
check(not general:find("%[mcm_host%]") and not general:find("%[mcm_player%]"),
	"the common configs\\coop_settings.ltx declares no mod: the MCM lists moved to the sets' declarations (MOD-2)")
for _, root in ipairs({ "SMR/", "drx_da/", "dotmarks/", "ssfx_module/", "auto_looter/", "sorting" }) do
	check(not general:find("\n" .. root, 1, true), "the common file names no " .. root)
end

-------------------------------------------------------------------------------
-- 3. The G.A.M.M.A. set: every shipped declaration reads without refusals, and the classes the reports asked for
-------------------------------------------------------------------------------
local names = decls.names()
check(#names >= 40, "the declarations of the sets are found (" .. #names .. ")")
LOG = {}
decls.use(oc)
check(cls("SMR/smr_mutants/anything") == "decider", "ZCP spawns: the decider's")
local lines_refused = 0
for _, line in ipairs(LOG) do if line:find("refused", 1, true) then lines_refused = lines_refused + 1 end end
check(lines_refused == 0, "no shipped declaration line is refused (" .. lines_refused .. ")")
local CASES = {
	-- B2031: a guest could not change DotMarks
	{ "dotmarks/dmarkmain/show_item_charge", "player" }, { "dotmarks/dmarksec/bind_sec_interact", "player" },
	{ "dotmarks/dmarkadv/write_to_save", "player" },
	-- the prefix of Sorting Plus was "sorting/*" while its options are "SortingPlus/*"
	{ "SortingPlus/hilitejunk", "player" }, { "SortingPlus/sortfavs", "player" },
	{ "SortingPlus/selljunk", "player_choice" }, { "SortingPlus/putallfavs", "player_choice" },
	{ "auto_looter/loot_ammo", "player_choice" }, { "auto_looter/delete_body", "decider" }, { "auto_looter/looter_key", "player" },
	{ "unusable_parts_handler/sell_parts", "player_choice" }, { "unusable_parts_handler/announce_handled_part", "player" },
	{ "idiots/options/autoWait", "player_choice" }, { "idiots/options/autoGuard", "player_choice" },
	{ "idiots/options/surgesKillCompanions", "decider" }, { "idiots/keybinds/point/move_key", "player" },
	{ "wpo/jamchance", "decider" }, { "wpo/profanity", "player" }, { "wpo/verbosity", "player" },
	{ "milpda/progressive/enabled", "decider" }, { "milpda/milpdagen/tracking_mode", "player" },
	{ "nerfs/nerfpresets/preset1_freq", "player" }, { "nerfs/nerfmain/enable_rrfr", "decider" },
	{ "stealth/memory", "decider" }, { "stealth/icon", "player" },
	{ "glowsticks/loot_chance", "decider" }, { "glowsticks/throw_force", "player" },
	{ "SMR/smr_amain/stalker_pop_factor", "decider" }, { "SMR/smr_loot/send_message", "player" },
	{ "drx_da/anomaly_amount_modifier", "decider" }, { "drx_da/debug_mode", "player" },
	{ "ssfx_module/ssfx_ao/ssfx_ao/quality", "player" }, { "pawsys/pawgen/enabled", "player" },
	{ "npe_module/gamma_tutorial_ammo/ammo", "player" }, { "npe/npe_settings/enabled", "player" },
	{ "fftd/gen/show_distdur", "player" }, { "fftd/cost/base", "decider" },
}
for _, c in ipairs(CASES) do
	local got, by = oc.class_of("m", c[1])
	check(got == c[2] and by == "declared", string.format("%s: %s (got %s by %s)", c[1], c[2], tostring(got), tostring(by)))
end
-- every declaration of a set names its mod (the engine logs it) and is no copy of another set's
for _, name in ipairs(names) do
	local text = read(assert(our_file("configs", name)))
	if text:find("[options_", 1, true) then
		check(text:find("\n%[content%]\nname = %S") ~= nil, name .. ": [content] name = <the mod>")
	end
end
check(oc._test.files()[1] ~= nil, "the declarations are counted")
oc.print_status()

print(string.format("%d passed, %d failed", PASSES, FAILS))
os.exit(FAILS == 0 and 0 or 1)
