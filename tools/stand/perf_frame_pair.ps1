$ErrorActionPreference = 'Stop'

# Paired frame evidence belongs to one process. Keep the engine filename intact
# so the analyzer can join the saved line and Lua frame numbers to this CSV.
$FrameAnalyzer = Join-Path $script:Root 'tests\tools\dx12_trace_summary.py'
$FrameError = '\[coop-perf\] !|\[frame-probe\] (?!requested |saved )|FATAL ERROR\b'
$FrameEnd = '\[coop-lua-frame\] end\s*$'

function Assert-FramePlan([string]$RootDir, [string]$Output, [string]$Program, [string]$Archive) {
    Assert-NoJunction -Dir $Output
    if ((Test-PerfSamePath $RootDir $Output) -or !(Test-StandForeignPath $Output $RootDir)) {
        throw 'frame output must be outside the stand'
    }
    if (Test-Path -LiteralPath (Join-Path $Output 'perf_single.pending')) {
        throw 'recover the interrupted run with -RecoverOnly first'
    }
    if (Test-Path -LiteralPath $Archive) { throw "choose a fresh label: $Archive already exists" }
    $folder = [IO.Path]::GetDirectoryName($Program)
    if ((Test-StandForeignPath $Program $RootDir) -or (Test-PerfSamePath $folder $RootDir) -or
        [IO.Path]::GetFileName($Program) -notin 'AnomalyCoopDX12AVX.exe', 'AnomalyDX12AVX.exe') {
        throw 'supply a DX12 executable in a separate stand folder'
    }
    foreach ($name in 'bin', 'gamedata', 'appdata', $DataName, $GuestDataName) {
        if (!(Test-StandForeignPath $Program (Join-Path $RootDir $name))) { throw "unsafe executable folder: $name" }
    }
    Assert-NoJunction -Dir $folder
    Assert-PerfPlainFile $Program
    # The engine appends this file to its arguments before opening the profile.
    foreach ($base in $RootDir, [IO.Path]::GetDirectoryName($folder)) {
        $extra = Join-Path $base 'commandline.txt'
        Assert-PerfPlainFile $extra
        if ((Test-Path -LiteralPath $extra) -and [IO.File]::ReadAllText($extra).Trim()) {
            throw "additional engine arguments in $extra"
        }
    }
    foreach ($name in 'appdata', 'gamedata\scripts', 'gamedata\configs') {
        Assert-NoJunction -Dir (Join-Path $RootDir $name)
    }
    foreach ($name in 'fsgame.ltx', 'appdata\user.ltx', 'gamedata\configs\axr_options.ltx') {
        Assert-PerfPlainFile (Join-Path $RootDir $name)
    }
    # The shared profile helper rewrites app_data_root. Reject overrides and
    # redirects before the stand is changed, including duplicate aliases.
    $fs = [IO.File]::ReadAllLines((Join-Path $RootDir 'fsgame.ltx'), $cp1251) -replace ';.*$', ''
    if ($fs -match '^\s*\$fs_root\$\s*=') { throw 'unexpected fs_root override' }
    foreach ($entry in @(@('app_data_root', 'fs_root', 'appdata'), @('logs', 'app_data_root', 'logs'),
                         @('game_saves', 'app_data_root', 'savedgames'))) {
        $prefix = '^\s*\$' + $entry[0] + '\$\s*='
        # FSGAME fields after the directory are an extension and a file dialog caption.
        $tail = if ($entry[0] -eq 'app_data_root') { '\s*$' } else { '\s*(?:\|[^|]*){0,2}$' }
        $expected = $prefix + '[^|]*\|[^|]*\|\s*\$' + $entry[1] + '\$\s*\|\s*' + $entry[2] + '\\' + $tail
        $lines = @($fs -match $prefix)
        if ($lines.Count -ne 1 -or $lines[0] -notmatch $expected) { throw "unsafe profile alias: $($entry[0])" }
    }
    if (!(Test-Path -LiteralPath $FrameAnalyzer -PathType Leaf)) { throw "missing analyzer: $FrameAnalyzer" }
    $null = Get-Command python -CommandType Application -ErrorAction Stop
}

# Recovery can resume an interrupted copy. Never replace unrelated evidence,
# follow a path supplied by a log, or require a complete capture to restore.
function Save-FrameFile([string]$Source, [string]$Target) {
    Assert-PerfPlainFile $Source
    Assert-PerfPlainFile $Target
    if (Test-Path -LiteralPath $Target) {
        if ((Get-PerfFileHash $Source) -ne (Get-PerfFileHash $Target)) { throw "archive collision: $Target" }
        return
    }
    Copy-StandFile -From $Source -To $Target
}

function Save-FramePair([string]$StandRoot, [string]$OutRoot, [string]$Run) {
    if ($Run -cnotmatch '^frames_[A-Za-z0-9_.-]+_(solo|host)$') { throw 'bad frame_run in the pending record' }
    $profile = Get-PerfProfile $StandRoot $Matches[1]
    if ((Test-PerfSamePath $StandRoot $OutRoot) -or !(Test-StandForeignPath $OutRoot $StandRoot)) {
        throw 'frame output must be outside the stand'
    }
    $archive = Join-Path $OutRoot $Run
    $logs = [IO.Path]::GetDirectoryName($profile.log)
    Assert-NoJunction -Dir $archive
    Assert-NoJunction -Dir $logs
    # A stop between directory creation and the owner marker leaves nothing
    # to archive. Restore the stand without claiming or deleting the directory.
    if ((Test-Path -LiteralPath $profile.data -PathType Container) -and
        !(Test-Path -LiteralPath $profile.fs) -and
        !(Get-ChildItem -LiteralPath $profile.data -Force | Select-Object -First 1)) {
        Write-Host "perf_single: left empty unmarked folder $($profile.data) untouched. Check it before reuse."
        return
    }
    Assert-PerfProfile $profile $OutRoot
    if (!(Test-Path -LiteralPath $logs -PathType Container)) { return }
    # Recovery can run under a different account. A fresh profile has at most
    # one engine log, and can still be empty if startup was interrupted.
    $journals = @(Get-ChildItem -LiteralPath $logs -File -Force -Filter 'xray_*.log')
    if ($journals.Count -gt 1) { throw "ambiguous engine logs in $logs" }
    if ($journals.Count) { Save-FrameFile $journals[0].FullName (Join-Path $archive 'game.log') }
    foreach ($trace in Get-ChildItem -LiteralPath $logs -File -Force -Filter 'frame_probe_*.csv') {
        Save-FrameFile $trace.FullName (Join-Path $archive $trace.Name)
    }
}

