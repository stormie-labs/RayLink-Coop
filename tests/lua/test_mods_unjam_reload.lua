-- G.A.M.M.A. Unjam Reload on the same key (arti_jamming) and Momopate's Barrel Condition Effects Display
-- (zzzz_arti_jamming_repairs): their adapters own the WPO path. Optional item storage must stay idle without its binder.
-- axr_main loads every script, then runs each one's on_game_start in file-name order (table.sort of the names).
-- The test starts the adapters
-- and coop_mods_item_state the same way, so a rename or a move that changes their order fails here. The order of every
-- step: at game start the jam rider and its binds and the part swap, all the Unjam Reload adapter's
-- (coop_mods_gamma_unjam_reload sorts before coop_mods_item_state), then the parts service of item_state with the strip
-- and the maintenance menu (coop_mods_momopate_barrel_condition sorts after item_state); at the first update each reader of
-- the parts binds from its own mod's adapter, in the file-name order of the adapters: the Autolooter's filters, the unjam,
-- the favourite parts menu and action, item_parts disassembly (the parts service's own), NimbleTrade.has_bad_part, the
-- workshop's scheme and repair. Each reader wraps another mod's function. Every role installs the same steps (the role
-- decides at call time).
-- Roles: cooph, coopc (Co-op), srvw, srvm, srvc (Server), as tests\lua\support\stubs.lua ROLE_ANSWERS states them.
MODE = "host"
dofile("tests/lua/support/stubs_mods.lua")

local ROLES = { "cooph", "coopc", "srvw", "srvm", "srvc" }
local UNJAM, STATE, BARREL = "coop_mods_gamma_unjam_reload", "coop_mods_item_state", "coop_mods_momopate_barrel_condition"
-- the adapters of the other mods whose readers of the parts bind at the first update
local AUTOLOOTER, IPF, WORKSHOP = "coop_mods_autolooter", "coop_mods_indirect_parts_favoriter", "coop_mods_serious_workshop"
local NIMBLE = "coop_mods_nimble_upgrades"
local MAGS = "coop_mods_mags"
local OURS = { MAGS, "coop_main", "coop_mode", "coop_mods_core", UNJAM, STATE, BARREL, "coop_economy_mdata", AUTOLOOTER, IPF,
	WORKSHOP, NIMBLE }

local function noop() end
-- fresh stand-ins of the mods every role: a wrapper of the previous role must not stay in a slot
local function mods()
	arti_jamming = { try_replace_part = noop, is_barrel = function(s) return s == "barrel" end, reset_cgd = noop,
		has_parts = function() return true end, is_part = function() return true end, unjam = noop, check_unjam = noop,
		string_unjam = noop, actor_on_update = noop, set_jam_status = noop, unset = noop, timed_unjam = noop,
		unjam_replace = noop, actor_on_weapon_jammed = noop, current_id = function() return 0 end, jammed_guns = {} }
	custom_functor_autoinject = { add_functor = noop }
	zzzz_arti_jamming_repairs = { act_fieldstrip = noop, replace_part = noop, is_part = function() return true end }
	item_parts = { evaluate_parts = noop, get_parts_con = noop, set_parts_con = noop, disassembly_weapon = noop,
		disassembly_outfit = noop }
	indirect_parts_favoriter = { init_favorite_parts_menu = noop, act_favorite_part = noop, on_game_start = noop }
	NimbleTrade = { has_bad_part = noop }
	ui_workshop = { UIWorkshopRepair = { ListPartScheme = noop, Repair = noop } }
	z_auto_looter = { cond_weapon_disassemble = noop, cond_armor_disassemble = noop }
	coop_economy_mdata = { on_se_value = noop, send_se = function() return true end, clone_pending = function() return false end }
end

local function index_of(list, label)
	for i, l in ipairs(list) do
		if l == label then return i end
	end
end

-- a before b in the core's list of wrapped labels (both there)
local function before(list, a, b, role, what)
	local ia, ib = index_of(list, a), index_of(list, b)
	check(ia ~= nil and ib ~= nil and ia < ib, role .. ": " .. what .. " (" .. a .. " #" .. tostring(ia) .. ", " .. b .. " #"
		.. tostring(ib) .. ")")
end

-- axr_main's start: the scripts on disk are loaded, then started in the order table.sort gives their names.
local function load_in_file_order(names)
	local order = {}
	for _, n in ipairs(names) do
		if our_file("scripts", n .. ".script") then order[#order + 1] = n end
	end
	table.sort(order)
	for _, n in ipairs(order) do load_script(n) end
	return order
end

-- spans[name] = { first, last }: the entries of coop_mods_core.wrapped that its on_game_start added.
local function start(order)
	local wrapped, spans = coop_mods_core.wrapped, {}
	for _, n in ipairs(order) do
		local first = #wrapped + 1
		_G[n].on_game_start()
		spans[n] = { first, #wrapped }
	end
	return spans
end

local function first_of(spans, name) return spans[name] and spans[name][1] or math.huge end
local function last_of(spans, name) return spans[name] and spans[name][2] or -1 end

-- `label` was wrapped by `name`'s on_game_start; its index or nil
local function wrapped_by(list, spans, label, name)
	local i = index_of(list, label)
	if i and i >= first_of(spans, name) and i <= last_of(spans, name) then return i end
	return nil
end

for _, role in ipairs(ROLES) do
	print("== " .. role)
	for _, n in ipairs(OURS) do rawset(_G, n, nil) end
	mods()
	load_script("coop_main")
	load_script("coop_mode")
	ROLE_INSTALL[role](coop_mode)
	load_script("coop_mods_core")
	magazine_binder = nil
	local order = load_in_file_order({ BARREL, STATE, UNJAM, AUTOLOOTER, IPF, WORKSHOP, NIMBLE, MAGS })
	check(#order == 8, role .. ": the adapters " .. UNJAM .. " and " .. BARREL .. " are installed with " .. STATE
		.. " and the readers' adapters (" .. table.concat(order, ", ") .. ")")
	-- what the Barrel Condition adapter hands item_state's parts service
	local calls, handed = 0, 0
	local install_parts = coop_mods_item_state.install_parts
	coop_mods_item_state.install_parts = function(...)
		calls = calls + 1
		for i = 1, select("#", ...) do
			if select(i, ...) == arti_jamming then handed = handed + 1 end
		end
		return install_parts(...)
	end
	-- who registers the callback of the mod's own jam check (actor_on_weapon_jammed_wpo)
	local register, jammed_wpo = RegisterScriptCallback, {}
	RegisterScriptCallback = function(name, f)
		if name == "actor_on_weapon_jammed_wpo" then jammed_wpo[#jammed_wpo + 1] = debug.getinfo(f, "S").source end
		return register(name, f)
	end
	local spans = start(order)
	check(spans[MAGS] and spans[MAGS][2] < spans[MAGS][1],
		role .. ": without its binder the optional storage adapter installs no wrappers")
	RegisterScriptCallback = register
	local wrapped = coop_mods_core.wrapped
	local at_start = #wrapped
	SendScriptCallback("actor_on_first_update")

	-- game start: the jam rider and its binds, the swap, the parts service, the strip and the maintenance menu
	local swap = wrapped_by(wrapped, spans, "arti_jamming.try_replace_part", UNJAM)
	check(swap ~= nil and swap < first_of(spans, STATE),
		role .. ": the part swap is the Unjam Reload adapter's wrap, before item_state's (#" .. tostring(swap) .. ")")
	check(select(2, string.gsub(table.concat(wrapped, " "), "arti_jamming%.try_replace_part", "")) == 1,
		role .. ": arti_jamming.try_replace_part has one wrap")
	for _, name in ipairs({ "set_jam_status", "unset", "timed_unjam", "unjam", "unjam_replace", "actor_on_weapon_jammed" }) do
		local i = wrapped_by(wrapped, spans, "item_state.arti_jamming." .. name, UNJAM)
		check(i ~= nil and i < first_of(spans, STATE) and i < swap,
			role .. ": the jam bind " .. name .. " is the Unjam Reload adapter's, at its start before item_state's first wrap")
	end
	local copy = function(v) return v end
	check(coop_mods_item_state.add_rider({ key = "coop_weapon_jam", module = "arti_jamming", field = "jammed_guns",
		copy = copy }) == false and log_has("! rider coop_weapon_jam (nil) refused: the key is a rider of arti_jamming already") ~= nil,
		role .. ": the jam rider is the Unjam Reload adapter's (its key is taken by arti_jamming's rider)")
	check(#jammed_wpo == 1 and jammed_wpo[1]:find(UNJAM, 1, true) ~= nil,
		role .. ": the jam callback of the mod's own jam check is the Unjam Reload adapter's (" .. table.concat(jammed_wpo, ", ") .. ")")
	check(calls == 1, role .. ": the Barrel Condition adapter installs item_state's parts service once (" .. calls .. ")")
	check(handed == 0, role .. ": the parts service is handed no module of arti_jamming: its jam readers bind the jam "
		.. "rider's own module")
	for _, label in ipairs({ "item_state.parts", "item_state.parts_read", "zzzz_arti_jamming_repairs.replace_part" }) do
		local i = wrapped_by(wrapped, spans, label, BARREL)
		check(i ~= nil and i > last_of(spans, STATE), role .. ": " .. label .. " is the Barrel Condition adapter's, after item_state")
	end
	before(wrapped, "item_state.arti_jamming.actor_on_weapon_jammed", "item_state.parts", role,
		"the parts service comes after item_state's riders")
	before(wrapped, "item_state.parts", "item_state.parts_read", role, "evaluate, then the read copy")
	before(wrapped, "item_state.parts_read", "zzzz_arti_jamming_repairs.replace_part", role,
		"the maintenance menu after the parts service")
	before(wrapped, "zzzz_arti_jamming_repairs.replace_part", "zzzz_arti_jamming_repairs.act_fieldstrip", role,
		"the menu, then the strip")
	local strip = wrapped_by(wrapped, spans, "zzzz_arti_jamming_repairs.act_fieldstrip", BARREL)
	check(strip ~= nil and strip > last_of(spans, STATE), role .. ": the strip is the Barrel Condition adapter's, after item_state")

	-- first update: the readers, each from its mod's adapter, in the file-name order of the adapters
	local readers = { "item_state.parts_unjam", "item_state.parts_favorite_menu", "item_state.parts_favorite_action",
		"item_state.parts_disassembly_weapon", "item_state.parts_disassembly_outfit", "item_state.parts_nimble",
		"item_state.parts_workshop", "item_state.parts_workshop_repair" }
	for i = 1, #readers - 1 do before(wrapped, readers[i], readers[i + 1], role, "first update reader order") end
	for _, key in ipairs({ "cond_weapon_disassemble", "cond_armor_disassemble" }) do
		local i = index_of(wrapped, "item_state.parts_" .. key)
		check(i ~= nil and i > at_start and i < (index_of(wrapped, "item_state.parts_unjam") or -1),
			role .. ": the Autolooter's " .. key .. " is the first reader, at the first update")
	end
	check((index_of(wrapped, "item_state.parts_unjam") or 0) > at_start, role .. ": the readers are bound at the first update")
	-- each reader wraps another mod's function: one slot, one label
	local SLOTS = {
		{ z_auto_looter, "cond_weapon_disassemble", "item_state.parts_cond_weapon_disassemble" },
		{ z_auto_looter, "cond_armor_disassemble", "item_state.parts_cond_armor_disassemble" },
		{ arti_jamming, "unjam", "item_state.parts_unjam" },
		{ indirect_parts_favoriter, "init_favorite_parts_menu", "item_state.parts_favorite_menu" },
		{ indirect_parts_favoriter, "act_favorite_part", "item_state.parts_favorite_action" },
		{ item_parts, "disassembly_weapon", "item_state.parts_disassembly_weapon" },
		{ item_parts, "disassembly_outfit", "item_state.parts_disassembly_outfit" },
		{ NimbleTrade, "has_bad_part", "item_state.parts_nimble" },
		{ ui_workshop.UIWorkshopRepair, "ListPartScheme", "item_state.parts_workshop" },
		{ ui_workshop.UIWorkshopRepair, "Repair", "item_state.parts_workshop_repair" },
	}
	for _, slot in ipairs(SLOTS) do
		local sites = coop_mods_core.timing_sites[slot[1]]
		check(sites and sites[slot[2]] == slot[3] and slot[1][slot[2]] ~= noop,
			role .. ": " .. slot[3] .. " holds its mod's slot " .. slot[2] .. " alone (" .. tostring(sites and sites[slot[2]]) .. ")")
	end
	check(arti_jamming.unjam ~= noop and arti_jamming.try_replace_part ~= noop and zzzz_arti_jamming_repairs.act_fieldstrip ~= noop,
		role .. ": the mod's slots hold the wrappers")

	-- the host's refusals keep their log line, their counter and (a strip) the requester's answer
	if role == "cooph" then
		coop_main.on_event("mods.wpo_swap", coop_main.encode({}), 1)
		coop_main.on_event("mods.wpo_strip", coop_main.encode({}), 1)
		check(log_has("wpo_swap from #1 refused: bad request") ~= nil, role .. ": a swap the host refuses is logged as before")
		check(log_has("wpo_strip from #1 refused: unknown weapon") ~= nil, role .. ": a strip the host refuses is logged as before")
		local no = sent("mods.wpo_no")
		check(no ~= nil and no.r == "gone", role .. ": the requester hears why his strip is refused")
		coop_mods_core.print_status()
		check(log_has("swaps 0, refused 1") ~= nil, role .. ": the swap status counts the refusal")
		check(log_has("strips 0, refused 1") ~= nil, role .. ": the strip status counts the refusal")
	end
end

-- LUA-1: an adapter logs through coop_mods_core.log, and each adapter counts its own refusals: neither copies the other's
-- helper (local log or refuse).
for _, n in ipairs({ UNJAM, BARREL }) do
	local path = our_file("scripts", n .. ".script")
	local fh = path and io.open(path, "r")
	local src = fh and fh:read("*a") or ""
	if fh then fh:close() end
	for _, helper in ipairs({ "log", "refuse" }) do
		check(src ~= "" and not src:find("local%s+function%s+" .. helper .. "%s*%("), n .. ": no local copy of " .. helper)
	end
end

-- Without the mods both adapters stay quiet and install nothing.
print("== no mods")
for _, n in ipairs(OURS) do rawset(_G, n, nil) end
arti_jamming, zzzz_arti_jamming_repairs, item_parts = nil, nil, nil
load_script("coop_main")
load_script("coop_mode")
ROLE_INSTALL.cooph(coop_mode)
load_script("coop_mods_core")
local quiet = load_in_file_order({ BARREL, UNJAM })
start(quiet)
check(#quiet == 2 and #coop_mods_core.wrapped == 0,
	"no mod: nothing is wrapped (" .. table.concat(coop_mods_core.wrapped, ", ") .. ")")

-- The optional Nimble reader keeps its own attachment report when the parts service is available without that mod.
NimbleTrade = nil
item_parts = {}
load_script(NIMBLE).on_game_start()
SendScriptCallback("actor_on_first_update")
coop_mods_core.print_status()
check(log_has("mod NimbleTrade optional in this build: script absent, adapter inactive (item_state.parts_nimble/has_bad_part)") ~= nil,
	"no NimbleTrade: the parts reader retains its optional attachment report")

-- A successful probe can precede a failed attachment if another patch removes the slot.
for _, role in ipairs(ROLES) do
	mods()
	load_script("coop_mode")
	ROLE_INSTALL[role](coop_mode)
	local C = load_script("coop_mods_core")
	local wrap, on = C.wrap, C.on
	local probed, registered = false, false
	C.wrap = function(module, key, label, make, ...)
		if module == zzzz_arti_jamming_repairs and key == "act_fieldstrip" and make then module[key] = nil end
		local ok, original = wrap(module, key, label, make, ...)
		if module == zzzz_arti_jamming_repairs and key == "act_fieldstrip" and not make then probed = ok end
		return ok, original
	end
	C.on = function(verb, ...)
		if verb == "wpo_strip" then registered = true end
		return on(verb, ...)
	end
	load_in_file_order({ STATE, BARREL })
	_G[BARREL].on_game_start()
	check(probed and not registered, role .. ": field strip registers no request handler when its attachment fails after probing")
end

done("mods_unjam_reload")
