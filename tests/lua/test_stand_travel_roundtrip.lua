local path = "tools/stand/coop_zz_travel_roundtrip.script"
local command, map, live, now = "", "l01_escape", true, 0
local jumps, votes = 0, 0

local function player(role)
    local stash, lines = {}, {}
    local function reload()
        local tick
        local env = setmetatable({
            command_line = function() return "-coop_probe " .. role end,
            RegisterScriptCallback = function(name, fn)
                if name == "actor_on_update" then tick = fn end
            end,
            getFS = function() return { update_path = function() return "step" end } end,
            io = { open = function()
                return { read = function() return command end, close = function() end }
            end },
            time_global = function() return now end,
            db = { actor = {} },
            level = { name = function() return map end },
            coop = {
                is_live = function() return live end,
                stash_get = function(k) return stash[k] end,
                stash_set = function(k, v) stash[k] = v return true end,
            },
            get_console = function() return { execute = function(_, cmd)
                if cmd == "coop_transition_confirm" then
                    assert(role == "ag")
                    votes = votes + 1
                end
            end } end,
            JumpToLevel = function(goal)
                assert(role == "h" and goal ~= map)
                jumps = jumps + 1
                return true
            end,
            printf = function(fmt, ...) lines[#lines + 1] = string.format(fmt, ...) end,
        }, { __index = _G })
        setfenv(assert(loadfile(path)), env)()
        env.on_game_start()
        return function() now = now + 2500 tick() end
    end
    return { reload = reload, lines = lines }
end

local host, guest = player("h"), player("ag")
local function update()
    host.reload()()
    guest.reload()()
end
for step = 1, 4 do
    local goal = map == "l01_escape" and "l02_garbage" or "l01_escape"
    local id = "run=T_1-a step=" .. step .. " from=" .. map .. " to=" .. goal
    command = id .. " prepare"
    update()
    update()
    assert(jumps == step - 1 and votes == step - 1)
    command = id .. " go"
    update()
    host.reload()()
    assert(jumps == step and votes == step)
    map = goal
    update()
    command = id .. " finish"
    live = false
    update()
    assert(#host.lines == 2 * step - 1 and #guest.lines == 2 * step - 1)
    live = true
    update()
    update()
    for _, p in ipairs({ host, guest }) do
        assert(#p.lines == 2 * step)
        assert(p.lines[2 * step - 1] == "[travel-step] " .. id .. " edge=begin")
        assert(p.lines[2 * step] == "[travel-step] " .. id .. " edge=arrived")
    end
end
print("1 passed, 0 failed")
