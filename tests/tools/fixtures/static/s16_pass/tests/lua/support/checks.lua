local function check(cond, what)
	if not cond then error(what) end
end
return { check = check }
