# Server: the player throws a bolt the game's own way right after he is in the world, on a map whose map server the world
# server has just started for him, and again a minute later. On his machine the bolt flies (a new free bolt goes away from him)
# within 10 s of the join, and again after the minute; no process of the world (the world server, any map server) refuses a throw
# ("throw of item ... refused") or loses its projectile. He starts from the staging file with the stalker's free kit of the stand,
# as the Co-op client does: it holds the bolt of the first throw (the world gives the creator exactly that list, his character
# spawns no supplies). Probe coop_zz_throw.script (role throwp); judge Get-ThrowProblems (player_paths.ps1).
#   powershell -ExecutionPolicy Bypass -File tools\stand_srv.ps1 -Only throw_server [-Kind anomaly -Stand <stand>]
#   powershell -ExecutionPolicy Bypass -File tools\stand\throw_server.ps1 -DryRun   (the judge on its fixtures: no stand, no game)
# The last line is "throw_server: PASS", or "throw_server: FAIL (<n> problem(s))" after one "! <symptom>" line each.
param(
    [string]$Stand,
    [ValidateRange(1024, 65535)][int]$Port = 28013,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'paths',
    [int]$UpTimeoutS = 600,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 180,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
. (Join-Path $PSScriptRoot 'player_paths.ps1')
if ($DryRun) { Test-PathJudge 'throw_server' 'throw' 'Server'; return }

$run = Invoke-PathServerScenario @{
    Name = 'throw_server'; Stand = $Stand; Tag = $Tag; Port = $Port; ProbeScript = 'coop_zz_throw.script'
    Nick = 'throw_tester'; Probe = 'throwp'
    UpTimeoutS = $UpTimeoutS; JoinTimeoutS = $JoinTimeoutS; StepsTimeoutS = $StepsTimeoutS
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $null = Wait-PathLine $Run.PlayerLog '\[throw-stand\] done\s*$' $StepsTimeoutS @($Run.Player, $Run.World)
    }
}
Show-PathLogs (Get-PathServerLogs $run) '\[throw-stand\]|throw of |thrown projectile|objects req:|map server \d starts for level'
$deciders = Get-PathMapLines $run
$deciders['the world server'] = @(Read-StandLogLines $run.WorldLog)
$problems = @()
if ($run.Failure) { $problems += "the run: $($run.Failure)" }
$problems += @(Get-ThrowProblems @(Read-StandLogLines $run.PlayerLog) $deciders)
Write-PathVerdict 'throw_server' $problems
