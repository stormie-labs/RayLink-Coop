-- Anomaly Coop: deleting one co-op save from the Co-op window (coop_saves.delete, coop_games.forget, the journal's line).
-- A save is its three files in the saves folder: the engine's .scop, Anomaly's Lua block .scoc, the picture .dds. Deleting it
-- takes those three and its line of the game's journal (<id>.csaves.json), and nothing else: the other saves of the game, the
-- saves of other games, the old ring, the cards. The card's owner is told after the files are gone (its last save may name this
-- one: test_game_settings, "a deleted save"). Never in a session, never while a host waits for a load, never a save of the
-- game that is loaded: those saves are the way back of a game in play.
-- The engine's file index is modelled: it knows what went through FS, and a .scoc written by Lua's io.open only after a rescan,
-- so a delete that does not rescan first leaves the .scoc behind.
-- Real scripts: coop_saves, coop_saves_journal, coop_json_card, coop_games. The folder, the engine and coop_game_settings are
-- stand-ins. Not shipped. Run: tools\test_lua.cmd saves_delete
dofile("tests/lua/support/menu_stubs.lua")

-- ------------------------------------------------------------------ the saves folder: disk, the engine's index, Lua's io
SAVES = "C:\\vsaves\\"
DISK, INDEX, LOCKED = {}, {}, {}
local real_open = io.open
local function virtual(path) return type(path) == "string" and path:sub(1, #SAVES):lower() == SAVES:lower() end
io.open = function(path, mode)
	if not virtual(path) then return real_open(path, mode) end
	local name = path:sub(#SAVES + 1):lower()
	if (mode or "r"):find("r", 1, true) then
		if DISK[name] == nil then return nil, path .. ": No such file or directory" end
		local data = DISK[name]
		return { read = function() return data end, close = function() return true end }
	end
	local buf = {}
	return { write = function(self, s) buf[#buf + 1] = s; return self end,
		close = function() DISK[name] = table.concat(buf); return true end } -- io.open writes the disk, not the index
end

local function rescan() INDEX = {}; for name in pairs(DISK) do INDEX[name] = true end end
local function glob(mask)
	return "^" .. mask:lower():gsub("[%.%-%+%[%]%(%)%%%^%$]", "%%%0"):gsub("%*", ".*") .. "$"
end
FS = { FS_ListFiles = 1, FS_RootOnly = 2, FS_sort_by_modif_down = 5 }
function bit_or(a, b) return a + b end
RESCANS = 0
function getFS()
	return {
		update_path = function(_, alias, file) return SAVES .. (file or "") end,
		rescan_path = function(_, alias) RESCAN_ASKED = alias end,
		rescan_pathes = function() if RESCAN_ASKED == "$game_saves$" then RESCANS = RESCANS + 1; rescan() end end,
		exist = function(_, alias, name) return INDEX[name:lower()] and {} or nil end,
		file_delete = function(_, alias, name)
			name = name:lower()
			if not INDEX[name] then return end -- the engine deletes only what its index knows
			INDEX[name] = nil
			if not LOCKED[name] then DISK[name] = nil end -- unlink of a file in use or read-only fails, and nobody is told
		end,
		file_list_open_ex = function(_, alias, flags, mask)
			local names = {}
			for name in pairs(INDEX) do if name:find(glob(mask)) then names[#names + 1] = name end end
			table.sort(names)
			return {
				Size = function() return #names end,
				Sort = function() end,
				GetAt = function(_, i)
					local name = names[i + 1]
					return { NameFull = function() return name end, ModifDigitOnly = function() return "29/10/2026 22:53" end,
						Size = function() return #DISK[name] end }
				end,
			}
		end,
	}
end

-- ------------------------------------------------------------------ the strings: the real eng table of the saves
STRINGS = {}
do
	local fh = assert(real_open(ROOT .. "configs/text/eng/st_coop_saves.xml", "rb"))
	local src = fh:read("*a")
	fh:close()
	for id, text in src:gmatch('<string id="([^"]+)">%s*<text>(.-)</text>') do STRINGS[id] = text end
end
game = { translate_string = function(id) return STRINGS[id] or id end }

-- ------------------------------------------------------------------ the engine and the game record
INFO = { active = false }
coop = {
	is_active = function() return INFO.active == true end,
	session_info = function() return INFO end,
}
LEVEL, RUNNING = false, nil
level = { present = function() return LEVEL end }
BLOCKS = {} -- stem -> game id, as the .scoc's block says
CARD_TOLD = {} -- every coop_game_settings.save_deleted(id, stem): "id|stem|<the .scop was still on the disk>"
coop_game_settings = {
	running_id = function() return RUNNING end,
	game_of_save = function(stem)
		if not DISK[stem:lower() .. ".scoc"] then return nil end
		local id = BLOCKS[stem:lower()]
		return id, id and { id = id } or nil
	end,
	save_deleted = function(id, stem)
		CARD_TOLD[#CARD_TOLD + 1] = tostring(id) .. "|" .. tostring(stem) .. "|" .. tostring(DISK[tostring(stem):lower() .. ".scop"] ~= nil)
		return true
	end,
}
load_module("coop_json_card")
load_module("coop_saves_journal")
local modes = dofile("tests/lua/support/modes.lua")
modes.live(load_module("coop_mode"), load_module)
local sv = load_module("coop_saves")
local G = load_module("coop_games")

local BIG = string.rep("x", 70000) -- a real save is far above MIN_SAVE_BYTES
local function add_save(stem, id)
	DISK[stem .. ".scop"], DISK[stem .. ".scoc"], DISK[stem .. ".dds"] = BIG, "block", "picture"
	BLOCKS[stem] = id
end
local function journal_of(id, stems)
	local lines = {}
	for i, stem in ipairs(stems) do lines[i] = coop_saves_journal.entry_line({ stem = stem, when = "2026-10-29 22:0" .. i, why = "timer" }) end
	DISK[id .. ".csaves.json"] = coop_saves_journal.encode(id, lines)
end
local function world()
	DISK, INDEX, LOCKED, BLOCKS = {}, {}, {}, {}
	add_save("coop_auto_g1_1", "g1")
	add_save("coop_auto_g1_2", "g1")
	add_save("coop_auto_g1_3", "g1")
	add_save("my_save", "g1")
	add_save("coop_auto_g2_1", "g2")
	add_save("coop_auto_1", nil) -- the old ring, no game
	DISK["coop_auto_1.scoc"] = nil
	DISK["g1.cgame"], DISK["g1.cgame.json"], DISK["g2.cgame"], DISK["g2.cgame.json"] = "card", "{}", "card", "{}"
	journal_of("g1", { "coop_auto_g1_1", "coop_auto_g1_2", "coop_auto_g1_3", "my_save" })
	journal_of("g2", { "coop_auto_g2_1" })
	rescan()
	-- the blocks of the last session were written by io.open after the last rescan: the index does not know them
	INDEX["coop_auto_g1_2.scoc"], INDEX["coop_auto_g1_3.scoc"] = nil, nil
	INFO, LEVEL, RUNNING = { active = false }, false, nil
	CARD_TOLD = {}
end
local function snapshot()
	local t = {}
	for k, v in pairs(DISK) do t[k] = v end
	return t
end
local function same_disk(before)
	for k, v in pairs(before) do if DISK[k] ~= v then return false, k end end
	for k in pairs(DISK) do if before[k] == nil then return false, k end end
	return true
end
local function stems_of(id)
	local out = {}
	for _, line in ipairs(coop_saves_journal.lines_of(DISK[id .. ".csaves.json"])) do out[#out + 1] = line:match('^{"stem":"([^"]*)"') end
	return table.concat(out, ",")
end

-------------------------------------------------------------------------------
print("== one save of one game goes, with its three files and its journal line")
world()
local before = snapshot()
local ok, why = sv.delete("coop_auto_g1_2", "g1")
check(ok == true and why == nil, "deleted (" .. tostring(why) .. ")")
check(not DISK["coop_auto_g1_2.scop"] and not DISK["coop_auto_g1_2.scoc"] and not DISK["coop_auto_g1_2.dds"],
	"its .scop, its .scoc (not in the index before the rescan) and its .dds are gone")
check(RESCANS >= 1, "the folder was rescanned first, so the engine knows the .scoc Lua wrote")
local gone = {}
for k in pairs(before) do if not DISK[k] then gone[#gone + 1] = k end end
table.sort(gone)
check(table.concat(gone, ",") == "coop_auto_g1_2.dds,coop_auto_g1_2.scoc,coop_auto_g1_2.scop",
	"nothing else is gone: the game's other saves, the other game, the old ring, the cards (" .. table.concat(gone, ",") .. ")")
check(stems_of("g1") == "coop_auto_g1_1,coop_auto_g1_3,my_save", "its line left the game's journal, the others stay in order (" .. stems_of("g1") .. ")")
check(DISK["g2.csaves.json"] == before["g2.csaves.json"] and DISK["g1.cgame"] == "card" and DISK["g1.cgame.json"] == "{}",
	"another game's journal and the cards are untouched")
check(table.concat(CARD_TOLD, ",") == "g1|coop_auto_g1_2|false",
	"the card's owner is told once, after the files are gone: its last save may have to follow (" .. table.concat(CARD_TOLD, ",") .. ")")
ok = sv.delete("my_save", "g1")
check(ok == true and not DISK["my_save.scop"] and stems_of("g1") == "coop_auto_g1_1,coop_auto_g1_3", "a save made under its own name goes the same way")
check(CARD_TOLD[2] == "g1|my_save|false", "and its card's owner is told too")

print("== a game whose journal is missing: the files go, nothing is written")
world()
DISK["g1.csaves.json"] = nil
rescan()
ok = sv.delete("coop_auto_g1_1", "g1")
check(ok == true and not DISK["coop_auto_g1_1.scop"] and DISK["g1.csaves.json"] == nil, "no journal is made for it")

print("== refused: nothing on the disk changes")
local function refused(name, id, want, what)
	before = snapshot()
	local told = #CARD_TOLD
	local r_ok, r_why = sv.delete(name, id)
	local same, diff = same_disk(before)
	check(r_ok == false and r_why == want and same, what .. " (" .. tostring(r_why) .. (same and "" or ", changed " .. tostring(diff)) .. ")")
	check(#CARD_TOLD == told, what .. ": the card is not touched")
end
world()
INFO = { active = true }
refused("coop_auto_g1_2", "g1", "in_session", "a session runs (host or client)")
check(sv.delete_refusal("g1") == "in_session" and sv.delete_refusal("g2") == "in_session", "the window asks the same question first")
INFO = { active = false, pending_host = 27960 }
refused("coop_auto_g1_2", "g1", "in_session", "a host waits for a save to load")
INFO = { active = false }
LEVEL, RUNNING = true, "g1"
refused("coop_auto_g1_2", "g1", "running", "the game is loaded: its saves are its way back")
check(sv.delete_refusal("g2") == nil, "a loaded game does not lock another game's saves")
before = snapshot()
check(sv.delete("coop_auto_g2_1", "g2") == true and not DISK["coop_auto_g2_1.scop"] and DISK["coop_auto_g1_2.scop"] ~= nil,
	"so a save of another game goes while one is loaded")
LEVEL, RUNNING = false, "g1"
check(sv.delete_refusal("g1") == nil, "the record of a game left in memory after its level is gone locks nothing")
world()
refused("coop_auto_g2_1", "g1", "not_of_game", "a save of another game")
refused("coop_auto_1", "g1", "not_of_game", "a save of the old ring, no game")
refused("..\\coop_auto_g1_1", "g1", "bad_name", "a path out of the folder")
refused("sub/coop_auto_g1_1", "g1", "bad_name", "a folder")
refused("coop_auto_tmp", "g1", "bad_name", "the autosave's temporary name")
refused("", "g1", "bad_name", "no name")
refused(nil, "g1", "bad_name", "nothing")
refused("coop_auto_g1_9", "g1", "missing", "a save that is not there")
DISK["coop_auto_g1_9.scoc"], BLOCKS["coop_auto_g1_9"] = "block", "g1"
rescan()
refused("coop_auto_g1_9", "g1", "missing", "a block without its save")

print("== a save file that will not go: the save stays whole")
world()
LOCKED["coop_auto_g1_2.scop"] = true
before = snapshot()
ok, why = sv.delete("coop_auto_g1_2", "g1")
check(ok == false and why == "locked" and same_disk(before), "refused as locked; its block, picture and journal line stay")
check(#CARD_TOLD == 0, "and the card still names it: the save is still there")
for _, key in ipairs({ "in_session", "running", "bad_name", "not_of_game", "missing", "locked" }) do
	local s = sv.text("delete_failed_" .. key)
	check(type(s) == "string" and s ~= "st_coop_saves_delete_failed_" .. key, "the reason " .. key .. " has a text")
end

print("== the window's data forgets a deleted save, read or not yet read")
world()
INFO = { active = false }
G.scan_begin()
G.scan_step(2) -- the folder is read over several frames
local listed = #G.saves_of("g1")
G.forget("coop_auto_g1_1")
G.forget("my_save")
while not G.scan_step(1) do end -- the rest of the folder
local names = {}
for _, e in ipairs(G.saves_of("g1")) do names[#names + 1] = e.name end
table.sort(names)
check(table.concat(names, ",") == "coop_auto_g1_2,coop_auto_g1_3", "the game's list has neither, read before or after (" .. table.concat(names, ",") .. ", "
	.. listed .. " read before)")
check(#G.saves_of("g2") == 1 and G.saves_of("g2")[1].name == "coop_auto_g2_1", "the other game's list is untouched")
check(G.scan_done(), "and the reading still ends")

print(string.format("%d passed, %d failed", PASSES, FAILS))
