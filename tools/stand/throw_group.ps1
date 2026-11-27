# Co-op: the client throws a bolt the game's own way right after he is in the host's world, and again a minute later. On his
# machine the bolt flies (a new free bolt goes away from him) within 10 s of the join, and again after the minute; the host,
# which judges a client's throw, refuses none ("throw of item ... refused") and loses no projectile. Probe
# coop_zz_throw.script (role throwp); judge Get-ThrowProblems (player_paths.ps1).
#   powershell -ExecutionPolicy Bypass -File tools\stand_hostplay.ps1 -Only throw_group [-Kind anomaly -Stand <stand>]
#   powershell -ExecutionPolicy Bypass -File tools\stand\throw_group.ps1 -DryRun   (the judge on its fixtures: no stand, no game)
# The last line is "throw_group: PASS", or "throw_group: FAIL (<n> problem(s))" after one "! <symptom>" line each.
param(
    [string]$Stand,
    [ValidateRange(1024, 65535)][int]$Port = 28012,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'paths',
    [int]$UpTimeoutS = 900,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 180,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
. (Join-Path $PSScriptRoot 'player_paths.ps1')
if ($DryRun) { Test-PathJudge 'throw_group' 'throw' 'Co-op'; return }

$null = Assert-PathStand $Stand
$run = Invoke-GroupScenario @{
    Name = 'throw_group'; Stand = $Stand; Tag = $Tag; Port = $Port; Faction = 'stalker'
    ProbeScript = 'coop_zz_throw.script'
    HostArguments = "-fsltx fsgame_h.ltx -coop_nick hoster -coop_host $Port -dbg -silent_error_mode -start server(all/single/alife/new) client(localhost)"
    ClientArguments = "-fsltx fsgame_t.ltx -coop_nick throw_tester -coop_autochoose stalker -coop_connect 127.0.0.1:$Port -coop_probe throwp -silent_error_mode"
    LoadoutPatch = @{ CharacterName = 'Hoster'; Map = 'rookie_village' }
    UpTimeoutS = $UpTimeoutS; JoinTimeoutS = $JoinTimeoutS; StepsTimeoutS = $StepsTimeoutS; StopTimeoutMs = 30000
    OptionsBackup = 'axr_options.before_paths.ltx'; CaptureFailure = $true
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $null = Wait-PathLine $Run.ClientLog '\[throw-stand\] done\s*$' $StepsTimeoutS @($Run.Client, $Run.GameHost)
    }
}
Show-PathLogs @(@($run.HostLog, 'host'), @($run.ClientLog, 'client')) '\[throw-stand\]|throw of |thrown projectile|objects req:'
$problems = @()
if ($run.Failure) { $problems += "the run: $($run.Failure)" }
$problems += @(Get-ThrowProblems @(Read-StandLogLines $run.ClientLog) @{ 'the host' = @(Read-StandLogLines $run.HostLog) })
Write-PathVerdict 'throw_group' $problems
