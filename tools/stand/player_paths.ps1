# The player paths of the scenarios bolts_*, throw_*, skinning_*, hits_* and sidor_board_* (tools\stand, one per path and
# mode): F7 bolts into one's own inventory, a bolt thrown right after the join and a minute later, the FDDA skinning animation,
# rifle damage on the same bone against single player, Sidorovich's tasks on the PDA board. Each path has one judge
# here that both modes use, so a mode cannot pass on a weaker check than the other. The scenarios dot-source this file after
# tools\stand_common.ps1; it runs nothing by itself.
#   Invoke-PathServerScenario   the Server session of one player: a world server with a staged new world whose creator he is
#                               (he starts at rookie_village from the staging file), the map server the world starts for his
#                               map; the Server twin of stand_common's Invoke-GroupScenario
#   Invoke-PathSinglePlayer     the single-player game (no -coop_ key) the hits scenarios compare damage against
#   Get-<Path>Problems          a judge: the lines of the logs in, one line per real symptom out (nothing: the path works)
#   Test-PathJudge              a scenario's -DryRun: its judge on the fixtures below, each symptom must be named
#   Write-PathVerdict           "! <symptom>" lines, then "<name>: PASS" or "<name>: FAIL (...)" (a FAIL also throws)
# PowerShell 5.1, ASCII only.

$script:PathLook = '\[coop-dbg\] (?<bang>! )?spawn_item bolt (?<source>.+?), 3 s later: asked (?<asked>\d+), had (?<had>\d+), have (?<have>\d+) \((?<delta>[+-]?\d+)\)'
$script:PathHitsDead = '\[hits-stand\] dead after (?<hits>\d+) hit\(s\) by the shooter, (?<others>\d+) by others, at (?<dist>\d+\.\d) m, difficulty (?<difficulty>-?\d+), target (?<target>\d+)\s*$'
$script:PathHitSample = '\[hits-stand\] hit \d+ by the shooter: (?<hp>\d+\.\d{6}) off, bone (?<bone>\d+), health -?\d+\.\d{6}, dist (?<dist>\d+\.\d{3,6}) m, ammo (?<ammo>\S+), sample target (?<target>\d+)(?:, barrel (?:(?<barrel>[01]\.\d{6})|unavailable))?\s*$'
$script:PathHitLine = '\[hits-stand\] firing line shooter .+, target .+'
$script:PathHitBallistics = '\[hits-stand\] ballistics grok_bo\s*$'
# A sample is a target's first impact on the bone the probe aims at (coop_zz_hits.script tags it, its other impacts are no
# samples), so each run needs this many on that bone.
$script:PathHitSamplesPerBone = 5
$script:PathHitDamageTolerance = [decimal]0.0005
$script:PathHitDistanceTolerance = [decimal]0.5
# The effective damage multiplier may differ by at most half a percentage point.
$script:PathHitBarrelTolerance = [decimal]0.005
$script:PathThrowFlew = '\[throw-stand\] (?<step>early|late) bolt \d+ flew (?<m>\d+\.\d) m, (?<s>\d+\.\d) s after live'
$script:PathThrowNone = '\[throw-stand\] FAIL (?<step>early|late): (?<why>.+), no press made\s*$'
$script:PathSidorLists = '\[sidor-stand\] sidorovich lists (?<n>\d+) task\(s\)(?:: (?<tasks>\S+))? \(path (?<path>board|dialog)\)'
$script:PathSidorMade = '\[sidor-stand\] (?<who>host|map) generation for \d+ esc_m_trader, sim \S+: ok, (?<n>[1-9]\d*) task\(s\): (?<tasks>\S+)'
$script:PathHitsDistance = @(13.0, 17.0) # the probe asks the dog 15 m away on level ground
$script:PathEarlyS = 10.0
$script:PathLateS = 60.0

function Get-PathText([string]$Line) { return (Hide-Hex $Line.Trim()) }

# ---- judges ------------------------------------------------------------------------------------------------------------

# One process's own F7 asks (probe coop_zz_bolts.script, role $Role): the k-th "3 s later" look of coop_debug_client is the
# answer to the k-th ask, and it must count every asked bolt in the inventory.
function Get-BoltsProblems([string[]]$Lines, [string]$Who, [string]$Role) {
    $asked = @(foreach ($line in $Lines) { if ($line -match "\[bolts-stand\] $Role asked bolt x(\d+):") { [int]$Matches[1] } })
    $looks = @(foreach ($line in $Lines) { $m = [regex]::Match($line, $script:PathLook); if ($m.Success) { $m } })
    if ($asked.Count -ne 2) { "${Who}: the probe asked $($asked.Count) time(s), not 2" }
    for ($i = 0; $i -lt $asked.Count; $i++) {
        $n = $asked[$i]
        if ($i -ge $looks.Count) { "${Who}: bolt x${n}: no look 3 s after the answer (the answer, or the map server's note, never came)"; continue }
        $m = $looks[$i]
        $had, $have, $count = [int]$m.Groups['had'].Value, [int]$m.Groups['have'].Value, [int]$m.Groups['asked'].Value
        if ($count -ne $n) { "${Who}: look $($i + 1) is of $count bolt(s), the probe asked $n" }
        elseif ($have -ne $had + $n) { "${Who}: bolt x${n} is not in the inventory 3 s after the answer: had $had, have $have" }
    }
    foreach ($line in $Lines) {
        if ($line -match '\[coop-dbg\] ! spawn_item bolt ' -or $line -match '\[bolts-stand\] .*\bFAIL\b') { "${Who}: $(Get-PathText $line)" }
    }
    if (-not ($Lines | Where-Object { $_ -match "\[bolts-stand\] $Role done:" })) { "${Who}: the probe did not finish its asks" }
}

