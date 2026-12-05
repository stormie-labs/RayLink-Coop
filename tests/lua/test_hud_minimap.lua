-- The team panel never covers the minimap: coop_hud_layout.avoid_minimap, the one placement rule (rects in, place out).
-- Rects are units of 1024x768. The minimap rects below are the stock top-left minimap of vanilla Anomaly as its XML puts
-- it (a round map of a fixed share of the screen height: across it shrinks with kx), and G.A.M.M.A.'s bottom-right one.
-- The panel's sizes are the Visor's (coop_core_hud V: 248 px wide, rows 58 px apart, 42 px high, px at 1080).
-- Run: tools\test_lua.cmd hud_minimap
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
local function near(a, b, eps) return type(a) == "number" and type(b) == "number" and math.abs(a - b) <= (eps or 1e-6) end

-- The Visor panel at the top left is the place G.A.M.M.A.'s layer declares (its DLTX file over the common ltx): the
-- common default stands at the top right (test_hud_party_skin).
local function ltx(paths)
	local data = {}
	for _, path in ipairs(paths) do
		local fh = assert(io.open(path, "rb"))
		local text = fh:read("*a")
		fh:close()
		local sec
		for line in text:gmatch("[^\r\n]+") do
			line = line:gsub(";.*$", "")
			local s = line:match("^%s*!?%[([%w_]+)%]")
			if s then
				sec = s
				data[sec] = data[sec] or {}
			elseif sec then
				local k, v = line:match("^%s*([%w_%$]+)%s*=%s*(.-)%s*$")
				if k then data[sec][k] = v end
			end
		end
	end
	return {
		section_exist = function(_, s) return data[s] ~= nil end,
		line_exist = function(_, s, k) return data[s] ~= nil and data[s][k] ~= nil end,
		r_string = function(_, s, k) return data[s][k] end,
	}
end

local env = setmetatable({}, { __index = _G })
env._G = env
env.ini_sys = ltx({ "gamedata/configs/mod_system_coop.ltx", "gamedata_gamma/configs/mod_system_coop_hud_gamma.ltx" })
local chunk = assert(loadfile("gamedata/scripts/coop_hud_layout.script"))
setfenv(chunk, env)
chunk()
local avoid = env.avoid_minimap
check(type(avoid) == "function", "coop_hud_layout.avoid_minimap exists")
if type(avoid) ~= "function" then
	print(("== %d passed, %d failed"):format(PASSES, FAILS))
	os.exit(1)
end
local L = env.get()
check(L.team_corner == "left" and L.team_skin == "visor" and L.team_top == 20, "the G.A.M.M.A. layer's place: top left, 20")
local GAP = L.team_minimap_gap
check(GAP and GAP > 0, "a gap to keep from the minimap (" .. tostring(GAP) .. ")")

local U = 768 / 1080
local ROW_H = 42 * U
local PITCH = 58 * U
local COMPACT = 46 * U
local ASPECTS = { { "4:3", 4 / 3 }, { "16:9", 16 / 9 }, { "21:9", 64 / 27 } }

local function kx_of(aspect) return 1024 / (768 * aspect) end
-- the panel of n rows as coop_core_hud lays it out by default
local function panel(kx, n)
	local pitch = n > 7 and COMPACT or PITCH
	return { x = L.team_x * kx, y = L.team_top, w = 248 * U * kx, h = (n - 1) * pitch + ROW_H }
end
local function area(kx) return { l = 0, t = 0, r = 512 - L.arc_r * kx, b = L.team_bottom } end
-- stock vanilla: frame and background at the top left, 0.38 of the height high, its width the height times kx
local function minimap_top_left(kx) return { l = 4, t = 4, r = 4 + 292 * kx, b = 196 } end
-- G.A.M.M.A.: bottom right, 0.1218 of the height from the right edge to the centre
local function minimap_bottom_right(kx) return { l = 1024 - 210 * kx, t = 520, r = 1024 - 2 * kx, b = 764 } end

local function overlaps(x, y, p, mm)
	return x < mm.r and x + p.w > mm.l and y < mm.b and y + p.h > mm.t
end

print("== minimap hidden or off: the panel stays where it stands")
for _, a in ipairs(ASPECTS) do
	local kx = kx_of(a[2])
	local p = panel(kx, 3)
	local x, y, h = avoid(p, nil, area(kx), GAP)
	check(x == p.x and y == p.y and h == p.h, a[1] .. ": no minimap, default place")
