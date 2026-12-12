# Run through run_guarded.ps1 with the same disposable copy under repo temp in -Stand and -ScriptArgs. Use a fresh tag for each capture.
param(
    [Parameter(Mandatory)][string]$Stand,
    [Parameter(Mandatory)][ValidateScript({ $_ -cmatch '\A[A-Za-z0-9_-]+\z' })][string]$Tag,
    [ValidateRange(2, 100)][int]$Rounds = 2,
    [ValidateRange(1024, 65535)][int]$Port = 27985,
    [ValidateRange(1, 3600)][int]$StepTimeoutS = 600
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')

function Invoke-TravelSteps($Run, $TimeoutS, $Plan) {
    $file = Join-Path $Plan.Stand $Plan.StepFileFilter
    $logs = @($Run.HostLog, $Run.ClientLog)
    $processes = @($Run.GameHost, $Run.Client)
    $expected = @()
    $from = 'l01_escape'
    $to = 'l02_garbage'
    for ($step = 1; $step -le 2 * $Plan.Rounds; $step++) {
        $id = "run=$($Plan.Tag) step=$step from=$from to=$to"
        $deadline = [datetime]::UtcNow.AddSeconds($TimeoutS)
        $begin = "[travel-step] $id edge=begin"
        $arrived = "[travel-step] $id edge=arrived"
        $expected += $begin, $arrived
        Write-StandText -Path $file -Text "$id prepare" -Encoding ([Text.Encoding]::ASCII)
        $offsets = @{}
        foreach ($log in $logs) {
            $hit = Wait-StandLogLine $log ([regex]::Escape($begin) + '\s*$') $deadline -Processes $processes
            if (!$hit) { throw "missing $begin in $log" }
            $offsets[$log] = $hit.LineNumber
        }
        Write-StandText -Path $file -Text "$id go" -Encoding ([Text.Encoding]::ASCII)
        # A host can report is_live before precache ends. Require each local engine outcome first.
        foreach ($log in $logs) {
            $event = if ($log -eq $Run.HostLog) { 'host_arrived' } else { 'live' }
            $pattern = "\[travel\] .* mode=coop .*event=$event\s"
            if (!(Wait-StandLogLine $log $pattern $deadline -After $offsets[$log] -Processes $processes)) {
                throw "missing $event for $id in $log"
            }
        }
        Write-StandText -Path $file -Text "$id finish" -Encoding ([Text.Encoding]::ASCII)
        foreach ($log in $logs) {
            $pattern = [regex]::Escape($arrived) + '\s*$'
            if (!(Wait-StandLogLine $log $pattern $deadline -After $offsets[$log] -Processes $processes)) {
                throw "missing $arrived in $log"
            }
        }
        Write-Host "Both players arrived for $id"
        $from, $to = $to, $from
    }
    foreach ($log in $logs) {
        $actual = @(Read-StandLogLines $log | ForEach-Object {
            if ($_ -cmatch '\[travel-step\].*') { $Matches[0].TrimEnd() }
        })
        if (($actual -join '|') -cne ($expected -join '|')) { throw "unexpected travel markers in $log" }
    }
}

# A guard termination can skip the scenario's finally. Consume this copy even on failure.
$Stand = (Get-StandFullPath $Stand).TrimEnd('\', '/')
$tempRoot = Split-Path -Parent (Get-StandFullPath $script:StandDir)
if ((Test-StandForeignPath $Stand $tempRoot) -or $Stand -eq $tempRoot -or
    $Stand -eq $script:StandDir -or !(Test-StandForeignPath $script:StandDir $Stand)) {
    throw 'Use a disposable prepared copy under repository temp, separate from the log archive.'
}
foreach ($relative in @('bin', 'bin_b', 'gamedata\scripts', 'gamedata\configs', 'appdata', 'appdata_h', 'appdata_t')) {
    Assert-NoJunction -Dir (Join-Path $Stand $relative)
}
function Assert-DisposableProfile($Dir) {
    if (!(Test-Path -LiteralPath $Dir)) { return }
    foreach ($entry in Get-ChildItem -LiteralPath $Dir -Force) {
        if (($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $entry.LinkType) {
            throw "linked entry in disposable profile: $($entry.FullName)"
        }
        if ($entry.PSIsContainer) { Assert-DisposableProfile $entry.FullName }
    }
}
foreach ($profile in @('appdata', 'appdata_h', 'appdata_t')) {
    Assert-DisposableProfile (Join-Path $Stand $profile)
}
foreach ($fs in @('fsgame.ltx', 'fsgame_t.ltx')) {
    $profile = if ($fs -eq 'fsgame.ltx') { 'appdata' } else { 'appdata_t' }
    $lines = @(Get-Content -LiteralPath (Join-Path $Stand $fs))
    if ($lines -match '^\s*\$fs_root\$\s*=') { throw "external root in $fs" }
    $roots = @{ app_data_root = @('fs_root', $profile); logs = @('app_data_root', 'logs')
                game_saves = @('app_data_root', 'savedgames') }
    foreach ($key in $roots.Keys) {
        $base, $folder = $roots[$key]
        $rows = @($lines -match "^\s*\x24$key\x24\s*=")
        $flag = '(?:true|false|0|1)'
        $tail = '(?:;[^|]*)?'
        if ($key -eq 'game_saves') { $tail = '(?:;[^|]*|\|\s*\*\.scop;\*\.scoc)?' }
        $alias = "^\s*\x24$key\x24\s*=\s*$flag\s*\|\s*$flag\s*\|\s*\x24$base\x24\s*\|\s*$folder\\\s*$tail\s*$"
        if ($rows.Count -ne 1 -or $rows[0] -notmatch $alias) {
            throw "unexpected $key path in $fs"
        }
    }
}
if ((Get-ChildItem -LiteralPath (Join-Path $Stand 'gamedata\scripts') -Force -Filter 'coop_zz_*.script') -or
    (Test-Path -LiteralPath (Join-Path $Stand 'zz_travel_roundtrip.txt'))) {
    throw 'The disposable copy already contains a stand probe or travel command.'
}
Assert-NoJunction -Dir $script:StandDir
New-Item -ItemType Directory -Force -Path $script:StandDir | Out-Null
$prefix = Join-Path $script:StandDir "$($Tag)_travel_group"
$hostLog = "$($prefix)_host.log"
$clientLog = "$($prefix)_client.log"
$report = "$prefix.json"
foreach ($path in @($hostLog, $clientLog, $report)) {
    if (Test-Path -LiteralPath $path) { throw "capture already exists: $path" }
}
New-StandClaimFile -Path "$prefix.started"
New-StandClaimFile -Path (Join-Path $Stand 'travel_group.started')

$previous = $env:RAYLINK_TRAVEL_TIMINGS
try {
    $env:RAYLINK_TRAVEL_TIMINGS = '1'
    $null = Invoke-GroupScenario @{
        Name = 'travel_group'
        Stand = $Stand
        Tag = $Tag
        Rounds = $Rounds
        Port = $Port
        Faction = 'stalker'
        HostRenderer = 'DX12'
        ClientRenderer = 'DX12'
        ProbeScript = 'coop_zz_travel_roundtrip.script'
        StepFileFilter = 'zz_travel_roundtrip.txt'
        HostArguments = "-fsltx fsgame_h.ltx -coop_nick hoster -coop_host $Port -coop_probe h -dbg -silent_error_mode -start server(all/single/alife/new) client(localhost)"
        ClientArguments = "-fsltx fsgame_t.ltx -coop_nick tester -coop_autochoose stalker -coop_connect 127.0.0.1:$Port -coop_probe ag -silent_error_mode"
        LoadoutPatch = @{ CharacterName = 'Hoster'; Map = 'rookie_village' }
        UpTimeoutS = 900
        JoinTimeoutS = 600
        StepsTimeoutS = $StepTimeoutS
        StopTimeoutMs = 30000
        OptionsBackup = "travel_$([guid]::NewGuid().ToString('N')).ltx"
        Steps = { param($Run, $TimeoutS) Invoke-TravelSteps $Run $TimeoutS $Spec }
    }
} finally {
    $env:RAYLINK_TRAVEL_TIMINGS = $previous
}

$analyzer = Join-Path $script:Root 'tests\tools\travel_roundtrip.py'
$json = @(& python -B $analyzer --rounds $Rounds $hostLog $clientLog)
$status = $LASTEXITCODE
if (!$json.Count) { throw "travel analyzer returned no report (exit $status)" }
New-StandClaimFile -Path $report
Write-StandLines -Path $report -Lines $json -Encoding ([Text.UTF8Encoding]::new($false))
if ($status -ne 0) { throw "travel analysis failed (exit $status), see $report" }
Write-Host "Travel report saved to $report"
