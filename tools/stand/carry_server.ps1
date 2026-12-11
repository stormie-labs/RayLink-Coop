# 2026-11-18, build 56 in the SERVER mode: a client walks to another level by himself; does his own state come through
# (coop_zz_cs.script, role cs)? Made from base_server.ps1.
#   powershell -ExecutionPolicy Bypass -File tools\stand\carry_server.ps1 [-Port 27989] [-Tag b56]
param(
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [int]$Port = 27989,
    [string]$Tag = 'b56',
    [int]$UpTimeoutS = 600,
    [int]$JoinTimeoutS = 600,
    [int]$AfterS = 6,
    [int]$StepsTimeoutS = 400
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')  # Write-Stand*, Copy-Stand*, Remove-StandFile: never write through a hard link (TZ R21)
# Tracked in tools\stand (docs/MODES.md section 10): the probes come from this folder; logs and the stand's
# settings kept for the restore go to the repository's temp\stand (ignored: the run history).
$OutDir = Join-Path $PSScriptRoot '..\..\temp\stand'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$exe = Join-Path $Stand 'bin\AnomalyCoopDX11AVX.exe'
if (Get-Process -Name 'AnomalyCoop*' -ErrorAction SilentlyContinue) { throw 'a game is running' }
if (Get-NetUDPEndpoint -LocalPort $Port -ErrorAction SilentlyContinue) { throw "UDP port $Port is taken" }
if (-not (Test-Path -LiteralPath (Join-Path $Stand 'fsgame_t.ltx'))) { throw 'no fsgame_t.ltx: run tools\stand\auto_world.ps1 -PrepareOnly' }
$serverLog = Join-Path $Stand ('appdata_server\logs\xray_' + $env:USERNAME + '.log')
$clientLog = Join-Path $Stand ('appdata_t\logs\xray_' + $env:USERNAME + '.log')
$msLog = Join-Path $Stand ('appdata_ms1\logs\xray_' + $env:USERNAME + '.log')
$scripts = Join-Path $Stand 'gamedata\scripts'
$probe = Join-Path $scripts 'coop_zz_cs.script'
foreach ($stale in @('coop_zz_npcprobe.script', 'coop_zz_lone.script')) { Remove-StandFile -Path (Join-Path $scripts $stale) }
foreach ($f in @($serverLog, $clientLog, $msLog)) { Remove-StandFile -Path $f }
Copy-StandFile -From (Join-Path $PSScriptRoot 'coop_zz_cs.script') -To $probe

$stage = Join-Path $Stand 'appdata_server\coop_new_world.ltx'
Write-StandText -Path $stage -Text "[world]`nfaction = stalker`ntitle = carry`n" -Encoding ([System.Text.Encoding]::ASCII)
$argsLine = "-fsltx fsgame_server.ltx -coop_dedicated $Port -coop_new -coop_stage coop_new_world.ltx -silent_error_mode -dbg"
$server = Start-StandServer -Stand $Stand -Exe $exe -Arguments $argsLine -Dedicated
$in = [System.IO.StreamWriter]::new($server.StandardInput.BaseStream, [System.Text.UTF8Encoding]::new($false))
$in.AutoFlush = $true
$in.NewLine = "`n"
Write-Host "server pid $($server.Id)"
$client = $null
try {
    if (-not ([bool](Wait-StandLogLine $serverLog '\[coop\] dedicated: the session is up on port' ([datetime]::UtcNow.AddSeconds($UpTimeoutS)) -PollMs 2000 -Processes $server))) { throw 'the server did not come up' }
    Write-Host 'the session is up'
    $client = Start-Process -FilePath $exe -WorkingDirectory $Stand -PassThru -ArgumentList "-fsltx fsgame_t.ltx -coop_nick tester -coop_autochoose stalker -coop_probe cs -coop_connect 127.0.0.1:$Port"
    $null = $client.Handle
    Write-Host "client pid $($client.Id)"
    if (-not ([bool](Wait-StandLogLine $clientLog '\[coop\] phase loading-world -> live' ([datetime]::UtcNow.AddSeconds($JoinTimeoutS)) -PollMs 2000 -Processes $client))) {
        if ($client.HasExited) { Write-Host ("the client's process ended by itself: exit code {0} (0x{0:X8})" -f $client.ExitCode) }
        throw 'the client did not get into the world'
    }
    Write-Host 'the client is in the world'
    if (-not ([bool](Wait-StandLogLine $clientLog '\[cs\] done' ([datetime]::UtcNow.AddSeconds($StepsTimeoutS)) -PollMs 2000 -Processes $client))) { Write-Host "! the client's steps did not end in $StepsTimeoutS s" }
    $until = (Get-Date).AddSeconds($AfterS)
    while ((Get-Date) -lt $until -and -not $server.HasExited) { Start-Sleep -Seconds 2 }
    Write-Host ("server alive {0} s after the request: {1}{2}" -f $AfterS, (-not $server.HasExited), $(if ($server.HasExited) { ', exit code ' + $server.ExitCode + (' (0x{0:X8})' -f $server.ExitCode) } else { '' }))
    if (-not $server.HasExited) {
        # the server's own console: its offer counters
        foreach ($line in @('coop_checkpoint_status', 'srv_levels_status')) { $in.WriteLine($line); Start-Sleep -Seconds 4 }
    }
}
finally {
    $stuck = @(Stop-StandClients $client -WaitMs 15000)
    if ($stuck) { Write-Host "! stand process $stuck did not stop in 15 s" }
    if (-not $server.HasExited) {
        Start-Sleep -Seconds 4
        $shutdown = Stop-StandServer -Process $server -DumpName "${Tag}_carry_server_hung" -Log $serverLog -RequestQuit {
            try { $in.WriteLine('quit'); $in.Flush() } finally { $in.Close() }
        }
        if ($shutdown.Outcome -eq 'TimedOut') { Write-Host '! the server did not quit in 150 s: stopped by force' }
        elseif ($shutdown.InputError) { Write-Host "! the server did not quit: $($shutdown.InputError)" }
    }
    Start-Sleep -Seconds 2
    Get-Process -Name 'AnomalyCoop*' -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($Stand, [StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { Write-Host "! left running: $($_.Id), stopped"; Stop-Process -Id $_.Id -Force }
    Write-Host ("server exit code: {0}" -f $(if ($server.HasExited) { $server.ExitCode } else { 'still running' }))
    foreach ($pair in @(@($clientLog, 'client'), @($serverLog, 'server'), @($msLog, 'ms1'))) {
        if (Test-Path -LiteralPath $pair[0]) { Copy-Item -LiteralPath $pair[0] -Destination (Join-Path $OutDir "${Tag}_cs_$($pair[1]).log") -Force }
    }
    Remove-StandFile -Path $probe
}
Write-Host '--- client ---'
Show-StandLogLines $clientLog '\[cs\]|\[coop\] (my state|restored my|arrival|health |load:)|kept .* for the load|player data kept|\[pdata\] restored|did not take the host|session reset' 80
Write-Host '--- world server ---'
Show-StandLogLines $serverLog '\[coop\] checkpoint|\[coop\]   checkpoint|checkpoint sources|body report' 80
Write-Host '--- map server 1 ---'
Show-StandLogLines $msLog '\[base\]|checkpoint sources' 50
