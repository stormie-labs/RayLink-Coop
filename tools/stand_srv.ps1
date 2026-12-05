# The server stand (SS of docs/MODES.md section 10): HEAD's gamedata deployed first (tools\stand\stand_head.py; refused
# while a working tree has product changes), then the server scenarios of tools\stand (tracked; ded_check is
# tools\ded_check.ps1) through tools\stand\run_guarded.ps1 on the stand C:\RayLinkGames\stands\gamma-dev, each scenario's
# output judged (its pass lines present; no FATAL ERROR / LUA error / lower-case Lua stack traceback / "! [coop" line outside the
# allow-list of tools\stand_common.ps1). All passed: the mark temp\gates\srv.ok (both HEAD ids, the exe's SHA-256, the
# time, the digests of the scenario files and of the deployed gamedata) that tools\check_gates.py demands for server /
# Core changes.
#   powershell -ExecutionPolicy Bypass -File tools\stand_srv.ps1 [-Tag b57] [-Only ded_check,base_server] [-NoMark]
#     [-Kind anomaly -Stand <a stand of tools\anomaly_stand.py>] [-DryRun]
# -Only runs a part and never writes the mark. -Kind anomaly runs the scenarios whose Kinds name it on a plain Anomaly
# stand and writes temp\gates\srv_anomaly.ok instead (check_gates.KIND_SCENARIOS).
# Exit code 0 = PASS. About 20-30 minutes.
param(
    [string]$Tag = 'b57',
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [string[]]$Only,
    [switch]$NoMark,
    # the stand's build: gamma (the launcher's G.A.M.M.A. stand, the default) or anomaly (a plain install that
    # tools\anomaly_stand.py made; -Stand is required, its scenarios are those whose Kinds name it)
    [ValidateSet('gamma', 'anomaly')][string]$Kind = 'gamma',
    # print the commands and paths of the run (deploy, each scenario, check, mark) and touch nothing
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$env:RAYLINK_STAND_KIND = $Kind  # read by stand_common.ps1 below and inherited by every scenario process
. (Join-Path $PSScriptRoot 'stand_common.ps1')
Assert-StandRootGiven $PSBoundParameters.ContainsKey('Stand')

$alive = 'server alive \d+ s after the request: True'
$scenarios = @(
    @{ Name = 'ded_check'; Script = '..\ded_check.ps1'; Args = '-World new'; TagArg = $false; StandArg = '-GameDir'; Pass = @('(?m)^PASS\s*$'); Bad = @(); Kinds = @('gamma', 'anomaly') },
    @{ Name = 'base_server'; Script = 'base_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('the client is in the world', $alive); Bad = @("^! the client's steps did not end", '^! the server did not quit'); Kinds = @('gamma', 'anomaly') },
    @{ Name = 'carry_server'; Script = 'carry_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('the client is in the world', $alive); Bad = @("^! the client's steps did not end", '^! the server did not quit') },
    @{ Name = 'taskboard_ws'; Script = 'taskboard_ws.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('the client is in the world', $alive, '(?m)^taskboard_ws: PASS$'); Bad = @('^! the board answer did not come', '^! the server did not quit') },
    @{ Name = 'phantoms_server'; Script = 'phantoms_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('the client is in the world', $alive, 'phantoms: PASS'); Bad = @("^! the client's steps did not end", '^! the server did not quit', 'phantoms: FAIL') },
    @{ Name = 'allymark_server'; Script = 'allymark_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^allymark: PASS$'); Bad = @('^allymark: FAIL\b') },
    @{ Name = 'companions_server'; Script = 'companions_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^companions_server: PASS$'); Bad = @('^companions_server: FAIL\b') },
    @{ Name = 'weather_server'; Script = 'weather_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^weather_server: PASS$'); Bad = @('^weather_server: FAIL\b') },
    @{ Name = 'cover_server'; Script = 'cover_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^cover_server: PASS$'); Bad = @('^cover_server: FAIL\b') },
    @{ Name = 'ms_crash_server'; Script = 'ms_crash_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^ms_crash_server: PASS$'); Bad = @('^ms_crash_server: FAIL\b') },
    @{ Name = 'save_handover_server'; Script = 'save_handover_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^save_handover_server: PASS$'); Bad = @('^save_handover_server: FAIL\b') },
    @{ Name = 'creator10_server'; Script = 'creator10_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^creator10_server: PASS$'); Bad = @('^creator10_server: FAIL\b') },
    @{ Name = 'feed_server'; Script = 'feed_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^feed: PASS$'); Bad = @('^feed: FAIL\b') },
    @{ Name = 'vehicle_server'; Script = 'vehicle_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^vehicle_server: PASS$'); Bad = @('^vehicle_server: FAIL\b') },
    @{ Name = 'progress_server'; Script = 'progress_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Bad = @('^progress_server: FAIL\b'); Pass = @(
        '\[progress-stand\] client walked 15 steps, 300\.0 m', '\[progress-stand\] client searched id=\d+ xp=',
        '\[progress-stand\] keeper facts .*step_m=(?:[1-9]\d*\.\d|0\.[1-9]) corpse_search=[1-9]\d* rank=veteran', '(?m)^progress_server: PASS$'
    ) },
    # the player paths (tools\stand\player_paths.ps1): each fails on its "! <symptom>" lines
    @{ Name = 'bolts_server'; Script = 'bolts_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^bolts_server: PASS$'); Bad = @('^! ', '^bolts_server: FAIL\b'); Kinds = @('gamma', 'anomaly') },
    @{ Name = 'throw_server'; Script = 'throw_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^throw_server: PASS$'); Bad = @('^! ', '^throw_server: FAIL\b'); Kinds = @('gamma', 'anomaly') },
    @{ Name = 'skinning_server'; Script = 'skinning_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^skinning_server: PASS$'); Bad = @('^! ', '^skinning_server: FAIL\b') },
    @{ Name = 'hits_server'; Script = 'hits_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^hits_server: PASS$'); Bad = @('^! ', '^hits_server: FAIL\b'); Kinds = @('gamma', 'anomaly') },
    @{ Name = 'sidor_board_server'; Script = 'sidor_board_server.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand'; Pass = @('(?m)^sidor_board_server: PASS$'); Bad = @('^! ', '^sidor_board_server: FAIL\b'); Kinds = @('gamma', 'anomaly') }
)
$code = Invoke-Stand -Mode 'srv' -Scenarios $scenarios -Tag $Tag -Stand $Stand -Only $Only -NoMark:$NoMark -DryRun:$DryRun
exit $code
