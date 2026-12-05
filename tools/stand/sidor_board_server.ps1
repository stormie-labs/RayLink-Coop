# Server: Sidorovich's tasks on the player's PDA task board. The player (the world's creator, at rookie_village) asks the board
# the way its Refresh does; the map server of his map, which makes the offers, makes Sidorovich's list without "offer generation
# failed" (the New Tasks Addon start-up step runs there too), the world server fails none, and the board lists his tasks from that
# list (not from a list the player's machine made itself). Intercept tasks are held back on a map server ("is not offered here").
# The plain Anomaly build has no board: the player asks the way Sidorovich's dialog does, next to him. Probe coop_zz_sidor.script
# (role sidorp; every process logs Sidorovich's generations); judge Get-SidorProblems (player_paths.ps1).
#   powershell -ExecutionPolicy Bypass -File tools\stand_srv.ps1 -Only sidor_board_server [-Kind anomaly -Stand <stand>]
#   powershell -ExecutionPolicy Bypass -File tools\stand\sidor_board_server.ps1 -DryRun   (the judge on its fixtures: no stand, no game)
# The last line is "sidor_board_server: PASS", or "sidor_board_server: FAIL (<n> problem(s))" after one "! <symptom>" line each.
param(
    [string]$Stand,
    [ValidateRange(1024, 65535)][int]$Port = 28019,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'paths',
    [int]$UpTimeoutS = 600,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 180,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
. (Join-Path $PSScriptRoot 'player_paths.ps1')
if ($DryRun) { Test-PathJudge 'sidor_board_server' 'sidor' 'Server'; return }

$run = Invoke-PathServerScenario @{
    Name = 'sidor_board_server'; Stand = $Stand; Tag = $Tag; Port = $Port; ProbeScript = 'coop_zz_sidor.script'
    Nick = 'sidor_tester'; Probe = 'sidorp'; Loadout = 'medkit'
    UpTimeoutS = $UpTimeoutS; JoinTimeoutS = $JoinTimeoutS; StepsTimeoutS = $StepsTimeoutS
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $null = Wait-PathLine $Run.PlayerLog '\[sidor-stand\] done\s*$' $StepsTimeoutS @($Run.Player, $Run.World) '\[sidor-stand\] FAIL\b'
    }
}
Show-PathLogs (Get-PathServerLogs $run) '\[sidor-stand\]|\[coop-quests\]\[offer\]|offer generation|is not offered here'
$deciders = Get-PathMapLines $run
$deciders['the world server'] = @(Read-StandLogLines $run.WorldLog)
$problems = @()
if ($run.Failure) { $problems += "the run: $($run.Failure)" }
$problems += @(Get-SidorProblems @(Read-StandLogLines $run.PlayerLog) $deciders)
Write-PathVerdict 'sidor_board_server' $problems
