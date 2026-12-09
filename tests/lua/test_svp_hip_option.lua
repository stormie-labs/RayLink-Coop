local command = "r__svp_lens_shooter_hip"
local extension = assert(loadfile("engine/gamedata/scripts/ui_options_modded_exes.script"))
local function run(supports_command)
	local rows = {
		{type = "title", text = "ui_mm_header_lighting"},
		{type = "title", text = "ui_mm_header_effects"},
		{id = "dof_enable", type = "check"},
	}
	local env = setmetatable({
		get_console = function()
			return {get_string = function(_, id)
				if supports_command and id == command then return "0" end
			end}
		end,
		options_modded_exes = {GROUP = {id = "modded_exes"}},
		ui_options = {
			options = {},
			for_renderer = function() return true end,
			get_opt_table = function() end,
		},
	}, {__index = _G})
	env.ui_options.init_opt_base = function()
		env.ui_options.options = {{id = "video", gr = {{id = "advanced", gr = rows}}}}
	end
	setfenv(extension, env)()
	env.on_xml_read()
	env.ui_options.init_opt_base()
	if supports_command then
		assert(rows[3].id == "svp_hip_lens" and rows[3].cmd == command)
		assert(rows[3].type == "check" and rows[3].val == 1 and rows[3].bool_to_num)
		assert(#rows == 4 and rows[4].id == "dof_enable")
	else
		assert(#rows == 3 and rows[3].id == "dof_enable")
	end
end
run(true)
run(false)

local pip_page = assert(loadfile("engine/gamedata/scripts/options_modded_exes_pip.script"))
local function check_pip_page(supported)
	local env = {
		this = nil,
		options_builder = {
			import_into = function(target)
				target.page = function(rows) return rows end
				target.line = function(args) return args end
				target.list = function(args)
					local content = args.content
					args.content = {function() return content end}
					return args
				end
				target.track = function(args) return args end
			end,
		},
		get_console = function()
			return {get_variable_bounds = function(_, id)
				if supported and id == "r__svpscope" then return {max = 2} end
				return {}
			end}
		end,
	}
	env.this = env
	setmetatable(env, {__index = _G})
	setfenv(pip_page, env)()
	if not supported then
		assert(#env.PAGE == 2 and env.PAGE[1].id == "pip")
		return
	end
	local option = env.PAGE[2]
	assert(option.id == "r__svpscope")
	local values = option.content[1]()
	assert(values[1][1] == "0" and values[1][2] == "OFF")
	assert(values[2][1] == "2" and values[2][2] == "ON")
end
check_pip_page(true)
check_pip_page(false)
print("== 4 passed, 0 failed")
