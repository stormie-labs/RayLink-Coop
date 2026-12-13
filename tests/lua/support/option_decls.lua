-- Anomaly Coop Lua test support: the option declarations of the run's script sets (configs\coop_content_*.ltx of
-- gamedata and of the builds' set folders, tools\sets.txt) for coop_option_class, which lists them through the game's file
-- system in the game. Not shipped.
--   local decls = dofile("tests/lua/support/option_decls.lua")
--   decls.names([folders]) -> { "coop_content_x.ltx", ... }   sorted, one per name
--   decls.use(class_module[, folders])                         coop_option_class reads those files at its next question
--   decls.settings(load) -> coop_settings                      load(name) loads a script: coop_option_class (with the
--                                                              declarations), coop_option_values, coop_option_choice,
--                                                              coop_option_defaults (coop_settings' ui_mcm.set calls it),
--                                                              then coop_settings
local BS = string.char(92)
local M = {}

function M.names(folders)
	folders = folders or set_folders()
	local out, seen = {}, {}
	for _, folder in ipairs(folders) do
		local dir = (folder .. "/configs"):gsub("/", BS)
		local pipe = assert(io.popen('dir /b /a-d "' .. dir .. BS .. 'coop_content_*.ltx" 2>nul'))
		for line in pipe:lines() do
			local name = line:gsub("%s+$", "")
			if name ~= "" and not seen[name:lower()] then
				seen[name:lower()] = true
				out[#out + 1] = name
			end
		end
		pipe:close()
	end
	table.sort(out)
	return out
end

function M.use(class_module, folders)
	assert(type(class_module) == "table" and class_module._test, "option_decls.use: not coop_option_class")
	class_module._test.reset(M.names(folders))
end

function M.settings(load)
	load("coop_mods_core")
	load("coop_settings_snapshot")
	M.use(load("coop_option_class"))
	load("coop_option_values")
	load("coop_option_choice")
	load("coop_option_defaults")
	return load("coop_settings")
end

return M
