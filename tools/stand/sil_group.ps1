# The playing Co-op host starts a new game; a test client joins it.
# coop_zz_sil.script checks the debug silencer given to the joining player (host h, client ag).
#   powershell -ExecutionPolicy Bypass -File tools\stand\sil_group.ps1
param(
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [int]$Port = 27986,
    [string]$Tag = 'b56',
    [string]$Faction = 'stalker',
    [string]$Map = 'rookie_village',
    [int]$UpTimeoutS = 900,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 600
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')

$run = Invoke-GroupScenario @{
    Name = 'sil'
    Stand = $Stand
    Tag = $Tag
    Port = $Port
    Faction = $Faction
    ProbeScript = 'coop_zz_sil.script'
    HostArguments = "-fsltx fsgame_h.ltx -coop_nick hoster -coop_host $Port -coop_probe h -dbg -silent_error_mode -start server(all/single/alife/new) client(localhost)"
    ClientArguments = "-fsltx fsgame_t.ltx -coop_nick tester -coop_autochoose $Faction -coop_connect 127.0.0.1:$Port -coop_probe ag -silent_error_mode"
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
        $doneHost = [bool](Wait-StandLogLine $run.hostLog '\[sil\] h done' ([datetime]::UtcNow.AddSeconds($StepsTimeoutS)) -PollMs 2000 -Processes $gameHost)
        $doneClient = [bool](Wait-StandLogLine $run.clientLog '\[sil\] ag done' ([datetime]::UtcNow.AddSeconds(120)) -PollMs 2000 -Processes $client)
        Write-Host "steps done: host $doneHost, client $doneClient; host alive $(-not $gameHost.HasExited), client alive $(-not $client.HasExited)"
    }
}
foreach ($pair in @(@($run.HostLog, 'host'), @($run.ClientLog, 'client'))) {
    Write-Host "--- $($pair[1]): the probe ---"
    Show-StandLogLines $pair[0] '\[sil\]|\[silencer\]|spawn_item' 160
}
