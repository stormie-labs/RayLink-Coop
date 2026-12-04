-- Previews and placement can read the same list several times in one game.
dofile("tests/lua/support/menu_stubs.lua")
local mc = load_module("coop_menu_char")
local point = { x = 0, y = 2, z = 3, lvid = 4.8, gvid = 5.9 }
local data = { stalker_start_locations = {}, first = point, second = point, unmarked = point, short = { x = 1, y = 2, z = 3, lvid = 4 } }
local rows = {
	{ "first", "map_a,true" }, { "unmarked", "map_b" }, { "missing", "map_a,false" },
	{ "", "map_a,true" }, { "short", "map_c,true" }, { "second", "map_b,false" },
}
for i = 1, 9 do rows[#rows + 1] = { "other_" .. i, "map_a" } end
local ini = ini_table(data)
function ini:line_count(section) assert(section == "stalker_start_locations"); return #rows end
function ini:r_line(section, i) return true, unpack(rows[i + 1]) end

local function summaries()
	local found = {}
	for _, line in ipairs(LOG) do
		if line:find("[coop] faction starts:", 1, true) then found[#found + 1] = line end
	end
	return found
end
local function build(story) return mc.faction_starts("stalker", story, ini) end

local starts = build(true)
check(#starts == 2 and starts[1].id == "first" and starts[2].id == "second", "story eligibility and file order")
check(starts[1].image == "map_a" and starts[1].x == 0 and starts[1].lvid == 4 and starts[1].gvid == 5, "point data is unchanged")
local logged = summaries()
local line = logged[1] or ""
check(#logged == 1 and line:find("[coop] faction starts: kept 2, dropped 13 (", 1, true), "one line counts all rows")
for _, detail in ipairs({ "story rule: unmarked", "missing section: missing", "empty section id: <unnamed>", "incomplete point: short" }) do
	check(line:find(detail, 1, true), "identifies " .. detail)
end
check(line:find("other_6", 1, true) and not line:find("other_7", 1, true), "at most ten names across reasons")
check(#build(true) == 2 and #summaries() == 1, "repeated reads do not log again")

mc.on_game_start()
rows = { { "first", "map_a" }, { "second", "map_b,true" } }
starts = build(false)
check(#starts == 2 and starts[1].id == "first" and starts[2].id == "second", "non-story eligibility and file order")
logged = summaries()
check(#logged == 2 and logged[2]:find("[coop] faction starts: kept 2, dropped 0", 1, true), "the next game reports a clean list once")
check(#build(false) == 2 and #summaries() == 2, "rebuilding the clean list is silent")
mc.join_closed("session ended")
data.stalker_start_locations = nil
check(#build(false) == 0, "a missing list has no points")
logged = summaries()
check(#logged == 3 and logged[3]:find("kept 0, dropped 0 (missing list: stalker_start_locations)", 1, true),
	"a new pre-world preview reports a missing list without inventing a dropped row")
print(string.format("%d passed, %d failed", PASSES, FAILS))
