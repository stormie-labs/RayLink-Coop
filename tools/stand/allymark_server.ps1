# Dev 57 SS. Start a dedicated world and two mirrors. One goes through a real
# level changer, the other checks the resulting PDA spot without following.
param(
    [string]$Stand = 'C:\RayLinkGames\GAMMA\game-dev',
    [ValidateRange(1024, 65535)][int]$Port = 27994,
    [ValidatePattern('^[a-zA-Z0-9_-]+$')][string]$Tag = 'b57',
    [int]$UpTimeoutS = 600,
    [int]$JoinTimeoutS = 600,
    [int]$StepsTimeoutS = 480
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
$Stand = [System.IO.Path]::GetFullPath($Stand).TrimEnd('\')
foreach ($dir in @('C:\RayLinkGames\GAMMA\game', 'E:\Programs\RayLink', (Join-Path $env:APPDATA 'RayLink'))) {
    if ($Stand.Equals($dir, [StringComparison]::OrdinalIgnoreCase) -or
        $Stand.StartsWith($dir + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'use a dedicated test stand' }
}
Assert-NoJunction -Dir $Stand
if (Get-Process -Name 'AnomalyCoop*', 'RayLinkServer*' -ErrorAction SilentlyContinue) { throw 'a game is running' }
if (Get-NetUDPEndpoint -LocalPort $Port -ErrorAction SilentlyContinue) { throw "UDP port $Port is taken" }

$observerFs = Join-Path $Stand 'fsgame_t.ltx'
$moverFs = Join-Path $Stand 'fsgame_allymark.ltx'
$probe = Join-Path $Stand 'gamedata\scripts\coop_zz_allymark.script'
$stageName = 'coop_allymark_stage.ltx'
$stage = Join-Path $Stand "appdata_server\$stageName"
foreach ($owned in @($probe, $stage, "$stage.used", $moverFs)) {
    if (Test-Path -LiteralPath $owned) { throw "scenario file already exists: $owned" }
}
$exe = Join-Path $Stand 'bin\AnomalyCoopDX11AVX.exe'
$moverBin = Join-Path $Stand 'bin_allymark'
$moverExe = Join-Path $moverBin 'AnomalyCoopDX11AVX.exe'
$logLeaf = "logs\xray_$($env:USERNAME).log"
$serverLog = Join-Path $Stand "appdata_server\$logLeaf"
$observerLog = Join-Path $Stand "appdata_t\$logLeaf"
$moverLog = Join-Path $Stand "appdata_allymark\$logLeaf"
$logs = @{ world = $serverLog; observer = $observerLog; mover = $moverLog }

function Wait-Line([string]$File, [string]$Pattern, [int]$Seconds) {
    $until = (Get-Date).AddSeconds($Seconds)
    $hit = Wait-StandLogLine $File $Pattern $until -PollMs 2000 -Last -Check {
        foreach ($proc in @($server, $observer, $mover)) {
            if ($proc -and $proc.HasExited) { throw "stand process $($proc.Id) exited ($($proc.ExitCode))" }
        }
        foreach ($path in $logs.Values) {
            if (Test-Path -LiteralPath $path) {
                $bad = Select-StandLogLine $path '\[allymark\] FAIL:' -Live | Select-Object -First 1
                if ($bad) { throw (Hide-Hex $bad.Line) }
            }
        }
    }
    if ($hit) { return $hit.Matches[0] }
    throw "timed out waiting for '$Pattern' in $File"
}

function Start-Mirror([string]$Exe, [string]$Fs, [string]$Role) {
    $p = Start-Process -FilePath $Exe -WorkingDirectory $Stand -WindowStyle Hidden -PassThru -ArgumentList `
        "-fsltx $Fs -coop_nick $Role -coop_probe $Role -coop_autochoose dolg -coop_connect 127.0.0.1:$Port"
    $null = $p.Handle
    return $p
}

$server = $observer = $mover = $null
$created = [System.Collections.Generic.List[string]]::new()
$runStarted = $false
try {
    $created.Add($moverFs)
    $null = New-StandTestProfile $Stand 'fsgame_t.ltx' 'appdata_t' 'fsgame_allymark.ltx' 'appdata_allymark' -ExcludeFiles @('coop_player.key', 'axr_options.ltx') -ExcludeDirs @('savedgames', 'logs', 'raylink', 'screenshots')

    # The game uses its executable directory to distinguish running instances.
    Get-ChildItem -LiteralPath (Join-Path $Stand 'bin') -File | ForEach-Object {
        Copy-StandFile -From $_.FullName -To (Join-Path $moverBin $_.Name)
    }

    foreach ($path in $logs.Values) { Remove-StandFile -Path $path }
    $runStarted = $true
    $created.Add($probe)
    Copy-StandFile -From (Join-Path $PSScriptRoot 'coop_zz_allymark.script') -To $probe
    $created.Add($stage)
    $created.Add("$stage.used")
    # Two players must start on one map: a Server world starts a new character at a random start of its faction
    # (b57 stand: stalker gave k00_marsh and l01_escape). Duty has one start, the Bar.
    Write-StandText -Path $stage -Text "[world]`nfaction = dolg`ntitle = allymark`n" -Encoding ([System.Text.Encoding]::ASCII)

    $argsLine = "-fsltx fsgame_server.ltx -coop_dedicated $Port -coop_new -coop_stage $stageName -silent_error_mode -dbg"
    $server = Start-StandServer -Stand $Stand -Exe $exe -Arguments $argsLine -Dedicated
    $null = Wait-Line $serverLog '\[coop\] dedicated: the session is up on port' $UpTimeoutS
    $observer = Start-Mirror $exe 'fsgame_t.ltx' 'allyobserver'
    $null = Wait-Line $observerLog '\[coop\] phase loading-world -> live' $JoinTimeoutS
    $mover = Start-Mirror $moverExe 'fsgame_allymark.ltx' 'allymover'
    $null = Wait-Line $moverLog '\[coop\] phase loading-world -> live' $JoinTimeoutS
    $together = Wait-Line $observerLog '\[allymark\] both players on ([\w_]+)' $StepsTimeoutS
    $arrival = Wait-Line $moverLog '\[allymark\] mover arrived ([\w_]+) -> ([\w_]+)' $StepsTimeoutS
    $spot = Wait-Line $observerLog '\[allymark\] PDA spot confirmed: observer=([\w_]+) friend=([\w_]+) id=\d+' $StepsTimeoutS
    if ($together.Groups[1].Value -ne $arrival.Groups[1].Value -or
        $together.Groups[1].Value -ne $spot.Groups[1].Value -or
        $arrival.Groups[2].Value -ne $spot.Groups[2].Value -or
        $spot.Groups[1].Value -eq $spot.Groups[2].Value) { throw 'the mover and PDA spot disagree on the level change' }
    Write-Host $spot.Value
}
catch {
    Write-Host ('allymark: FAIL ({0})' -f (Hide-Hex "$_"))
    throw
}
finally {
    try {
        $stuck = @(Stop-StandClients @($mover, $observer) -WaitMs 15000)
        if ($stuck) { Write-Host "! stand process $($stuck -join ', ') did not stop in 15 s" }
        if ($server -and -not $server.HasExited) {
            $shutdown = Stop-StandServer -Process $server -DumpName "${Tag}_allymark_server_hung" -Log $serverLog
            if ($shutdown.Outcome -eq 'TimedOut') { throw 'the world server did not quit' }
            if ($shutdown.InputError) { throw $shutdown.InputError }
        }
    }
    finally {
        foreach ($path in $created) { Remove-StandFile -Path $path }
        if ($runStarted) {
            foreach ($name in $logs.Keys) {
                if (Test-Path -LiteralPath $logs[$name]) {
                    Copy-StandFile -From $logs[$name] -To (Join-Path $script:StandDir "${Tag}_allymark_$name.log")
                }
            }
        }
    }
}
Write-Host 'allymark: PASS'
