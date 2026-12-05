-- The process that makes a player's offers keeps the time of his last request per NPC (coop_quests_offer last_req) to refuse
-- a repeat inside HOST_REQ_GAP. An entry older than the gap refuses nothing; kept, the table grew by one entry per player and
-- NPC he ever asked, for the whole session (peers come back under new numbers). A long session stays bounded, and the gap
-- still refuses a repeat.
dofile("tests/lua/support/harness_quests.lua")
local modes = dofile("tests/lua/support/modes.lua")

local REQ, LIST = "quests.offer_req", "quests.offer"
local PLAYER = 1

local function boot(M)
	M.players = { { id = PLAYER, avatar_id = 500 } }
	M.new_obj(500, "coop_player_avatar", vec(1, 0, 0), { _stalker = true })
	M.npc_tasks = {}
	local main = M.env.coop_main
	load_script(M, "coop_route")
	local codec = load_script(M, "coop_main")
	main.encode, main.decode = codec.encode, codec.decode
	M.env.coop_main = main
	modes.live(load_script(M, "coop_mode"), function(name) return load_script(M, name) end)
	load_script(M, "coop_quests_core").on_game_start()
	load_script(M, "coop_quests_offer").on_game_start()
	fire(M, "actor_on_first_update")
	return M
end

-- The table a function reaches under `name` (its upvalue, or an upvalue of a function it holds), depth-limited.
local function upvalue_table(f, name, depth, seen)
	seen = seen or {}
	if type(f) ~= "function" or seen[f] or depth < 0 then return nil end
	seen[f] = true
	local i = 1
	while true do
		local uname, uv = debug.getupvalue(f, i)
		if uname == nil then return nil end
		if uname == name and type(uv) == "table" then return uv end
		if type(uv) == "function" then
			local found = upvalue_table(uv, name, depth - 1, seen)
			if found then return found end
		end
		i = i + 1
	end
end

local function size(t) local n = 0 for _ in pairs(t or {}) do n = n + 1 end return n end

local host = boot(machine("host", 0))
local last_req = upvalue_table(host.handlers[REQ], "last_req", 6)
check(type(last_req) == "table", "(the request times are found through the request handler)")

local function ask(npc, q)
	host.handlers[REQ](host.env.coop_main.encode({ n = npc, k = "dyn", q = q, b = true }), PLAYER)
	local reply = host.sent[#host.sent]
	return reply and reply.name == LIST and host.env.coop_main.decode(reply.payload) or nil
end

print("-- a long session: a player asks a thousand NPCs, one after another")
local N = 3000
collectgarbage("collect")
local before = collectgarbage("count")
for i = 1, N do
	local id = 1000 + i
	host.new_obj(id, "esc_m_trader", vec(5, 0, 0), { _stalker = true })
	host.npc_tasks[id] = { "stock_task" }
	ask(id, i)
	NOW = NOW + 700
	if i % 200 == 0 then host.sent = {} end
end
collectgarbage("collect")
print(string.format("  Lua heap %.0f KB -> %.0f KB over %d requests, %d request times kept", before, collectgarbage("count"), N,
	size(last_req)))
check(size(last_req) <= 100, "only the recent request times are kept (" .. size(last_req) .. " of " .. N .. ")")

print("-- the gap still refuses a repeat")
host.new_obj(900, "esc_m_trader", vec(5, 0, 0), { _stalker = true })
host.npc_tasks[900] = { "stock_task" }
NOW = NOW + 60000
local first = ask(900, 1)
check(first and first.l == "stock_task" and not first.e, "a request after a long pause is answered")
local again = ask(900, 2)
check(again and again.e == "rate", "a repeat right after it is refused (" .. tostring(again and again.e) .. ")")

print(string.format("%d passed, %d failed", PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
