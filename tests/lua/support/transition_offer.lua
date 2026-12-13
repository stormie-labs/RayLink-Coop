-- A separate Lua state per local player. Load the installed script intact, with its normal external dependencies.
local function noop() end
printf, vlog, AddScriptCallback = noop, noop, noop
utils_catspaw_common = { import_metatable = noop }
utils_catspaw_text, utils_catspaw_mapspots = {}, {}
utils_data, dynamic_news_helper = {}, {}
easing = { InSine = function(x) return 1 - math.cos(x * math.pi / 2) end }
CScriptXmlInit = function() return {} end
game = { translate_string = function(id) return id end }
time_global = function() return 100 end
clamp = function(n,lo,hi) return math.max(lo,math.min(hi,n)) end
level = { name = function() return "l01_escape" end }
local reads = 0
local actor = { money = function() return 5000 end }
function actor:character_rank()
	assert(self == actor and db.actor == actor)
	reads = reads + 1
	return peer == 0 and 1000 or 42000
end
db = { actor = actor }
coop = { is_active = function() return true end }
function coop.transition_fare(a, q, ru)
	assert(a == attempt and q == quote and ru and ru > 0)
	result = ru
	return true
end
coop_util = { logger = function() return noop end }
coop_economy_core = { rule = function() return true end }
local function module_from(path)
	local env = setmetatable({}, {__index=_G})
	env.this = env
	setfenv(assert(loadfile(path)),env)()
	return env
end
game_fast_travel = module_from(assert(os.getenv("GAMMA_SCRIPTS")).."/game_fast_travel.script")
game_fast_travel.td.ft = {cfg={cost_coef=1.75}}
game_fast_travel.progressive_cost = true
local tariff = module_from("gamedata/scripts/coop_transition_fare.script")
local v = { attempt=attempt, state="waiting", kind="exit", level="l05_bar",
	me={ peer=peer, quote=quote, metres=metres, free=false } }
local shown = assert(tariff.quote(v))
assert(tariff.agree(v, shown.cost) and result == shown.cost and reads >= 2 and db.actor == actor)
tariff.step(nil, false)
