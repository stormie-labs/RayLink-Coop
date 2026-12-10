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

local profile_settings = {
	{"r__svp_supersample", "1.0", "1.7"},
	{"r__svp_adaptive_res", "1.0", "1.2"},
	{"r__svp_adaptive_grow", "0", "1"},
	{"r__svp_lod", "1.0", "0.5"},
	{"r__svp_cull", "1", "0"},
	{"r__svp_cull_ssa", "4.0", "2.0"},
	{"r__svp_light_cull", "1", "0"},
	{"r__svp_grass_cull", "1", "0"},
	{"r__svp_skip_ssr", "2", "0"},
	{"r__svp_skip_volumetric", "1", "0"},
	{"r__svp_skip_motionblur", "1", "0"},
	{"r__svp_sss_sun", "0", "1"},
	{"r__svp_bloom", "0", "1"},
}

local function run_profile(supported, rejected)
	local values = {r__pp_lean = "1", r__cp_scale_region = "0"}
	for _, entry in ipairs(profile_settings) do
		if supported then values[entry[1]] = entry[3] end
	end
	local stored = {}
	local errors = {}
	local enabled = false
	local advanced_rows = {
		{type = "title", text = "ui_mm_header_effects"},
		{id = "dof_enable", type = "check"},
	}
	local advanced = {id = "advanced", gr = advanced_rows}
	local basic = {id = "basic", gr = {}}
	local config = {
		r_value = function(_, _, key) return stored[key] end,
		w_value = function(_, _, key, value) stored[key] = value end,
		remove_line = function(_, _, key) stored[key] = nil end,
		save = function() end,
	}
	local env = setmetatable({
		get_console = function()
			return {get_string = function(_, id) return values[id] end}
		end,
		exec_console_cmd = function(command_line)
			if command_line == "cfg_save" then return end
			local id, value = string.match(command_line, "^(%S+)%s+(.+)$")
			assert(id and values[id] ~= nil, command_line)
			if id ~= rejected then values[id] = value end
		end,
		printf = function(format, ...)
			errors[#errors + 1] = string.format(format, ...)
		end,
		options_modded_exes = {GROUP = {id = "modded_exes"}},
		axr_main = {config = config},
		ui_options = {
			options = {},
			for_renderer = function() return true end,
			get_opt_table = function() end,
			get = function() return enabled end,
		},
	}, {__index = _G})
	env.ui_options.init_opt_base = function()
		env.ui_options.options = {{id = "video", gr = {basic, advanced}}}
	end
	setfenv(extension, env)()
	env.on_xml_read()
	env.ui_options.init_opt_base()

	local profile
	for _, row in ipairs(advanced_rows) do
		if row.id == "svp_performance_profile" then profile = row end
	end
	if not supported then
		assert(not profile)
		return
	end

	assert(profile and profile.def == false and profile.functor)
	enabled = true
	profile.functor[1]()
	if rejected then
		for _, entry in ipairs(profile_settings) do
			assert(values[entry[1]] == entry[3])
			assert(stored[entry[1]] == nil)
		end
		assert(#errors == 1 and string.find(errors[1], rejected, 1, true))
		assert(values.r__pp_lean == "1" and values.r__cp_scale_region == "0")
		return
	end

	for _, entry in ipairs(profile_settings) do
		assert(tonumber(values[entry[1]]) == tonumber(entry[2]))
		assert(stored[entry[1]] == entry[3])
	end
	enabled = false
	profile.functor[1]()
	for _, entry in ipairs(profile_settings) do
		assert(values[entry[1]] == entry[3])
		assert(stored[entry[1]] == nil)
	end
	assert(values.r__pp_lean == "1" and values.r__cp_scale_region == "0")
end

run_profile(false)
run_profile(true)
run_profile(true, "r__svp_bloom")
print("== 7 passed, 0 failed")