# The thrower's own machine (probe coop_zz_throw.script) and the processes a throw is judged on: a bolt flew within 10 s of
# the join and again a minute later, and none of them refused a throw or lost its projectile. A step that made no press threw
# nothing (no bolt in his inventory, or none in hand). For Server, a frame stall during the early observation window makes
# a missing flight inconclusive. Server refusal and projectile diagnostics still apply.
function Get-ThrowProblems([string[]]$PlayerLines, [hashtable]$Deciders) {
    $flew = @{}
    $none = @{}
    $watchStalls = $Deciders.ContainsKey('the world server') -or ($Deciders.Keys -like 'map server *')
    $live = $false
    $stallMs = 0
    foreach ($line in $PlayerLines) {
        if ($watchStalls) {
            if ($line -match '\[throw-stand\] live map=') { $live = $true }
            elseif ($line -match '\[throw-stand\] (early bolt \d+ flew |FAIL early:)') { $watchStalls = $false }
            elseif ($live -and $line -match 'device: frames run again after (\d+) ms without one') {
                $stallMs = [Math]::Max($stallMs, [long]$Matches[1])
            }
        }
        $m = [regex]::Match($line, $script:PathThrowFlew)
        if ($m.Success -and -not $flew.ContainsKey($m.Groups['step'].Value)) { $flew[$m.Groups['step'].Value] = [double]::Parse($m.Groups['s'].Value, [Globalization.CultureInfo]::InvariantCulture) }
        $m = [regex]::Match($line, $script:PathThrowNone)
        if ($m.Success) { $none[$m.Groups['step'].Value] = $m.Groups['why'].Value }
    }
    foreach ($step in @('early', 'late')) {
        if ($none.ContainsKey($step)) { "the player: the $step step threw nothing: $($none[$step])" }
    }
    $earlyInconclusive = $stallMs -gt 0 -and -not $none.ContainsKey('early') -and -not $flew.ContainsKey('early')
    if ($earlyInconclusive) { "the player: early throw inconclusive, player frames stalled for $stallMs ms" }
    elseif (-not $none.ContainsKey('early')) {
        if (-not $flew.ContainsKey('early')) { "the player: no bolt he threw right after the join flew (within $($script:PathEarlyS) s)" }
        elseif ($flew['early'] -gt $script:PathEarlyS) { "the player: the first bolt that flew left $($flew['early']) s after the join, not within $($script:PathEarlyS) s" }
    }
    if (-not $none.ContainsKey('late')) {
        if (-not $flew.ContainsKey('late')) { 'the player: no bolt he threw a minute after the join flew' }
        elseif ($flew['late'] -lt $script:PathLateS) { "the player: the late bolt flew $($flew['late']) s after the join, before the minute" }
    }
    foreach ($line in $PlayerLines) {
        if ($earlyInconclusive -and $line -match '\[throw-stand\] FAIL early: no thrown bolt flew\b') { continue }
        if ($line -match '\[throw-stand\] FAIL\b' -and $line -notmatch $script:PathThrowNone) { "the player: $(Get-PathText $line)" }
    }
    if (-not ($PlayerLines | Where-Object { $_ -match '\[throw-stand\] done\s*$' })) { 'the player: the probe did not finish both throws' }
    foreach ($who in @($Deciders.Keys | Sort-Object)) {
        foreach ($line in $Deciders[$who]) {
            if ($line -match 'throw of item \d+ by #\d+ refused|thrown projectile \d+ never came online') { "${who}: $(Get-PathText $line)" }
        }
    }
}

# The skinner's machine (probe coop_zz_skin.script): FDDA's skinning animation started; a window that closed without it is
# named by coop_mods_fdda's own line, which fails the path with its reason.
function Get-SkinProblems([string[]]$PlayerLines) {
    $reasons = @($PlayerLines | Where-Object { $_ -match '\[coop-mods\] \[xchg_fdda\] skinning of body \S+: no animation' })
    foreach ($line in $reasons) { "the player: $(Get-PathText $line)" }
    foreach ($line in $PlayerLines) { if ($line -match '\[skin-stand\] FAIL\b') { "the player: $(Get-PathText $line)" } }
    $played = $PlayerLines | Where-Object { $_ -match '\[skin-stand\] animation mutant_skin plays for body \d+' }
    if (-not $played -and $reasons.Count -eq 0) { 'the player: no skinning animation played, and no line names why' }
    if (-not ($PlayerLines | Where-Object { $_ -match '\[skin-stand\] done: the skinning animation played' })) { 'the player: the probe did not finish' }
}

function Read-PathHitsCounts([string[]]$Lines) {
    $c = [Globalization.CultureInfo]::InvariantCulture
    for ($i = 0; $i -lt $Lines.Count; $i++) {
        $m = [regex]::Match($Lines[$i], $script:PathHitsDead)
        if ($m.Success) {
            [pscustomobject]@{
                Target = [int]$m.Groups['target'].Value; Line = $i
                Hits = [int]$m.Groups['hits'].Value; Others = [int]$m.Groups['others'].Value
                Dist = [decimal]::Parse($m.Groups['dist'].Value, $c); Difficulty = [int]$m.Groups['difficulty'].Value
            }
        }
    }
}

function Read-PathHitSamples([string[]]$Lines) {
    $c = [Globalization.CultureInfo]::InvariantCulture
    for ($i = 0; $i -lt $Lines.Count; $i++) {
        $m = [regex]::Match($Lines[$i], $script:PathHitSample)
        if (-not $m.Success) { continue }
        [pscustomobject]@{
            Target = [int]$m.Groups['target'].Value; Line = $i
            Bone = [int]$m.Groups['bone'].Value; Ammo = $m.Groups['ammo'].Value
            Dist = [decimal]::Parse($m.Groups['dist'].Value, $c); Damage = [decimal]::Parse($m.Groups['hp'].Value, $c)
            Barrel = if ($m.Groups['barrel'].Success) { [decimal]::Parse($m.Groups['barrel'].Value, $c) }
        }
    }
}

# Prefer the first free partner in distance order. Reassign an earlier pair if both tolerances leave no free partner.
function Find-PathHitPartner([int]$Left, [hashtable]$Candidates, [hashtable]$Pairs, [hashtable]$Visited) {
    foreach ($right in $Candidates[$Left]) {
        if (-not $Visited.ContainsKey($right) -and -not $Pairs.ContainsKey($right)) {
            $Pairs[$right] = $Left
            return $true
        }
    }
    foreach ($right in $Candidates[$Left]) {
        if ($Visited.ContainsKey($right)) { continue }
        $Visited[$right] = $true
        if (Find-PathHitPartner ($Pairs[$right]) $Candidates $Pairs $Visited) {
            $Pairs[$right] = $Left
            return $true
        }
    }
    return $false
}

