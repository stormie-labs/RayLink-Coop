# Co-op, G.A.M.M.A. (FDDA): the client skins a mutant he killed, the game's own way (the debug's mutant and kill, the stock use
# of the body, the loot window's "loot all"), and FDDA's skinning animation plays on his machine. A window that closes without it
# fails the path on coop_mods_xchg_fdda's own line, which names why ("skinning of body <id>: no animation, ..."). Probe
# coop_zz_skin.script (role skinp); judge Get-SkinProblems (player_paths.ps1). The plain Anomaly build has no FDDA.
#   powershell -ExecutionPolicy Bypass -File tools\stand_hostplay.ps1 -Only skinning_group
#   powershell -ExecutionPolicy Bypass -File tools\stand\skinning_group.ps1 -DryRun   (the judge on its fixtures: no stand, no game)
# The last line is "skinning_group: PASS", or "skinning_group: FAIL (<n> problem(s))" after one "! <symptom>" line each.
param(
    [string]$Stand,
    [ValidateRange(1024, 65535)][int]$Port = 28014,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'paths',
    [int]$UpTimeoutS = 900,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 240,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
. (Join-Path $PSScriptRoot 'player_paths.ps1')
if ($DryRun) { Test-PathJudge 'skinning_group' 'skin' 'Co-op'; return }

$null = Assert-PathStand $Stand
$run = Invoke-GroupScenario @{
    Name = 'skinning_group'; Stand = $Stand; Tag = $Tag; Port = $Port; Faction = 'stalker'
    ProbeScript = 'coop_zz_skin.script'
    HostArguments = "-fsltx fsgame_h.ltx -coop_nick hoster -coop_host $Port -dbg -silent_error_mode -start server(all/single/alife/new) client(localhost)"
    ClientArguments = "-fsltx fsgame_t.ltx -coop_nick skin_tester -coop_autochoose stalker -coop_connect 127.0.0.1:$Port -coop_probe skinp -silent_error_mode"
    LoadoutPatch = @{ CharacterName = 'Hoster'; Map = 'rookie_village' }
    UpTimeoutS = $UpTimeoutS; JoinTimeoutS = $JoinTimeoutS; StepsTimeoutS = $StepsTimeoutS; StopTimeoutMs = 30000
    OptionsBackup = 'axr_options.before_paths.ltx'; CaptureFailure = $true
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $null = Wait-PathLine $Run.ClientLog '\[skin-stand\] done:' $StepsTimeoutS @($Run.Client, $Run.GameHost) '\[skin-stand\] FAIL\b'
    }
}
Show-PathLogs @(@($run.HostLog, 'host'), @($run.ClientLog, 'client')) '\[skin-stand\]|\[xchg_fdda\]|mutant loot'
$problems = @()
if ($run.Failure) { $problems += "the run: $($run.Failure)" }
$problems += @(Get-SkinProblems @(Read-StandLogLines $run.ClientLog))
Write-PathVerdict 'skinning_group' $problems
