# Co-op: the hits the client's rifle needs to kill a pseudodog equal single player's. One rifle (wpn_ak74) and one ammo
# (ammo_5.45x39_fmj) from a debug spawn; the shooter then moves (the debug's tp) away from the NPCs of his start to a spot with
# nobody within 100 m; a pseudodog_normal from a debug spawn 15 m away on level ground, held still where the hits apply (a capture
# the stock monster binder keeps: the dog judges nobody its enemy); the shots are the game's own (the fire key, aimed at the
# dog's chest) and nothing writes its health. First a single-player game of the same exe counts the same way (the same probe,
# its stock spawn and teleport calls), then the Co-op session: the playing host, where the client's hits apply, counts them.
# Probe coop_zz_hits.script (roles sp, hitsh, hitsp); judge Get-HitsProblems (player_paths.ps1). The steps' time covers the
# probe's own step budgets (20 s to start, then arm, ready, the move, place, settle, fire), so a step fails by its own line first.
#   powershell -ExecutionPolicy Bypass -File tools\stand_hostplay.ps1 -Only hits_group [-Kind anomaly -Stand <stand>]
#   powershell -ExecutionPolicy Bypass -File tools\stand\hits_group.ps1 -DryRun   (the judge on its fixtures: no stand, no game)
# The last line is "hits_group: PASS", or "hits_group: FAIL (<n> problem(s))" after one "! <symptom>" line each.
param(
    [string]$Stand,
    [ValidateRange(1024, 65535)][int]$Port = 28016,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'paths',
    [int]$UpTimeoutS = 900,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 360,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
. (Join-Path $PSScriptRoot 'player_paths.ps1')
if ($DryRun) { Test-PathJudge 'hits_group' 'hits' 'Co-op'; return }

$null = Assert-PathStand $Stand
$shooterDone = '\[hits-stand\] shooter done:'
$shooterFail = '\[hits-stand\] FAIL\b'
$single = Invoke-PathSinglePlayer @{
    Name = 'hits_group'; Stand = $Stand; Tag = $Tag; ProbeScript = 'coop_zz_hits.script'; ProbeKey = '-zz_hits sp'
    Map = 'rookie_village'; Faction = 'stalker'; StepsTimeoutS = $StepsTimeoutS
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $null = Wait-PathLine $Run.Log '\[hits-stand\] shooter ready' $UpTimeoutS @($Run.Game)
        $null = Wait-PathLine $Run.Log $shooterDone $StepsTimeoutS @($Run.Game) $shooterFail
    }
}
$run = Invoke-GroupScenario @{
    Name = 'hits_group'; Stand = $Stand; Tag = $Tag; Port = $Port; Faction = 'stalker'
    ProbeScript = 'coop_zz_hits.script'
    HostArguments = "-fsltx fsgame_h.ltx -coop_nick hoster -coop_host $Port -coop_probe hitsh -dbg -silent_error_mode -start server(all/single/alife/new) client(localhost)"
    ClientArguments = "-fsltx fsgame_t.ltx -coop_nick hits_tester -coop_autochoose stalker -coop_connect 127.0.0.1:$Port -coop_probe hitsp -silent_error_mode"
    LoadoutPatch = @{ CharacterName = 'Hoster'; Map = 'rookie_village' }
    UpTimeoutS = $UpTimeoutS; JoinTimeoutS = $JoinTimeoutS; StepsTimeoutS = $StepsTimeoutS; StopTimeoutMs = 30000
    OptionsBackup = 'axr_options.before_paths.ltx'; CaptureFailure = $true
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $both = @($Run.Client, $Run.GameHost)
        $null = Wait-PathLine $Run.ClientLog $shooterDone $StepsTimeoutS $both $shooterFail
        $null = Wait-PathLine $Run.HostLog '\[hits-stand\] dead after' 15 $both
    }
}
Show-PathLogs @(@($single.Log, 'single player'), @($run.HostLog, 'host'), @($run.ClientLog, 'client')) '\[hits-stand\]'
$problems = @()
if ($single.Failure) { $problems += "single player: $($single.Failure)" }
if ($run.Failure) { $problems += "the run: $($run.Failure)" }
$mode = @(Read-StandLogLines $run.HostLog) + @(Read-StandLogLines $run.ClientLog)
$problems += @(Get-HitsProblems @(Read-StandLogLines $single.Log) $mode 'Co-op')
Write-PathVerdict 'hits_group' $problems
