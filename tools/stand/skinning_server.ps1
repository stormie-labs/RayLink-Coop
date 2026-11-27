# Server, G.A.M.M.A. (FDDA): the player skins a mutant he killed, the game's own way (the debug's mutant and kill, made by the
# map server of his map; the stock use of the body, the loot window's "loot all"), and FDDA's skinning animation plays on his
# machine. A window that closes without it fails the path on coop_mods_xchg_fdda's own line, which names why ("skinning of body
# <id>: no animation, ..."). Probe coop_zz_skin.script (role skinp); judge Get-SkinProblems (player_paths.ps1). The plain Anomaly
# build has no FDDA.
#   powershell -ExecutionPolicy Bypass -File tools\stand_srv.ps1 -Only skinning_server
#   powershell -ExecutionPolicy Bypass -File tools\stand\skinning_server.ps1 -DryRun   (the judge on its fixtures: no stand, no game)
# The last line is "skinning_server: PASS", or "skinning_server: FAIL (<n> problem(s))" after one "! <symptom>" line each.
param(
    [string]$Stand,
    [ValidateRange(1024, 65535)][int]$Port = 28015,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'paths',
    [int]$UpTimeoutS = 600,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 240,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
. (Join-Path $PSScriptRoot 'player_paths.ps1')
if ($DryRun) { Test-PathJudge 'skinning_server' 'skin' 'Server'; return }

$run = Invoke-PathServerScenario @{
    Name = 'skinning_server'; Stand = $Stand; Tag = $Tag; Port = $Port; ProbeScript = 'coop_zz_skin.script'
    Nick = 'skin_tester'; Probe = 'skinp'; Loadout = 'medkit'
    UpTimeoutS = $UpTimeoutS; JoinTimeoutS = $JoinTimeoutS; StepsTimeoutS = $StepsTimeoutS
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $null = Wait-PathLine $Run.PlayerLog '\[skin-stand\] done:' $StepsTimeoutS @($Run.Player, $Run.World) '\[skin-stand\] FAIL\b'
    }
}
Show-PathLogs (Get-PathServerLogs $run) '\[skin-stand\]|\[xchg_fdda\]|mutant loot'
$problems = @()
if ($run.Failure) { $problems += "the run: $($run.Failure)" }
$problems += @(Get-SkinProblems @(Read-StandLogLines $run.PlayerLog))
Write-PathVerdict 'skinning_server' $problems
