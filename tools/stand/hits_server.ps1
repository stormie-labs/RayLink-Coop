# Server: the hits the player's rifle needs to kill a pseudodog equal single player's. One rifle (wpn_ak74) and one ammo
# (ammo_5.45x39_fmj) from a debug spawn; the shooter then moves (the debug's tp) away from the NPCs of his start to a spot with
# nobody within 100 m; a pseudodog_normal from a debug spawn 15 m away on level ground, held still where the hits apply (a capture
# the stock monster binder keeps: the dog judges nobody its enemy); the shots are the game's own (the fire key, aimed at the
# dog's chest) and nothing writes its health. First a single-player game of the same exe counts the same way (the same probe,
# its stock spawn and teleport calls), then the Server session: the map server of the player's map, where his hits apply,
# counts them. Probe coop_zz_hits.script (roles sp, hitsp, the map server); judge Get-HitsProblems (player_paths.ps1). The
# steps' time covers the probe's own step budgets (20 s to start, then arm, ready, the move, place, settle, fire), so a step
# fails by its own line first.
#   powershell -ExecutionPolicy Bypass -File tools\stand_srv.ps1 -Only hits_server [-Kind anomaly -Stand <stand>]
#   powershell -ExecutionPolicy Bypass -File tools\stand\hits_server.ps1 -DryRun   (the judge on its fixtures: no stand, no game)
# The last line is "hits_server: PASS", or "hits_server: FAIL (<n> problem(s))" after one "! <symptom>" line each.
param(
    [string]$Stand,
    [ValidateRange(1024, 65535)][int]$Port = 28017,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'paths',
    [int]$UpTimeoutS = 900,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 360,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
. (Join-Path $PSScriptRoot 'player_paths.ps1')
if ($DryRun) { Test-PathJudge 'hits_server' 'hits' 'Server'; return }

$null = Assert-PathStand $Stand
$shooterDone = '\[hits-stand\] shooter done:'
$shooterFail = '\[hits-stand\] FAIL\b'
$single = Invoke-PathSinglePlayer @{
    Name = 'hits_server'; Stand = $Stand; Tag = $Tag; ProbeScript = 'coop_zz_hits.script'; ProbeKey = '-zz_hits sp'
    Map = 'rookie_village'; Faction = 'stalker'; StepsTimeoutS = $StepsTimeoutS
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $null = Wait-PathLine $Run.Log '\[hits-stand\] shooter ready' $UpTimeoutS @($Run.Game)
        $null = Wait-PathLine $Run.Log $shooterDone $StepsTimeoutS @($Run.Game) $shooterFail
    }
}
$run = Invoke-PathServerScenario @{
    Name = 'hits_server'; Stand = $Stand; Tag = $Tag; Port = $Port; ProbeScript = 'coop_zz_hits.script'
    Nick = 'hits_tester'; Probe = 'hitsp'; Loadout = 'medkit'
    UpTimeoutS = $UpTimeoutS; JoinTimeoutS = $JoinTimeoutS; StepsTimeoutS = $StepsTimeoutS
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $null = Wait-PathLine $Run.PlayerLog $shooterDone $StepsTimeoutS @($Run.Player, $Run.World) $shooterFail
        $null = Wait-PathLine $Run.MapLogs '\[hits-stand\] dead after' 15 @($Run.Player, $Run.World)
    }
}
Show-PathLogs (@(, @($single.Log, 'single player')) + (Get-PathServerLogs $run)) '\[hits-stand\]'
$problems = @()
if ($single.Failure) { $problems += "single player: $($single.Failure)" }
if ($run.Failure) { $problems += "the run: $($run.Failure)" }
$mode = @(Read-StandLogLines $run.PlayerLog)
foreach ($lines in (Get-PathMapLines $run).Values) { $mode += $lines }
$problems += @(Get-HitsProblems @(Read-StandLogLines $single.Log) $mode 'Server')
Write-PathVerdict 'hits_server' $problems
