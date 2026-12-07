# 2026-11-18, step S0 of docs/plans/2026-11-18-two-modes.md: regression R1 of build 52 (issue 1293). An ORDINARY co-op world
# (its host plays, no split levels): the client walks 100-180 m away from the host, the host makes two squads 15-30 m from the
# CLIENT, and the client must stay alive and see their members (coop_zz_squads.script, roles h and ag). Builds 52-54 crashed
# every such client (CSE_ALifeOnlineOfflineGroup::switch_online, R_ASSERT(!m_bOnline)). Made from carry_group.ps1.
#   powershell -ExecutionPolicy Bypass -File tools\stand\run_guarded.ps1 -Script squads_group.ps1 -Out b57_squads.out -ScriptArgs '-Tag b57'
# The last line is "squads: PASS" or "squads: FAIL (<why>)".
param(
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [int]$Port = 27986,
    [string]$Tag = 'b57',
    [string]$Faction = 'stalker',
    [string]$Map = 'rookie_village',
    [int]$UpTimeoutS = 900,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 600,
    [ValidateSet('DX11', 'DX12')][string]$HostRenderer = 'DX11',
    [ValidateSet('DX11', 'DX12')][string]$ClientRenderer = 'DX11'
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')

$token = 'sq' + (Get-Date -Format 'HHmmss')
$run = Invoke-GroupScenario @{
    Name = 'squads'
    Stand = $Stand
    HostRenderer = $HostRenderer
    ClientRenderer = $ClientRenderer
    Tag = $Tag
    Port = $Port
    Faction = $Faction
    ProbeScript = 'coop_zz_squads.script'
    HostArguments = "-fsltx fsgame_h.ltx -coop_nick hoster -coop_host $Port -coop_probe h -zz_token $token -dbg -silent_error_mode -start server(all/single/alife/new) client(localhost)"
    ClientArguments = "-fsltx fsgame_t.ltx -coop_nick tester -coop_autochoose $Faction -coop_connect 127.0.0.1:$Port -coop_probe ag -zz_token $token -silent_error_mode"
    LoadoutPatch = @{ CharacterName = 'Hoster'; Map = $Map }
    UpTimeoutS = $UpTimeoutS
    JoinTimeoutS = $JoinTimeoutS
    StepsTimeoutS = $StepsTimeoutS
    StopTimeoutMs = 30000
    OptionsBackup = 'axr_options.before_squads.ltx'
    CaptureFailure = $true
    StepFileFilter = 'zz_squads_*.txt'
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $gameHost = $Run.GameHost
        $client = $Run.Client
        $doneClient = [bool](Wait-StandLogLine $run.clientLog '\[squads\] ag done' ([datetime]::UtcNow.AddSeconds($StepsTimeoutS)) -PollMs 2000 -Processes $client)
        $doneHost = [bool](Wait-StandLogLine $run.hostLog '\[squads\] h done' ([datetime]::UtcNow.AddSeconds(120)) -PollMs 2000 -Processes $gameHost)
        $hostAlive = -not $gameHost.HasExited
        $clientAlive = -not $client.HasExited
        if (-not $clientAlive) { Write-Host ("the client's process ended: exit code {0} (0x{0:X8})" -f $client.ExitCode) }
        Write-Host "steps done: host $doneHost, client $doneClient; host alive $hostAlive, client alive $clientAlive"
        $pass = [bool](Find-StandLogLine $run.ClientLog '\[squads\] ag PASS')
        if (-not $clientAlive) { $run.Failure = 'the client died' }
        elseif (-not $hostAlive) { $run.Failure = 'the host died' }
        elseif (-not $doneClient) { $run.Failure = 'the client steps did not end' }
        elseif (-not $pass) { $run.Failure = 'a squad has no member live on the client' }
    }
}
foreach ($pair in @(@($run.HostLog, 'host'), @($run.ClientLog, 'client'))) {
    Write-Host "--- $($pair[1]): the probe ---"
    Show-StandLogLines $pair[0] '\[squads\]' 60 -MaxChars 420
    Write-Host "--- $($pair[1]): squads through the mirror ---"
    Show-StandLogLines $pair[0] '\[coop\] mirror: .*(squad|comes online now)|switch_online|m_bOnline' 30 -MaxChars 420
    Write-Host "--- $($pair[1]): errors ---"
    Show-StandLogLines $pair[0] 'SCRIPT ERROR|attempt to |! \[SCRIPT|xr_conditions fail|xr_effects fail' 30
}
if ($run.Failure) { Write-Host "squads: FAIL ($($run.Failure))" } else { Write-Host 'squads: PASS' }
