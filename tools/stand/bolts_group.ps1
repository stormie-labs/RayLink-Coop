# Co-op: F7 "spawn_item bolt" into one's own inventory, for the client (the playing host decides for him) and for the host
# himself. Every asked bolt is in the asker's inventory at coop_debug_client's own look 3 s after the answer ("3 s later: asked N,
# had A, have A+N"). Probe coop_zz_bolts.script (roles boltsh, boltsp); judge Get-BoltsProblems (player_paths.ps1).
#   powershell -ExecutionPolicy Bypass -File tools\stand_hostplay.ps1 -Only bolts_group [-Kind anomaly -Stand <stand>]
#   powershell -ExecutionPolicy Bypass -File tools\stand\bolts_group.ps1 -DryRun   (the judge on its fixtures: no stand, no game)
# -WithSidor also runs the board in this session. The stand runner checks both verdicts independently.
# The last line is "bolts_group: PASS", or "bolts_group: FAIL (<n> problem(s))" after one "! <symptom>" line each.
param(
    [string]$Stand,
    [ValidateRange(1024, 65535)][int]$Port = 28010,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'paths',
    [int]$UpTimeoutS = 900,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 300,
    [switch]$WithSidor,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
. (Join-Path $PSScriptRoot 'player_paths.ps1')
if ($DryRun) {
    Test-PathJudge 'bolts_group' 'bolts' 'Co-op'
    if ($WithSidor) { Test-PathJudge 'sidor_board_group' 'sidor' 'Co-op' }
    return
}
if ($WithSidor) { $shared = Assert-SharedGuard $Stand group }

$null = Assert-PathStand $Stand
$spec = @{
    Name = 'bolts_group'; Stand = $Stand; Tag = $Tag; Port = $Port; Faction = 'stalker'
    ProbeScript = 'coop_zz_bolts.script'
    HostArguments = "-fsltx fsgame_h.ltx -coop_nick hoster -coop_host $Port -coop_probe boltsh -dbg -silent_error_mode -start server(all/single/alife/new) client(localhost)"
    ClientArguments = "-fsltx fsgame_t.ltx -coop_nick bolts_tester -coop_autochoose stalker -coop_connect 127.0.0.1:$Port -coop_probe boltsp -silent_error_mode"
    LoadoutPatch = @{ CharacterName = 'Hoster'; Map = 'rookie_village' }
    UpTimeoutS = $UpTimeoutS; JoinTimeoutS = $JoinTimeoutS; StepsTimeoutS = $StepsTimeoutS; StopTimeoutMs = 30000
    OptionsBackup = 'axr_options.before_paths.ltx'; CaptureFailure = $true
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $both = @($Run.Client, $Run.GameHost)
        $null = Wait-PathLine $Run.ClientLog '\[bolts-stand\] boltsp done:' $StepsTimeoutS $both
        $null = Wait-PathLine $Run.HostLog '\[bolts-stand\] boltsh done:' 60 $both
        if ($WithSidor) { Wait-BoardAfterBolts $Run $Run.ClientLog $both }
    }
}
if ($WithSidor) {
    $spec.Shared = $shared
    $spec.ExtraProbe = 'coop_zz_sidor.script'
    $spec.ClientArguments = $spec.ClientArguments.Replace(' boltsp ', ' boltssidor ')
}
$run = Invoke-GroupScenario $spec
Show-PathLogs @(@($run.HostLog, 'host'), @($run.ClientLog, 'client')) '\[bolts-stand\]|\[coop-dbg\] .*spawn_item bolt'
$problems = @()
if ($run.Failure) { $problems += "the run: $($run.Failure)" }
$problems += @(Get-BoltsProblems @(Read-StandLogLines $run.HostLog) 'the host' 'boltsh')
$problems += @(Get-BoltsProblems @(Read-StandLogLines $run.ClientLog) 'the client' 'boltsp')
if ($WithSidor) { Write-SharedPaths $run 'group' $problems; return }
Write-PathVerdict 'bolts_group' $problems
