local passed, failed = 0, 0

local function check(name, condition, actual)
	if condition then
		passed = passed + 1
	else
		failed = failed + 1
		print("  FAIL " .. name .. (actual ~= nil and (": " .. tostring(actual)) or ""))
	end
end

local native = coop_native
if type(native) ~= "table" or type(native.gc_debt_kb) ~= "function" then
	print("  FAIL coop_native.gc_debt_kb missing: rebuild the Lua test runner")
	print(string.format("%d passed, %d failed", passed, failed + 1))
	return
end

local debt = native.gc_debt_kb()
check("GC debt is a non-negative integer", type(debt) == "number" and debt >= 0 and debt == math.floor(debt), debt)
check("GC debt is saturated to the Lua C API integer range", debt <= 2147483647, debt)

print(string.format("%d passed, %d failed", passed, failed))
