-- The playing host keeps local encounter state without a server share transport.
dofile("tests/lua/support/harness_npc.lua")
local modes = dofile("tests/lua/support/modes.lua")

reset_world()
local H = machine("host", 0, { [0] = 0, [1] = 500 })
local E = H.env
local function load(name) return load_script(H, name) end
modes.live(load("coop_mode"), load)
load("coop_npc_players")
local trust = load("coop_trust")
load("coop_mods_core")
local quests = load("coop_quests_core")
quests.share = nil -- consumers use the facade over the registry, without the old convenience wrapper
local arena = load("coop_arena")
arena.on_game_start()
load("coop_encounters").on_game_start()

local shared = quests.shared()
check(shared.up.arena_ledger ~= nil and shared.down.arena_ledger ~= nil, "the arena keeps its ledger providers at startup")
check(shared.down.guarded ~= nil and shared.down.encounters ~= nil, "the encounter rule keeps its providers at startup")
check(shared.up.arena_point ~= nil and shared.up.arena_point.every == 30000, "the arena point keeps its 30-second interval")
check(#H.sent == 0, "the co-op host needs no transport for these providers")

trust._test.reset({ default = "log" })
local key = string.format("%064x", 500)
H.add(make_obj(500, 0, 0, 0, { _section = "coop_player_avatar",
	_spawn_ini = make_ini({ coop = { { "key", key } } }) }))
local row = { items = {}, kit = {} }
E.coop_arena_returns._test.state().ledger["500:" .. key] = row
local function tell_kit(i, from)
	for _, handle in ipairs(H.handlers["arena.kit"]) do
		handle(E.coop_main.encode({ i = i, _peer = 2 }), from)
	end
end
tell_kit("701", 1)
tell_kit("1,65534", 1)
check(table.concat(row.kit, ",") == "701,1,65534", "the host records valid kit IDs against the transport's player")
local invalid_kits = {
	{ "702,65535", "reserved ID" }, { "702,0", "zero ID" }, { "702,65536", "out-of-range ID" },
	{ "702,1.5", "fractional ID" }, { "702,-1", "negative ID" }, { "702x703", "non-CSV delimiter" },
	{ "702,,703", "empty field" }, { ",702", "leading comma" }, { "702,", "trailing comma" },
	{ "", "empty list" }, { 702, "number instead of CSV" }, { nil, "missing list" },
	{ string.rep("1,", 256) .. "1", "too many IDs" },
	{ string.rep("0", 1536) .. "1", "oversized CSV" },
}
for _, invalid in ipairs(invalid_kits) do
	row.kit = { 701, 1, 65534 }
	tell_kit(invalid[1], 1)
	check(table.concat(row.kit, ",") == "701,1,65534", "the host leaves the whole kit intact after " .. invalid[2])
end
row.kit = { 701, 1, 65534 }
tell_kit("702", 2)
check(table.concat(row.kit, ",") == "701,1,65534", "a sender without a character cannot change the kit")
local audit = trust.status()["arena.kit"]
check(audit and audit.checked == #invalid_kits + 3 and audit.failed == #invalid_kits + 1 and audit.refused == 0,
	"the kit validation audits every request and hard-drops an invalid request in log mode")

do
	trust._test.reset({ default = "log" })
	for _, case in ipairs({
		{ 0, true, false }, { 16, true, false }, { 17, false, true }, { 256, false, true },
		{ 257, false, true }, { 264, false, true }, { 0xfffffffe, false, true }, { 0xffffffff, false, false },
		{ -1, false, false }, { 1.5, false, false }, { "1", false, false }, { math.huge, false, false },
	}) do
		local from = case[1]
		check(E.coop.is_player_peer(from) == case[2] and E.coop.is_map_link(from) == case[3],
			"the NPC harness classifies transport ID " .. tostring(from) .. " like the native binding")
	end

	local calls = 0
	E.coop_npc_players.on("npc.player_sender_test", function() calls = calls + 1 end, "host")
	for _, receive in ipairs(H.handlers["npc.player_sender_test"]) do
		for _, from in ipairs({ 0, 1, 16, 17, 255, 256, 257, 263, 264, 0xfffffffe, 0xffffffff, -1, 1.5, "1" }) do
			receive("", from)
		end
	end
	local sender = trust.status().npc_level_sender
	local dropped = false
	for _, line in ipairs(H.log) do
		if line:find("! npc_level_sender:", 1, true) and line:find("(dropped,", 1, true) then dropped = true end
	end
	check(calls == 2 and sender.checked == 14 and sender.failed == 12 and sender.guard and dropped,
		"the Co-op host admits only the player slot and audits all out-of-range NPC senders")

	local disguise = load("coop_npc_disguise")
	disguise.on_game_start()
	for _, receive in ipairs(H.handlers["npc.disg"]) do
		for _, from in ipairs({ 0, 16, 17, 1.5, 255, 257 }) do
			receive(E.coop_main.encode({ d = true, c = "bandit", def = "stalker" }), from)
		end
	end
	check(disguise.disguised_as(16) == "bandit" and disguise.disguised_as(0) == nil
		and disguise.disguised_as(17) == nil and disguise.disguised_as(1.5) == nil
		and disguise.disguised_as(255) == nil and disguise.disguised_as(257) == nil,
		"the Co-op disguise handler tracks only nonzero player slots")
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