end

print("== minimap bottom right (G.A.M.M.A.): no overlap, the panel stays top left")
for _, a in ipairs(ASPECTS) do
	local kx = kx_of(a[2])
	local p = panel(kx, 7)
	local x, y, h = avoid(p, minimap_bottom_right(kx), area(kx), GAP)
	check(x == p.x and y == p.y and h == p.h, a[1] .. ": default place")
end

print("== minimap top left (vanilla): directly under it")
for _, a in ipairs(ASPECTS) do
	local kx = kx_of(a[2])
	local mm = minimap_top_left(kx)
	local p3 = panel(kx, 3)
	check(overlaps(p3.x, p3.y, p3, mm), a[1] .. ": the default place covers the minimap (the report)")
	for _, n in ipairs({ 1, 3, 7 }) do
		local p = panel(kx, n)
		local x, y, h = avoid(p, mm, area(kx), GAP)
		check(x == p.x and near(y, mm.b + GAP) and h == p.h and not overlaps(x, y, p, mm),
			("%s, %d rows: under the minimap at y %.1f, x kept, the full height"):format(a[1], n, y))
	end
end

print("== a panel taller than the space under the minimap")
do
	-- 15 rows at the compact pitch: 488 units, under the minimap only 386 are left above team_bottom
	for _, a in ipairs(ASPECTS) do
		local kx = kx_of(a[2])
		local mm, p = minimap_top_left(kx), panel(kx, 15)
		p.min_h = 15 * ROW_H
		check(mm.b + GAP + p.h > L.team_bottom, a[1] .. ": too tall for the place under the minimap")
		local x, y, h = avoid(p, mm, area(kx), GAP)
		check(not overlaps(x, y, { w = p.w, h = h }, mm), a[1] .. ": off the minimap")
		if mm.r + GAP + p.w <= area(kx).r then
			-- room beside it, left of the compass arc: the whole panel there
			check(near(x, mm.r + GAP) and y == p.y and h == p.h,
				("%s: beside the minimap, left of the compass (x %.1f), the full height"):format(a[1], x))
		else
			-- no room beside it either (the compass): under it, closed up to the height left above team_bottom
			check(x == p.x and near(y, mm.b + GAP) and h < p.h and near(h, math.max(p.min_h, L.team_bottom - mm.b - GAP)),
				("%s: under the minimap, %.1f of %.1f high"):format(a[1], h, p.h))
		end
	end
	local k21 = kx_of(64 / 27)
	check(minimap_top_left(k21).r + GAP + panel(k21, 15).w <= area(k21).r, "21:9 has room beside the minimap")
	local k43 = kx_of(4 / 3)
	check(minimap_top_left(k43).r + GAP + panel(k43, 15).w > area(k43).r, "4:3 has none")
end

print("== the panel hanging from the bottom and a minimap at the bottom left: over it")
do
	local kx = kx_of(16 / 9)
	local mm = { l = 4, t = 520, r = 4 + 292 * kx, b = 764 }
	local h0 = 2 * PITCH + ROW_H
	local p = { x = L.team_x * kx, y = L.team_bottom - h0, w = 248 * U * kx, h = h0 }
	local x, y, h = avoid(p, mm, { l = 0, t = 0, r = 1024, b = 768 }, GAP)
	check(x == p.x and near(y + h, mm.t - GAP) and h == h0, ("above the minimap, bottom at %.1f"):format(y + h))
end

print("== whatever the minimap's place and the rows, the panel never covers it")
do
	local bad, cases = 0, 0
	for _, a in ipairs(ASPECTS) do
		local kx = kx_of(a[2])
		for _, n in ipairs({ 1, 7, 15 }) do
			local p = panel(kx, n)
			p.min_h = n * ROW_H
			for mx = 0, 1024 - 100, 32 do
				for my = 0, 768 - 100, 32 do
					local mm = { l = mx, t = my, r = mx + 292 * kx, b = my + 192 }
					local x, y, h = avoid(p, mm, area(kx), GAP)
					cases = cases + 1
					if overlaps(x, y, { w = p.w, h = h }, mm) or h < p.min_h - 1e-9 then bad = bad + 1 end
				end
			end
		end
	end
	check(bad == 0, ("no place over the minimap, no rows over each other (%d bad of %d)"):format(bad, cases))
end

print(("== %d passed, %d failed"):format(PASSES, FAILS))
if FAILS > 0 then os.exit(1) end
