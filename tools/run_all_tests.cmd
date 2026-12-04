@echo off
rem Run the acceptance suites in docs/MODES.md section 10. The layer and hygiene checks (tools\check_layers.py and
rem tools\check_static.py on one model: check_gates.py --checks) run once, first; a failure stops the run.
rem Python tools run after the native and Lua suites have produced their prerequisites.
rem Run external-input comparisons separately with python -B -m pytest -m external_input tests/tools.
rem The gate writes tests.ok only for green suites, clean and unchanged HEADs, and a fresh Lua runner.
rem COOP_SKIP_LAYERS=1 runs the suites without stamping the result.
rem Exit 0 for passing suites, 1 for suite failures, or 2 if the HEADs cannot be read.
setlocal
set "ROOT=%~dp0.."
for %%I in ("%ROOT%") do set "ROOT=%%~fI"
set "GATES=%ROOT%\temp\gates"
set "STATE=%GATES%\tests.state"
if not exist "%GATES%" mkdir "%GATES%"

python -I "%ROOT%\tools\check_gates.py" --root "%ROOT%" --tests-mark begin > "%STATE%"
if errorlevel 1 (
	type "%STATE%"
	echo [run_all_tests] cannot read the HEAD ids: no run
	exit /b 2
)
type "%STATE%"

set "COOP_LAYERS_CHECKED="
if /i "%COOP_SKIP_LAYERS%"=="1" goto layers_done
python -I "%ROOT%\tools\check_gates.py" --checks --root "%ROOT%"
if errorlevel 1 (
	echo [run_all_tests] the layer and hygiene checks failed ^(above^): no suite runs, no tests.ok
	exit /b 1
)
set "COOP_LAYERS_CHECKED=1"
:layers_done

call "%ROOT%\tools\build_tests.cmd"
set "NRC=%ERRORLEVEL%"
rem The tests of the engine's own LuaJIT (tests\luajit) count as native tests.
call "%ROOT%\tools\test_luajit.cmd"
set "JRC=%ERRORLEVEL%"
if not "%JRC%"=="0" if "%NRC%"=="0" set "NRC=%JRC%"
set "SRC=0"
python -I "%ROOT%\tests\test_s6_hub_paths.py"
if errorlevel 1 set "SRC=1"
python -I "%ROOT%\tests\test_s6_npc_paths.py"
if errorlevel 1 set "SRC=1"
python -I "%ROOT%\tests\test_story_worldstate.py"
if errorlevel 1 set "SRC=1"
python -I "%ROOT%\tests\test_survival_s6_paths.py"
if errorlevel 1 set "SRC=1"
if not "%SRC%"=="0" if "%NRC%"=="0" set "NRC=%SRC%"
rem The Lua suite runs every script variant (a plain install and each build of tools\sets.txt) and records which ran:
rem tests.ok needs that record to name all of them (check_gates.py lua_record_problem).
set "COOP_LUA_RECORD=%GATES%\lua.record"
set "COOP_LUA_VARIANTS="
call "%ROOT%\tools\test_lua.cmd"
set "LRC=%ERRORLEVEL%"
set "COOP_LUA_RECORD="
python -B -m pytest -q -p no:cacheprovider -m "not external_input" "%ROOT%\tests\tools"
set "PRC=%ERRORLEVEL%"
if not "%PRC%"=="0" if "%NRC%"=="0" set "NRC=%PRC%"
echo [run_all_tests] native tests: exit %NRC% (LuaJIT tests: exit %JRC%, engine slices: exit %SRC%, Python tools: exit %PRC%); Lua tests: exit %LRC%

if /i "%COOP_SKIP_LAYERS%"=="1" (
	echo [run_all_tests] ******************************************************************************************
	echo [run_all_tests] COOP_SKIP_LAYERS=1: the layer check was skipped, so this run writes NO tests.ok
	echo [run_all_tests] ******************************************************************************************
	goto done
)
python -I "%ROOT%\tools\check_gates.py" --root "%ROOT%" --tests-mark write --state "%STATE%" --native %NRC% --lua %LRC%

:done
if not "%NRC%"=="0" exit /b 1
if not "%LRC%"=="0" exit /b 1
exit /b 0
