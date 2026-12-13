-- A table-backed INI with the same checked, zero-based reads as the engine.
return function(config, data)
	config.ini = config
	function config:section_exist(s) return data[s] ~= nil end
	function config:line_count(s)
		local n = 0
		for _ in pairs(data[s]) do n = n + 1 end
		return n
	end
	function config:r_line(s, i)
		if i == 0 then self.cursor = nil end
		local k, v = next(data[s], self.cursor)
		self.cursor = k
		return k ~= nil, k, tostring(v)
	end
	function config:collect_section(s)
		local rows = {}
		local n = self:section_exist(s) and self:line_count(s) or 0
		for i = 0, n - 1 do
			local _, k, v = self:r_line(s, i, "", "")
			rows[k] = v
		end
		return rows
	end
end
