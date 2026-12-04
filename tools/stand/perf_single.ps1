# The one-process frame benchmark of the stand (docs\MEASURE.md): a single player game (-Role solo) or a Co-op host with no
# client (-Role host), a new game in the rookie village from a fresh profile of its own (fsgame_perf.ltx, appdata_perf seeded
# with the stand's appdata\user.ltx only, the same fixed settings for both roles), the exe from an isolated copy of the
# stand's bin (bin_perf) or a test exe the caller puts inside the stand. coop_zz_perf.script logs coop_mapserver_stats every
# 10 s after 20 s of warm-up and coop_status every 30 s; -Lua adds coop_route's timing, -Items the item_state handlers
# timed by name (coop_zz_perf_items.script). Not shipped with the game; runs only while no game runs on the machine.
# The summary's worst frame leaves out the windows the probe marked with one of its own dumps (coop_status and the like stall
# the frame they run in); it lists them with their own worst.
#   powershell -ExecutionPolicy Bypass -File tools\stand\perf_single.ps1 -Role solo -Label new [-Lua] [-Items] [-Exe <exe in the stand>]
#   powershell -ExecutionPolicy Bypass -File tools\stand\perf_single.ps1 -Role host -Label new [-Lua] [-Items] [-Exe <exe in the stand>]
#   powershell -ExecutionPolicy Bypass -File tools\stand\perf_single.ps1 -Summarize <log>[,<log>...]   one line per run
#   ... -Summarize <log> -Role solo|host [-WindowS <s>] [-Port <p>] [-Lua] [-Items]   also checks it as a run's log (PASS/FAIL)
#   -DryRun prints the plan and writes nothing; -RecoverOnly puts back what a broken run left in the stand (no game running).
# PASS needs the game's own log to show the role and keys asked for and all ceil(WindowS/10) samples of the window; the
# item_state timing is optional: its absence is said in the summary and does not fail the run.
# The log goes to <OutDir>\<Label>_perf_single_<Role>.log, its summary next to it (.summary.txt). The last line is
# "perf_single: PASS" or "perf_single: FAIL (<why>)".
param(
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [ValidateSet('solo', 'host')][string]$Role = '',
    [ValidatePattern('^[A-Za-z0-9_.-]+$')][string]$Label = 'perf',
    [string]$Exe = '',                    # a test exe inside the stand (not its bin); default: the copy bin_perf of bin
    [switch]$Lua,                         # -coop_perf_lua: coop_route's timing for the window
    [switch]$Items,                       # -coop_perf_items: the item_state actor_on_update handlers timed by name
    [switch]$NoSound,
    [string]$Faction = 'stalker',
    [string]$Map = 'rookie_village',
    [ValidateRange(1024, 65535)][int]$Port = 27995,
    [ValidateRange(60, 3600)][int]$StartTimeoutS = 900,
    [ValidateRange(10, 3600)][int]$WindowS = 150,   # after the probe's 20 s of warm-up
    [string]$OutDir = '',
    [switch]$DryRun,
    [switch]$RecoverOnly,
    [string]$Summarize = '',               # with -Role also the check of a run: its role, keys and the whole window
    [ValidatePattern('^[A-Za-z0-9_.*-]+$')][string[]]$AlsoGuard = @()  # more process names that count as a game (tests)
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')  # Write-Stand*, Copy-Stand*, Remove-Stand*: never write through a hard link
$inv = [Globalization.CultureInfo]::InvariantCulture
$cp1251 = [Text.Encoding]::GetEncoding(1251)
$utf8 = [Text.UTF8Encoding]::new($false)  # the record and the summary: as [IO.File]::WriteAllLines wrote them
$Owner = 'raylink_perf_single.owner'  # the mark of a folder this scenario made: anything without it is not touched
$FsName = 'fsgame_perf.ltx'
$DataName = 'appdata_perf'
$BinName = 'bin_perf'
$ExeName = 'AnomalyCoopDX11AVX.exe'
$Probes = @('coop_zz_perf.script', 'coop_zz_perf_items.script')
$BackupName = '^perf_single_options_[0-9a-f]{12}\.ltx$'  # the only name a run gives the copy of axr_options.ltx
$Need = [int][Math]::Ceiling($WindowS / 10.0)            # coop_zz_perf.script samples every 10 s

# The samples of the window: the first stats line after each "[coop-perf] sample <k>", in order; with $Need only k <= $Need
# (the requested window), the samples after it are the game still running while it is closed. dumps: window k -> the probe's
# own dumps that stalled a frame of it ("<command> <ms> ms"), by the probe's marks.
function Get-PerfSamples([string[]]$Lines, [int]$Need = 0) {
    $samples = [Collections.Generic.List[object]]::new()
    $dumps = [Collections.Generic.Dictionary[int, Collections.Generic.List[string]]]::new()
    $k = 0; $taken = $true; $parts = $null
    foreach ($line in $Lines) {
        $d = [regex]::Match($line, '\[coop-perf\] probe dump in window (\d+): (\S+) took (\S+) ms\s*$')
        if ($d.Success) {
            $w = [int]$d.Groups[1].Value
            if (-not $dumps.ContainsKey($w)) { $dumps[$w] = [Collections.Generic.List[string]]::new() }
            $dumps[$w].Add("$($d.Groups[2].Value) $($d.Groups[3].Value) ms")
            continue
        }
        $s = [regex]::Match($line, '\[coop-perf\] sample (\d+)\s*$')
        if ($s.Success) { $k = [int]$s.Groups[1].Value; $taken = $false; continue }
        if ($k -eq 0 -or ($Need -gt 0 -and $k -gt $Need)) { continue }
        $m = [regex]::Match($line, 'coop_mapserver_stats: private .*frame avg ([0-9.]+) ms, worst (\d+) ms, (\d+) frames')
        if ($m.Success -and -not $taken) {
            $taken = $true
            $samples.Add([pscustomobject]@{ k = $k; avg = [double]::Parse($m.Groups[1].Value, $inv)
                worst = [int]$m.Groups[2].Value; frames = [int]$m.Groups[3].Value })
        } elseif ($line -match 'coop_mapserver_stats: frame parts') { $parts = $line }
    }
    return [pscustomobject]@{ list = $samples; parts = $parts; dumps = $dumps }
}

# The keys the game was started with, by the engine's own first line ("command line "<exe>" <keys>"); $null without it.
function Get-PerfCommandKeys([string[]]$Lines) {
    foreach ($line in $Lines) {
        $m = [regex]::Match($line, '^\s*command line\s+(?:"[^"]*"|\S+)(.*)$')
        if ($m.Success) { return ' ' + ($m.Groups[1].Value -replace '\s+', ' ').Trim() + ' ' }
    }
    return $null
}

# What keeps a run's log from being the run asked for: its role and keys by the command line, the whole window measured.
function Get-PerfProblems([string[]]$Lines, [string]$Role, [int]$Port, [int]$Need, [bool]$WithLua, [bool]$WithItems) {
    $problems = [Collections.Generic.List[string]]::new()
    $keys = Get-PerfCommandKeys $Lines
    if ($null -eq $keys) {
        $problems.Add('no command line in the log: the role and keys of the run are unknown')
    } else {
        if ($keys -notmatch " -fsltx $([regex]::Escape($FsName)) ") { $problems.Add("not the test profile: no '-fsltx $FsName'") }
        if ($keys -notmatch ' -coop_perf ') { $problems.Add("no '-coop_perf' in the command line") }
        $hostKeys = ($keys -match " -coop_host $Port ") -and ($keys -match ' -coop_nick perf_host ')
        $anyHost = $keys -match ' -coop_(host|connect)\b'
        if ($Role -eq 'host' -and -not $hostKeys) { $problems.Add("not the role host: no '-coop_nick perf_host -coop_host $Port'") }
        if ($Role -eq 'solo' -and $anyHost) { $problems.Add('not the role solo: the command line has Co-op session keys') }
        foreach ($pair in @(@('-coop_perf_lua', $WithLua), @('-coop_perf_items', $WithItems))) {
            $has = $keys -match " $($pair[0]) "
            if ($has -ne $pair[1]) { $problems.Add("$($pair[0]) $(if ($pair[1]) { 'asked for but not' } else { 'not asked for but' }) in the command line") }
        }
    }
    $got = (Get-PerfSamples $Lines $Need).list.Count
    if ($got -lt $Need) { $problems.Add("the window has $got of $Need samples ($($Need * 10) s asked for)") }
    return $problems
}

function Get-PerfSummary([string]$Path, [int]$Need = 0) {
    $lines = @(Read-StandLogLines $Path $cp1251)
    $name = [IO.Path]::GetFileNameWithoutExtension($Path)
    if (-not ($lines -match '\[coop-perf\] sample 1\s*$')) { throw "${name}: no window samples (no '[coop-perf] sample 1' line)" }
    $window = Get-PerfSamples $lines $Need
    # worst: of the windows the probe's own dumps did not stall (of all of them when every window has one)
    $n = 0; $frames = 0; $total = 0.0; $worst = 0; $clean = -1; $lo = [double]::MaxValue; $hi = 0.0
    $dumped = [Collections.Generic.List[string]]::new()
    foreach ($s in $window.list) {
        $n++; $frames += $s.frames; $total += $s.avg * $s.frames
        $worst = [Math]::Max($worst, $s.worst)
        if ($window.dumps.ContainsKey($s.k)) { $dumped.Add("window $($s.k) worst $($s.worst) ms ($($window.dumps[$s.k] -join ', '))") }
        else { $clean = [Math]::Max($clean, $s.worst) }
        $lo = [Math]::Min($lo, $s.avg); $hi = [Math]::Max($hi, $s.avg)
    }
    $parts = $window.parts
    if ($n -eq 0 -or $frames -eq 0) { throw "${name}: no window samples (no stats line after '[coop-perf] sample 1')" }
    $mean = $total / $frames
    $out = [Collections.Generic.List[string]]::new()
    $out.Add([string]::Format($inv, '{0}: samples {1}, frames {2}, avg {3:0.00} ms ({4:0.0} fps), worst {5} ms, sample avg {6:0.0}..{7:0.0} ms',
        $name, $n, $frames, $mean, (1000.0 / $mean), $(if ($clean -ge 0) { $clean } else { $worst }), $lo, $hi))
    if ($dumped.Count) {
        $head = if ($clean -ge 0) { 'probe dumps left out of worst' } else { 'probe dumps in every window, worst is over all of them' }
        $out.Add("  ${head}: $($dumped -join '; ')")
    }
    if ($parts) { $out.Add('  ' + $parts.Trim()) }
    # coop_route's timing: the last block coop_status printed
    $top = -1
    for ($i = $lines.Count - 1; $i -ge 0; $i--) { if ($lines[$i] -match '\[coop-route\] timing by ms #1 ') { $top = $i; break } }
    if ($top -ge 0) {
        for ($i = $top; $i -lt $lines.Count -and $lines[$i] -match '\[coop-route\] timing by '; $i++) { $out.Add('  ' + $lines[$i].Trim()) }
    }
    # the item_state handlers: the last line of each
    $items = [ordered]@{}
    foreach ($line in $lines) {
        $m = [regex]::Match($line, '\[coop-perf-items\] item_state \S+ (.+?): ')
        if ($m.Success) { $items[$m.Groups[1].Value] = $line.Trim() }
        elseif ($line -match '\[coop-perf-items\] !') { $items['!'] = $line.Trim() }
    }
    foreach ($v in $items.Values) { if ($v -notmatch '\[coop-perf-items\] !') { $out.Add('  ' + $v) } }
    $keys = Get-PerfCommandKeys $lines
    $hasItems = @($items.Keys | Where-Object { $_ -ne '!' }).Count -gt 0
    if (-not $hasItems -and ($items.Contains('!') -or ($keys -and $keys -match ' -coop_perf_items '))) {
        $reason = if ($items.Contains('!')) { $items['!'] -replace '^.*\[coop-perf-items\] !\s*', '' } else { 'no [coop-perf-items] line in the log' }
        $out.Add("  item_state timing: missing ($reason)")
    }
    $errors = @($lines | Where-Object { $_ -match 'LUA error|SCRIPT ERROR' }).Count
    $out.Add("  lua errors in the log: $errors")
    return $out
}

function Test-PerfSamePath([string]$A, [string]$B) {
    return [string]::Equals($A.TrimEnd('\'), $B.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)
}

# A file a record names is a plain file: never a link to something else.
function Assert-PerfPlainFile([string]$Path) {
    if ((Test-Path -LiteralPath $Path) -and ([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint)) {
        throw "refusing a link the pending record names: $Path"
    }
}

# SHA-256 by .NET: Get-FileHash lives in a module a shell with another PSModulePath does not load
function Get-PerfFileHash([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($Path))).Replace('-', '') }
    finally { $sha.Dispose() }
}

# The record of a run (perf_single.pending in the out folder), every entry checked before anything changes: its stand is
# this stand; the copy of axr_options.ltx is a plain file in the out folder under the exact name a run gives it; a probe is
# one of this scenario's names in the stand's scripts, with the hash of the copy the run put in. A record without the hash
# (written before hashes were kept) is matched against the probe's source next to this script, the file that run copied.
function Read-PerfPending([string]$File, [string]$StandRoot, [string]$OutRoot, [string]$Options, [string]$Scripts) {
    Assert-NoJunction -Dir ([IO.Path]::GetDirectoryName($Options))
    Assert-NoJunction -Dir $Scripts
    Assert-PerfPlainFile $File
    $rec = @{}
    $entries = [Collections.Generic.List[object]]::new()
    foreach ($line in [IO.File]::ReadAllLines($File)) {
        if (-not $line.Trim()) { continue }
        $m = [regex]::Match($line, '^(stand|options_backup|options_existed|probe)=(.*)$')
        if (-not $m.Success) { throw "the pending record $File has a line it does not know: '$line'" }
        $k = $m.Groups[1].Value; $v = $m.Groups[2].Value
        if ($k -ne 'probe') {
            if ($rec.ContainsKey($k)) { throw "the pending record $File names $k twice" }
            $rec[$k] = $v
            continue
        }
        $p = [regex]::Match($v, '^([^|]+?)(?:\|([0-9A-Fa-f]{64}))?$')
        if (-not $p.Success -or -not [IO.Path]::IsPathRooted($p.Groups[1].Value)) { throw "the pending record $File has a bad probe entry: '$v'" }
        $full = Get-StandFullPath $p.Groups[1].Value
        $name = [IO.Path]::GetFileName($full)
        if (-not (Test-PerfSamePath ([IO.Path]::GetDirectoryName($full)) $Scripts) -or $name -notin $Probes) {
            throw "the pending record names a file that is not this scenario's probe: $full"
        }
        if (@($entries | Where-Object { Test-PerfSamePath $_.path $full }).Count) { throw "the pending record names the probe $name twice" }
        $hash = if ($p.Groups[2].Success) { $p.Groups[2].Value.ToUpperInvariant() } else { Get-PerfFileHash (Join-Path $PSScriptRoot $name) }
        Assert-PerfPlainFile $full
        $entries.Add([pscustomobject]@{ path = $full; hash = $hash })
    }
    foreach ($k in 'stand', 'options_backup', 'options_existed') {
        if (-not $rec.ContainsKey($k)) { throw "the pending record $File has no $k" }
    }
    if (-not $rec.stand -or -not [IO.Path]::IsPathRooted($rec.stand) -or -not (Test-PerfSamePath (Get-StandFullPath $rec.stand) $StandRoot)) {
        throw "the pending record $File is of another stand ($($rec.stand)): run with that -Stand -RecoverOnly"
    }
    if ($rec.options_existed -notin '0', '1') { throw "the pending record $File has options_existed=$($rec.options_existed)" }
    $backup = ''
    if ($rec.options_existed -eq '1') {
        if (-not $rec.options_backup -or -not [IO.Path]::IsPathRooted($rec.options_backup)) {
            throw "the pending record $File has no full path of the copy of axr_options.ltx"
        }
        $backup = Get-StandFullPath $rec.options_backup
        if (-not (Test-PerfSamePath ([IO.Path]::GetDirectoryName($backup)) $OutRoot) -or
            [IO.Path]::GetFileName($backup) -cnotmatch $BackupName) {
            throw "the pending record names a copy of axr_options.ltx that is not this scenario's: $backup"
        }
        Assert-PerfPlainFile $backup
        if (-not (Test-Path -LiteralPath $backup -PathType Leaf)) {
            throw "the copy $backup of axr_options.ltx is gone: put the stand's file back by hand, then delete $File"
        }
    } elseif ($rec.options_backup) {
        throw "the pending record $File names a copy of axr_options.ltx the stand never had"
    }
    Assert-PerfPlainFile $Options
    return [pscustomobject]@{ backup = $backup; probes = $entries }
}

# What a broken run left: the stand's axr_options.ltx back from its copy, the probes it put in gone (a probe that is not the
# copy it put in stays: another scenario's), then the record, then the copy. Nothing changes before the whole record is
# checked; the caller makes sure no game runs.
function Restore-PerfStand([string]$StandRoot, [string]$OutRoot, [string]$Pending, [string]$Options, [string]$Scripts) {
    Assert-NoJunction -Dir $OutRoot
    if (-not (Test-Path -LiteralPath $Pending -PathType Leaf)) { return $false }
    $rec = Read-PerfPending $Pending $StandRoot $OutRoot $Options $Scripts
    if ($rec.backup) { Copy-StandFile -From $rec.backup -To $Options } else { Remove-StandFile -Path $Options }
    foreach ($p in $rec.probes) {
        if (-not (Test-Path -LiteralPath $p.path -PathType Leaf)) { continue }
        if ((Get-PerfFileHash $p.path) -eq $p.hash) { Remove-StandFile -Path $p.path }
        else { Write-Host "perf_single: left $($p.path): not the copy this scenario put in" }
    }
    Remove-StandFile -Path $Pending
    if ($rec.backup) { Remove-StandFile -Path $rec.backup }
    return $true
}

function Assert-PerfNoGame {
    $names = @('Anomaly*', 'RayLinkServer*') + @($AlsoGuard)
    if (Get-Process -Name $names -ErrorAction SilentlyContinue) { throw 'a game is running: close it first' }
}

function Assert-PerfOwned([string]$Dir) {
    if ((Test-Path -LiteralPath $Dir) -and -not (Test-Path -LiteralPath (Join-Path $Dir $Owner) -PathType Leaf)) {
        throw "$Dir is not made by perf_single (no $Owner): it is left alone; pick another stand or remove it yourself"
    }
}

function New-PerfOwnedDir([string]$Dir) {
    Assert-NoJunction -Dir $Dir
    New-Item -ItemType Directory -Force -Path $Dir | Out-Null
    Write-StandText -Path (Join-Path $Dir $Owner) -Text "perf_single`r`n" -Encoding ([Text.Encoding]::ASCII)
}

# The end of a run: the game it started stopped (asked to close first, its log is flushed), then the stand put back. While
# any game runs, its own that did not stop or another, the stand stays as it is and the record stays for -RecoverOnly.
function Close-PerfRun([Diagnostics.Process]$Game, [bool]$Installed, [string]$StandRoot, [string]$OutRoot, [string]$Pending,
    [string]$Options, [string]$Scripts, [int]$CloseMs = 20000) {
    $failures = @()
    $stopped = $true
    if ($Game) {
        try {
            if (-not $Game.HasExited) {
                try { $null = $Game.CloseMainWindow(); $null = $Game.WaitForExit($CloseMs) } catch { }
                $stuck = @(Stop-StandClients @($Game) -WaitMs 15000)
                if ($stuck) { $stopped = $false; $failures += "process $($stuck -join ', ') did not stop" }
            }
        } catch { $stopped = $false; $failures += "the game was not stopped: $_" }
    }
    if ($Installed) {
        try {
            if (-not $stopped) { throw 'the game is still running' }
            Assert-PerfNoGame
            $null = Restore-PerfStand $StandRoot $OutRoot $Pending $Options $Scripts
        } catch { $failures += "the stand was not restored: $_ (run -RecoverOnly once no game runs)" }
    }
    $failures
}

if ($MyInvocation.InvocationName -eq '.') { return }  # dot-sourced by its tests: the functions only, nothing runs

try {
    if ($Summarize) {
        $problems = @()
        foreach ($log in ($Summarize -split ',')) {
            $path = Get-StandFullPath $log.Trim()
            Get-PerfSummary $path $(if ($Role) { $Need } else { 0 }) | ForEach-Object { Write-Host $_ }
            if ($Role) {
                $problems += @(Get-PerfProblems @(Read-StandLogLines $path $cp1251) $Role $Port $Need $Lua.IsPresent $Items.IsPresent |
                    ForEach-Object { "$([IO.Path]::GetFileName($path)): $_" })
            }
        }
        if ($problems) { throw ($problems -join '; ') }
        if ($Role) { Write-Host 'perf_single: PASS' }
        return
    }
    $Stand = (Get-StandFullPath $Stand).TrimEnd('\')
    Assert-NoJunction -Dir $Stand
    if (-not $OutDir) { $OutDir = Join-Path $script:Root 'temp\stand' }
    $OutDir = (Get-StandFullPath $OutDir).TrimEnd('\')
    $scripts = Join-Path $Stand 'gamedata\scripts'
    $options = Join-Path $Stand 'gamedata\configs\axr_options.ltx'
    $pending = Join-Path $OutDir 'perf_single.pending'
    if ($RecoverOnly) {
        Assert-PerfNoGame
        if (Restore-PerfStand $Stand $OutDir $pending $options $scripts) { Write-Host "perf_single: recovered the stand after an earlier run" }
        else { Write-Host 'perf_single: nothing to recover' }
        return
    }
    if (-not $Role) { throw '-Role solo | host is required' }

    # ---- the plan: the same for a dry run and a run
    if (-not (Test-Path -LiteralPath (Join-Path $Stand 'fsgame.ltx') -PathType Leaf)) { throw "no fsgame.ltx in $Stand" }
    $seedUser = Join-Path $Stand 'appdata\user.ltx'
    if (-not (Test-Path -LiteralPath $seedUser -PathType Leaf)) { throw "no appdata\user.ltx in $Stand (the seed of the test profile's settings)" }
    $data = Join-Path $Stand $DataName
    $fs = Join-Path $Stand $FsName
    Assert-PerfOwned $data
    if ((Test-Path -LiteralPath $fs) -and -not (Test-Path -LiteralPath (Join-Path $data $Owner) -PathType Leaf)) {
        throw "$fs is not made by perf_single (no $Owner in $DataName): it is left alone"
    }
    $bin = Join-Path $Stand 'bin'
    if ($Exe) {
        $exePath = Get-StandFullPath $Exe
        if (Test-StandForeignPath $exePath $Stand) { throw "the exe is outside the stand: $exePath" }
        if ([IO.Path]::GetDirectoryName($exePath) -eq $bin) { throw "the exe is the stand's own bin (the Dev channel's): copy it to a folder of its own in the stand" }
        if (-not (Test-Path -LiteralPath $exePath -PathType Leaf)) { throw "no exe at $exePath" }
        $binCopy = 'none'
    } else {
        $binDir = Join-Path $Stand $BinName
        Assert-PerfOwned $binDir
        if (-not (Test-Path -LiteralPath (Join-Path $bin $ExeName) -PathType Leaf)) { throw "no $ExeName in $bin" }
        $exePath = Join-Path $binDir $ExeName
        $binCopy = $bin
    }
    $hostKeys = if ($Role -eq 'host') { " -coop_nick perf_host -coop_host $Port" } else { '' }
    $keys = ' -coop_perf' + $(if ($Lua) { ' -coop_perf_lua' } else { '' }) + $(if ($Items) { ' -coop_perf_items' } else { '' })
    $arguments = "-fsltx $FsName$hostKeys -silent_error_mode$(if ($NoSound) { ' -nosound' } else { '' })$keys -start server(all/single/alife/new) client(localhost)"
    $log = Join-Path $data ('logs\xray_' + $env:USERNAME + '.log')
    $logCopy = Join-Path $OutDir "$($Label)_perf_single_$Role.log"
    $settings = 'g_always_active on', 'keypress_on_start off', 'rs_v_sync off'
    $plan = [ordered]@{
        role = $Role; label = $Label; exe = $exePath; bin_copy = $binCopy; fsltx = $FsName; appdata = $data
        args = $arguments; map = $Map; faction = $Faction; window_s = $WindowS; samples = $Need; settings = ($settings -join '; ')
        log = $log; log_copy = $logCopy
    }
    foreach ($k in $plan.Keys) { Write-Output "$k=$($plan[$k])" }
    if ($DryRun) { Write-Host 'perf_single: dry run, nothing written'; return }

    # ---- the run
    Assert-PerfNoGame
    Assert-NoJunction -Dir $OutDir
    New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
    if (Restore-PerfStand $Stand $OutDir $pending $options $scripts) { Write-Host 'perf_single: recovered the stand after an earlier run' }
    if ($Role -eq 'host' -and (Get-NetUDPEndpoint -LocalPort $Port -ErrorAction SilentlyContinue)) { throw "UDP port $Port is taken" }
    foreach ($p in $Probes) { if (Test-Path -LiteralPath (Join-Path $scripts $p)) { throw "a probe is already in the stand: $p (another scenario's run?)" } }
    $kit = Get-StandStartKit (Join-Path $Stand 'gamedata\configs\items\settings\new_game_loadouts.ltx') $Faction
    if (-not $kit.Loadout) { throw "no free kit for faction '$Faction'" }

    $token = [Guid]::NewGuid().ToString('N').Substring(0, 12)
    $game = $null
    $installed = $false
    $why = ''
    try {
        # the profile: fresh every run, made under its mark before anything goes into it
        if (Test-Path -LiteralPath $data) { Remove-StandTree -Dir $data }
        Remove-StandFile -Path $fs
        New-PerfOwnedDir $data
        $null = New-StandTestProfile $Stand 'fsgame.ltx' 'appdata' $FsName $DataName -SeedConfigOnly -EditUser {
            param([string[]]$SeedLines)
            @($SeedLines | Where-Object { $_ -notmatch '^\s*(coop_nick|g_always_active|keypress_on_start|rs_v_sync)\s' }) + $settings
        }
        Remove-StandFile -Path (Join-Path $data 'axr_options.ltx')  # only user.ltx is seeded
        $userHash = (Get-PerfFileHash (Join-Path $data 'user.ltx')).Substring(0, 12)
        if ($binCopy -ne 'none') {
            if (-not (Test-Path -LiteralPath $binDir)) { New-PerfOwnedDir $binDir }
            Copy-StandTree -From $bin -To $binDir -Mirror -ExcludeFiles @($Owner)
        }
        # the stand's axr_options.ltx: copied out and recorded before it changes
        $optionsExisted = Test-Path -LiteralPath $options -PathType Leaf
        $backup = Join-Path $OutDir "perf_single_options_$token.ltx"
        if ($optionsExisted) { Copy-StandFile -From $options -To $backup }
        $record = @("stand=$Stand", "options_backup=$(if ($optionsExisted) { $backup })", "options_existed=$([int]$optionsExisted)")
        $ours = if ($Items) { $Probes } else { @($Probes[0]) }
        $record += @($ours | ForEach-Object { "probe=$(Join-Path $scripts $_)|$(Get-PerfFileHash (Join-Path $PSScriptRoot $_))" })
        Write-StandLines -Path $pending -Lines $record -Encoding $utf8
        $installed = $true
        $lines = [Collections.Generic.List[string]]::new()
        if ($optionsExisted) { $lines.AddRange([string[]][IO.File]::ReadAllLines($options, $cp1251)) }
        $start = $lines.FindIndex([Predicate[string]] { param($l) $l -match '^\[character_creation\]' })
        if ($start -ge 0) {
            $end = $lines.FindIndex($start + 1, [Predicate[string]] { param($l) $l -match '^\[' })
            if ($end -lt 0) { $end = $lines.Count }
            $lines.RemoveRange($start, $end - $start)
        }
        $lines.AddRange([string[]]@(
            '[character_creation]', 'new_game_difficulty = 1', 'new_game_economy = 1', 'new_game_economy_treasure = 1',
            'new_game_story_mode = true', 'new_game_character_name = PerfTester', "new_game_faction = $Faction",
            "new_game_loadout = $($kit.Loadout)", "new_game_map = $Map"
        ))
        if ($kit.Money) { $lines.Add("new_game_money = $($kit.Money)") }
        Write-StandLines -Path $options -Lines $lines -Encoding $cp1251
        foreach ($p in $ours) { Copy-StandFile -From (Join-Path $PSScriptRoot $p) -To (Join-Path $scripts $p) }
        Remove-StandFile -Path $log

        $game = Start-StandServer -Stand $Stand -Exe $exePath -Arguments $arguments
        Write-Host ("{0} {1}: pid {2}, started {3:HH:mm:ss}" -f $Label, $Role, $game.Id, (Get-Date))
        if (-not ([bool](Wait-StandLogLine $log '\[coop-perf\] armed' ([datetime]::UtcNow.AddSeconds($StartTimeoutS)) -PollMs 2000 -Processes $game))) {
            throw $(if ($game.HasExited) { "the game exited before the window ($($game.ExitCode))" } else { "no '[coop-perf] armed' in $StartTimeoutS s" })
        }
        if ($Role -eq 'host' -and -not (Get-NetUDPEndpoint -LocalPort $Port -OwningProcess $game.Id -ErrorAction SilentlyContinue)) {
            throw "the host has no session on UDP $Port"
        }
        Write-Host ("{0} {1}: in the world, measuring {2} s ({3} samples) from {4:HH:mm:ss}" -f $Label, $Role, $WindowS, $Need, (Get-Date))
        # the window ends with its last sample in the log (the probe flushes after each), not by the clock
        if (-not ([bool](Wait-StandLogLine $log "\[coop-perf\] sample $Need\s*$" ([datetime]::UtcNow.AddSeconds($WindowS + 60)) -PollMs 2000 -Processes $game))) {
            throw $(if ($game.HasExited) { "the game exited during the window ($($game.ExitCode))" } else { "no '[coop-perf] sample $Need' in $($WindowS + 60) s" })
        }
    }
    catch { $why = Hide-Hex "$_" }
    finally {
        $failures = @(Close-PerfRun $game $installed $Stand $OutDir $pending $options $scripts)
        if (Test-Path -LiteralPath $log -PathType Leaf) {
            Copy-StandFile -From $log -To $logCopy
            try {
                $summary = @(Get-PerfSummary $logCopy $Need) + "  settings: $($settings -join '; '); user.ltx $userHash; exe $exePath; args $arguments"
                Write-StandLines -Path ([IO.Path]::ChangeExtension($logCopy, '.summary.txt')) -Lines $summary -Encoding $utf8
                $summary | ForEach-Object { Write-Host $_ }
            } catch { if (-not $why) { $why = "$_" } }
            # PASS only for the run asked for: its role and keys in the game's own log, the whole window measured
            $failures += @(Get-PerfProblems @(Read-StandLogLines $logCopy $cp1251) $Role $Port $Need $Lua.IsPresent $Items.IsPresent)
        } elseif (-not $why) { $why = "no log at $log" }
        if ($failures) { $why = (@($why) + $failures | Where-Object { $_ }) -join '; ' }
    }
    if ($why) { throw $why }
    Write-Host 'perf_single: PASS'
}
catch {
    Write-Host ("perf_single: FAIL ({0})" -f (Hide-Hex "$($_.Exception.Message)"))
    exit 1
}
