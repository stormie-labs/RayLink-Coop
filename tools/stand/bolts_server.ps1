# Server: F7 "spawn_item bolt" into the player's own inventory; the map server of his map makes the bolts, the world server
# brings its note back. Every asked bolt is in his inventory at coop_debug_client's own look 3 s after that note ("3 s later:
# asked N, had A, have A+N"). Probe coop_zz_bolts.script (role boltsp); judge Get-BoltsProblems (player_paths.ps1).
#   powershell -ExecutionPolicy Bypass -File tools\stand_srv.ps1 -Only bolts_server [-Kind anomaly -Stand <stand>]
#   powershell -ExecutionPolicy Bypass -File tools\stand\bolts_server.ps1 -DryRun   (the judge on its fixtures: no stand, no game)
# -WithSidor also runs the board in this session. The stand runner checks both verdicts independently.
# The last line is "bolts_server: PASS", or "bolts_server: FAIL (<n> problem(s))" after one "! <symptom>" line each.
param(
    [string]$Stand,
    [ValidateRange(1024, 65535)][int]$Port = 28011,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'paths',
    [int]$UpTimeoutS = 600,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 300,
    [switch]$WithSidor,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
. (Join-Path $PSScriptRoot 'player_paths.ps1')
if ($DryRun) {
    Test-PathJudge 'bolts_server' 'bolts' 'Server'
    if ($WithSidor) { Test-PathJudge 'sidor_board_server' 'sidor' 'Server' }
    return
}
if ($WithSidor) { $shared = Assert-SharedGuard $Stand server }

$spec = @{
    Name = 'bolts_server'; Stand = $Stand; Tag = $Tag; Port = $Port; ProbeScript = 'coop_zz_bolts.script'
    Nick = 'bolts_tester'; Probe = 'boltsp'; Loadout = 'medkit'
    UpTimeoutS = $UpTimeoutS; JoinTimeoutS = $JoinTimeoutS; StepsTimeoutS = $StepsTimeoutS
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $null = Wait-PathLine $Run.PlayerLog '\[bolts-stand\] boltsp done:' $StepsTimeoutS @($Run.Player, $Run.World)
        if ($WithSidor) { Wait-BoardAfterBolts $Run $Run.PlayerLog @($Run.Player, $Run.World) }
    }
}
if ($WithSidor) {
    $spec.Shared = $shared
    $spec.ExtraProbe = 'coop_zz_sidor.script'
    $spec['Probe'] = 'boltssidor'
}
$run = Invoke-PathServerScenario $spec
Show-PathLogs (Get-PathServerLogs $run) '\[bolts-stand\]|\[coop-dbg\] .*spawn_item bolt|spawn_item.*\bbolt\b'
$problems = @()
if ($run.Failure) { $problems += "the run: $($run.Failure)" }
$problems += @(Get-BoltsProblems @(Read-StandLogLines $run.PlayerLog) 'the player' 'boltsp')
if ($WithSidor) { Write-SharedPaths $run 'server' $problems; return }
Write-PathVerdict 'bolts_server' $problems