function Compare-PathHitSamples([object[]]$Single, [object[]]$ModeSamples, [string]$Mode, [bool]$BarrelRequired) {
    $bones = @(($Single + $ModeSamples) | ForEach-Object { $_.Bone } | Sort-Object -Unique)
    if (-not $bones.Count) { 'incomplete hit coverage, no valid bone samples in either run'; return }
    $need = $script:PathHitSamplesPerBone
    $c = [Globalization.CultureInfo]::InvariantCulture
    $distance = $script:PathHitDistanceTolerance
    $barrel = $script:PathHitBarrelTolerance
    foreach ($bone in $bones) {
        $sp = @($Single | Where-Object { $_.Bone -eq $bone } | Sort-Object Dist, Line)
        $md = @($ModeSamples | Where-Object { $_.Bone -eq $bone } | Sort-Object Dist, Line)
        if ($sp.Count -lt $need -or $md.Count -lt $need) {
            "incomplete hit coverage, bone $($bone): $($sp.Count) in single player, $($md.Count) in $Mode"
            continue
        }
        $candidates = @{}
        $pairs = @{}
        for ($i = 0; $i -lt $sp.Count; $i++) {
            $a = $sp[$i]
            $candidates[$i] = @(for ($j = 0; $j -lt $md.Count; $j++) {
                $b = $md[$j]
                if ($a.Ammo -ne $b.Ammo -or [Math]::Abs($a.Dist - $b.Dist) -gt $distance) { continue }
                if ($BarrelRequired -and [Math]::Abs($a.Barrel - $b.Barrel) -gt $barrel) { continue }
                $j
            })
            $null = Find-PathHitPartner $i $candidates $pairs @{}
        }
        if ($pairs.Count -lt $need) {
            $criteria = "same ammo and within $($distance.ToString($c)) m"
            if ($BarrelRequired) { $criteria = "same ammo, within $($distance.ToString($c)) m and barrel condition within $($barrel.ToString($c))" }
            "incomplete hit coverage, bone $($bone): $($pairs.Count) comparable samples in $Mode, need $need ($criteria)"
        }
        $worst = [decimal]0
        foreach ($j in $pairs.Keys) {
            $worst = [Math]::Max($worst, [Math]::Abs($sp[$pairs[$j]].Damage - $md[$j].Damage))
        }
        if ($worst -gt $script:PathHitDamageTolerance) {
            "$($Mode): bone $bone damage differs by up to $($worst.ToString('0.000000', $c)) HP (tolerance $($script:PathHitDamageTolerance.ToString('0.000000', $c)) HP)"
        }
    }
}

function Get-HitsProblems([string[]]$SingleLines, [string[]]$ModeLines, [string]$Mode) {
    $runs = [ordered]@{ 'single player' = $SingleLines; $Mode = $ModeLines }
    $difficulties = @{}
    $placements = @{}
    $samples = @{}
    $barrelRequired = [bool](($SingleLines + $ModeLines) -match $script:PathHitBallistics)
    $minDist, $maxDist = $script:PathHitsDistance
    $c = [Globalization.CultureInfo]::InvariantCulture
    foreach ($name in $runs.Keys) {
        foreach ($line in $runs[$name]) {
            if ($line -match '\[hits-stand\] FAIL\b') { "$($name): $(Get-PathText $line)" }
            if ($line -match $script:PathHitLine) { $placements[$name] = $Matches[0].TrimEnd() }
        }
        $counts = @(Read-PathHitsCounts $runs[$name])
        if (-not $counts.Count) { "$($name): the dog did not die where hits apply (no count)" }
        else {
            $others = ($counts | Measure-Object Others -Sum).Sum
            if ($others -gt 0) { "$($name): $others hit(s) on the dog by others: not the shooter's count" }
            foreach ($dist in @($counts | ForEach-Object { $_.Dist } | Sort-Object -Unique)) {
                if ($dist -lt $minDist -or $dist -gt $maxDist) {
                    "$($name): the dog stood $dist m from the shooter, not $minDist-$maxDist m"
                }
            }
            $diff = @($counts | ForEach-Object { $_.Difficulty } | Sort-Object -Unique)
            if ($diff.Count -ne 1 -or $diff[0] -lt 0) { "$($name): the difficulty was not fixed and known ($($diff -join ', '))" }
            else { $difficulties[$name] = $diff[0] }
        }
        $deaths = @{}
        foreach ($death in $counts) {
            $deaths[$death.Target] = if (-not $deaths.ContainsKey($death.Target)) { $death }
        }
        $seen = @{}
        $valid = [Collections.Generic.List[object]]::new()
        foreach ($sample in Read-PathHitSamples $runs[$name]) {
            $id = $sample.Target
            $coverage = "$($name): incomplete hit coverage, target $id"
            if ($seen.ContainsKey($id)) { "$coverage has more than one aimed-bone sample"; continue }
            $seen[$id] = $true
            $trial = $deaths[$id]
            if (-not $trial -or $trial.Hits -lt 1 -or $trial.Line -le $sample.Line) { "$coverage has no completed trial"; continue }
            if ($trial.Others -gt 0) { "$coverage took $($trial.Others) hit(s) by others"; continue }
            if ($sample.Dist -lt $minDist -or $sample.Dist -gt $maxDist) {
                "$coverage impact at $($sample.Dist.ToString($c)) m is outside $minDist-$maxDist m"
                continue
            }
            if ($barrelRequired -and ($null -eq $sample.Barrel -or $sample.Barrel -gt 1)) {
                "$coverage has no effective barrel reading"
                continue
            }
            $valid.Add($sample)
        }
        $samples[$name] = $valid.ToArray()
    }
    if ($difficulties.Count -eq 2 -and $difficulties['single player'] -ne $difficulties[$Mode]) {
        "the difficulty differs: $($difficulties['single player']) in single player, $($difficulties[$Mode]) in $Mode"
    }
    if ($placements.Count -ne 2) { 'incomplete hit coverage, missing firing line' }
    elseif ($placements['single player'] -ne $placements[$Mode]) { "incomplete hit coverage, the firing line differs in $Mode" }
    Compare-PathHitSamples $samples['single player'] $samples[$Mode] $Mode $barrelRequired
}

# The asking player's machine and the processes that decide the offers (probe coop_zz_sidor.script): Sidorovich lists tasks on
# his board, the list is the decider's (his machine did not make it itself), and no decider failed the offer.
function Get-SidorProblems([string[]]$PlayerLines, [hashtable]$Deciders) {
    $id = $null
    foreach ($line in $PlayerLines) { if ($line -match '\[sidor-stand\] sidorovich (\d+) at ') { $id = $Matches[1] } }
    $listed = $null
    foreach ($line in $PlayerLines) { $m = [regex]::Match($line, $script:PathSidorLists); if ($m.Success) { $listed = $m } }
    if (-not $listed) { "the player: the board never listed Sidorovich's tasks" }
    elseif ([int]$listed.Groups['n'].Value -lt 1) { "the player: the board lists no task of Sidorovich (path $($listed.Groups['path'].Value))" }
    $asked = $false
    foreach ($line in $PlayerLines) {
        if ($line -match '\[sidor-stand\] asked path=') { $asked = $true }
        elseif ($asked -and $line -match '\[sidor-stand\] player generation for \d+ esc_m_trader') {
            "the player: his machine made Sidorovich's list itself, no list of the decider came: $(Get-PathText $line)"
        }
        if ($id -and $line -match "host refused the offer of #$id`: ") { "the player: $(Get-PathText $line)" }
        if ($line -match '\[sidor-stand\] FAIL\b') { "the player: $(Get-PathText $line)" }
    }
    if (-not ($PlayerLines | Where-Object { $_ -match '\[sidor-stand\] done\s*$' })) { 'the player: the probe did not finish' }
    $made = @{}
    foreach ($who in @($Deciders.Keys | Sort-Object)) {
        foreach ($line in $Deciders[$who]) {
            if ($line -match 'offer generation failed for peer') { "${who}: $(Get-PathText $line)" }
            $m = [regex]::Match($line, $script:PathSidorMade)
            if ($m.Success) { foreach ($task in $m.Groups['tasks'].Value.Split(',')) { $made[$task] = $true } }
        }
    }
    if ($made.Count -eq 0) { 'no decider made an offer of Sidorovich with a task' }
    elseif ($listed -and $listed.Groups['tasks'].Success) {
        foreach ($task in $listed.Groups['tasks'].Value.Split(',')) {
            if (-not $made.ContainsKey($task)) { "the player: task $task on his board is in no list the decider made" }
        }
    }
}

