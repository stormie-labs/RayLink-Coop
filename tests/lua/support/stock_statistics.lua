-- Anomaly Coop test helper: the actor_statistics table of the stock game_statistics.script, as the game loads it (not
-- shipped). For tests whose game_statistics is a stand-in: the record keeper (coop_progress_check) reads its statistic
-- rewards from that table of the running script, so a stand-in without it would know no statistic at all.
--   return stock_actor_statistics() -> a fresh copy of the table each call
dofile("tests/lua/support/script_sets.lua")

local source
function stock_actor_statistics()
	if not source then
		local path = stock_script("game_statistics")
		local fh = assert(io.open(path, "rb"), "cannot read " .. path)
		local text = fh:read("*a"):gsub("\r", "")
		fh:close()
		source = assert(text:match("\nactor_statistics = (%b{})"), "no actor_statistics table in " .. path)
	end
	return assert(loadstring("return " .. source))()
end
