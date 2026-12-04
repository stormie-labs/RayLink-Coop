local BS = package.config:sub(1, 1)
local OUT = os.getenv("COOP_LUA_OUT") or ("temp" .. BS .. "lua" .. BS .. "out")
local EXE = "temp\\lua\\runlua.exe"