# ---- fixtures of the judges (a scenario's -DryRun) -----------------------------------------------------------------------

# Each path: a passing case, then each symptom with the text its problem must hold. $Decider names the deciding process of the
# mode (its lines go to the judge as the Server's map server or the Co-op host).
function Get-PathCases([string]$Path, [string]$Mode, [string]$Decider) {
    switch ($Path) {
        'bolts' {
            $good = @('[bolts-stand] boltsp ready map=l01_escape, the debug on, 1 bolt(s) here',
                '[bolts-stand] boltsp asked bolt x3: true true nil',
                '[coop-dbg] spawn_item bolt made by a map server, rid 3110, 3 s later: asked 3, had 1, have 4 (+3); new ids 3110-3112',
                '[bolts-stand] boltsp asked bolt x1: true true nil',
                '[coop-dbg] spawn_item bolt made by a map server, rid 3113, 3 s later: asked 1, had 4, have 5 (+1); new ids 3113',
                '[bolts-stand] boltsp done: 5 bolt(s) here')
            @{ Name = 'every asked bolt is there'; Lines = $good }
            @{ Name = 'none came'; Expect = 'bolt x3 is not in the inventory 3 s after the answer: had 1, have 1'; Lines = @($good[0], $good[1],
                '[coop-dbg] ! spawn_item bolt made by a map server, rid 3110, 3 s later: asked 3, had 1, have 1 (+0); new ids none', $good[3], $good[4], $good[5]) }
            @{ Name = 'no answer'; Expect = 'bolt x1: no look 3 s after the answer'; Lines = @($good[0], $good[1], $good[2], $good[3], $good[5]) }
            @{ Name = 'one short'; Expect = 'bolt x1 is not in the inventory 3 s after the answer: had 4, have 4'; Lines = @($good[0], $good[1], $good[2], $good[3],
                '[coop-dbg] spawn_item bolt made by a map server, rid 3113, 3 s later: asked 1, had 4, have 4 (+0); new ids none', $good[5]) }
            @{ Name = 'the probe stopped'; Expect = 'the probe did not finish'; Lines = @($good[0], $good[1], $good[2], $good[3], $good[4]) }
        }
        'throw' {
            $good = @('[throw-stand] live map=l01_escape', '[throw-stand] early press 1 at 2.0 s after live: hand bolt 4011',
                '[throw-stand] early bolt 4120 flew 7.6 m, 2.9 s after live', '[throw-stand] late press 1 at 63.0 s after live: hand bolt 4011',
                '[throw-stand] late bolt 4131 flew 8.1 m, 63.8 s after live', '[throw-stand] done')
            $quiet = @{ $Decider = @('[coop]   objects req: 0 uses, 0 pushes, 2 throws ok / 0 refused / 0 malformed') }
            @{ Name = 'both throws fly'; Lines = $good; Deciders = $quiet }
            @{ Name = 'refused at the join'; Expect = "${Decider}: ! [coop] throw of item 4011 by #1 refused: not in the player's inventory"; Lines = $good
                Deciders = @{ $Decider = @("! [coop] throw of item 4011 by #1 refused: not in the player's inventory") } }
            @{ Name = 'flew late'; Expect = 'left 12.4 s after the join, not within 10 s'; Lines = @($good[0], $good[1],
                '[throw-stand] early bolt 4120 flew 7.6 m, 12.4 s after live', $good[3], $good[4], $good[5]); Deciders = $quiet }
            @{ Name = 'did not fly'; Expect = 'no bolt he threw right after the join flew'; Lines = @($good[0], $good[1],
                '[throw-stand] FAIL early: no thrown bolt flew within 10 s (7 press(es); in hand: bolt 4011)', $good[3], $good[4], $good[5]); Deciders = $quiet }
            @{ Name = 'projectile lost'; Expect = 'thrown projectile 4120 never came online'; Lines = $good
                Deciders = @{ $Decider = @('! [coop] thrown projectile 4120 never came online, removed') } }
            @{ Name = 'no late throw'; Expect = 'no bolt he threw a minute after the join flew'; Lines = @($good[0], $good[1], $good[2], $good[3],
                '[throw-stand] FAIL late: no thrown bolt flew within 10 s (7 press(es); in hand: no bolt)', $good[5]); Deciders = $quiet }
            @{ Name = 'nothing to throw at the join'; Expect = 'the early step threw nothing: no bolt in the inventory within 10 s'
                Absent = 'no bolt he threw right after the join flew'; Lines = @($good[0],
                '[throw-stand] FAIL early: no bolt in the inventory within 10 s, no press made', $good[3], $good[4], $good[5]); Deciders = $quiet }
        }
        'skin' {
            $good = @('[skin-stand] ready map=l01_escape', '[skin-stand] knife wpn_knife here', '[skin-stand] flesh_normal 5021 is dead',
                '[skin-stand] the loot window is open for body 5021', '[skin-stand] loot all pressed',
                '[skin-stand] animation mutant_skin queued for body 5021', '[skin-stand] animation mutant_skin plays for body 5021, 0.9 s after the loot',
                '[skin-stand] done: the skinning animation played')
            @{ Name = 'the animation plays'; Lines = $good }
            @{ Name = 'the adapter names why'; Expect = 'skinning of body 5021: no animation, the window closed at its 10 s deadline'; Lines = @($good[0..4] +
                '[coop-mods] [xchg_fdda] skinning of body 5021: no animation, the window closed at its 10 s deadline: 0 part(s) without a leased id, 2 leased part(s) the decider did not confirm, 0 not in this inventory, 0 with the body gone or renamed, 0 destroyed, 0 not made, 0 cut off'
                ) }
            @{ Name = 'nothing names why'; Expect = 'no skinning animation played, and no line names why'; Lines = $good[0..5] }
            @{ Name = 'no window'; Expect = 'FAIL open: not done in 5 s'; Lines = @($good[0], $good[1], $good[2], '[skin-stand] FAIL open: not done in 5 s') }
        }
        'hits' {
            $line = '[hits-stand] firing line shooter -82.600 -21.700 -225.400, target -68.600 -21.500 -231.000'
            $dead = '[hits-stand] dead after 7 hit(s) by the shooter, 0 by others, at 15.1 m, difficulty 1, target'
            $samples = @(1..5 | ForEach-Object { "[hits-stand] hit 1 by the shooter: 0.210000 off, bone 12, health 0.790000, dist 15.125 m, ammo ammo_5.45x39_fmj, sample target $_" })
            $singleDeaths = @(1..5 | ForEach-Object { "$dead $_" })
            $modeDeaths = @($singleDeaths | ForEach-Object { $_.Replace('after 7 ', 'after 5 ') })
            $single = @($line) + $samples + $singleDeaths
            $modeLines = @($line) + $samples + $modeDeaths
            $grok = '[hits-stand] ballistics grok_bo'
            $withBarrel = @($grok, $line) + @($samples | ForEach-Object { "$_, barrel 0.724000" })
            $singleGrok = $withBarrel + $singleDeaths
            @{ Name = 'same bone damage'; Single = $single; Mode = $modeLines }
            @{ Name = 'different bone damage'; Expect = 'bone 12 damage differs'; Single = $single
                Mode = @($modeLines | ForEach-Object { $_.Replace('0.210000 off', '0.211000 off') }) }
            @{ Name = 'missing bone sample'; Expect = "incomplete hit coverage, bone 12: 5 in single player, 4 in $Mode"; Single = $single
                Mode = $modeLines[0..4] + $modeDeaths }
            @{ Name = 'someone else shot'; Expect = "$($Mode): 2 hit(s) on the dog by others"; Single = $single
                Mode = $modeLines[0..9] + $modeDeaths[-1].Replace('0 by others', '2 by others') }
            @{ Name = 'other difficulty'; Expect = "the difficulty differs: 1 in single player, 3 in $Mode"; Single = $single
                Mode = @($modeLines | ForEach-Object { $_.Replace('difficulty 1', 'difficulty 3') }) }
            @{ Name = 'no death in the mode'; Expect = "$($Mode): the dog did not die where hits apply"; Single = $single
                Mode = $modeLines[0..5] + '[hits-stand] FAIL fire: the dog is alive after 40 shots' }
            @{ Name = 'too close'; Expect = 'the dog stood 4.2 m from the shooter'; Single = $single
                Mode = @($modeLines | ForEach-Object { $_.Replace('at 15.1 m', 'at 4.2 m') }) }
            @{ Name = 'no death for one sampled target'; Expect = 'target 5 has no completed trial'; Single = $single
                Mode = $modeLines[0..9] }
            $offRange = @($single | ForEach-Object { $_.Replace('dist 15.125 m', 'dist 1.125 m') })
            @{ Name = 'both impacts out of range'; Expect = 'impact at 1.125 m is outside 13-17 m'; Single = $offRange; Mode = $offRange }
            @{ Name = 'missing barrel'; Expect = 'target 5 has no effective barrel reading'; Single = $singleGrok
                Mode = $withBarrel[0..5] + $samples[-1] + $modeDeaths }
            @{ Name = 'different barrels'; Expect = '0 comparable samples'; Single = $singleGrok
                Mode = @($withBarrel | ForEach-Object { $_.Replace('barrel 0.724000', 'barrel 0.730000') }) + $modeDeaths }
        }
        'sidor' {
            $good = @('[sidor-stand] ready map=l01_escape', '[sidor-stand] sidorovich 912 at 41.3 m', '[sidor-stand] asked path=board npcs=14: true',
                '[sidor-stand] the batch is over after 640 ms', '[sidor-stand] sidorovich lists 2 task(s): esc_m_trader_task_1,esc_m_trader_task_2 (path board)',
                '[sidor-stand] done')
            $tag = if ($Mode -eq 'Server') { 'map' } else { 'host' }
            $made = @{ $Decider = @("[sidor-stand] $tag generation for 30914 esc_m_trader, sim nil: ok, 3 task(s): esc_m_trader_task_1,esc_m_trader_task_2,esc_m_trader_task_9") }
            @{ Name = 'the board lists the decider''s tasks'; Lines = $good; Deciders = $made }
            @{ Name = 'the offer failed'; Expect = 'offer generation failed for peer 1, NPC 30914, sequence 3'; Lines = $good
                Deciders = @{ $Decider = @($made[$Decider][0], '[coop-quests][offer] offer generation failed for peer 1, NPC 30914, sequence 3') } }
            @{ Name = 'an empty board'; Expect = 'the board lists no task of Sidorovich'; Lines = @($good[0..3] + '[sidor-stand] sidorovich lists 0 task(s) (path board)' + $good[5]); Deciders = $made }
            @{ Name = 'made on his machine'; Expect = "his machine made Sidorovich's list itself"; Lines = @($good[0..3] +
                '[sidor-stand] player generation for 912 esc_m_trader, sim nil: ok, 2 task(s): esc_m_trader_task_1,esc_m_trader_task_2' + $good[4..5]); Deciders = $made }
            @{ Name = 'refused'; Expect = 'host refused the offer of #912: faction'; Lines = @($good[0..3] + '[coop-quests][offer] host refused the offer of #912: faction' + $good[4..5]); Deciders = $made }
            @{ Name = 'no offer anywhere'; Expect = 'no decider made an offer of Sidorovich with a task'; Lines = $good; Deciders = @{ $Decider = @() } }
            @{ Name = 'a task nobody offered'; Expect = 'task esc_m_trader_task_2 on his board is in no list the decider made'; Lines = $good
                Deciders = @{ $Decider = @("[sidor-stand] $tag generation for 30914 esc_m_trader, sim nil: ok, 1 task(s): esc_m_trader_task_1") } }
        }
        default { throw "no fixtures of path '$Path'" }
    }
}

