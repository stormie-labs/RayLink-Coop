# Stage 1 headless check of the dedicated host (docs/plans/2026-11-12-split-levels-no-reloads.md): a hidden server with a new world or
# -coop_load last, commands through its stdin pipe, the pipe closed = save and quit. No player, no window.
#   powershell -ExecutionPolicy Bypass -File tools/ded_check.ps1 -GameDir C:\RayLinkGames\stands\gamma-dev -World new
#   powershell -ExecutionPolicy Bypass -File tools/ded_check.ps1 -GameDir C:\RayLinkGames\stands\gamma-dev -World last
# Stage 2 (plan 2026-11-12-split-levels-native.md 6.3): with -coop_hidden the server's standard output is a pipe; the script waits for
# "@rl phase ready" (and takes the port of "@rl ready port=") and for "@rl phase down" there. The log file stays the evidence printed
# at the end; without -Hidden the server writes no stdout and the script waits on the log as before.
# Exit code 0: every step passed (the last line is "PASS").
param(
    [string]$GameDir = 'C:\RayLinkGames\stands\gamma-dev',
    [string]$Exe = 'bin\AnomalyCoopDX11AVX.exe',
    [ValidateSet('new', 'last')][string]$World = 'new',
    [int]$Port = 27960,
    [int]$UpTimeoutS = 900,      # HostAutostart gives up at 15 min itself
    [int]$QuitTimeoutS = 120,
    [switch]$Hidden = $true,
    [switch]$Bom                 # write a UTF-8 BOM before the first command, as PowerShell pipes do: it must be harmless now
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'stand_common.ps1')  # Remove-StandFile: never delete through a junction or with a cleared read-only attribute (TZ R21)
$log = Join-Path $GameDir ('appdata_server\logs\xray_' + $env:USERNAME + '.log')
if (Get-NetUDPEndpoint -LocalPort $Port -ErrorAction SilentlyContinue) { throw "UDP port $Port is taken" }
Remove-StandFile -Path $log

$worldKey = if ($World -eq 'new') { '-coop_new' } else { '-coop_load last' }
$hiddenKey = if ($Hidden) { ' -coop_hidden' } else { '' }
$argsLine = "-fsltx fsgame_server.ltx -coop_dedicated $Port $worldKey$hiddenKey -dbg"
$p = Start-StandServer -Stand $GameDir -Exe (Join-Path $GameDir $Exe) -Arguments $argsLine -Dedicated -CaptureStdout
$in = [System.IO.StreamWriter]::new($p.StandardInput.BaseStream, [System.Text.UTF8Encoding]::new($Bom.IsPresent))
$in.AutoFlush = $true
$in.NewLine = "`n"
Write-Host "pid $($p.Id): $argsLine"

# The server's stdout, read without blocking: one ReadLineAsync at a time, taken when it is done. Every wait pumps it, so the pipe never
# fills (the server would drop log lines then, never block, but the @rl lines are what we wait for).
$script:outLines = [System.Collections.Generic.List[string]]::new()
$script:outTask = $p.StandardOutput.ReadLineAsync()
$script:outEnded = $false
function Read-Out {
    while (-not $script:outEnded -and $script:outTask.IsCompleted) {
        $line = $script:outTask.Result
        if ($null -eq $line) { $script:outEnded = $true; break }
        $script:outLines.Add($line)
        if ($line.StartsWith('@rl ')) { Write-Host "  $line" }
        $script:outTask = $p.StandardOutput.ReadLineAsync()
    }
}

# An exact @rl line of the server's stdout (a CR at its end is not part of it); the first match, or $null.
function Find-Out([string]$pattern) {
    Read-Out
    foreach ($l in $script:outLines) { if ($l.TrimEnd("`r") -match $pattern) { return $l.TrimEnd("`r") } }
    return $null
}

function Wait-Out([string]$pattern, [int]$seconds) {
    $until = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $until) {
        $found = Find-Out $pattern
        if ($found) { return $found }
        if ($script:outEnded -or $p.HasExited) {
            Start-Sleep -Seconds 1
            $found = Find-Out $pattern
            if ($found) { return $found }
            $exit = if ($p.HasExited) { "exited ($($p.ExitCode))" } else { 'closed its stdout' }
            $err = Find-Out '^@rl error '
            throw "the server $exit before '$pattern' on its stdout$(if ($err) { ": $err" })"
        }
        $err = Find-Out '^@rl error '
        if ($err) { throw "the server gave up: $err" }
        Start-Sleep -Milliseconds 500
    }
    throw "no '$pattern' on the server's stdout in $seconds s"
}


