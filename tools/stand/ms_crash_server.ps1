# Dev 57 A-S7, Server. Run through the stand guard. The other S7 scenarios load the helpers below.
param(
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [ValidateRange(1024, 65535)][int]$Port = 27990,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Tag = 'b57',
    [int]$UpTimeoutS = 600,
    [int]$JoinTimeoutS = 600,
    [int]$StepTimeoutS = 600,
    [switch]$DefinitionsOnly
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')

$s7Live = '\[coop\] phase loading-world -> live\b'
$s7Load = 'host replaced the world|phase .* -> (?:receiving-world|loading-world)\b|\[coop\] load: the group moves to '
$s7Bad = '\[s7\] FAIL\b|ownership violation:|Unknown command:.*srv_|@rl error\b'
$s7Player = 'role=(?<role>s7move|s7stay) map=(?<map>\w+) peer=(?<peer>\d+) operator=(?<operator>[01]) alive=(?<alive>[01]) kits=(?<kits>\d+) character=(?<character>\d+) levelid=(?<level>\d+) god=(?<god>[01])\s*$'
$s7Counter = '\[coop\] levels: (?<held>\d+) object\(s\) online at map servers, .*\| xfer in flight (?<pending>\d+), retries \d+, completed (?<completed>\d+), rolled back (?<rolled>\d+), resyncs (?<asked>\d+) asked (?<heard>\d+) heard, violations (?<violations>\d+)\s*$'
$s7Start = '\[coop\] map server (?<slot>[1-7]) starts for level (?<level>\d+) \(.+, process (?<process>\d+)\)\s*$'
$s7God = '\[coop\] debug: my flags from the server: god on\b'
# A trip's join ends with the server's DebugState (the client logs "debug of the server" anew after its reset). The flags its actor
# had stay (coop_debug_rules.h flags_taken_at_reset), so no "my flags" line comes unless the state takes one: god off.
$s7DebugIn = '\[coop\] debug of the server: on\b'
$s7GodLost = '\[coop\] debug: (?:my flags from the server:.* on,(?: \w+)* god(?: \w+)* off|the server''s flags taken back:(?: \w+)* god\b)'
$s7From = 'l01_escape'
$s7To = 'l02_garbage'


function Find-S7Line([string[]]$Paths, [string]$Pattern, [int]$After = 0) {
    foreach ($file in $Paths) {
        if (Test-Path -LiteralPath $file -PathType Leaf) {
            $hit = Select-String -LiteralPath $file -Pattern $Pattern | Where-Object LineNumber -gt $After | Select-Object -First 1
            if ($hit) { return $hit }
        }
    }
}

function Assert-S7Logs($Context) {
    foreach ($file in $Context.Logs.Values) {
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { continue }
        $expected = $null
        if ($file -eq $Context.Logs.world -and $Context.ExpectedMapLoss) {
            $expected = Find-StandLogLine $file $Context.ExpectedMapLoss.Pattern $Context.ExpectedMapLoss.After
        }
        $bad = Select-StandLogLine $file $s7Bad -Live | Where-Object { -not $expected -or $_.LineNumber -ne $expected.LineNumber } |
            Select-Object -First 1
        if ($bad) { throw (Hide-Hex ((Get-S7LossNote $file $bad) + "$($bad.Path):$($bad.LineNumber) $($bad.Line)")) }
    }
}

function Get-S7LossNote([string]$File, $Bad) {
    # A map server lost that the scenario did not kill (the expected loss is the one after its own fault injection): the
    # world's lines before it tell how. "its process ended with code" is a process that died; "left: connection lost"
    # with no such line is a process alive and silent past the world's peer timeout, which the world then ended; the last
    # memory line tells a machine short of memory.
    if ($Bad.Line -notmatch '\[coop\] map server of level (\d+) is gone: ') { return '' }
    $level = $Matches[1]
    $before = @(Get-Content -LiteralPath $File -TotalCount ($Bad.LineNumber - 1))
    $leaderPattern = "\[coop\] (?:levels: )?map server ([1-7]) leads (?:no level now\b|level $level\s*$)"
    $leader = $before | Where-Object { $_ -match $leaderPattern } | Select-Object -Last 1
    $how = 'no line says how'
    if ($leader -match $leaderPattern) {
        $slot = $Matches[1]
        # A slot can be reused, so a new start cuts off the previous process's cause.
        $causePattern = "\[coop\] map server $slot(?:: its process ended with code | left: )"
        $event = $before | Where-Object { $_ -match $causePattern -or $_ -match "\[coop\] map server $slot starts for level " } |
            Select-Object -Last 1
        if ($event -match $causePattern) { $how = $event.Trim() }
    }
    $memory = $before | Where-Object { $_ -match '\[coop\] map servers: .* running of a cap' } | Select-Object -Last 1
    $parts = @('a map server the scenario did not kill was lost', $how)
    if ($memory -and $memory -match '(memory \d+ MB free of \d+ MB.*)$') { $parts += $Matches[1].Trim() }
    return ($parts -join '; ') + ': '
}

function Assert-S7Running($Context) {
    foreach ($proc in @($Context.World) + @($Context.Clients.Values)) {
        if ($proc -and $proc.HasExited) { throw "stand process $($proc.Id) exited ($($proc.ExitCode))" }
    }
    if ($Context.CheckAt -gt [DateTime]::UtcNow) { return }
    $Context.CheckAt = [DateTime]::UtcNow.AddSeconds(1)
    Assert-S7Logs $Context
}

function Wait-S7Line($Context, [string]$Log, [string]$Pattern, [int]$Seconds, [int]$After = 0) {
    $hit = Wait-StandLogLine $Log $Pattern ([DateTime]::UtcNow.AddSeconds($Seconds)) -After $After -PollMs 250 -CheckOnce -Check {
        Assert-S7Running $Context
    }
    if ($hit) { return $hit }
    throw "timed out waiting for '$Pattern' in $Log after line $After"
}

function Get-S7LineCount([string]$Log) {
    if (Test-Path -LiteralPath $Log -PathType Leaf) { return @(Get-Content -LiteralPath $Log).Count }
    return 0
}

function New-S7Fs($Context, [string]$Profile, [string]$Template) {
    $seedName = if ($Profile -eq 'world') { 'appdata_server' } else { 'appdata_t' }
    $result = New-StandTestProfile $Context.Stand $Template $seedName "$($Context.Leaf)\fsgame_$Profile.ltx" (
        "$($Context.Leaf)\$Profile") -ExplicitFsRoot -SeedConfigOnly -EditUser {
        param([string[]]$SeedLines)
        @($SeedLines | Where-Object { $_ -notmatch '^\s*g_always_active\s' }) + 'g_always_active on'
    }
    return $result.FsRelative
}

function Send-S7World($Context, [string]$Command) {
    $pipe = $Context.World.StandardInput
    $pipe.WriteLine($Command)
    $pipe.Flush()
}

function Start-S7World($Context, [string]$Load = '') {
    $worldArgs = "-coop_new -coop_stage $($Context.StageName)"
    if ($Load) {
        if ($Load -notmatch '^coop_auto_[a-z0-9_-]+$') { throw 'invalid save name' }
        $worldArgs = "-coop_load $Load"
    }
    $argsLine = "-fsltx $($Context.Fs.world) -coop_dedicated $($Context.Port) $worldArgs -coop_operator $($Context.Token) -coop_probe s7world -silent_error_mode -dbg"
    $Context.World = Start-StandServer -Stand $Context.Stand -Exe $Context.Exe -Arguments $argsLine -Dedicated
    $null = Wait-S7Line $Context $Context.Logs.world ("\[coop\] dedicated: the session is up on port $($Context.Port)\b") $UpTimeoutS
    if ($Load) {
        $null = Wait-S7Line $Context $Context.Logs.world ("\[coop\] dedicated: the world of the save " + [regex]::Escape($Load) + '\s*$') 15
    }
}

function Stop-S7Clients($Context) {
    # Every client is killed before any is waited for, and one that does not stop leaves no other running: a client that
    # stays up keeps its exe mapped, and the run's files could not go.
    $clients = @($Context.Clients.Values)
    foreach ($proc in $clients) {
        try { if (-not $proc.HasExited) { $proc.Kill() } } catch { } # one that ends meanwhile; the wait below decides
    }
    $stuck = @()
    foreach ($proc in $clients) {
        if (-not $proc.WaitForExit(15000)) { $stuck += "client $($proc.Id) did not stop in 15 s" }
        $proc.Dispose()
    }
    $Context.Clients.Clear()
    if ($stuck.Count) { throw ($stuck -join '; ') }
}

function Stop-S7RunProcesses($Context) {
    # Whatever still runs of this run (a map server of the world, a client the stops before missed) is killed and waited for
    # before the run's files go. Each process of the run names the run's folder in its -fsltx, and runs an exe of the stand.
    $mark = "$($Context.Leaf)\"
    $root = $Context.Stand.TrimEnd('\') + '\'
    $stuck = @()
    $found = @(Get-CimInstance -ClassName Win32_Process -Filter "Name LIKE 'Anomaly%'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($mark, [StringComparison]::OrdinalIgnoreCase) -ge 0 })
    foreach ($entry in $found) {
        try {
            $proc = Get-Process -Id $entry.ProcessId -ErrorAction SilentlyContinue
            if (-not $proc) { continue }
            try {
                # Call the getter so a failed path read reaches the catch. PowerShell property access can turn it into null.
                $path = $proc.get_MainModule().FileName
                if (-not $path -or -not $path.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) { continue }
                try { if (-not $proc.HasExited) { $proc.Kill() } } catch { }
                if (-not $proc.WaitForExit(15000)) { $stuck += "process $($proc.Id) of the run did not stop in 15 s" }
            } finally { $proc.Dispose() }
        } catch { $stuck += "process $($entry.ProcessId): $($_.Exception.Message)" }
    }
    if ($stuck.Count) { throw ($stuck -join '; ') }
}

function Stop-S7Run($Context) {
    # The end of a run: the clients, the world, then whatever else of the run still runs. Each step runs whatever the one
    # before it threw; what went wrong is returned, every item, so no later error hides an earlier one.
    $problems = [System.Collections.Generic.List[string]]::new()
    foreach ($step in @({ Stop-S7Clients $Context }, { Stop-S7World $Context }, { Stop-S7RunProcesses $Context })) {
        try { & $step } catch { $problems.Add("$_") }
    }
    return $problems.ToArray()
}

function Stop-S7World($Context) {
    $world = $Context.World
    if (-not $world) { return }
    try {
        $shutdown = Stop-StandServer -Process $world -DumpName "$($Context.Tag)_$($Context.Name)_world_hung" -Log $Context.Logs.world -RequestQuit {
            Send-S7World $Context 'quit'
        }
        if ($shutdown.Outcome -eq 'TimedOut') { throw 'world server did not quit in 150 s' }
        if ($shutdown.InputError) { throw $shutdown.InputError }
        if ($shutdown.ExitCode -ne 0) { throw "world server exited with $($shutdown.ExitCode)" }
    } finally {
        $world.Dispose()
        $Context.World = $null
    }
}

function Read-S7Player($Hit) {
    $fields = $Hit.Matches[0].Groups
    return [pscustomobject]@{
        Role = $fields['role'].Value; Map = $fields['map'].Value; Line = $Hit.LineNumber
        Peer = [int]$fields['peer'].Value; Operator = [int]$fields['operator'].Value
        Alive = [int]$fields['alive'].Value; Kits = [int]$fields['kits'].Value
        Character = [int]$fields['character'].Value; Level = [int]$fields['level'].Value; God = [int]$fields['god'].Value
    }
}

function Start-S7Client($Context, [ValidateSet('s7move','s7stay')][string]$Role) {
    if (-not $Context.Fs.ContainsKey($Role)) {
        $Context.Fs[$Role] = New-S7Fs $Context $Role 'fsgame_t.ltx'
        $bin = Join-Path $Context.Run "bin_$Role"
        # The executable mutex is per bin directory. Independent copies also isolate any runtime bin files.
        Get-ChildItem -LiteralPath (Join-Path $Context.Stand 'bin') -File | ForEach-Object {
            Copy-StandFile -From $_.FullName -To (Join-Path $bin $_.Name)
        }
    }
    $clientExe = if ($Context.TravelTiming) { 'AnomalyCoopDX12AVX.exe' } else { 'AnomalyCoopDX11AVX.exe' }
    $exe = Join-Path $Context.Run "bin_$Role\$clientExe"
    $operator = if ($Role -eq 's7move') { " -coop_operator $($Context.Token)" } else { '' }
    $argsLine = "-fsltx $($Context.Fs[$Role]) -coop_nick $Role -coop_probe $Role -coop_autochoose stalker -coop_connect 127.0.0.1:$($Context.Port)$operator -silent_error_mode"
    $proc = Start-Process -FilePath $exe -WorkingDirectory $Context.Stand -ArgumentList $argsLine -WindowStyle Hidden -PassThru
    $Context.Clients[$Role] = $proc
    $null = $proc.Handle
    $null = Wait-S7Line $Context $Context.Logs[$Role] $s7Live $JoinTimeoutS
    $ready = Read-S7Player (Wait-S7Line $Context $Context.Logs[$Role] "\[s7\] ready $s7Player" 90)
    Set-S7Immortal $Context $Role
    return $ready
}

# b57h creator10_server: on trip 6 of 10 the creator was downed 1.5 s after his arrival on l02_garbage (damage of his own game,
# the actor its own initiator; no hit came from the map server), died, and the death drop put the staged medkit into a stash:
# "unexpected player evidence ... Kits 0". In ms_crash_server dogs downed him at the same arrival point. S7 judges transitions,
# not the Zone: both players are immortal through the server's debug (docs/DEBUG_DESIGN.md §B.9). A trip replaces the client's
# world and keeps the flags on his actor; Complete-S7Trip waits for the join's DebugState and checks that god stayed.
function Set-S7Immortal($Context, [string]$Role) {
    $worldAfter = Get-S7LineCount $Context.Logs.world
    $after = Get-S7LineCount $Context.Logs[$Role]
    Send-S7World $Context "coop_dbg god @$Role on=1"
    $null = Wait-S7Line $Context $Context.Logs.world "\[coop\] debug: #\d+ '$Role' flags: god\b" 30 $worldAfter
    $null = Wait-S7Line $Context $Context.Logs[$Role] $s7God 30 $after
}

function Set-S7Step($Context, [string]$Role, [string]$Command) {
    $Context.Step++
    Write-StandText -Path $Context.StepFile -Text "$($Context.Step) $Role $Command`n" -Encoding ([Text.Encoding]::ASCII)
    return $Context.Step
}

function Start-S7Trip($Context, $Player, [string]$Goal, [int[]]$SaveFixtures, [int]$TravelIndex) {
    if ($Player.Map -eq $Goal) { throw "$($Player.Role) is already on $Goal" }
    $status = Get-S7Status $Context
    $source = Get-S7PlayerLevel $status $Player $Player.Map
    if (-not $status.Maps.ContainsKey($Goal)) { throw "the world did not name a level ID for $Goal" }
    $target = $status.Maps[$Goal]
    $after = Get-S7LineCount $Context.Logs[$Player.Role]
    $worldAfter = Get-S7LineCount $Context.Logs.world
    if ($SaveFixtures.Count) {
        $ids = $SaveFixtures -join ','
        $armed = $Context.Step + 1
        Send-S7World $Context "run_string coop_zz_s7.arm_save($armed, $source, $target, $($Player.Peer), $($Player.Character), '$ids')"
        $null = Wait-S7Line $Context $Context.Logs.world "\[s7\] save armed seq=$armed\s*$" 45 $worldAfter
    }
    $command = if ($Context.TravelTiming) {
        if ($Player.Role -ne 's7move' -or $TravelIndex -lt 1) { throw 'invalid measured travel step' }
        "timedtravel $Goal $($Context.Tag) $TravelIndex $($Player.Map)"
    } else { "travel $Goal" }
    $seq = Set-S7Step $Context $Player.Role $command
    $null = Wait-S7Line $Context $Context.Logs[$Player.Role] "\[s7\] trip seq=$seq role=$($Player.Role) from=$($Player.Map) to=$Goal\s*$" 60 $after
    $accepted = Wait-S7Line $Context $Context.Logs.world "\[coop\] '$($Player.Role)' leaves for level '$Goal' \(a trip\), the world stays\s*$" 90 $worldAfter
    return @{ Sequence = $seq; Goal = $Goal; SourceLevel = $source; GoalLevel = $target
        Peer = $Player.Peer; ClientLine = $after; WorldLine = $accepted.LineNumber; TravelIndex = $TravelIndex }
}

function Complete-S7Trip($Context, $Player, $Trip) {
    $loaded = Wait-S7Line $Context $Context.Logs[$Player.Role] $s7Live $StepTimeoutS $Trip.ClientLine
    $arrival = Wait-S7Line $Context $Context.Logs[$Player.Role] "\[s7\] arrival seq=$($Trip.Sequence) $s7Player" 90 $loaded.LineNumber
    $null = Wait-S7Line $Context $Context.Logs[$Player.Role] $s7DebugIn 90 $Trip.ClientLine
    $lost = Find-S7Line $Context.Logs[$Player.Role] $s7GodLost $Trip.ClientLine
    $new = Read-S7Player $arrival
    if ($lost -or $new.God -ne 1) { throw "$($Player.Role) is not immortal after trip $($Trip.Sequence): $(if ($lost) { $lost.Line } else { 'god=0' })" }
    $status = Get-S7Status $Context
    $worldLevel = Get-S7PlayerLevel $status $new $Trip.Goal
    if ($worldLevel -ne $Trip.GoalLevel) { throw 'the world changed the trip destination level ID' }
    Assert-S7Player $new $Player $Trip.Goal -ExpectedLevel $worldLevel -RequireAlive
    if ($Context.TravelTiming) {
        $slot = [int]$status.Bridges[$worldLevel] - 256
        if ($slot -lt 1 -or $slot -gt 7) { throw "no active map server for $($new.Map)" }
        $mapServer = Get-S7MapProcess $Context $new -ActiveSlot $slot -StatusLine $status.LogEnd
        try {
            $line = "[travel-map] run=$($Context.Tag) step=$($Trip.TravelIndex) map=$($new.Map) pid=$($mapServer.Process.Id)"
            $Context.TravelMapLines.Add($line)
            Write-StandLines -Path $Context.TravelMapLog -Lines $Context.TravelMapLines.ToArray() -Encoding ([Text.Encoding]::ASCII)
            Write-Host $line
        } finally { $mapServer.Process.Dispose() }
    }
    return $new
}

function Get-S7PlayerLevel($Status, $Player, [string]$Map) {
    $seat = $Status.Players[[int]$Player.Peer]
    if ($seat -and $seat.Map -eq $Map -and -not $Status.Maps.ContainsKey($Map)) {
        throw "the world placed $($Player.Role) on $Map, the probe named no level ID for it"
    }
    if (-not $seat -or $seat.Map -ne $Map -or -not $Status.Maps.ContainsKey($Map) -or
        $seat.Level -ne $Status.Maps[$Map]) {
        throw "the world did not place $($Player.Role) on $Map"
    }
    return $seat.Level
}

function Assert-S7Player($Current, $Before, [string]$Map, [int]$ExpectedLevel = $Before.Level,
    [switch]$RequireAlive, [switch]$SamePeer) {
    if ($Current.Map -ne $Map -or $Current.Role -ne $Before.Role -or $Current.Operator -ne $Before.Operator -or
        $Current.Character -ne $Before.Character -or $Current.Level -ne $ExpectedLevel -or
        ($RequireAlive -and $Current.Alive -ne 1) -or ($SamePeer -and $Current.Peer -ne $Before.Peer) -or
        $Current.Kits -ne $Before.Kits -or
        ($Current.Role -eq 's7move' -and ($Current.Operator -ne 1 -or $Current.Kits -ne 1))) {
        throw "unexpected player evidence for $($Before.Role) on $Map ($($Current | Out-String))"
    }
}

function Assert-S7Creator($Context, $Player) {
    $worldLevel = Get-S7PlayerLevel (Get-S7Status $Context) $Player $s7From
    Assert-S7Player $Player $Player $s7From -ExpectedLevel $worldLevel -RequireAlive
    $null = Wait-S7Line $Context $Context.Logs.world "\[coop\] 's7move' is the operator and the world's creator: his character from the staging file \(1 item\(s\)\), no window\s*$" 30
}

function Start-S7Observer($Context) {
    $observer = Start-S7Client $Context 's7stay'
    if ($observer.Operator -ne 0 -or $observer.Alive -ne 1) { throw 'observer must be a live regular player' }
    if ($observer.Map -ne $s7From) {
        $observer = Complete-S7Trip $Context $observer (Start-S7Trip $Context $observer $s7From)
    }
    return $observer
}

function Read-S7Sample($Context, $Player, [int]$Sequence) {
    $sample = Wait-S7Line $Context $Context.Logs[$Player.Role] "\[s7\] sample seq=$Sequence $s7Player" 45
    return Read-S7Player $sample
}

function Assert-S7NoLoad($Context, $Player) {
    $load = Find-S7Line $Context.Logs[$Player.Role] $s7Load $Player.Line
    if ($load) { throw (Hide-Hex "unexpected $($Player.Role) load: $($load.Line)") }
}

function Read-S7Counters([string]$Line) {
    $m = [regex]::Match($Line, $s7Counter)
    if (-not $m.Success) { return }
    return @{
        Held = [long]$m.Groups['held'].Value; Pending = [long]$m.Groups['pending'].Value
        Asked = [long]$m.Groups['asked'].Value; Heard = [long]$m.Groups['heard'].Value
        Completed = [long]$m.Groups['completed'].Value; RolledBack = [long]$m.Groups['rolled'].Value
        Violations = [long]$m.Groups['violations'].Value
    }
}

function Add-S7Object([hashtable]$Objects, [string]$Line) {
    if ($Line -notmatch '\[s7\] object id=(\d+) section=(\w+) levelid=(\d+) owner=(-?\d+)\s*$') { return }
    $id = [int]$Matches[1]
    if ($Objects.ContainsKey($id)) { throw "duplicate fixture object $id" }
    $Objects[$id] = @{ Name = $Matches[2]; Level = [int]$Matches[3]; Owner = [int]$Matches[4] }
}

function Get-S7Status($Context, [switch]$Audit, [switch]$SelectFixtures, [switch]$Stationary, [int[]]$FixtureIds) {
    $Context.Query++
    $seq = $Context.Query
    $flag = if ($Audit) { 'true' } else { 'false' }
    # -Stationary: only squads the stock simulation keeps at a smart of their level (coop_zz_s7.script stays).
    $pick = if ($Stationary) { ", 'fixed'" } else { ", 'auto'" }
    $selection = if ($SelectFixtures) { $pick } elseif ($FixtureIds.Count) { ", '$($FixtureIds -join ',')'" } else { '' }
    Send-S7World $Context "run_string coop_zz_s7.world_status($seq, $flag$selection)"
    $end = Wait-S7Line $Context $Context.Logs.world "\[s7\] status end seq=$seq\s*$" 45
    $begin = Find-S7Line $Context.Logs.world "\[s7\] status begin seq=$seq\s*$"
    if (-not $begin -or $begin.LineNumber -ge $end.LineNumber) { throw "no opening tag for status $seq" }
    $bridges = @{}
    $players = @{}
    $maps = @{}
    $objects = @{}
    $status = $null
    $auditRound = $auditBridges = $auditStart = $null
    $block = @(Get-Content -LiteralPath $Context.Logs.world -TotalCount ($end.LineNumber - 1))
    for ($i = $begin.LineNumber; $i -lt $block.Count; $i++) {
        $line = $block[$i]
        if ($line -match $s7Counter) {
            # Some builds also print a short status during the audit. The explicit status follows it.
            $status = Read-S7Counters $line
        } elseif ($Audit -and $line -cmatch '\[coop\] levels audit begin round=([1-9][0-9]{0,9}) bridges=(0|[1-9][0-9]{0,9})\s*$') {
            if ($null -ne $auditRound) { throw "multiple native audit rounds in status $seq" }
            $auditRound = [uint32]$Matches[1]
            $auditBridges = [uint32]$Matches[2]
            $auditStart = $i + 1
        } elseif ($line -match '\[coop\] levels: +#(\d+) on level (\d+) \[(\w+)\]') {
            $players[[int]$Matches[1]] = @{ Level = [int]$Matches[2]; Map = $Matches[3] }
        } elseif ($line -match '\[s7\] world bridge peer=(25[7-9]|26[0-3]) levelid=(\d+)\s*$') {
            $map = [int]$Matches[2]
            if ($bridges.ContainsKey($map)) { throw "multiple bridges for level $map" }
            $bridges[$map] = [int]$Matches[1]
        } elseif ($line -match '\[s7\] world map=(\w+) levelid=(\d+)\s*$') {
            $maps[$Matches[1]] = [int]$Matches[2]
        } else {
            Add-S7Object $objects $line
        }
    }
    if (-not $status) { throw "no native ownership counters for status $seq" }
    if ($status.Violations -ne 0) { throw "$($status.Violations) ownership violations" }
    $status.Bridges = $bridges
    $status.Players = $players
    $status.Maps = $maps
    $status.Objects = $objects
    $status.LogEnd = $end.LineNumber
    $status.AuditRound = $auditRound
    $status.AuditBridges = $auditBridges
    $status.AuditStart = $auditStart
    return $status
}

function Test-S7AuditAcks([string]$Path, $Audit, $Sample) {
    # The native world logs these only after accepting the full-book report for this round
    # from the transport connection it challenged. Local holder snapshots cannot attest to that.
    $pattern = "\[coop\] levels audit ack round=$($Audit.AuditRound) peer=(25[7-9]|26[0-3]) mask=ffffffff\s*$"
    $seen = @{}
    foreach ($hit in (Select-String -LiteralPath $Path -Pattern $pattern -CaseSensitive)) {
        if ($hit.LineNumber -le $Audit.AuditStart -or $hit.LineNumber -gt $Sample.LogEnd) { continue }
        $peer = [int]$hit.Matches[0].Groups[1].Value
        if ($peer -notin $Audit.Bridges.Values) { throw "unexpected native audit acknowledgement from bridge $peer" }
        if ($seen.ContainsKey($peer)) { throw "duplicate native audit acknowledgement from bridge $peer" }
        $seen[$peer] = $true
    }
    return $seen.Count -eq $Audit.Bridges.Count
}

function Assert-S7BridgeReplies([hashtable]$LinesByLevel, [hashtable]$Expected, [int]$Sequence) {
    if ($Expected.Count -eq 0 -or $LinesByLevel.Count -ne $Expected.Count) { throw 'incomplete bridge audit' }
    foreach ($map in $Expected.Keys) {
        $begin = "\[s7\] bridge begin seq=$Sequence peer=$($Expected[$map]) levelid=$map\s*$"
        $end = "\[s7\] bridge end seq=$Sequence\s*$"
        $holder = '\[coop\] levels: holding \d+ object\(s\), (?:idle|busy), granted '
        $state = 0
        foreach ($line in $LinesByLevel[$map]) {
            if ($state -eq 0 -and $line -match $begin) { $state = 1 }
            elseif ($state -eq 1 -and $line -match $holder) { $state = 2 }
            elseif ($state -eq 2 -and $line -match $end) { $state = 3 }
            elseif ($line -match '\[s7\] bridge (?:begin|end)' -or $line -match $holder) { $state = -1 }
        }
        if ($state -ne 3) { throw "no unique fresh native holder reply from bridge for level $map" }
    }
}

function Assert-S7Fixtures([hashtable]$Expected, [hashtable]$Actual) {
    if ($Expected.Count -eq 0 -or $Actual.Count -ne $Expected.Count) { throw 'fixture object count changed' }
    foreach ($id in $Expected.Keys) {
        $before = $Expected[$id]
        $after = $Actual[$id]
        if (-not $after -or $after.Name -ne $before.Name -or $after.Level -ne $before.Level -or $after.Owner -ne $before.Owner) {
            $now = if ($after) { "$($after.Name) level $($after.Level) owner $($after.Owner)" } else { 'not listed' }
            throw "fixture object $id changed section, level, or owner ($($before.Name) level $($before.Level) owner $($before.Owner) -> $now)"
        }
    }
}

function Assert-S7Audit($Context, [int[]]$Levels, [switch]$SelectFixtures, [switch]$Stationary, [int[]]$FixtureIds) {
    $until = [DateTime]::UtcNow.AddSeconds(90)
    do {
        $before = Get-S7Status $Context
        if ($before.Bridges.Count -eq $Levels.Count -and $before.Pending -eq 0 -and
            @($Levels | Where-Object { -not $before.Bridges.ContainsKey($_) }).Count -eq 0) {
            $sent = Get-S7Status $Context -Audit
            if (-not $sent.AuditRound) { throw 'no native audit round logged for srv_levels_audit' }
            if ($sent.AuditBridges -eq $Levels.Count -and $sent.Bridges.Count -eq $Levels.Count -and
                @($Levels | Where-Object { $sent.Bridges[$_] -ne $before.Bridges[$_] }).Count -eq 0) {
                # Independently challenge each current bridge's own holder.
                $after = @{}
                foreach ($map in $Levels) {
                    $log = $Context.Logs["ms$($sent.Bridges[$map] - 256)"]
                    $after[$map] = Get-S7LineCount $log
                }
                $seq = Set-S7Step $Context 'all' 'bridge'
                $replies = @{}
                foreach ($map in $Levels) {
                    $peer = $sent.Bridges[$map]
                    $log = $Context.Logs["ms$($peer - 256)"]
                    $last = Wait-S7Line $Context $log "\[s7\] bridge end seq=$seq\s*$" 45 $after[$map]
                    $replies[$map] = @(Get-Content -LiteralPath $log -TotalCount $last.LineNumber |
                        Select-Object -Skip $after[$map])
                }
                Assert-S7BridgeReplies $replies $sent.Bridges $seq
                do {
                    $status = Get-S7Status $Context -SelectFixtures:$SelectFixtures -Stationary:$Stationary -FixtureIds $FixtureIds
                    if ($status.Bridges.Count -ne $Levels.Count -or
                        @($Levels | Where-Object { $status.Bridges[$_] -ne $sent.Bridges[$_] }).Count -ne 0) { break }
                    if ($status.Pending -eq 0 -and $status.Held -gt 0 -and (Test-S7AuditAcks $Context.Logs.world $sent $status)) {
                        $status.AuditRound = $sent.AuditRound
                        $status.AuditBridges = $sent.AuditBridges
                        Write-Host "ownership audit: $($status.Held) objects held, $($Levels.Count) full-book acknowledgements for round $($sent.AuditRound), 0 in flight, 0 violations"
                        return $status
                    }
                    Start-Sleep -Milliseconds 500
                } while ([DateTime]::UtcNow -lt $until)
            }
        }
        Start-Sleep -Milliseconds 500
    } while ([DateTime]::UtcNow -lt $until)
    throw 'ownership audit did not confirm every expected bridge on a settled, nonempty ledger'
}

function Get-S7MapProcess($Context, $Player, [int]$After = 0, [int]$ActiveSlot, [int]$StatusLine) {
    if ($ActiveSlot) {
        # The world's status identifies the active slot. Its newest start supplies that process's PID.
        $start = Select-String -LiteralPath $Context.Logs.world -Pattern $s7Start |
            Where-Object { $_.LineNumber -lt $StatusLine -and [int]$_.Matches[0].Groups['slot'].Value -eq $ActiveSlot } | Select-Object -Last 1
        if (-not $start) { throw "no process start for active map server slot $ActiveSlot" }
    } else {
        $start = Wait-S7Line $Context $Context.Logs.world ("\[coop\] map server [1-7] starts for level $($Player.Level) \(.+, process \d+\)\s*$") $StepTimeoutS $After
    }
    $m = [regex]::Match($start.Line, $s7Start)
    $slot = [int]$m.Groups['slot'].Value
    $processId = [int]$m.Groups['process'].Value
    if (-not $ActiveSlot) {
        $null = Wait-S7Line $Context $Context.Logs.world "\[coop\] map server $slot leads level $($Player.Level)\s*$" $StepTimeoutS $start.LineNumber
    }
    $proc = Get-Process -Id $processId
    try {
        $handle = $proc.Handle
        $owner = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $processId"
        if ($proc.HasExited -or $proc.Path -ne $Context.Exe -or $owner.ParentProcessId -ne $Context.World.Id -or
            $owner.CommandLine -notmatch '\s-coop_mapserver\s') {
            throw "PID $processId is not the map server started by this world"
        }
        return @{ Process = $proc; Handle = $handle; Slot = $slot; Line = $start.LineNumber }
    } catch {
        $proc.Dispose()
        throw
    }
}

function Stop-S7MapProcess($Victim) {
    if (-not ('RayLinkStand.S7Fault' -as [type])) {
        Add-Type -Namespace RayLinkStand -Name S7Fault -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError = true)]
public static extern bool TerminateProcess(System.IntPtr process, uint exitCode);
'@
    }
    if ($Victim.Process.HasExited) { throw 'the map server exited before fault injection' }
    if (-not [RayLinkStand.S7Fault]::TerminateProcess($Victim.Handle, 1)) {
        throw [ComponentModel.Win32Exception]::new([Runtime.InteropServices.Marshal]::GetLastWin32Error())
    }
    if (-not $Victim.Process.WaitForExit(15000)) { throw 'fault injection did not exit the map process' }
}

function Get-S7RunLogs([string]$Run) {
    $logName = "logs\xray_$($env:USERNAME).log"
    $logs = @{}
    foreach ($key in @('world', 's7move', 's7stay')) { $logs[$key] = Join-Path $Run "$key\$logName" }
    foreach ($slot in 1..7) { $logs["ms$slot"] = Join-Path $Run "appdata_ms$slot\$logName" }
    return $logs
}

function Save-S7Logs($Context, [string]$Suffix = '', [switch]$MissingOnly) {
    foreach ($key in $Context.Logs.Keys) {
        $file = $Context.Logs[$key]
        if (Test-Path -LiteralPath $file -PathType Leaf) {
            $out = Join-Path $script:StandDir "$($Context.Tag)_$($Context.Name)_$key$Suffix.log"
            if (-not $MissingOnly -or -not (Test-Path -LiteralPath $out -PathType Leaf)) {
                Copy-StandFile -From $file -To $out
            }
        }
        # A process started again in the same profile (a map server after a loss) keeps the log of the one before it in
        # logs\old: that log is the only account of how the first one ended, and the run's folder goes after the run.
        $old = Join-Path ([IO.Path]::GetDirectoryName($file)) 'old'
        if (Test-Path -LiteralPath $old -PathType Container) {
            $n = 0
            foreach ($kept in @(Get-ChildItem -LiteralPath $old -File -Filter '*.log' | Sort-Object Name)) {
                $n++
                $out = Join-Path $script:StandDir "$($Context.Tag)_$($Context.Name)_${key}_old$n$Suffix.log"
                if (-not $MissingOnly -or -not (Test-Path -LiteralPath $out -PathType Leaf)) {
                    Copy-StandFile -From $kept.FullName -To $out
                }
            }
        }
    }
}

function Clear-S7Logs($Context) {
    foreach ($file in $Context.Logs.Values) { Remove-StandFile -Path $file }
    $Context.CheckAt = [DateTime]::MinValue
}

function Assert-S7TravelLocalEntries([string]$Dir) {
    foreach ($entry in Get-ChildItem -LiteralPath $Dir -Force -ErrorAction Stop) {
        if (($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $entry.LinkType) {
            throw "linked entry in disposable Server profile: $($entry.FullName)"
        }
        if ($entry.PSIsContainer) { Assert-S7TravelLocalEntries $entry.FullName }
    }
}

function Assert-S7TravelStand([string]$Stand) {
    $standPath = (Get-StandFullPath $Stand).TrimEnd('\', '/')
    $tempRoot = Split-Path -Parent (Get-StandFullPath $script:StandDir)
    if ((Split-Path -Parent $standPath) -ne $tempRoot -or $standPath -eq $script:StandDir -or
        (Split-Path -Leaf $standPath) -cnotmatch '\Aserver-s05-[A-Za-z0-9_-](?:[A-Za-z0-9_ -]*[A-Za-z0-9_-])?\z') {
        throw 'Use a fresh server-s05-* copy directly under repository temp.'
    }
    foreach ($relative in @('bin', 'gamedata\scripts', 'gamedata\configs', 'appdata', 'appdata_server', 'appdata_t')) {
        $path = Join-Path $standPath $relative
        Assert-NoJunction -Dir $path
        Assert-S7TravelLocalEntries $path
    }
    foreach ($entry in Get-ChildItem -LiteralPath $standPath -File -Force -ErrorAction Stop) {
        if (($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $entry.LinkType) {
            throw "linked file in disposable Server root: $($entry.FullName)"
        }
    }
    if ((Get-ChildItem -LiteralPath (Join-Path $standPath 'gamedata\scripts') -Force -Filter 'coop_zz_*.script') -or
        (Test-Path -LiteralPath (Join-Path $standPath 'zz_s7_step.txt')) -or
        (Test-Path -LiteralPath (Join-Path $standPath 'travel_server.started'))) {
        throw 'Server travel requires an unused disposable copy.'
    }
    $validateAliases = "import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); from inventory_patches_prepare import fs_template, check_server_lua; root=Path(sys.argv[2]); fs_template(root/'fsgame.ltx'); fs_template(root/'fsgame_server.ltx','appdata_server',explicit_fs_root=True); fs_template(root/'fsgame_t.ltx','appdata_t',explicit_fs_root=True); check_server_lua(root,Path(sys.argv[1])/'coop_zz_s7.script')"
    python -B -c $validateAliases $script:ScenarioDir $standPath
    if ($LASTEXITCODE -ne 0) { throw 'Server travel filesystem aliases or Lua inputs did not pass isolation checks.' }
    $manifestPath = Join-Path $standPath 'server_travel.inputs.json'
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    foreach ($relative in @('bin/AnomalyCoopDX12AVX.exe', 'bin/amd_fidelityfx_dx12.dll', 'fsgame.ltx', 'fsgame_server.ltx', 'fsgame_t.ltx',
        'appdata/user.ltx', 'appdata_server/user.ltx', 'appdata_t/user.ltx', 'gamedata/configs/axr_options.ltx')) {
        $file = Join-Path $standPath $relative
        $expected = $manifest.$relative
        if ($expected -cnotmatch '\A[a-f0-9]{64}\z' -or (Get-StandSha256 $file) -ne $expected) {
            throw "Server travel input changed or is missing: $relative"
        }
    }
    foreach ($profile in @('appdata', 'appdata_server', 'appdata_t')) {
        $relative = "$profile/axr_options.ltx"
        $expected = $manifest.PSObject.Properties[$relative]
        $file = Join-Path $standPath $relative
        if ($null -eq $expected -or
            ($expected.Value -and (Get-StandSha256 $file) -ne $expected.Value) -or
            (-not $expected.Value -and (Test-Path -LiteralPath $file))) {
            throw "Server travel seed options changed: $relative"
        }
    }
    return $standPath
}

function Remove-S7OldRuns([string]$StandPath) {
    # Never sweep measured runs. A different worktree may not know where their archives live.
    foreach ($earlier in @(Get-ChildItem -LiteralPath $StandPath -Directory -Force | Where-Object { $_.Name -cmatch '^zz_s7_[a-f0-9]{12}$' })) {
        if (-not (Test-Path -LiteralPath (Join-Path $script:StandDir "$($earlier.Name).travel-preserve"))) {
            Remove-StandTree -Dir $earlier.FullName
        }
    }
}

function Invoke-S7Run([string]$Name, [scriptblock]$Body) {
    $standPath = (Get-StandFullPath $Stand).TrimEnd('\')
    $travelTiming = $Name -eq 'travel_server'
    if ($travelTiming) {
        $standPath = Assert-S7TravelStand $standPath
        if ($standPath -cne $env:RAYLINK_S7_TRAVEL_ROOT -or -not $env:RAYLINK_S7_GUARD_CLAIM) {
            throw 'Server travel stand does not match the guard.'
        }
    } else {
        if ($standPath -ne 'C:\RayLinkGames\stands\gamma-dev') { throw 'use the game-dev stand' }
    }
    Assert-NoJunction -Dir $standPath
    Assert-NoJunction -Dir (Join-Path $standPath 'bin')
    if (Get-Process -Name 'AnomalyCoop*','AnomalyDX*','RayLinkServer*' -ErrorAction SilentlyContinue) { throw 'a game is running' }
    if (Get-NetUDPEndpoint -LocalPort $Port -ErrorAction SilentlyContinue) { throw "UDP port $Port is taken" }
    if ($travelTiming) {
        $prefix = "${Tag}_${Name}_"
        $tagClaim = Join-Path $script:StandDir "${prefix}tag.claim"
        Assert-NoJunction -Dir $script:StandDir
        if (-not (Test-Path -LiteralPath $script:StandDir)) { New-Item -ItemType Directory -Path $script:StandDir | Out-Null }
        if (@(Get-ChildItem -LiteralPath $script:StandDir -Force -Filter "$prefix*" -ErrorAction Stop).Count) {
            throw "Server travel tag already used: $Tag"
        }
        New-StandClaimFile -Path $tagClaim
        New-StandClaimFile -Path (Join-Path $standPath 'travel_server.started')
    }
    # What an earlier run left (a file its process still held at its cleanup) goes now: no game of the stand runs, and the
    # S7 mutex keeps any other S7 run out.
    Remove-S7OldRuns $standPath

    $leafPrefix = if ($travelTiming) { 'zz_s7travel_' } else { 'zz_s7_' }
    $leaf = $leafPrefix + [Guid]::NewGuid().ToString('N').Substring(0, 12)
    $run = Join-Path $standPath $leaf
    $probe = Join-Path $standPath 'gamedata\scripts\coop_zz_s7.script'
    $stepFile = Join-Path $standPath 'zz_s7_step.txt'
    foreach ($path in @($run, $probe, $stepFile)) {
        if (Test-Path -LiteralPath $path) { throw "scenario path already exists: $path" }
    }
    if ($env:RAYLINK_S7_GUARD_CLAIM) {
        # The guard owns the mutex until the job is empty and this claim is cleared.
        $owner = "$leaf $PID"
        if ($travelTiming) {
            $preserve = Join-Path $script:StandDir "$leaf.travel-preserve"
            $childArchive = Join-Path $script:StandDir "$leaf.travel-child-archive"
            New-StandClaimFile -Path $preserve
            $owner += " $Tag"
        }
        Write-StandText -Path $env:RAYLINK_S7_GUARD_CLAIM -Text $owner -Encoding ([Text.Encoding]::ASCII)
    }
    $serverExe = if ($travelTiming) { 'AnomalyCoopDX12AVX.exe' } else { 'AnomalyCoopDX11AVX.exe' }
    $ctx = @{
        Name = $Name; Stand = $standPath; Run = $run; Leaf = $leaf; Port = $Port; Tag = $Tag
        Exe = Join-Path $standPath "bin\$serverExe"
        World = $null; Clients = @{}; Logs = @{}; Fs = @{}
        StepFile = $stepFile; StageName = 'creator.ltx'; Token = [Guid]::NewGuid().ToString('N')
        Step = 0; Query = 0; CheckAt = [DateTime]::MinValue
    }
    if ($travelTiming) {
        $ctx.TravelTiming = $true
        $ctx.TravelMapLines = [System.Collections.Generic.List[string]]::new()
        $ctx.TravelMapLog = Join-Path $script:StandDir "${prefix}map.log"
    }
    $ctx.Logs = Get-S7RunLogs $run
    $finished = $false
    try {
        $ctx.Fs.world = New-S7Fs $ctx 'world' 'fsgame_server.ltx'
        Copy-StandFile -From (Join-Path $PSScriptRoot 'coop_zz_s7.script') -To $probe
        if ($travelTiming) {
            $inputs = Get-Content -LiteralPath (Join-Path $standPath 'server_travel.inputs.json') -Raw | ConvertFrom-Json
            if ((Get-StandSha256 $probe) -ne $inputs.probe_sha256) { throw 'Server travel copied probe hash mismatch.' }
        }
        $stageFile = Join-Path $run "world\$($ctx.StageName)"
        $stage = "[world]`nfaction = stalker`ntitle = $Name`nstory = 0`nroutes = 0`n[creator]`nname = s7move`nmap = rookie_village`nloadout = medkit`nmoney = 3000`n"
        Write-StandText -Path $stageFile -Text $stage -Encoding ([Text.Encoding]::ASCII)
        & $Body $ctx
        Assert-S7Running $ctx
        $finished = $true
    } catch {
        Write-Host ("$Name`: FAIL ({0})" -f (Hide-Hex "$_"))
        throw
    } finally {
        if (-not $finished -and @($ctx.Clients.Values | Where-Object { -not $_.HasExited }).Count) {
            # b57i creator10_server: the clients were killed 30 ms after the probe's FAIL, before the client's health ledger
            # (15 s windows, engine xrCoop/coop_health_ledger.h) named what wrote his health. The probe flushes 20 s after it.
            Write-Host 'the processes stay up 17 s after the failure (the health ledger, flushed logs)'
            Start-Sleep -Seconds 17
        }
        # Every process of the run is stopped and waited for before its files go; what the stop met is said, and fails a run
        # that had passed. A failed run keeps its own error: nothing here throws over it.
        $stopProblems = @(Stop-S7Run $ctx)
        foreach ($p in $stopProblems) { Write-Host ('cleanup: ' + (Hide-Hex $p)) }
        try {
            $archived = $false
            try {
                if ($travelTiming) {
                    if ($stopProblems.Count) { throw "run processes may still hold logs: $run" }
                    New-StandClaimFile -Path $childArchive
                }
                Save-S7Logs $ctx
                $archived = $true
            }
            catch {
                Write-Host ('cleanup: ' + (Hide-Hex $_.Exception.Message))
                if ($finished) { throw }
            }
            if ($finished) { Assert-S7Logs $ctx }
        } finally {
            foreach ($path in @($probe, $stepFile)) {
                try { Remove-StandFile -Path $path } catch { Write-Host "left for the next run's cleanup: $path ($($_.Exception.Message))" }
            }
            try {
                if (-not $travelTiming -or $archived) {
                    Remove-StandTree -Dir $run
                    if ($travelTiming) {
                        Remove-StandFile -Path $childArchive
                        Remove-StandFile -Path $preserve
                    }
                } else {
                    Write-Host "original Server travel logs retained at $run"
                }
            }
            catch {
                Write-Host ('cleanup: ' + (Hide-Hex $_.Exception.Message))
                if ($finished) { throw }
            }
        }
        if ($finished -and $stopProblems.Count) { throw "cleanup: $($stopProblems[0])" }
    }
    if ($travelTiming) {
        $analyzer = Join-Path $script:Root 'tests/tools/travel_roundtrip.py'
        $playerLog = Join-Path $script:StandDir "${prefix}s7move.log"
        python -B $analyzer --rounds $ctx.TravelRounds --map-log $ctx.TravelMapLog $playerLog
        if ($LASTEXITCODE -ne 0) { throw "Server travel analysis failed (exit $LASTEXITCODE)" }
    }
    Write-Host "$Name`: PASS"
}

function Invoke-S7Scenario([string]$Name, [scriptblock]$Body) {
    if ($env:RAYLINK_S7_GUARD_CLAIM) {
        Invoke-S7Run $Name $Body
        return
    }
    $guard = [Threading.Mutex]::new($false, 'RayLink_A_S7_game_dev')
    try {
        try { $locked = $guard.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
        if (-not $locked) { throw 'another S7 scenario owns the stand' }
        try { Invoke-S7Run $Name $Body } finally { $guard.ReleaseMutex() }
    } finally {
        $guard.Dispose()
    }
}

if ($DefinitionsOnly) { return }

Invoke-S7Scenario 'ms_crash_server' {
    param($ctx)
    Start-S7World $ctx
    $mover = Start-S7Client $ctx 's7move'
    Assert-S7Creator $ctx $mover
    $observer = Start-S7Observer $ctx
    $null = Get-S7PlayerLevel (Get-S7Status $ctx) $observer $s7From
    $mover = Complete-S7Trip $ctx $mover (Start-S7Trip $ctx $mover $s7To)
    $victim = Get-S7MapProcess $ctx $mover
    $other = Get-S7MapProcess $ctx $observer
    $levels = @($mover.Level, $observer.Level)
    # Squads that stay at a smart of their level: a free sim squad may walk to the next level while the map restarts (b57h).
    $snapshot = Assert-S7Audit $ctx $levels -SelectFixtures -Stationary
    $fixtures = @{}
    foreach ($map in $levels) {
        $ids = @($snapshot.Objects.Keys | Where-Object {
            $snapshot.Objects[$_].Level -eq $map -and $snapshot.Objects[$_].Owner -eq $map
        } | Sort-Object | Select-Object -First 2)
        if ($ids.Count -eq 0) { throw "no held fixture objects on level $map" }
        foreach ($id in $ids) { $fixtures[$id] = $snapshot.Objects[$id] }
    }
    $worldId = $ctx.World.Id
    $worldLine = Get-S7LineCount $ctx.Logs.world
    $clientLine = Get-S7LineCount $ctx.Logs.s7move

    $victimLog = $ctx.Logs["ms$($victim.Slot)"]
    if (Test-Path -LiteralPath $victimLog -PathType Leaf) {
        Copy-StandFile -From $victimLog -To (Join-Path $script:StandDir "${Tag}_ms_crash_server_victim.log")
    }
    Stop-S7MapProcess $victim
    # Only this occurrence, in the world log after injecting the fault, is expected.
    $loss = "$script:StandBang\[coop\] map server of level $($mover.Level) is gone: its objects are at their last confirmed state, 1 failure\(s\) in a row\s*$"
    $ctx.ExpectedMapLoss = @{ Pattern = $loss; After = $worldLine }
    $lost = Wait-S7Line $ctx $ctx.Logs.world $loss 60 $worldLine
    $cameHome = Find-StandLogLine $ctx.Logs.world "\[coop\] levels: map server $($victim.Slot) leads no level now, (?<count>[1-9]\d*) object\(s\) came home\s*$" $worldLine
    $victimCount = @($fixtures.Values | Where-Object Owner -eq $mover.Level).Count
    if (-not $cameHome -or $cameHome.LineNumber -ge $lost.LineNumber -or
        [int]$cameHome.Matches[0].Groups['count'].Value -lt $victimCount) {
        throw 'the failed map returned fewer objects than its fixture count'
    }
    $fresh = Get-S7MapProcess $ctx $mover $lost.LineNumber
    if ($fresh.Process.Id -eq $victim.Process.Id -or $other.Process.HasExited -or $ctx.World.Id -ne $worldId) {
        throw 'the failed map did not get a new process, or another server went down'
    }
    $null = Wait-S7Line $ctx $ctx.Logs.s7move '\[coop\] host replaced the world \(st_coop_levels_server_restart, epoch \d+\), rejoining\s*$' $StepTimeoutS $clientLine
    $null = Wait-S7Line $ctx $ctx.Logs.s7move $s7Live $StepTimeoutS $clientLine
    $seq = Set-S7Step $ctx 'all' 'sample'
    $returned = Read-S7Sample $ctx $mover $seq
    $stayed = Read-S7Sample $ctx $observer $seq
    $status = Get-S7Status $ctx
    Assert-S7Player $returned $mover $s7To -ExpectedLevel (Get-S7PlayerLevel $status $returned $s7To) -RequireAlive
    Assert-S7Player $stayed $observer $s7From -ExpectedLevel (Get-S7PlayerLevel $status $observer $s7From) -RequireAlive -SamePeer
    Assert-S7NoLoad $ctx $observer
    $recovered = Assert-S7Audit $ctx $levels -FixtureIds @($fixtures.Keys)
    Assert-S7Fixtures $fixtures $recovered.Objects
    if ($fresh.Process.HasExited -or $other.Process.HasExited -or $ctx.World.Id -ne $worldId) {
        throw 'the post-recovery audit did not finish with the same world and expected map processes'
    }
    Write-Host "map server $($victim.Process.Id) replaced by $($fresh.Process.Id); $($cameHome.Matches[0].Groups['count'].Value) objects returned"
    Write-Host "world $worldId and the other map stayed up; $($fixtures.Count) fixture objects retained their owners by level: $($fixtures.Keys -join ',')"
}