function Invoke-PathJudge([string]$Path, [hashtable]$Case, [string]$Mode) {
    switch ($Path) {
        'bolts' { Get-BoltsProblems $Case.Lines 'the player' 'boltsp' }
        'throw' { Get-ThrowProblems $Case.Lines $Case.Deciders }
        'skin' { Get-SkinProblems $Case.Lines }
        'hits' { Get-HitsProblems $Case.Single $Case.Mode $Mode }
        'sidor' { Get-SidorProblems $Case.Lines $Case.Deciders }
    }
}

# -DryRun of a scenario: the judge of its path on the fixtures; the passing case gives no problem, every other case a problem
# that holds its text, and none that holds its Absent text (a symptom the case is not). Throws on the first case that does not.
function Test-PathJudge([string]$Name, [string]$Path, [ValidateSet('Co-op', 'Server')][string]$Mode) {
    $decider = if ($Mode -eq 'Server') { 'map server 1' } else { 'the host' }
    $passed = 0
    foreach ($case in @(Get-PathCases $Path $Mode $decider)) {
        $problems = @(Invoke-PathJudge $Path $case $Mode)
        if (-not $case.Expect) {
            if ($problems.Count) { throw "$Name dry run: FAIL ($($case.Name): $($problems[0]))" }
        } elseif (-not ($problems | Where-Object { $_.Contains($case.Expect) })) {
            throw "$Name dry run: FAIL ($($case.Name): no problem names '$($case.Expect)'; got: $($problems -join ' | '))"
        }
        if ($case.Absent -and ($problems | Where-Object { $_.Contains($case.Absent) })) {
            throw "$Name dry run: FAIL ($($case.Name): a problem names '$($case.Absent)', which the case is not; got: $($problems -join ' | '))"
        }
        $passed++
    }
    Write-Host "$Name dry run: $passed passed, 0 failed"
}