function Wait-Line([string]$pattern, [int]$seconds) {
    $hit = Wait-StandLogLine $log $pattern ([DateTime]::UtcNow.AddSeconds($seconds)) -PollMs 2000 -Check { Read-Out } -Processes $p
    if ($hit) { return }
    if ($p.HasExited) {
        # The last lines can reach the reader just after the process stops.
        Start-Sleep -Seconds 2
        if (Find-StandLogLine $log $pattern) { return }
        throw "the server exited ($($p.ExitCode)) before '$pattern'"
    }
    throw "no '$pattern' in $seconds s"
}

$quitRequested = $false
$shutdown = $null
$requestEof = {
    # Closing the pipe is part of the stdout protocol canary.
    if (-not $quitRequested) { $in.Close() }
}
try {
    $t0 = Get-Date
    if ($Hidden) {
        Wait-Out '^@rl phase ready$' $UpTimeoutS | Out-Null
        $ready = Find-Out '^@rl ready port=\d+'
        if (-not $ready) { throw "'@rl phase ready' came without '@rl ready port=...' before it" }
        $saidPort = [int]($ready -replace '^@rl ready port=(\d+).*$', '$1')
        if ($saidPort -ne $Port) { throw "the server says port $saidPort, it was given $Port" }
    } else {
        Wait-Line '\[coop\] dedicated: the session is up on port' $UpTimeoutS
    }
    Write-Host ("session up after {0:N0} s" -f ((Get-Date) - $t0).TotalSeconds)
    $udp = Get-NetUDPEndpoint -LocalPort $Port -ErrorAction SilentlyContinue | Where-Object OwningProcess -eq $p.Id
    Write-Host "UDP $Port owned by the server: $([bool]$udp)"
    if (-not $udp) { throw "UDP port $Port is not the server's" }

    $in.WriteLine('coop_status')
    Wait-Line '\[coop\] phase hosting, self' 60   # print_status: a BOM before this line made it "Unknown command" before
    $in.WriteLine('coop_players')
    Wait-Line '\[coop\] 0 player\(s\) in the session' 180   # a new world autosaves in its first frames: one frame took 11 s (2026-11-12)

    $in.Close()
    $quitRequested = $true
    if ($Hidden) {
        Wait-Out '^@rl phase saving$' 90 | Out-Null
        Wait-Out '^@rl phase down$' 90 | Out-Null
    }
    Wait-Line '\[coop\] dedicated: the world is saved, the host goes down' 90
    $shutdown = Stop-StandServer -Process $p -DumpName 'ded_check_server_hung' -Log $log -QuitTimeoutMs (
        $QuitTimeoutS * 1000) -RequestQuit $requestEof
    if ($shutdown.Outcome -eq 'TimedOut') { throw "the server did not exit in $QuitTimeoutS s" }
    if ($shutdown.InputError) { throw $shutdown.InputError }
    Write-Host "exit code $($p.ExitCode)"
    Read-Out
    Write-Host "stdout: $($script:outLines.Count) line(s), $(@($script:outLines | Where-Object { $_.StartsWith('@rl ') }).Count) of them @rl"
    if ($Hidden -and -not (Find-Out '^@rl phase starting$')) { throw "no '@rl phase starting' on the server's stdout" }
    if ($p.ExitCode -ne 0) { throw "the server's exit code is $($p.ExitCode)" }
    Select-String -LiteralPath $log -Pattern '\[coop\] (autostart|dedicated|phase)|! \[coop\]|Unknown command: .*coop_(status|players)|autosave|ModelPool|Lua error survived' | ForEach-Object { $_.Line }
    if (Select-String -LiteralPath $log -Pattern 'Unknown command: .*coop_(status|players)' -Quiet) { throw 'a command of the pipe was not understood' }
    Write-Host 'PASS'
} finally {
    if (-not $shutdown -and -not $p.HasExited) {
        $null = Stop-StandServer -Process $p -DumpName 'ded_check_server_hung' -Log $log -QuitTimeoutMs (
            $QuitTimeoutS * 1000) -RequestQuit $requestEof
    }
    $p.Dispose()
}
