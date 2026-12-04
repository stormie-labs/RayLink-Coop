# Prepare a test player from the launcher stand, or manually test a Server started by that player.
#   powershell -ExecutionPolicy Bypass -File tools\stand\auto_world.ps1 -PrepareOnly
#   powershell -ExecutionPolicy Bypass -File tools\stand\run_guarded.ps1 -Script auto_world.ps1 -Out auto_world.out
param(
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [switch]$PrepareOnly,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Mode = 'new',
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Faction = 'stalker',
    [int]$JoinWaitS = 900,
    [int]$WatchS = 45,
    [switch]$Perf,
    [ValidateRange(0, 65535)][int]$Port = 0,
    [ValidateSet(-1, 0, 1)][int]$HeadlessTracks = -1
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')

function Set-AutoWorldUserLines([string[]]$Lines, [System.Collections.IDictionary]$Settings) {
    $result = [Collections.Generic.List[string]]::new()
    $result.AddRange($Lines)
    foreach ($key in $Settings.Keys) {
        $line = "$key $($Settings[$key])"
        $at = $result.FindIndex([Predicate[string]] { param($entry) $entry -match "^$key\s" })
        if ($at -lt 0) { $result.Add($line) } else { $result[$at] = $line }
    }
    $result
}

function Get-AutoWorldChildren([Diagnostics.Process]$Parent, [string]$Root) {
    foreach ($entry in @(Get-CimInstance -ClassName Win32_Process -Filter "ParentProcessId = $($Parent.Id)")) {
        if ($entry.Name -notin @('AnomalyCoopDX11AVX.exe', 'RayLinkServer.exe') -or
            -not $entry.CreationDate -or (Test-StandForeignPath $entry.ExecutablePath $Root)) { continue }
        $child = Get-Process -Id $entry.ProcessId -ErrorAction SilentlyContinue
        if (-not $child) { continue }
        try {
            if ($child.HasExited -or $child.StartTime -lt $Parent.StartTime -or
                [Math]::Abs(($child.StartTime - $entry.CreationDate).TotalMilliseconds) -gt 1 -or
                $child.Path -ne $entry.ExecutablePath) { continue }
            $null = $child.Handle
        } catch [System.InvalidOperationException], [System.ComponentModel.Win32Exception] { continue }
        $child
        Get-AutoWorldChildren $child $Root
    }
}

$Stand = (Get-StandFullPath $Stand).TrimEnd('\')
Assert-NoJunction -Dir $Stand
if (Get-Process -Name 'AnomalyCoop*', 'RayLinkServer*' -ErrorAction SilentlyContinue) { throw 'a game is running' }
$encoding = [Text.Encoding]::GetEncoding(1251)
$appdata = Join-Path $Stand 'appdata_t'
$user = Join-Path $appdata 'user.ltx'
if ($PrepareOnly) {
    # The launcher seeds appdata_a's user settings and distributes the mod defaults under appdata.
    $launcher = Join-Path $Stand 'appdata_a'
    Assert-NoJunction -Dir $launcher
    $seedLines = $null
    if (-not (Test-Path -LiteralPath $user -PathType Leaf)) {
        $seedUser = Join-Path $launcher 'user.ltx'
        if (-not (Test-Path -LiteralPath $seedUser -PathType Leaf)) { throw "missing launcher user profile: $seedUser" }
        $seedLines = [IO.File]::ReadAllLines($seedUser, $encoding)
    }
    $profile = New-StandTestProfile $Stand 'fsgame.ltx' 'appdata' 'fsgame_t.ltx' 'appdata_t' -ExcludeFiles @(
        'user.ltx', 'coop_player.key') -ExcludeDirs @('savedgames', 'logs', 'raylink', 'screenshots')
    if ($null -ne $seedLines) {
        $settings = [ordered]@{
            rs_screenmode = 'windowed'
            vid_mode = '1280x720'
            g_always_active = 'on'
            coop_nick = 'tester'
            log_timestamps = '1'
        }
        Write-StandLines -Path $profile.UserLtx -Lines (Set-AutoWorldUserLines $seedLines $settings) -Encoding $encoding
    }
    $cache = Join-Path $launcher 'shaders_cache'
    if (Test-Path -LiteralPath $cache -PathType Container) {
        Assert-NoJunction -Dir $cache
        Copy-StandTree -From $cache -To (Join-Path $profile.Appdata 'shaders_cache')
    }
    Invoke-HeadProfile -Stand $Stand
    Write-Host 'prepared fsgame_t.ltx and appdata_t'
    return
}

if (-not (Test-Path -LiteralPath (Join-Path $Stand 'fsgame_t.ltx') -PathType Leaf) -or
    -not (Test-Path -LiteralPath $user -PathType Leaf)) {
    throw 'run tools\stand\auto_world.ps1 -PrepareOnly first'
}
Assert-NoJunction -Dir $appdata
Invoke-HeadProfile -Stand $Stand
if ($HeadlessTracks -ge 0) {
    $lines = [IO.File]::ReadAllLines($user, $encoding)
    Write-StandLines -Path $user -Lines (Set-AutoWorldUserLines $lines @{ coop_headless_tracks = $HeadlessTracks }) -Encoding $encoding
}
if ($Port -gt 0) {
    $optFile = Join-Path $appdata 'axr_options.ltx'
    $opt = [Collections.Generic.List[string]]::new()
    if (Test-Path -LiteralPath $optFile) { $opt.AddRange([IO.File]::ReadAllLines($optFile, $encoding)) }
    $portLine = "coop/coop_player/host_port = $Port"
    $at = $opt.FindIndex([Predicate[string]] { param($line) $line -match '^\s*coop/coop_player/host_port\s*=' })
    if ($at -ge 0) { $opt[$at] = $portLine }
    else {
        $section = $opt.FindIndex([Predicate[string]] { param($line) $line -match '^\s*\[options\]' })
        if ($section -ge 0) { $opt.Insert($section + 1, $portLine) } else { $opt.Add('[options]'); $opt.Add($portLine) }
    }
    Write-StandLines -Path $optFile -Lines $opt -Encoding $encoding
}

$exe = Join-Path $Stand 'bin\AnomalyCoopDX11AVX.exe'
$world = Join-Path $Stand 'appdata_t_world'
$logName = 'logs\xray_' + $env:USERNAME + '.log'
$clientLog = Join-Path $appdata $logName
$serverLog = Join-Path $world $logName
foreach ($log in @($clientLog, $serverLog)) { Remove-StandFile -Path $log }
$probe = Join-Path $Stand 'gamedata\scripts\coop_zz_perf.script'
if ($Perf -and (Test-Path -LiteralPath $probe)) { throw "scenario file already exists: $probe" }
$probeKey = if ($Perf) { ' -coop_perf' } else { '' }
$game = $null
$children = @()
try {
    if ($Perf) { Copy-StandFile -From (Join-Path $PSScriptRoot 'coop_zz_perf.script') -To $probe }
    $started = [datetime]::UtcNow
    $game = Start-Process -FilePath $exe -WorkingDirectory $Stand -PassThru -ArgumentList (
        "-fsltx fsgame_t.ltx -dbg -coop_world_auto $Mode -coop_world_faction $Faction$probeKey")
    $null = $game.Handle
    Write-Host "game pid $($game.Id): -coop_world_auto $Mode"
    $joined = [bool](Wait-StandLogLine $clientLog '\[coop\] join complete|\[coop-world-wait\] joined' (
        $started.AddSeconds($JoinWaitS)) -PollMs 2000 -Processes $game)
    Write-Host ("joined: {0} after {1:N0} s" -f $joined, ([datetime]::UtcNow - $started).TotalSeconds)
    if ($joined) { Start-Sleep -Seconds $WatchS }
} finally {
    try {
        if ($game) {
            $discoveryError = $null
            try { $children = @(Get-AutoWorldChildren $game $Stand) } catch { $discoveryError = $_ }
            Write-Host ("processes beside the game before it stops: {0}" -f ($children.Id -join ', '))
            $stuck = @(Stop-StandClients $game)
            if ($stuck) { Write-Host "! game $stuck did not stop in 15 s" }
            else { Write-Host 'game stopped (its pipe to the world server is closed)' }
            if ($discoveryError) { throw $discoveryError }
            $until = [datetime]::UtcNow.AddSeconds(150)
            while ([datetime]::UtcNow -lt $until -and @($children | Where-Object { -not $_.HasExited }).Count) {
                Start-Sleep -Seconds 2
            }
            $left = @($children | Where-Object { -not $_.HasExited })
            if ($left) {
                Write-Host ("! still running after 150 s: {0}; stopping by force" -f ($left.Id -join ', '))
                $stuck = @(Stop-StandClients $left)
                if ($stuck) { Write-Host "! stand process $($stuck -join ', ') did not stop in 15 s" }
            } elseif ($children.Count) { Write-Host 'the world server and its map servers went down by themselves' }
            else { Write-Host 'no world server process was found at shutdown' }
        }
    } finally {
        foreach ($child in $children) { $child.Dispose() }
        if ($game) { $game.Dispose() }
        if ($Perf) { Remove-StandFile -Path $probe }
    }
}
Write-Host '--- game: the world flow ---'
if (Test-Path -LiteralPath $clientLog) {
    Select-String -LiteralPath $clientLog -Pattern '\[coop-world-wait\]|\[coop-newgame\]|world server|\[coop-probe\]|LUA error|coop_world|join complete|refused|rejected' |
        Select-Object -First 60 | ForEach-Object { Hide-Hex $_.Line }
} else { Write-Host 'no game log' }
if ($Perf -and (Test-Path -LiteralPath $clientLog)) {
    Write-Host '--- game: the frame ---'
    Select-String -LiteralPath $clientLog -Pattern 'coop_mapserver_stats|hud v2: frame|coop-perf|coop_ini_stats|coop_memory_map|private allocations|MB committed|^\[coop\]\s+\d+ items' |
        ForEach-Object { Hide-Hex $_.Line }
}
Write-Host '--- world server ---'
if (Test-Path -LiteralPath $serverLog) {
    Select-String -LiteralPath $serverLog -Pattern 'command line|stag|creator|operator|session is up|the world is saved|autosave coop_auto|bad_args|FATAL|stack trace|LUA error' |
        Select-Object -First 40 | ForEach-Object { Hide-Hex $_.Line }
} else { Write-Host "no world server log at $serverLog" }
Write-Host '--- the world folder and the cards ---'
if (Test-Path -LiteralPath $world) { Get-ChildItem -LiteralPath $world | ForEach-Object { $_.Name } }
Get-ChildItem -LiteralPath (Join-Path $appdata 'savedgames') -Filter '*.cgame.json' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime |
    Select-Object -Last 1 | ForEach-Object { $_.Name; Hide-Hex ([IO.File]::ReadAllText($_.FullName)) }
Write-Host '--- the journal of the world''s saves ---'
Get-ChildItem -LiteralPath (Join-Path $appdata 'savedgames') -Filter '*.csaves.json' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime |
    Select-Object -Last 1 | ForEach-Object { $_.Name; Hide-Hex ([IO.File]::ReadAllText($_.FullName)) }
Get-ChildItem -LiteralPath (Join-Path $appdata 'savedgames') -Filter 'coop_auto_*.scop' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime |
    Select-Object -Last 4 | ForEach-Object { '{0}  {1:yyyy-MM-dd HH:mm:ss}  {2} bytes' -f $_.Name, $_.LastWriteTime, $_.Length }