function Wait-BoardAfterBolts($Run, $Log, $Processes) {
    try {
        $null = Wait-PathLine $Log '\[sidor-stand\] done\s*$' 180 $Processes '\[sidor-stand\] FAIL\b'
    } catch {
        $Run.BoardFailure = Hide-Hex "$_"
    }
}

function Write-SharedPaths($Run, $Mode, $BoltProblems) {
    $board = @()
    if ($Run.Failure) { $board += $Run.Failure }
    if ($Run.BoardFailure) { $board += $Run.BoardFailure }
    if ($Mode -eq 'server') {
        $logs = Get-PathServerLogs $Run
        $playerLog = $Run.PlayerLog
        $deciders = Get-PathMapLines $Run
        if (-not $deciders.Count) { $board += 'no map logs' }
        $deciders['the world server'] = @(Read-StandLogLines $Run.WorldLog)
        if (-not $deciders['the world server'].Count) { $board += 'no world log' }
    } else {
        $logs = @(@($Run.HostLog, 'host'), @($Run.ClientLog, 'client'))
        $playerLog = $Run.ClientLog
        $deciders = @{ 'the host' = @(Read-StandLogLines $Run.HostLog) }
    }
    Show-PathLogs $logs '\[sidor-stand\]|\[coop-quests\]\[offer\]|offer generation|is not offered here'
    $lines = @(Read-StandLogLines $playerLog)
    $done = $false
    $ordered = $false
    foreach ($line in $lines) {
        if ($line -match '\[bolts-stand\] boltsp done:') { $done = $true }
        if ($line -match '\[sidor-stand\] ready map=') { $ordered = $done; break }
    }
    if (-not $ordered) { $board += 'no board start after the player finished bolts' }
    $board += @(Get-SidorProblems $lines $deciders)
    # Both judges must finish. The parent checks each verdict and applies guard errors to both.
    Write-PathVerdict "bolts_$Mode" $BoltProblems -Shared
    Write-PathVerdict "sidor_board_$Mode" $board -Shared
}

function Write-PathVerdict([string]$Name, [string[]]$Problems, [switch]$Shared) {
    $prefix = if ($Shared) { "$Name problem:" } else { "!" }
    $list = @($Problems | Where-Object { $_ })
    foreach ($p in $list) { Write-Host "$prefix $p" }
    if ($list.Count -gt 0) {
        $line = '{0}: FAIL ({1} problem(s))' -f $Name, $list.Count
        Write-Host $line
        if ($Shared) { return }
        throw $line
    }
    Write-Host "${Name}: PASS"
}

# ---- sessions --------------------------------------------------------------------------------------------------------------