function Wait-FramePair([string]$Log, [Diagnostics.Process]$Game, [int]$Timeout, [switch]$Series) {
    if ($Series) {
        $Timeout += 120
        $FrameEnd = '\[frame-series\] complete\s*$'
        $FrameError = $script:FrameError + '|\[frame-series\] incomplete'
    }
    $hit = Wait-StandLogLine $Log "$FrameEnd|$FrameError" ([datetime]::UtcNow.AddSeconds($Timeout)) -PollMs 1000 -Processes $Game
    if (!$hit -and $Series) { throw 'incomplete engine series: timeout or process exit' }
    if (!$hit) { throw 'paired frame report did not finish before timeout or process exit' }
    if ($hit.Line -notmatch $FrameEnd) { throw $hit.Line }
    if ($Game.HasExited -and $Game.ExitCode -ne 0) { throw "capture process failed: $($Game.ExitCode)" }
}

function Complete-FramePair([string]$Archive, [string]$OriginalLog, [int]$ProcessId, [string]$Arguments,
                            [switch]$Series, [string]$RegistrationScript) {
    Assert-NoJunction -Dir $Archive
    $log = Join-Path $Archive 'game.log'
    Assert-PerfPlainFile $log
    $lines = @(Read-StandLogLines $log $cp1251)
    if (@($lines -match '^\s*command line\s+').Count -ne 1 -or (Get-PerfCommandKeys $lines) -ne " $Arguments ") {
        throw 'unexpected command line in paired log'
    }
    $armed = '\[coop-perf\] paired capture armed\b'
    $suffix = '\d+'
    if ($Series) {
        $armed = '\[coop-perf\] series armed\s*$'
        $suffix = 'series_[1-9][0-9]*'
        if (($lines -match '\[frame-series\] incomplete') -or
            @($lines -match '\[frame-series\] complete\s*$').Count -ne 1 -or
            @($lines -match '\[frame-series\] requested 120 seconds\s*$').Count -ne 1) {
            throw 'incomplete or ambiguous engine series'
        }
    }
    if (($lines -match $FrameError) -or @($lines -match $armed).Count -ne 1) {
        throw 'failed or ambiguous paired capture'
    }
    $traces = @(Get-ChildItem -LiteralPath $Archive -Force -File -Filter 'frame_probe_*.csv')
    if ($traces.Count -ne 1 -or !$traces[0].Length -or $traces[0].Name -notmatch "^frame_probe_$($ProcessId)_${suffix}\.csv$") {
        throw 'expected one nonempty frame CSV from the launched process'
    }
    $trace = $traces[0]
    Assert-PerfPlainFile $trace.FullName
    $saved = @($lines -match '\[frame-probe\] saved ')
    $expected = Join-Path ([IO.Path]::GetDirectoryName($OriginalLog)) $trace.Name
    if ($saved.Count -ne 1 -or $saved[0] -notmatch '\[frame-probe\] saved (.+?)\s*$' -or
        !(Test-PerfSamePath ($Matches[1].Trim('"').Replace('/', '\')) $expected)) {
        throw 'saved path does not match the profile CSV'
    }
    if ($Series) {
        $report = Join-Path $Archive 'series.json'
        if (Test-Path -LiteralPath $report) { throw 'analysis output already exists' }
        $result = @(& python -B -E -s $FrameAnalyzer $trace.FullName)
        if ($LASTEXITCODE -ne 0 -or !$result) { throw 'incomplete or invalid engine series' }
        Write-StandLines -Path $report -Lines $result -Encoding $utf8
        $result | ForEach-Object { Write-Host $_ }
        return
    }
    if ($RegistrationScript) {
        $profile = [regex]::Escape("registrations_v2:${RegistrationScript}:256:")
        if (@($lines -cmatch "\[coop-lua-frame\] begin .* profiler=$($profile)[01]:(0|[1-9][0-9]{0,15})\s*$").Count -ne 1) {
            throw 'paired log did not profile the selected Lua registration script'
        }
        if ($lines -cmatch "\[coop-lua-frame\] begin .* profiler=$($profile)[01]:0\s*$") {
            throw 'no calls from the selected Lua registration script in the capture window'
        }
    }
    $selected = Join-Path $Archive 'selected.csv'
    $rank = Join-Path $Archive 'rank.txt'
    if ((Test-Path -LiteralPath $selected) -or (Test-Path -LiteralPath $rank)) { throw 'analysis output already exists' }
    $result = @(& python -B -E -s $FrameAnalyzer $trace.FullName $selected --rank --lua-log $log --require-pair)
    if ($LASTEXITCODE -ne 0 -or !$result -or !(Test-Path -LiteralPath $selected -PathType Leaf)) {
        throw "frame analyzer failed (exit $LASTEXITCODE)"
    }
    Write-StandLines -Path $rank -Lines $result -Encoding $utf8
    $result | ForEach-Object { Write-Host $_ }
}
