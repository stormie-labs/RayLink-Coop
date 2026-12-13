-- Anomaly Coop, the fare of a level change from afar (scripts\coop_transition_fare.script).
-- Real player-side tariff and HUD receipts. The native slice owns all monetary operations.
local ROOT = "gamedata/"

FAILS, PASSES = 0, 0
local function check(cond, what)
	if cond then
		PASSES = PASSES + 1
		print("  ok   " .. what)
	else
		FAILS = FAILS + 1
		print("  FAIL " .. what)
	end
end

local function readfile(p)
	local fh = io.open(p, "rb")
	if not fh then return nil end
	local s = fh:read("*a")
	fh:close()
	return s
end

NOW = 100000

local function machine(o)
	o = o or {}
	local M = { log = {}, tips = {}, money = o.money or 5000, paid = {}, rules = { transition_fare = o.rule, gather_radius = o.radius },
		peers = o.peers or {}, pos = o.pos or { x = 0, y = 0, z = 0 }, active = o.active ~= false, fft_calls = 0, told = {}, taken = {} }
	local env = setmetatable({}, { __index = _G })
	env._G = env
	M.env = env
	env.printf = function(fmt, ...)
		local ok, line = pcall(string.format, fmt, ...)
		M.log[#M.log + 1] = ok and line or tostring(fmt)
		if os.getenv("VERBOSE") then print("    " .. M.log[#M.log]) end
	end
	env.time_global = function() return NOW end
	env.game = { translate_string = function(id) return id end }
	env.level = { name = function() return "l01_escape" end }
	env.coop = { is_active = function() return M.active end }
	if o.engine ~= false then
		env.coop.transition_fare = function(attempt, quote, fare)
			if o.engine == "error" then error("the engine is gone") end
			M.told[#M.told + 1] = { attempt = attempt, quote = quote, fare = fare }
			return true
		end
	end
	env.db = { actor = {
		money = function() return M.money end,
		give_money = function() error("a HUD cannot charge") end,
		position = function() return M.pos end,
		character_rank = function() return o.rank or 0 end,
	} }
	env.coop_economy_core = {
		rule = function(key)
			local v = M.rules[key]
			if v == nil and key == "transition_fare" then return true end
			if v == nil and key == "gather_radius" then return 20 end
			return v
		end,
		player = function(peer)
			local p = M.peers[peer]
			return p and { id = peer, pos = p } or nil
		end,
		tip = function(text) M.tips[#M.tips + 1] = text end,
	}
	if o.fft ~= false then
		-- game_fast_travel.cost_to_travel(dist, tt, is_npc, map_coef): the mod's own coefficients (0 = that kind of travel is free),
		-- twice the base without its progressive cost, rounded to 100 and 100 at least (its nice_round_numbers)
		local coefs = o.fft or { ft = 0.85, gt = 1.5 }
		env.game_fast_travel = {
			travel_cost_coef = function(tt) return coefs[tt] or 0 end,
			get_map_hazard_coef = function(a, b) M.hazard_asked = { a, b } return 1 end,
			cost_to_travel = function(dist, tt, is_npc, map_coef)
				M.fft_calls = M.fft_calls + 1
				local base = dist * (coefs[tt] or 0)
				local a = env.db.actor -- the traveller: the mod reads his rank (actor_rank_val)
				local rankadj = o.progressive and (a and a:character_rank() or 0) / 56000 or 1
				local cost = math.floor((base + base * rankadj * (map_coef or 1)) / 100 + 0.5) * 100
				return cost < 100 and 100 or cost
			end,
		}
	end
	env.coop_util = setmetatable({}, { __index = env })
	setfenv(assert(loadfile(ROOT .. "scripts/coop_util.script")), env.coop_util)()
	local src = readfile(ROOT .. "scripts/coop_transition_fare.script")
	local mod = setmetatable({}, { __index = env })
	env.coop_transition_fare = mod
	if not src then
		print("  the script is not there")
		return M
	end
	local f, err = loadstring(src, "@coop_transition_fare.script")
	if not f then
		print("  syntax error: " .. tostring(err))
		return M
	end
	setfenv(f, mod)
	local ok, e = pcall(f)
	if not ok then print("  load error: " .. tostring(e)) end
	M.F, M.env = mod, env
	return M
end

local function offer(d, free, kind, id)
	return { state="waiting", kind=kind or "exit", level="l05_bar", attempt=7,
		me={peer=1, dist=2, metres=d, quote=id or 91, free=free},
		rows={{peer=1, dist=d and math.floor(d+0.5)}} }
end

for _, kind in ipairs({"guide", "exit"}) do
	for _, d in ipairs({19.9, 20, 20.1, 20.4, 20.5}) do
		local p = machine({fft=false})
		local v = offer(d, d <= 20, kind)
		local q = p.F.quote(v)
		check(d <= 20 and not q or q and q.cost == 100 and q.dist == d, kind.." exact distance "..d)
		check(p.F.agree(v) and #p.told == 1 and p.told[1].attempt == 7 and p.told[1].quote == 91
			and p.told[1].fare == (d <= 20 and 0 or 100), kind.." accepts the shown Q "..d)
	end
end

for _, spec in ipairs({{fft=false, cost=1700}, {fft={ft=0,gt=1.5}, cost=3000}, {fft={}, cost=1700},
	{progressive=true, rank=56000, cost=1700}, {progressive=true, rank=0, cost=900}}) do
	local p, v = machine(spec), offer(1000,false)
	local actor = p.env.db.actor
	local q = p.F.quote(v)
	check(q and q.cost == spec.cost and q.enough and q.money == 5000, "configured price "..spec.cost)
	check(p.F.hint("consent", v, "hold"):find(tostring(spec.cost),1,true), "hint contains the price")
	check(p.F.hint("cancel", v, "cancel") == "cancel", "no charge to cancel")
	check(p.F.agree(v) and p.told[1].fare == spec.cost and p.env.db.actor == actor, "own character only")
end

local p = machine()
local v = offer(1000,false)
for n=1,60 do p.F.quote(v) NOW = NOW + 16 end
check(p.fft_calls > 0 and p.fft_calls <= 4, "price cached across frames")
check(p.hazard_asked and p.hazard_asked[1]=="l01_escape" and p.hazard_asked[2]=="l05_bar", "route hazard")
check(p.F.quote(offer(1000,true)) == nil and p.F.agree(offer(1000,true)) and p.told[1].fare == 0, "host free route")
check(not p.F.agree(offer(nil,false,"guide",0)), "unknown distance is not free")
check(not p.F.quote(nil) and not p.F.quote({}), "no board")
check(machine({rule=false}).F.radius() < 0 and machine({radius=100}).F.radius()==100, "world tariff policy")
local poor = machine({money=100})
check(not poor.F.agree(v) and #poor.told == 0 and #poor.tips == 1, "poor yes refused")
check(not poor.F.hint("confirm",v,"hold"):find("hold",1,true), "no invitation without funds")
for _,engine in ipairs({false,"error"}) do
	check(not machine({engine=engine}).F.agree(v), "engine refusal blocks the command")
end
for _,field in ipairs({"cost_to_travel","get_map_hazard_coef","travel_cost_coef"}) do
	for _,bad in ipairs({"error", -1, 0/0, math.huge, 1.25, 4294967296}) do
		local m = machine()
		local actor = m.env.db.actor
		m.env.game_fast_travel[field] = function()
			assert(m.env.db.actor == actor)
			if bad=="error" then error("broken tariff") end
			return bad
		end
		if field=="cost_to_travel" or bad~=1.25 and bad~=4294967296 then
			check(not m.F.agree(v) and #m.told==1 and not m.told[1].fare and m.env.db.actor==actor,
				field.." explicitly aborts on "..tostring(bad))
		end
	end
end
for _,gap in ipairs({300, 5400}) do
	local m = machine()
	check(m.F.agree(v), "priced yes before gap")
	m.F.step(nil,false)
	NOW = NOW + gap
	m.money = 77
	local going = offer(1000,false)
	going.state,going.me.paid = "going",37
	m.F.step(going)
	m.F.step(going)
	check(#m.tips==1 and m.tips[1]:find("37",1,true) and m.money==77, "receipt after gap "..gap)
end
v.state,v.me.paid = "going",37
local fresh = machine()
fresh.F.step(v)
fresh.F.step(v)
check(#fresh.tips==1 and fresh.tips[1]:find("37",1,true), "Going alone tells the actual 37 once")
v.attempt,v.me.paid=8,0
fresh.F.step(v)
check(#fresh.tips==1, "no tip for zero balance")

print(("== %d passed, %d failed"):format(PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