function Assert-PathStand([string]$Stand) {
    if (-not $Stand) { throw 'pass -Stand: the stand to run on (tools\stand_hostplay.ps1 / stand_srv.ps1 pass theirs)' }
    $root = (Get-StandFullPath $Stand).TrimEnd('\')
    Assert-NoJunction -Dir $root
    if (Get-Process -Name 'AnomalyCoop*', 'RayLinkServer*' -ErrorAction SilentlyContinue) { throw 'a game is running' }
    return $root
}

# The staging file of a Server session (coop_world_stage.h): a stalker world and its creator $Spec.Nick at rookie_village, no
# window. The world server gives the creator exactly the loadout of the file and his own character spawns no supplies, so with
# no $Spec.Loadout he gets the stalker's free kit and money from the stand's new_game_loadouts.ltx, the kit the Co-op client
# and a new single-player game start with (it holds his bolt); a $Spec.Loadout is that list and 3000 RU.
function Get-PathStageText([hashtable]$Spec, [string]$Stand) {
    $loadout, $money = $Spec.Loadout, 3000
    if (-not $loadout) {
        $kit = Get-StandStartKit (Join-Path $Stand 'gamedata\configs\items\settings\new_game_loadouts.ltx') 'stalker'
        if (-not $kit.Loadout) { throw "no free kit for faction 'stalker'" }
        # the world server refuses a staging file whose loadout has more entries than its limit (kMaxLoadout)
        $entries = @($kit.Loadout.Split(',')).Count
        if ($entries -gt 64) { throw "the stalker's free kit has $entries entries, a staging file takes 64" }
        $loadout = $kit.Loadout
        if ($kit.Money) { $money = $kit.Money }
    }
    return (@('[world]', 'faction = stalker', "title = $($Spec.Name)", 'difficulty = 1', '[creator]', "name = $($Spec.Nick)",
        'map = rookie_village', "loadout = $loadout", "money = $money", '') -join "`n")
}

# A Server session: Spec = Name, Stand, Tag, Port, ProbeScript, Nick, Probe (his -coop_probe), Loadout (optional: his kit from the
# staging file, see Get-PathStageText), UpTimeoutS, JoinTimeoutS, StepsTimeoutS, Steps ({ param($Run, $StepsTimeoutS) }). Steps
# run once he is live and the world names him its creator. A failure in them becomes $run.Failure ("! ..." in the output); the
# logs stay where the processes wrote them ($run.WorldLog, PlayerLog, MapLogs) for the judge and are kept in temp\stand.
function Invoke-PathServerScenario([hashtable]$Spec) {
    $stand = Assert-PathStand $Spec.Stand
    $exe = Join-Path $stand 'bin\AnomalyCoopDX11AVX.exe'
    if (Get-NetUDPEndpoint -LocalPort $Spec.Port -ErrorAction SilentlyContinue) { throw "UDP port $($Spec.Port) is taken" }
    foreach ($prepared in @('fsgame_t.ltx', 'fsgame_server.ltx')) {
        if (-not (Test-Path -LiteralPath (Join-Path $stand $prepared) -PathType Leaf)) { throw "no $prepared`: run tools\stand\auto_world.ps1 -PrepareOnly" }
    }
    $logName = "logs\xray_$($env:USERNAME).log"
    $run = @{
        WorldLog = Join-Path $stand "appdata_server\$logName"
        PlayerLog = Join-Path $stand "appdata_t\$logName"
        MapLogs = @(1..7 | ForEach-Object { Join-Path $stand "appdata_ms$_\$logName" })
        World = $null; Player = $null; Failure = ''
    }
    $scripts = Join-Path $stand 'gamedata\scripts'
    $probe = Join-Path $scripts $Spec.ProbeScript
    $stageId = [Guid]::NewGuid().ToString('N')
    if ($Spec.ExtraProbe -and $env:RAYLINK_SHARED_ID -match '^[a-f0-9]{32}$') { $stageId = $env:RAYLINK_SHARED_ID }
    $stageName = "zz_$($Spec.Name)_stage_$stageId.ltx"
    $stage = Join-Path $stand "appdata_server\$stageName"
    $token = [Guid]::NewGuid().ToString('N')
    foreach ($path in @($stage, "$stage.used")) { if (Test-Path -LiteralPath $path) { throw "scenario file already exists: $path" } }
    foreach ($log in @($run.WorldLog, $run.PlayerLog) + $run.MapLogs) { Remove-StandFile -Path $log }
    New-Item -ItemType Directory -Force -Path $script:StandDir | Out-Null
    $started = $false
    try {
        Install-StandProbes $Spec $scripts
        $stageText = Get-PathStageText $Spec $stand
        if ($Spec.Shared) { Set-SharedInput $Spec.Shared $stage ([Text.Encoding]::ASCII.GetBytes($stageText)) }
        else { Write-StandText -Path $stage -Text $stageText -Encoding ([Text.Encoding]::ASCII) }
        $worldArgs = "-fsltx fsgame_server.ltx -coop_dedicated $($Spec.Port) -coop_new -coop_stage $stageName -coop_operator $token -silent_error_mode -dbg"
        $run.World = Start-StandServer -Stand $stand -Exe $exe -Arguments $worldArgs -Dedicated
        $started = $true
        Write-Host "world server pid $($run.World.Id)"
        if (-not (Wait-StandLogLine $run.WorldLog '\[coop\] dedicated: the session is up on port' ([datetime]::UtcNow.AddSeconds($Spec.UpTimeoutS)) -PollMs 2000 -Processes $run.World)) {
            throw 'the world server did not come up'
        }
        $playerArgs = "-fsltx fsgame_t.ltx -coop_nick $($Spec.Nick) -coop_autochoose stalker -coop_connect 127.0.0.1:$($Spec.Port) -coop_operator $token -coop_probe $($Spec.Probe) -silent_error_mode"
        $run.Player = Start-Process -FilePath $exe -WorkingDirectory $stand -PassThru -ArgumentList $playerArgs
        $null = $run.Player.Handle
        Write-Host "player pid $($run.Player.Id)"
        if (-not (Wait-StandLogLine $run.PlayerLog '\[coop\] phase loading-world -> live' ([datetime]::UtcNow.AddSeconds($Spec.JoinTimeoutS)) -PollMs 2000 -Processes $run.Player)) {
            if ($run.Player.HasExited) { Write-Host ("the player's process ended by itself: exit code {0} (0x{0:X8})" -f $run.Player.ExitCode) }
            throw 'the player did not get into the world'
        }
        Write-Host ("the player is in the world ({0:HH:mm:ss})" -f (Get-Date))
        $creator = "\[coop\] '$([regex]::Escape($Spec.Nick))' is the operator and the world's creator: his character from the staging file"
        if (-not (Wait-StandLogLine $run.WorldLog $creator ([datetime]::UtcNow.AddSeconds(30)) -PollMs 1000 -Processes $run.World)) {
            throw 'the world did not make the player its creator: he did not start from the staging file'
        }
        $null = & $Spec.Steps $run $Spec.StepsTimeoutS
    } catch {
        $run.Failure = Hide-Hex "$_"
        Write-Host "! $($run.Failure)"
    } finally {
        $stuck = @(Stop-StandClients @($run.Player) -WaitMs 15000)
        if ($stuck) { Write-Host "! stand process $($stuck -join ', ') did not stop in 15 s" }
        if ($run.World -and -not $run.World.HasExited) {
            $shutdown = Stop-StandServer -Process $run.World -DumpName "$($Spec.Tag)_$($Spec.Name)_hung" -Log $run.WorldLog
            if ($shutdown.Outcome -eq 'TimedOut') { Write-Host '! the world server did not quit in 150 s: stopped by force' }
            elseif ($shutdown.InputError) { Write-Host "! the world server did not quit: $($shutdown.InputError)" }
        }
        Start-Sleep -Seconds 2
        Get-Process -Name 'AnomalyCoop*' -ErrorAction SilentlyContinue | Where-Object { $_.Path -and -not (Test-StandForeignPath $_.Path $stand) } |
            ForEach-Object { Write-Host "! left running: $($_.Id), stopped"; Stop-Process -Id $_.Id -Force }
        if ($started) {
            $kept = @(@($run.WorldLog, 'world'), @($run.PlayerLog, 'player'))
            for ($i = 0; $i -lt $run.MapLogs.Count; $i++) { $kept += , @($run.MapLogs[$i], "ms$($i + 1)") }
            foreach ($pair in $kept) {
                if (Test-Path -LiteralPath $pair[0] -PathType Leaf) {
                    Copy-StandFile -From $pair[0] -To (Join-Path $script:StandDir "$($Spec.Tag)_$($Spec.Name)_$($pair[1]).log")
                }
            }
        }
        if (-not $Spec.Shared) {
            foreach ($path in @($probe, $stage, "$stage.used")) { Remove-StandFile -Path $path }
        }
    }
    return $run
}

# The map servers' logs of a Server run that exist, as label -> lines (the deciders of the player's map).
function Get-PathMapLines([hashtable]$Run) {
    $out = @{}
    for ($i = 0; $i -lt $Run.MapLogs.Count; $i++) {
        if (Test-Path -LiteralPath $Run.MapLogs[$i] -PathType Leaf) { $out["map server $($i + 1)"] = @(Read-StandLogLines $Run.MapLogs[$i]) }
    }
    return $out
}

# A single-player game of the stand's exe with no -coop_ key: Spec = Name, Stand, Tag, ProbeScript, ProbeKey (the probe's own
# key, such as '-zz_hits sp'), Map, Faction, StepsTimeoutS, Steps ({ param($Run, $StepsTimeoutS) }). A new game of the faction's
# free kit at Map, its options restored after; the log stays at $run.Log and is kept in temp\stand.
function Invoke-PathSinglePlayer([hashtable]$Spec) {
    $stand = Assert-PathStand $Spec.Stand
    $exe = Join-Path $stand 'bin\AnomalyCoopDX11AVX.exe'
    if (-not (Test-Path -LiteralPath (Join-Path $stand 'appdata_t') -PathType Container)) { throw 'no appdata_t: run tools\stand\auto_world.ps1 -PrepareOnly' }
    $spProfile = New-StandTestProfile $stand 'fsgame.ltx' 'appdata_t' 'fsgame_s.ltx' 'appdata_s' -ExcludeFiles @('coop_player.key', 'axr_options.ltx') -ExcludeDirs @('savedgames', 'logs', 'raylink', 'screenshots') -EditUser {
        param([string[]]$SeedLines)
        # an unattended game keeps running and passes the load screen without a keypress
        @($SeedLines | Where-Object { $_ -notmatch '^\s*(g_always_active|keypress_on_start)\s' }) + 'g_always_active on' + 'keypress_on_start off'
    }
    $run = @{ Log = $spProfile.LogPath; Game = $null; Failure = '' }
    $scripts = Join-Path $stand 'gamedata\scripts'
    $probe = Join-Path $scripts $Spec.ProbeScript
    $options = Join-Path $stand 'gamedata\configs\axr_options.ltx'
    $optionsBackup = Join-Path $script:StandDir "$($Spec.Name)_sp_options_$PID.ltx"
    if (Test-Path -LiteralPath $optionsBackup) { throw "scenario file already exists: $optionsBackup" }
    Remove-StandFile -Path $run.Log
    Get-ChildItem -LiteralPath $scripts -Filter 'coop_zz_*.script' | ForEach-Object { Remove-StandFile -Path $_.FullName }
    New-Item -ItemType Directory -Force -Path $script:StandDir | Out-Null
    $backedUp = $false
    try {
        $kit = Get-StandStartKit (Join-Path $stand 'gamedata\configs\items\settings\new_game_loadouts.ltx') $Spec.Faction
        if (-not $kit.Loadout) { throw "no free kit for faction '$($Spec.Faction)'" }
        Copy-StandFile -From $options -To $optionsBackup
        $backedUp = $true
        $encoding = [Text.Encoding]::GetEncoding(1251)
        $text = [IO.File]::ReadAllText($optionsBackup, $encoding)
        $kept = [regex]::Replace($text, '(?ms)^\[character_creation\][^\r\n]*(?:\r?\n|\z).*?(?=^\[|\z)', '').TrimEnd()
        $creation = @('[character_creation]', 'new_game_difficulty = 1', 'new_game_economy = 1', 'new_game_economy_treasure = 1',
            'new_game_story_mode = true', 'new_game_character_name = Loner', "new_game_faction = $($Spec.Faction)",
            "new_game_loadout = $($kit.Loadout)", "new_game_map = $($Spec.Map)")
        if ($kit.Money) { $creation += "new_game_money = $($kit.Money)" }
        Write-StandLines -Path $options -Lines (@($kept, '') + $creation) -Encoding $encoding
        Copy-StandFile -From (Join-Path $script:ScenarioDir $Spec.ProbeScript) -To $probe
        $run.Game = Start-Process -FilePath $exe -WorkingDirectory $stand -PassThru -ArgumentList "-fsltx fsgame_s.ltx $($Spec.ProbeKey) -silent_error_mode -start server(all/single/alife/new) client(localhost)"
        $null = $run.Game.Handle
        Write-Host "single-player game pid $($run.Game.Id)"
        $null = & $Spec.Steps $run $Spec.StepsTimeoutS
    } catch {
        $run.Failure = Hide-Hex "$_"
        Write-Host "! single player: $($run.Failure)"
    } finally {
        $stuck = @(Stop-StandClients @($run.Game) -WaitMs 15000)
        if ($stuck) { Write-Host "! stand process $($stuck -join ', ') did not stop in 15 s" }
        if (Test-Path -LiteralPath $run.Log -PathType Leaf) { Copy-StandFile -From $run.Log -To (Join-Path $script:StandDir "$($Spec.Tag)_$($Spec.Name)_sp.log") }
        Remove-StandFile -Path $probe
        if ($backedUp) {
            Copy-StandFile -From $optionsBackup -To $options
            Remove-StandFile -Path $optionsBackup
        }
    }
    return $run
}

# What a run shows of each log (label -> path): the lines of $Pattern, then the errors (the stand's error lines are among them,
# and the runner fails the scenario on any of those it prints).
function Show-PathLogs([object[]]$Logs, [string]$Pattern) {
    foreach ($pair in $Logs) {
        if (-not (Test-Path -LiteralPath $pair[0] -PathType Leaf)) { continue }
        Write-Host "--- $($pair[1]): the path ---"
        Show-StandLogLines $pair[0] $Pattern 60 -MaxChars 420
        Write-Host "--- $($pair[1]): errors ---"
        Show-StandLogLines $pair[0] 'SCRIPT ERROR|attempt to |! \[SCRIPT|xr_conditions fail|xr_effects fail' 30
    }
}

# The logs of a Server run as (path, label) pairs: the world server, the player, every map server that wrote one.
function Get-PathServerLogs([hashtable]$Run) {
    $pairs = @(, @($Run.WorldLog, 'world server')) + @(, @($Run.PlayerLog, 'player'))
    for ($i = 0; $i -lt $Run.MapLogs.Count; $i++) { $pairs += , @($Run.MapLogs[$i], "map server $($i + 1)") }
    return , $pairs
}

# A probe line in a log within the time, else a step failure that names it. A line of the probe's own FAIL ($Fail) ends the
# wait at once with that line; a process of $Processes that ends ends it too.
function Wait-PathLine([string[]]$Paths, [string]$Pattern, [int]$Seconds, [Diagnostics.Process[]]$Processes, [string]$Fail = '') {
    $either = if ($Fail) { "$Pattern|$Fail" } else { $Pattern }
    $hit = Wait-StandLogLine $Paths $either ([datetime]::UtcNow.AddSeconds($Seconds)) -PollMs 2000 -Processes $Processes
    if (-not $hit) { throw "no line '$Pattern' in $Seconds s" }
    if ($Fail -and $hit.Line -match $Fail) { throw (Hide-Hex $hit.Line.Trim()) }
    return $hit
}
