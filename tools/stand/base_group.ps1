# 2026-11-18, build 57, the CO-OP mode (its host plays, one map): the checkpoint at the sleeping place of a base and no
# "checkpoint updated" again at the same place (coop_zz_base.script, roles bh and bc). Made from carry_group.ps1.
#   powershell -ExecutionPolicy Bypass -File tools\stand\base_group.ps1 [-Port 27987] [-Tag b57] [-Faction stalker] [-Map rookie_village]
param(
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [int]$Port = 27987,
    [string]$Tag = 'b57',
    [string]$Faction = 'stalker',
    [string]$Map = 'rookie_village',
    [int]$UpTimeoutS = 900,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 600
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')

$run = Invoke-GroupScenario @{
    Name = 'base'
    Stand = $Stand
    Tag = $Tag
    Port = $Port
    Faction = $Faction
    ProbeScript = 'coop_zz_base.script'
    HostArguments = "-fsltx fsgame_h.ltx -coop_nick hoster -coop_host $Port -coop_probe bh -dbg -silent_error_mode -start server(all/single/alife/new) client(localhost)"
    ClientArguments = "-fsltx fsgame_t.ltx -coop_nick tester -coop_autochoose $Faction -coop_connect 127.0.0.1:$Port -coop_probe bc -silent_error_mode"
    LoadoutPatch = @{ CharacterName = 'Hoster'; Map = $Map }
    UpTimeoutS = $UpTimeoutS
    JoinTimeoutS = $JoinTimeoutS
    StepsTimeoutS = $StepsTimeoutS
    StopTimeoutMs = 30000
    OptionsBackup = 'axr_options.before_night.ltx'
    Steps = {
        param([hashtable]$Run, [int]$StepsTimeoutS)
        $gameHost = $Run.GameHost
        $client = $Run.Client
        $doneHost = [bool](Wait-StandLogLine $run.hostLog '\[base\] bh done' ([datetime]::UtcNow.AddSeconds($StepsTimeoutS)) -PollMs 2000 -Processes $gameHost)
        $doneClient = [bool](Wait-StandLogLine $run.clientLog '\[base\] bc done' ([datetime]::UtcNow.AddSeconds(120)) -PollMs 2000 -Processes $client)
        Write-Host "steps done: host $doneHost, client $doneClient; host alive $(-not $gameHost.HasExited), client alive $(-not $client.HasExited)"
    }
}
foreach ($pair in @(@($run.HostLog, 'host'), @($run.ClientLog, 'client'))) {
    Write-Host "--- $($pair[1]): the probe ---"
    Show-StandLogLines $pair[0] '\[base\]' 80 -MaxChars 420
    Write-Host "--- $($pair[1]): checkpoints ---"
    Show-StandLogLines $pair[0] '\[coop\] checkpoint|\[coop\]   checkpoint|checkpoint sources' 70 -MaxChars 420
    Write-Host "--- $($pair[1]): errors ---"
    Show-StandLogLines $pair[0] 'SCRIPT ERROR|attempt to |! \[SCRIPT|xr_conditions fail|xr_effects fail|Cannot find saved game' 30
}
