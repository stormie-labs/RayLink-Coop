local function check(cond, what)
	if not cond then error(what) end
end
check(true, "x")
