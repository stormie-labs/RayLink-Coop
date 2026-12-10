# Dev 57 A-S7, Server. The staged creator makes ten personal map transitions; the other player stays live.
# Measurement: run_guarded.ps1 -Script creator10_server.ps1 -Out <unique-run>.out -Stand <prepared-copy> -ServerTravelRounds 2 -ServerTravelTag <fresh-tag>
# The guard owns the S7 mutex and job, and removes only the run's claimed files after it stops.
param(
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [ValidateRange(1024, 65535)][int]$Port = 27993,
    [ValidatePattern('^[A-Za-z0-9_-]+\z')][string]$Tag = 'b57',
    [int]$UpTimeoutS = 600,
    [int]$JoinTimeoutS = 600,
    [int]$StepTimeoutS = 600,
    [ValidateRange(2, 1000)][int]$Rounds
)
$measured = $PSBoundParameters.ContainsKey('Rounds')
if ($measured -and -not $PSBoundParameters.ContainsKey('Stand') -and $env:RAYLINK_S7_TRAVEL_ROOT) {
    $Stand = $env:RAYLINK_S7_TRAVEL_ROOT
}
. (Join-Path $PSScriptRoot 'ms_crash_server.ps1') -DefinitionsOnly -Stand $Stand -Port $Port -Tag $Tag `
    -UpTimeoutS $UpTimeoutS -JoinTimeoutS $JoinTimeoutS -StepTimeoutS $StepTimeoutS

if ($measured) {
    if (-not $env:RAYLINK_S7_GUARD_CLAIM -or (Get-StandFullPath $Stand) -cne $env:RAYLINK_S7_TRAVEL_ROOT) {
        throw 'Measured Server travel requires the same prepared stand admitted by run_guarded.ps1.'
    }
} elseif ($env:RAYLINK_S7_TRAVEL_ROOT) {
    throw 'Guarded Server travel requires -Rounds.'
}
$tripCount = if ($measured) { 2 * $Rounds } else { 10 }
$scenario = if ($measured) { 'travel_server' } else { 'creator10_server' }
$previousTiming = $env:RAYLINK_TRAVEL_TIMINGS
if ($measured) { $env:RAYLINK_TRAVEL_TIMINGS = '1' }
try {
    Invoke-S7Scenario $scenario {
        param($ctx)
        if ($measured) { $ctx.TravelRounds = $Rounds }
        Start-S7World $ctx
        $creator = Start-S7Client $ctx 's7move'
        Assert-S7Creator $ctx $creator
        $observer = Start-S7Observer $ctx
        $observerLevel = Get-S7PlayerLevel (Get-S7Status $ctx) $observer $s7From
        # Hold the vacated map warm for the return trips, subject to the engine's memory policy.
        Send-S7World $ctx 'srv_mapserver_linger 600'
        $worldId = $ctx.World.Id
        $firstLine = Get-S7LineCount $ctx.Logs.world
        for ($i = 1; $i -le $tripCount; $i++) {
            $goal = if ($creator.Map -eq $s7From) { $s7To } else { $s7From }
            $creator = Complete-S7Trip $ctx $creator (Start-S7Trip $ctx $creator $goal -TravelIndex $i)
            $seq = Set-S7Step $ctx 's7stay' 'sample'
            Assert-S7Player (Read-S7Sample $ctx $observer $seq) $observer $s7From `
                -ExpectedLevel $observerLevel -RequireAlive -SamePeer
            Assert-S7NoLoad $ctx $observer
            Write-Host "creator trip ${i}/$tripCount arrived on $($creator.Map); observer stayed live on $s7From"
        }
        $moves = @(Select-String -LiteralPath $ctx.Logs.world -Pattern "\[coop\] 's7move' leaves for level '($s7From|$s7To)' \(a trip\), the world stays\s*$" |
            Where-Object LineNumber -gt $firstLine)
        if ($moves.Count -ne $tripCount -or $creator.Map -ne $s7From -or $ctx.World.Id -ne $worldId) {
            throw "the world did not accept exactly $tripCount round-trip map transitions in one session"
        }
        Assert-S7NoLoad $ctx $observer
        Write-Host "$tripCount creator transitions, 0 observer loads"
    }
} finally {
    if ($measured) { $env:RAYLINK_TRAVEL_TIMINGS = $previousTiming }
}
