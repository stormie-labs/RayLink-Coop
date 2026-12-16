-- Amount window, selection and confirmed notifications. The native tests drive the delivery and commit.
dofile("tests/lua/support/harness_economy.lua")
local E = dofile("tests/lua/support/economy_give.lua")
local modes = E.modes
local mode = modes.names()[1] -- runs once per answer set
local DIK = E.DIK
local readfile = E.readfile
local avatar_in = E.avatar_in
local setup = E.setup
local put = E.put
local move = E.move
local take_made = E.take_made
local menu = E.menu
local win = E.win
local track = E.track
local number = E.number
local slide = E.slide
local key = E.key
local press_give = E.press_give
local give_amount = E.give_amount
local events = E.events
local told = E.told
local wait = E.wait
local rounds_of = E.rounds_of
local last_tip = E.last_tip
local refused = E.refused

section("one unit: no window, the item goes at once as before")
do
	local H, A, B = setup(2)
	put(700, "medkit", 1)
	check(menu(A, 700, 2), "the menu entry 'Give to boris' is there")
	check(win(A) == nil, "no window for one item")
	check(A.TRANSFERS and #A.TRANSFERS == 1 and A.TRANSFERS[1][1] == 700, "given at once")
	local ev = events(A, "gift")
	check(#ev == 1 and ev[1].t.i == 700 and ev[1].t.u == nil, "the old economy.gift { i } (no units)")
	-- an ammo box of a single round: one unit
	put(701, "ammo_9x19_fmj", 1, 1)
	check(menu(A, 701, 2) and win(A) == nil and #A.TRANSFERS == 2, "a box of one round: no window, given at once")
	-- a multi-use item alone: whole, no window
	put(702, "cigarettes", 1)
	A.OBJ[702].uses = 3
	check(menu(A, 702, 2) and win(A) == nil and #A.TRANSFERS == 3, "a multi-use item alone: given whole at once")
end

section("the window: icon, name, slider 1..max with the number, one button")
do
	local H, A, B = setup(2)
	put(710, "ammo_9x19_fmj", 1, 30)
	check(menu(A, 710, 2), "menu")
	local w = win(A)
	check(w ~= nil and w:IsShown(), "a box of 30 rounds opens the window")
	check(A.UI.xml == "ui_coop_give.xml", "built from ui_coop_give.xml")
	check(#(A.TRANSFERS or {}) == 0 and #events(A, "give_part") == 0, "nothing given while it is open")
	local icon = A.UI.ctl["coop_give:icon"]
	check(icon and icon.texture == "ui\\ui_icon_equipment" and icon.rect and icon.rect.x1 == 50 and icon.rect.y2 == 150,
		"the item's icon from its section")
	check(A.UI.ctl["coop_give:name"].text == "9x19 FMJ", "the item's name")
	check(A.UI.ctl["coop_give:whom"].text == "To: boris", "the receiver")
	local t = track(A)
	check(t.lo == 1 and t.hi == 30 and t.step == 1, "slider 1..30, step 1 (" .. tostring(t.lo) .. ".." .. tostring(t.hi) .. ")")
	check(t.value == 30 and number(A) == "30 / 30", "starts at what the old menu gave: the whole box (" .. tostring(number(A)) .. ")")
	check(A.UI.buttons == 1 and A.UI.callbacks.btn_give ~= nil, "exactly one button, Give")
	slide(A, 12)
	check(number(A) == "12 / 30" and w.amount == 12, "the number follows the slider")
	slide(A, 0)
	check(w.amount == 1 and number(A) == "1 / 30" and t.value == 1, "below 1: 1")
	slide(A, 99)
	check(w.amount == 30 and t.value == 30, "above the max: the max")
	slide(A, 7.6)
	check(w.amount == 8 and t.value == 8, "a fraction rounds to the nearest round (" .. tostring(w.amount) .. ")")
	slide(A, 0 / 0)
	check(w.amount == 8, "NaN from the control changes nothing")
	key(A, DIK.DIK_LEFT)
	check(w.amount == 7 and t.value == 7 and number(A) == "7 / 30", "Left: one less")
	key(A, DIK.DIK_RIGHT) key(A, DIK.DIK_RIGHT)
	check(w.amount == 9, "Right: one more")
	slide(A, 1) key(A, DIK.DIK_LEFT)
	check(w.amount == 1, "Left at 1 stays 1")
	slide(A, 30) key(A, DIK.DIK_RIGHT)
	check(w.amount == 30, "Right at the max stays the max")
	-- a stack of items starts at 1 (the old menu gave one item of a stack)
	put(711, "bandage", 1) put(712, "bandage", 1) put(713, "bandage", 1)
	A.STACK[711] = { 712, 713 }
	key(A, DIK.DIK_ESCAPE)
	check(menu(A, 711, 2), "menu on a stack of 3 bandages")
	check(track(A).hi == 3 and track(A).value == 1 and number(A) == "1 / 3", "items: 1..3, starts at 1")
	check(A.UI.ctl["coop_give:name"].text == "Bandage", "the stack's name")
end

section("the window closes without giving: Esc, a click outside")
do
	local H, A, B = setup(2)
	put(720, "ammo_9x19_fmj", 1, 30)
	menu(A, 720, 2)
	slide(A, 10)
	check(key(A, DIK.DIK_ESCAPE) == true, "Esc is taken")
	check(win(A) == nil, "Esc: closed")
	check(#(A.TRANSFERS or {}) == 0 and #events(A, "give_part") == 0 and A.OBJ[720].ammo == 30, "Esc: nothing given")
	menu(A, 720, 2)
	A.UI.cursor_over = true
	key(A, DIK.MOUSE_1)
	check(win(A) ~= nil, "a click on the window keeps it open")
	A.UI.cursor_over = false
	key(A, DIK.MOUSE_1)
	check(win(A) == nil and A.OBJ[720].ammo == 30 and #events(A, "give_part") == 0, "a click outside: closed, nothing given")
	A.UI.cursor_over = true
	menu(A, 720, 2)
	A.UI.cursor_over = false
	key(A, DIK.MOUSE_2)
	check(win(A) == nil, "a right click outside closes it too")
	A.UI.cursor_over = true
	-- Enter gives like the button
	menu(A, 720, 2)
	slide(A, 30)
	key(A, DIK.DIK_RETURN)
	check(win(A) == nil and A.TRANSFERS and #A.TRANSFERS == 1, "Enter: given (the whole box) and closed")
end


section("rounds stay in the source until the engine reports the decision")
do
	local H, A, B = setup(2)
	put(730, "ammo_9x19_fmj", 1, 30)
	local before = #A.TIPS
	give_amount(A, 730, 2, 20)
	check(A.PLAN and A.PLAN.id == 730 and A.PLAN.n == 20 and A.PLAN.to == 2, "one request for twenty")
	check(A.OBJ[730].ammo == 30 and #A.TIPS == before, "no debit or success on submission")
	A.coop.reserved_units = function(id) return id == 730 and 20 or 0 end
	menu(A, 730, 2)
	check(track(A).hi == 10, "ten remain available")
	fire(A, "coop_gift_result", 0, "ammo_9x19_fmj", 20, 2)
	check(has(A.TIPS, "9x19 FMJ x20 given to boris"), "confirmed gift")
	put(731, "ammo_9x19_fmj", 2, 20)
	fire(B, "coop_gift_received", 731, 1, 20)
	fire(B, "actor_on_item_take", B.OBJ[731])
	wait(B, 1500)
	check(told(B)[1] == "anna gave you: 9x19 FMJ x20.", "recipient gets the confirmed quantity")
end

section("rounds, all of one box: the box moves as before")
do
	local H, A, B = setup(2)
	put(740, "ammo_9x19_fmj", 1, 30)
	give_amount(A, 740, 2, 30)
	check(A.TRANSFERS and #A.TRANSFERS == 1 and A.TRANSFERS[1][1] == 740 and A.TRANSFERS[1][2] == avatar_in(A, 2), "one transfer of the box")
	check(#events(A, "give_part") == 0 and A.OBJ[740].ammo == 30, "no split")
	local g = events(A, "gift")
	check(#g == 1 and g[1].t.i == 740 and g[1].t.u == 30, "economy.gift { i = 740, u = 30 }")
	deliver_all()
	move(740, 2, true)
	wait(B, 1500)
	check(told(B)[1] == "anna gave you: 9x19 FMJ x30.", "boris: 'anna gave you: 9x19 FMJ x30.'")
end

section("rounds across the boxes of a stack: whole boxes first, one box split")
do
	local H, A, B = setup(2)
	put(750, "ammo_9x19_fmj", 1, 30) put(751, "ammo_9x19_fmj", 1, 30) put(752, "ammo_9x19_fmj", 1, 10)
	put(753, "ammo_9x19_fmj", 1, 0) -- an emptied box the host has not destroyed yet: no rounds, never touched
	A.STACK[750] = { 751, 752, 753 }
	menu(A, 750, 2)
	check(track(A).hi == 70 and track(A).value == 30, "the slider sums the stack: 1..70, starts at the clicked box (30)")
	slide(A, 45)
	press_give(A)

	local p = A.PLAN
	check(p and p.id == 751 and p.n == 5 and #p.whole == 2 and p.whole[1] == 750 and p.whole[2] == 752,
		"30 + 10 whole, 5 out of the other 30")
	check(not A.TRANSFERS and A.OBJ[751].ammo == 30 and A.OBJ[753].ammo == 0, "nothing moved before the decision")
	fire(A, "coop_gift_result", 4, "ammo_9x19_fmj", 45, 2)
	check(refused(A, "too far") and not has(A.TIPS, "x45 given"), "a refusal never announces a partial plan")
	-- everything: every box moves, nothing split
	put(760, "ammo_545x39_bp", 1, 60) put(761, "ammo_545x39_bp", 1, 7)
	A.STACK[760] = { 761 }
	local before, sent = #(A.TRANSFERS or {}), #events(A, "give_part")
	give_amount(A, 760, 2, 67)
	check(#A.TRANSFERS == before + 2 and #events(A, "give_part") == sent, "67 of 67: two transfers, no new split")
end

section("identical items of a stack: N plain transfers, one line 'x N'")
do
	local H, A, B = setup(2)
	for i = 0, 4 do put(770 + i, "bandage", 1) end
	A.STACK[770] = { 771, 772, 773, 774 }
	give_amount(A, 770, 2, 3)
	check(A.TRANSFERS and #A.TRANSFERS == 3, "three transfers")
	local ids = {}
	for _, t in ipairs(A.TRANSFERS) do ids[t[1]] = true check(t[2] == avatar_in(A, 2), "to boris") end
	check(ids[770] and ids[771] and ids[772], "the clicked one first, then the stack in order")
	check(#events(A, "give_part") == 0, "no split of items")
	local g = events(A, "gift")
	check(#g == 3 and g[1].t.u == 1, "one economy.gift per item, u = 1")
	check(has(A.TIPS, "Bandage x3 given to boris"), "anna: 'Bandage x3 given to boris.'")
	-- live 2026-11-08 ("I give 2, 4 are given"): the giver logs the ids he moved and what the cell held
	local function logged(W, pat)
		for i = #W.LOG, 1, -1 do if W.LOG[i]:find(pat) then return W.LOG[i] end end
		return nil
	end
	local gl = logged(A, "give: 3 item%(s%) of bandage to boris")
	check(gl ~= nil and gl:find("moved 770%-772") ~= nil and gl:find("the cell held 5: 770%-774") ~= nil,
		"the giver's log: N, the section, the ids moved, the cell", tostring(gl))
	deliver_all()
	for id in pairs(ids) do move(id, 2, true) end
	B.INV = { 770, 771, 772 }
	wait(B, 1500)
	check(told(B)[1] == "anna gave you: Bandage x3.", "boris: 'anna gave you: Bandage x3.' (" .. tostring(told(B)[1]) .. ")")
	local rl = logged(B, "gift: item 771 %[bandage%] from anna")
	check(rl ~= nil and rl:find("units 1") ~= nil and rl:find("3 of bandage here: 770%-772") ~= nil,
		"the receiver's log: each gift that came, and what he has of it", tostring(rl))
	-- multi-use items: whole items only
	put(780, "cigarettes", 1) put(781, "cigarettes", 1)
	A.OBJ[780].uses, A.OBJ[781].uses = 2, 3
	for _, id in ipairs({ 780, 781 }) do
		A.OBJ[id].get_remaining_uses = function(obj) return obj.uses end
	end
	A.STACK[780] = { 781 }
	menu(A, 780, 2)
	check(track(A).hi == 2 and number(A) == "x1 (2 uses) / x2 (5 uses)", "multi-use items: number shows objects and uses")
	slide(A, 2)
	check(number(A) == "x2 (5 uses) / x2 (5 uses)", "uses follow the selected objects")
	key(A, DIK.DIK_ESCAPE)
end

-------------------------------------------------------------------------------
-- The existing whole-item channel keeps its sender checks.
-------------------------------------------------------------------------------
section("the receiver: units only from the host, the old gift unchanged")
do
	local H, A, B = setup(2)
	put(920, "ammo_9x19_fmj", 2, 20)
	-- anna claims to be giving on behalf of the host (g) with units: g is only the host's word
	A.coop_economy_core.send("gift", { i = 920, u = 20, g = 0 }, 2)
	deliver_all()
	fire(B, "actor_on_item_take", B.OBJ[920])
	wait(B, 1500)
	check(told(B)[1] == "anna gave you: 9x19 FMJ x20.", "from a client g is ignored: anna named (" .. tostring(told(B)[1]) .. ")")
	put(921, "ammo_9x19_fmj", 2, 5)
	H.coop_economy_core.send("gift", { i = 921, u = "lots", g = 2 }, 2) -- the receiver himself as the giver
	H.coop_economy_core.send("gift", { i = 921, u = 5, g = 77 }, 2) -- nobody
	deliver_all()
	fire(B, "actor_on_item_take", B.OBJ[921])
	wait(B, 3000)
	check(#told(B) == 1 and B.HANDLER_ERRORS == nil, "the receiver or a stranger as g: nothing told")
end

section("texts in both languages, files")
do
	local function uniform_line_ends(text)
		local _, crlf = text:gsub("\r\n", "")
		local _, lf = text:gsub("\n", "")
		return crlf == 0 or crlf == lf
	end
	local EN = {
		st_coop_eco_give_btn = "Give", st_coop_eco_give_whom = "To: %s", st_coop_eco_item_count = "%s x%d",
		st_coop_eco_part_refused = "%s x%d did not reach %s: %s. The rounds are back.",
		st_coop_eco_part_why_far = "too far away", st_coop_eco_part_why_gone = "the player is not in the game",
		st_coop_eco_part_why_rate = "too many gifts at once", st_coop_eco_part_why_box = "the box is no longer yours on the host",
		st_coop_eco_part_why_count = "more rounds than a box holds", st_coop_eco_part_why_spawn = "the host could not make the box",
		st_coop_eco_part_why_bad = "a broken request", st_coop_eco_give_nothing = "There is nothing left to give.",
	}
	local RU = {
		st_coop_eco_give_btn = "\207\229\240\229\228\224\242\252", -- "Peredat" in cp1251
		st_coop_eco_give_to = "\207\229\240\229\228\224\242\252 %s", -- "Peredat %s" in cp1251
		st_coop_eco_item_count = "%s x%d",
	}
	for lang, want in pairs({ eng = EN, rus = RU }) do
		local xml = readfile(ROOT .. "configs/text/" .. lang .. "/st_coop_economy.xml")
		for id, text in pairs(want) do
			local body = xml:match('<string id="' .. id .. '">%s*<text>(.-)</text>')
			check(body == text, lang .. " " .. id .. " = " .. tostring(body))
		end
		check(uniform_line_ends(xml), lang .. ": uniform line ends")
	end
	local rus = readfile(ROOT .. "configs/text/rus/st_coop_economy.xml")
	for id in pairs(EN) do
		check(rus:find('<string id="' .. id .. '">', 1, true) ~= nil, "rus has " .. id)
	end
	local ui = readfile(ROOT .. "configs/ui/ui_coop_give.xml")
	check(ui:find('encoding="windows-1251"', 1, true) ~= nil and not ui:find("[\128-\255]"), "ui_coop_give.xml: ASCII, cp1251 header")
	local buttons = 0
	for _ in ui:gmatch("<btn_") do buttons = buttons + 1 end
	check(buttons == 1 and ui:find("<btn_give", 1, true) ~= nil, "the window has one button: btn_give")
	for _, node in ipairs({ "<coop_give ", "<frame ", "<icon ", "<name ", "<whom ", "<track ", "<num " }) do
		check(ui:find(node, 1, true) ~= nil, "ui_coop_give.xml has " .. node)
	end
	check(not ui:find("cancel", 1, true) and not ui:find("half", 1, true), "no cancel, no quick buttons")
	local scr = readfile(ROOT .. "scripts/coop_economy_give.script")
	-- line 1 is the layer label (CODE_RULES LUA-7), the only non-ASCII line
	local label, body = scr:match("^([^\r\n]*)\r?\n(.*)$")
	check(label == "-- Ядро: без проверок режима (docs/MODES.md)" and body and not body:find("[\128-\255]") and uniform_line_ends(scr),
		"coop_economy_give.script: layer label, ASCII body, uniform line ends")
end

print(string.format("\n%d passed, %d failed", CHECKS - FAILS, FAILS))
os.exit(FAILS == 0 and 0 or 1)
