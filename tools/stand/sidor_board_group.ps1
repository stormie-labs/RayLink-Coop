# Co-op: Sidorovich's tasks on the client's PDA task board. The client asks the board the way its Refresh does; the playing host,
# which decides the offers of its map, makes Sidorovich's list without "offer generation failed", and the board lists his tasks
# from that list (not from a list the client's machine made itself). The plain Anomaly build has no board: the client asks the way
# Sidorovich's dialog does, next to him. Probe coop_zz_sidor.script (role sidorp; every process logs Sidorovich's generations);
# judge Get-SidorProblems (player_paths.ps1).
#   powershell -ExecutionPolicy Bypass -File tools\stand_hostplay.ps1 -Only sidor_board_group [-Kind anomaly -Stand <stand>]
#   powershell -ExecutionPolicy Bypass -File tools\stand\sidor_board_group.ps1 -DryRun   (the judge on its fixtures: no stand, no game)
# The last line is "sidor_board_group: PASS", or "sidor_board_group: FAIL (<n> problem(s))" after one "! <symptom>" line each.
param(
    [string]$Stand,
    [ValidateRange(1024, 65535)][int]$Port = 28018,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'paths',
    [int]$UpTimeoutS = 900,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 180,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
. (Join-Path $PSScriptRoot 'player_paths.ps1')
if ($DryRun) { Test-PathJudge 'sidor_board_group' 'sidor' 'Co-op'; return }

$null = Assert-PathStand $Stand
$run = Invoke-GroupScenario @{
    Name = 'sidor_board_group'; Stand = $Stand; Tag = $Tag; Port = $Port; Faction = 'stalker'
    ProbeScript = 'coop_zz_sidor.script'
    HostArguments = "-fsltx fsgame_h.ltx -coop_nick hoster -coop_host $Port -dbg -silent_error_mode -start server(all/single/alife/new) client(localhost)"
    ClientArguments = "-fsltx fsgame_t.ltx -coop_nick sidor_tester -coop_autochoose stalker -coop_connect 127.0.0.1:$Port -coop_probe sidorp -silent_error_mode"
    LoadoutPatch = @{ CharacterName = 'Hoster'; Map = 'rookie_village' }
    UpTimeoutS = $UpTimeoutS; JoinTimeoutS = $JoinTimeoutS; StepsTimeoutS = $StepsTimeoutS; StopTimeoutMs = 30000
    OptionsBackup = 'axr_options.before_paths.ltx'; CaptureFailure = $true
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $null = Wait-PathLine $Run.ClientLog '\[sidor-stand\] done\s*$' $StepsTimeoutS @($Run.Client, $Run.GameHost) '\[sidor-stand\] FAIL\b'
    }
}
Show-PathLogs @(@($run.HostLog, 'host'), @($run.ClientLog, 'client')) '\[sidor-stand\]|\[coop-quests\]\[offer\]|offer generation'
$problems = @()
if ($run.Failure) { $problems += "the run: $($run.Failure)" }
$problems += @(Get-SidorProblems @(Read-StandLogLines $run.ClientLog) @{ 'the host' = @(Read-StandLogLines $run.HostLog) })
Write-PathVerdict 'sidor_board_group' $problems
