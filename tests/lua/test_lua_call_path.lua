-- Anomaly Coop: luafn::call_path (engine/src/xrCoop/coop_lua_fn.h), the protected call of a function by a dotted path such as
-- coop.progress.community_ok, on the engine's own LuaJIT through the runner's module coop_native (tests/lua/native_coop.cpp,
-- coop_native.fn_call_path, no message handler as the engine's progress check calls it). The lookup, the call and the stack each
-- answer as the progress check reads them: missing (no table on the way, no function, a lookup that raises), a Lua error, or the
-- first result as the function returned it. Run: tools\test_lua.cmd lua_call_path
local PASSES, FAILS = 0, 0

local function check(name, cond, extra)
	if cond then
		PASSES = PASSES + 1
	else
		FAILS = FAILS + 1
		print("  FAIL " .. name .. (extra and (": " .. tostring(extra)) or ""))
	end
end

local N = coop_native
if type(N) ~= "table" or type(N.fn_call_path) ~= "function" then
	print("  FAIL coop_native.fn_call_path missing: temp\\lua\\runlua.exe predates tests\\lua\\native_coop.cpp, rebuild it "
		.. "with set LUA_REBUILD=1 & tools\\test_lua.cmd")
	print(string.format("%d passed, %d failed", PASSES, FAILS + 1))
	return
end

local seen = nil
coop_path_test = {
	inner = {
		args = function(...) seen = { n = select("#", ...), ... }; return true end,
		yes = function() return true end,
		no = function() return false end,
		none = function() end,
		two = function() return "first", "second" end,
		boom = function() error("kaboom") end,
		text = "not a function",
	},
	number = 7,
}

do
	local ok, v = N.fn_call_path("coop_path_test.inner.args", 5, "actor_stalker", 3, 1234)
	check("a nested function runs", ok == true and v == true, tostring(v))
	check("its arguments keep their order", seen and seen.n == 4 and seen[1] == 5 and seen[2] == "actor_stalker" and seen[3] == 3
		and seen[4] == 1234, seen and seen.n)
	local top = select("#", N.fn_call_path("coop_path_test.inner.yes"))
	check("success answers two values", top == 2, top)
end

do
	local ok, v = N.fn_call_path("coop_path_test.inner.yes")
	check("true comes back as true", ok == true and v == true, tostring(v))
	ok, v = N.fn_call_path("coop_path_test.inner.no")
	check("false comes back as false", ok == true and v == false, tostring(v))
	ok, v = N.fn_call_path("coop_path_test.inner.none")
	check("no result comes back as nil", ok == true and v == nil, tostring(v))
	ok, v = N.fn_call_path("coop_path_test.inner.two")
	check("only the first result is read", ok == true and v == "first", tostring(v))
end

do
	local ok, kind, why, err = N.fn_call_path("coop_path_test.inner.boom")
	check("a raising function is a lua_error", ok == false and kind == "lua_error", kind)
	check("the error carries its message", type(err) == "string" and err:find("kaboom", 1, true) ~= nil, err)
	check("no handler: no traceback", type(err) == "string" and err:find("stack traceback", 1, true) == nil, err)
	check("the reason is the first line", type(why) == "string" and why:find("kaboom", 1, true) ~= nil, why)
end

do
	local ok, kind, why, err = N.fn_call_path("coop_no_such_root.inner.fn")
	check("no root: missing", ok == false and kind == "missing" and err == "coop_no_such_root: nil", err)
	check("no root: reason", why == "missing (coop_no_such_root: nil)", why)
	ok, kind, why, err = N.fn_call_path("coop_path_test.absent.fn")
	check("no middle table: missing", ok == false and kind == "missing" and err == "coop_path_test.absent: nil", err)
	ok, kind, why, err = N.fn_call_path("coop_path_test.number.fn")
	check("a middle link that is no table: missing", ok == false and kind == "missing" and err == "coop_path_test.number: number",
		err)
	ok, kind, why, err = N.fn_call_path("coop_path_test.inner.nothing")
	check("no function: missing", ok == false and kind == "missing" and err == "coop_path_test.inner.nothing: nil", err)
	ok, kind, why, err = N.fn_call_path("coop_path_test.inner.text")
	check("not a function: missing", ok == false and kind == "missing" and err == "coop_path_test.inner.text: string", err)
	ok, kind = N.fn_call_path("coop_path_test.inner")
	check("a table at the end: missing", ok == false and kind == "missing", kind)
end

do
	-- a link whose read raises (an __index that errors): the lookup is protected and answers missing, as nothing to call
	local raising = setmetatable({}, { __index = function() error("index raised") end })
	coop_path_test.raising = raising
	local ok, kind, _, err = N.fn_call_path("coop_path_test.raising.fn")
	coop_path_test.raising = nil
	check("a raising lookup is missing", ok == false and kind == "missing", kind)
	check("its error is kept", type(err) == "string" and err:find("index raised", 1, true) ~= nil, err)
end

do
	-- the stack is left as it was, whatever the answer: fn_call_path raises "stack not restored" otherwise
	local balanced = pcall(function()
		for i = 1, 200 do
			N.fn_call_path("coop_path_test.inner.args", i, 1)
			N.fn_call_path("coop_path_test.inner.boom")
			N.fn_call_path("coop_path_test.absent.fn")
			N.fn_call_path("coop_path_test.inner.text")
			N.fn_call_path("coop_no_such_root.fn")
		end
	end)
	check("every answer restores the stack", balanced)
	local ok, v = N.fn_call_path("coop_path_test.inner.yes")
	check("no stack left behind", ok == true and v == true, tostring(v))
end

print(string.format("%d passed, %d failed", PASSES, FAILS))
