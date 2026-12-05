# 2026-11-18, step S0 of docs/plans/2026-11-18-two-modes.md: single player WITHOUT any -coop_ key (regressions R2 and R3 of
# builds 52-54 crossed the line "inside / outside a session"). A new game, a save, a load of that save, one minute alive after
# the load, no error line (coop_zz_sp.script, started by the key -zz_sp <token>).
#   powershell -ExecutionPolicy Bypass -File tools\stand\run_guarded.ps1 -Script sp_smoke.ps1 -Out b57_sp.out -ScriptArgs '-Tag b57'
# The last line is "sp_smoke: PASS" or "sp_smoke: FAIL (<why>)".
param(
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [string]$Tag = 'b57',
    [string]$Faction = 'stalker',
    [string]$Map = 'rookie_village',
    [int]$StepsTimeoutS = 900,
    # 2026-11-25: no audio output on the machine (headphones unplugged: every endpoint Unknown) makes the engine stop at once with
    # "OpenAL: Can't create sound device". -NoSound starts the game with the engine's -nosound key; the run says so in its result.
    [switch]$NoSound
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')  # Write-Stand*, Copy-Stand*, Remove-StandFile: never write through a hard link (TZ R21)
# Tracked in tools\stand (docs/MODES.md section 10): the probes come from this folder; logs and the stand's
# settings kept for the restore go to the repository's temp\stand (ignored: the run history).
$OutDir = Join-Path $PSScriptRoot '..\..\temp\stand'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$cp1251 = [System.Text.Encoding]::GetEncoding(1251)
$exe = Join-Path $Stand 'bin\AnomalyCoopDX11AVX.exe'
if (Get-Process -Name 'AnomalyCoop*', 'RayLinkServer*' -ErrorAction SilentlyContinue) { throw 'a game is running' }
if (-not (Test-Path -LiteralPath (Join-Path $Stand 'appdata_t'))) { throw 'no appdata_t: run tools\stand\auto_world.ps1 -PrepareOnly' }
# Additional errors the run must not show.
$bad = 'SCRIPT ERROR|attempt to |! \[SCRIPT|xr_conditions fail|xr_effects fail|Cannot find saved game'


$token = 'sp' + (Get-Date -Format 'HHmmss')
$profile = New-StandTestProfile $Stand 'fsgame.ltx' 'appdata_t' 'fsgame_s.ltx' 'appdata_s' -ExcludeFiles @('coop_player.key', 'axr_options.ltx') -ExcludeDirs @('savedgames', 'logs', 'raylink', 'screenshots') -EditUser {
    param([string[]]$SeedLines)
    # An unattended game must keep running and pass the load screen without a keypress.
    @($SeedLines | Where-Object { $_ -notmatch '^\s*(g_always_active|keypress_on_start)\s' }) +
        'g_always_active on' + 'keypress_on_start off'
}
$data = $profile.Appdata
$log = Join-Path $data ('logs\xray_' + $env:USERNAME + '.log')
Remove-StandFile -Path $log
$saves = Join-Path $data 'savedgames'
if (Test-Path -LiteralPath $saves) { Get-ChildItem -LiteralPath $saves -Filter 'zz_sp_smoke*' | ForEach-Object { Remove-StandFile -Path $_.FullName } }
$scripts = Join-Path $Stand 'gamedata\scripts'
Get-ChildItem -LiteralPath $scripts -Filter 'coop_zz_*.script' | ForEach-Object { Remove-StandFile -Path $_.FullName }
Copy-StandFile -From (Join-Path $PSScriptRoot 'coop_zz_sp.script') -To (Join-Path $scripts 'coop_zz_sp.script')
Get-ChildItem -LiteralPath $Stand -Filter 'zz_sp_*.txt' | ForEach-Object { Remove-StandFile -Path $_.FullName }

$opt = Join-Path $Stand 'gamedata\configs\axr_options.ltx'
$optKeep = Join-Path $OutDir 'axr_options.before_sp.ltx'
if (-not (Test-Path -LiteralPath $optKeep)) { Copy-Item -LiteralPath $opt -Destination $optKeep }
$kit = Get-StandStartKit (Join-Path $Stand 'gamedata\configs\items\settings\new_game_loadouts.ltx') $Faction
if (-not $kit.Loadout) { throw "no free kit for faction '$Faction'" }
$lines = [System.Collections.Generic.List[string]]::new()
$lines.AddRange([string[]][System.IO.File]::ReadAllLines($opt, $cp1251))
$start = $lines.FindIndex([Predicate[string]] { param($l) $l -match '^\[character_creation\]' })
if ($start -ge 0) {
    $end = $lines.FindIndex($start + 1, [Predicate[string]] { param($l) $l -match '^\[' })
    if ($end -lt 0) { $end = $lines.Count }
    $lines.RemoveRange($start, $end - $start)
}
$lines.Add('[character_creation]')
$lines.Add('new_game_difficulty = 1')
$lines.Add('new_game_economy = 1')
$lines.Add('new_game_economy_treasure = 1')
$lines.Add('new_game_story_mode = true')
$lines.Add('new_game_character_name = Loner')
$lines.Add("new_game_faction = $Faction")
$lines.Add("new_game_loadout = $($kit.Loadout)")
$lines.Add("new_game_map = $Map")
if ($kit.Money) { $lines.Add("new_game_money = $($kit.Money)") }
Write-StandLines -Path $opt -Lines $lines -Encoding $cp1251

$game = $null
$why = ''
try {
    # no -coop_ key: the plain single player game of the stand's exe
    $game = Start-Process -FilePath $exe -WorkingDirectory $Stand -PassThru -ArgumentList "-fsltx fsgame_s.ltx -zz_sp $token -silent_error_mode$(if ($NoSound) { ' -nosound' } else { '' }) -start server(all/single/alife/new) client(localhost)"
    $null = $game.Handle
    Write-Host "game pid $($game.Id)"
    if ($NoSound) { Write-Host 'sound: off (-nosound): the run checks no sound' }
    if (-not ([bool](Wait-StandLogLine $log '\[sp\] the steps start' ([datetime]::UtcNow.AddSeconds(900)) -PollMs 2000 -Processes $game))) { throw 'the new game did not start' }
    Write-Host ("in the new game ({0:HH:mm:ss})" -f (Get-Date))
    if (-not ([bool](Wait-StandLogLine $log '\[sp\] load zz_sp_smoke asked' ([datetime]::UtcNow.AddSeconds(180)) -PollMs 2000 -Processes $game))) { throw 'the save and the load were not asked' }
    if (-not ([bool](Wait-StandLogLine $log '\[sp\] after the load' ([datetime]::UtcNow.AddSeconds(600)) -PollMs 2000 -Processes $game))) { throw 'the save did not load' }
    Write-Host ("the save is loaded ({0:HH:mm:ss})" -f (Get-Date))
    if (-not ([bool](Wait-StandLogLine $log '\[sp\] done' ([datetime]::UtcNow.AddSeconds(180)) -PollMs 2000 -Processes $game))) { throw 'the game did not live 60 s after the load' }
    $alive = -not $game.HasExited
    Write-Host "steps done; game alive $alive"
    if (-not $alive) { $why = 'the game ended' }
    $saved = Test-Path -LiteralPath (Join-Path $saves 'zz_sp_smoke.scop')
    Write-Host "save file: $saved"
    if (-not $saved -and -not $why) { $why = 'no save file' }
    if (-not $why -and (Select-StandLogLine $log $bad | Select-Object -First 1)) { $why = 'error lines in the log' }
}
catch {
    $why = "$_"
    if ($game -and $game.HasExited) { Write-Host ("the game ended by itself: exit code {0} (0x{0:X8})" -f $game.ExitCode) }
    Write-Host "! $why"
}
finally {
    if ($why -and $game -and -not $game.HasExited) {
        # b57i: a forced stop left the log cut 1 s after the steps start, so nothing told a hang from a game that ran on.
        # On a failure the game is asked to close first (WM_CLOSE flushes its log); the CPU it burns says busy or waiting.
        $game.Refresh(); $cpu0 = $game.TotalProcessorTime
        Start-Sleep -Seconds 5
        $game.Refresh(); $cpu1 = $game.TotalProcessorTime
        Write-Host ("the game is still running: {0:N1} s of CPU in 5 s, responding {1}" -f ($cpu1 - $cpu0).TotalSeconds, $game.Responding)
        $null = $game.CloseMainWindow()
        if ($game.WaitForExit(20000)) { Write-Host 'closed on WM_CLOSE (its log is complete)' }
        else { Write-Host '! did not close on WM_CLOSE in 20 s: the main thread does not take window messages' }
    }
    $stuck = @(Stop-StandClients $game -WaitMs 15000)
    if ($stuck) { Write-Host "! stand process $stuck did not stop in 15 s" }
    Start-Sleep -Seconds 3
    Get-Process -Name 'AnomalyCoop*' -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($Stand, [StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { Write-Host "! left running: $($_.Id), stopped"; Stop-Process -Id $_.Id -Force }
    if (Test-Path -LiteralPath $log) { Copy-Item -LiteralPath $log -Destination (Join-Path $OutDir "${Tag}_sp.log") -Force }
    Get-ChildItem -LiteralPath $scripts -Filter 'coop_zz_*.script' | ForEach-Object { Remove-StandFile -Path $_.FullName }
    Get-ChildItem -LiteralPath $Stand -Filter 'zz_sp_*.txt' | ForEach-Object { Remove-StandFile -Path $_.FullName }
    Copy-StandFile -From $optKeep -To $opt
}
Write-Host '--- the probe ---'
Show-StandLogLines $log '\[sp\]' 40 -MaxChars 420
Write-Host '--- errors ---'
Show-StandLogLines $log $bad 30
if ($why) { Write-Host "sp_smoke: FAIL ($why)" } else { Write-Host 'sp_smoke: PASS' }
