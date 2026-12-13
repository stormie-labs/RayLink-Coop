# Shared part of tools\stand_hostplay.ps1 and tools\stand_srv.ps1 (dot-sourced): deploy HEAD's gamedata to the stand
# (tools\stand\stand_head.py: refused while either working tree has a product change or a scenario differs from HEAD;
# leftovers of our layers HEAD does not have leave the stand; the mode cvars of tools\stand\stand_profile.ltx go into
# the stand's profiles), run the scenarios of tools\stand (tracked) through tools\stand\run_guarded.ps1 (the profiles'
# mode cvars are written again before each one), judge each scenario's output (the outputs go to temp\stand, the run
# history), check that the stand still holds HEAD's gamedata, no leftover, and that nothing moved, and write the gate
# mark temp\gates\<mode>.ok on success.
# A mark: mode, mod_head, engine_head (the HEAD ids of both repositories), exe and exe_sha256 (the stand's exe), time,
# scenarios, dirty (product files changed or untracked, not committed, when the stand ran), scenarios_sha256 (the
# scenario files that ran), gamedata_sha256 (the gamedata deployed), exe_source (the engine HEAD the exe is engine-ci's
# build of, or none), stand_fingerprint (manifest, coop scripts and dual-renderer binaries), stand_extra (leftovers: 0),
# stand_foreign (coop scripts a GAMMA mod ships) and profile_sha256 (the profile template). tools\check_gates.py reads it
# and counts a mark only with dirty=0, every scenario of the runner (check_gates.SCENARIOS), exe_source = engine HEAD,
# the stand's own exe path and fingerprint, and the digests equal to HEAD's.
# PowerShell 5.1, ASCII only.

$script:Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$script:StandDir = Join-Path $script:Root 'temp\stand'
$script:ScenarioDir = Join-Path $script:Root 'tools\stand'
$script:HeadTool = Join-Path $script:ScenarioDir 'stand_head.py'
$script:AnomalyStandTool = Join-Path $script:Root 'tools\anomaly_stand.py'
$script:MarkDir = Join-Path $script:Root 'temp\gates'

$script:ErrorPattern = @(
    'FATAL ERROR'
    '(?-i:LUA error)'
    '(?-i:stack traceback)'
    'crash: (exception 0x|access violation)'
    '! (\[[0-9:.]+\] +)?\[coop'
    '\[coop[^\]]*\](\[[^\]]*\])* +! '
    '\bcoop_(?!route\b|zz_)\w+\.script \(line: \d+\)'
    'SCRIPT RUNTIME ERROR|SCRIPT SYNTAX ERROR|\[SCRIPT ERROR\]'
) -join '|'

# Engine diagnostics use one space on the world server and add a timestamp elsewhere.
$script:StandBang = '^\s*! (?:\[[0-9:.]+\] +)?'
$script:StandLuaHeader = $script:StandBang + '\[LUA\] SCRIPT (?:RUNTIME|SYNTAX) ERROR\s*$'
$script:StandLuaFrame = $script:StandBang + '\[LUA\] +\d+ : '
$script:StandGammaSource = '(?<source>(?:(?:[A-Z]:)?[^:\r\n]*[\\/])?(?:' + (@(
    'a_faction_prices\.script:16: attempt to index global ''faction_stocks'' \(a nil value\)' # G.A.M.M.A. UI
    'mags_patches\.script:4: attempt to index global ''magazine_binder'' \(a nil value\)' # 433- UDP-9 Carbine
    'zz_ui_inventory_better_stats_bars\.script:41: attempt to index global ''better_stats_bars_mcm'' \(a nil value\)' # G.A.M.M.A. Keybinds fixes
    'zzz_mspizza_godis_zoomcalc\.script:113: unexpected symbol near ''/''' # 410- 3DSS for GAMMA
) -join '|') + '))\s*$'
$script:StandGammaDetail = $script:StandBang + '\[LUA\] ' + $script:StandGammaSource
$script:StandGammaReport = $script:StandBang + '\[SCRIPT ERROR\]: ' + $script:StandGammaSource

# The build kind of the stand this process works on (check_gates.STAND_KINDS): gamma, the launcher's G.A.M.M.A. stand (the
# default), or anomaly, a plain Anomaly install made by tools\anomaly_stand.py. The runners take it as -Kind and set
# RAYLINK_STAND_KIND before they load this file, so every scenario process they start inherits it. The known load errors
# of G.A.M.M.A.'s mods are noise on the gamma stand only: on the anomaly stand the same line is an error.
$script:StandKinds = @('gamma', 'anomaly')
$script:StandKind = if ($env:RAYLINK_STAND_KIND) { $env:RAYLINK_STAND_KIND } else { 'gamma' }
if ($script:StandKinds -cnotcontains $script:StandKind) { throw "unknown stand kind '$($script:StandKind)' (RAYLINK_STAND_KIND)" }
if ($script:StandKind -ne 'gamma') {
    $script:StandGammaDetail = '(?!)'
    $script:StandGammaReport = '(?!)'
}
# Each kind keeps its own backup of what stand_head.py replaced: a deploy restores a mod's file from it.
$script:HeadBackup = Join-Path $script:StandDir $(if ($script:StandKind -eq 'gamma') { 'head_backup' } else { "head_backup_$($script:StandKind)" })

# A regex for `$Literal` cut anywhere (any prefix of it, the empty one too), then `$Inner` after the whole of it: a game or
# a map server stopped while writing a line leaves it cut at any character.
function Get-StandCutRegex([string]$Literal, [string]$Inner = '') {
    $r = $Inner
    for ($i = $Literal.Length - 1; $i -ge 0; $i--) { $r = '(?:' + [regex]::Escape([string]$Literal[$i]) + $r + ')?' }
    return $r
}
# The torso fallback's tail after its visual's name (b57i ms_crash_server: the killed map server's last line ended "(20 so f").
$script:StandTorsoTail = Get-StandCutRegex ': the torso motion of its active item is not in the visual (' (
    '(?:\d+' + (Get-StandCutRegex ' so far), the no-item motion plays') + ')?')

$script:StandNoise = @(
    $script:StandGammaDetail # debug Lua detail from the four GAMMA sources above
    $script:StandGammaReport # engine summary from the same four sources
    ($script:StandBang + '\[coop\] .* asks to leave through level exit .* ignored\s*$') # srv/coop_srv_join.cpp: rejects out-of-range requests
    ($script:StandBang + '\[coop\] map servers: this PC has .* free \(under .*\): an empty map server does not linger(?:, it stops at once)?\s*$') # srv/coop_mapserver.cpp: low-memory policy
    ($script:StandBang + '\[coop\] the host''s level is still precaching after \d+ s \(window without focus\?\): joins go on\s*$') # coop_join.cpp: lets joins proceed
    ($script:StandBang + '\[coop\] the host does not answer \(\d+ ms\): the game waits for it, out after \d+ s\s*$') # coop_manager.cpp: warns at the start of a recoverable wait
    ($script:StandBang + '\[coop\] stalker \[[^\]]*\] visual(?: \[[^\]]*(?:\]' + $script:StandTorsoTail + ')?)?\s*$') # stalker_animation_manager_update.cpp play_torso (b51, RL-4BXZ-R24J): a GAMMA weapon's motion the NPC visual lacks; stock crashed here, rate-limited. Also the line cut after "visual" or inside its [visual] by a game stopped while writing it
    ($script:StandBang + '\[coop\] disconnected: the server is shutting down\s*$') # coop_manager.cpp:409 with the reason of srv/coop_dedicated.cpp:461: a client's notice of the world server's orderly quit (a scenario's own Stop-World)
    ($script:StandBang + '\[coop\] script event ''(?:core\.status|economy\.(?:se|imd|pmd)|mods\.(?:sf_motion|sf_wct|sf_shot|pda_marks_q|pd))'' from #\d+ dropped: sender is not in the world yet\s*$') # coop_script.cpp server_on_script_event (P6), rate-limited: what a Live player sent before the SessionReset of his rejoin reached him (coop_join.cpp host_rejoin_peer; b57b save_handover_server, b57g ms_crash_server: 111 ms between his trip request and the reset). Each is resent or carried: the HUD status (coop_core_hud.script, within STATUS_KEEPALIVE_MS); the stealth facts (coop_npc_stealth_facts.script, every 500 ms, bound to the body he left); the PDA marks ask (coop_pda_marks_local.script, every 3 s); his item data and player keys (coop_economy_mdata.script: kept at coop_on_world_leaving, put back and sent again once he is live, tests\lua\test_economy_trip_carry.lua); his mods' personal record (coop_mods_pdata.script: kept at coop_on_world_leaving, and the first report of the new world goes even when it equals the last one sent, tests\lua\test_mods_pdata.lua 3b', b57i allymark_server). Any other event dropped so stays an error
    '^\s*(?:\[[0-9:.]+\] +)?\[coop-game\] ! the record was not read at the world start: switched on late, scripts that cached an option keep the machine''s\s*$' # coop_game_settings.script: save callback loaded the record
) -join '|'

function Test-StandErrorLine([string]$Line) {
    return ($Line -match $script:ErrorPattern -and $Line -notmatch $script:StandNoise)
}

# GAMMA NPE (npe_director Register_npe_callbacks): a one-shot tutorial callback that fired was unregistered and its guard
# cleared; the next on_option_change adds the name again, and axr_main callback_add prints a warning with its callstack and
# goes on (stock GAMMA does the same after an MCM apply). On a client the host's settings change runs on_option_change
# through coop_settings, so our frames are in that stack (b57i weather_server, 2026-11-21). A frame is noise only when the
# lines before it, read back, are frames of one stack up to its opening rule right under that header, with npe_director's
# re-add among them.
$script:StandAxrReAdd = '^\s*!\s*(?:\[[0-9:.]+\] +)?\[axr_main callback_add\] callback \w+ already exists!\s*$'
$script:StandStackLine = '^\s*(?:(?:\.\.\. |[A-Za-z]:[\\/]|\[C\]: )[^\r\n]*\bin (?:function|main chunk)\b.*|(?:\[[0-9:.]+\] *)?|~ (?:\[[0-9:.]+\] +)?STACK TRACEBACK:\s*)$'
$script:StandStackRule = '^~ (?:\[[0-9:.]+\] +)?-{20,}\s*$'
$script:StandNpeReAdd = '\bnpe_director\.script \(line: \d+\) in function ''Register_npe_callbacks''\s*$'
if ($script:StandKind -ne 'gamma') { $script:StandNpeReAdd = '(?!)' } # npe_director is G.A.M.M.A.'s
$script:StandStackContext = 40

function Test-StandNpeReAddFrame([Microsoft.PowerShell.Commands.MatchInfo]$Hit) {
    if ($Hit.Line -notmatch '^\t[^\r\n]*\(line: \d+\) in function') { return $false }
    $pre = @($Hit.Context.PreContext)
    $npe = $false
    for ($i = $pre.Count - 1; $i -ge 0; $i--) {
        $line = $pre[$i]
        if ($line -match $script:StandStackRule) {
            # the opening rule: right under the header; any other rule closed a block before this frame
            return ($npe -and $i -gt 0 -and $pre[$i - 1] -match $script:StandAxrReAdd)
        }
        if ($line -match $script:StandNpeReAdd) { $npe = $true }
        if ($line -notmatch $script:StandStackLine) { return $false }
    }
    return $false
}

# Stock death of a stalker in an animpoint with its animation item in hand: xr_motivator death_callback releases the item
# (death_manager keep_item, IsItem "anim"), then resets the state manager, whose detach (state_mgr_animation
# process_special_action) releases the same item again; _g alife_release prints its callstack and "no server object" and
# goes on (single player and a Coop host do the same). On a map server the death callback runs through our pcall wrappers
# (coop_reputation, coop_client_binders), so our frames are in that stack. A frame is noise only when the lines before it,
# read back, are frames of one callstack up to its opening rule, and that stack's two top frames are that release and that
# detach.
$script:StandStackHeader = '^~ (?:\[[0-9:.]+\] +)?STACK TRACEBACK:\s*$'
$script:StandStackFrame = '^\t(?:[^\r\n]*\(line: \d+\) in function|\[C\]: in function)'
$script:StandAnimRelease = '[\\/]_g\.script \(line: \d+\) in function ''alife_release_id''\s*$'
$script:StandAnimDetach = '\bstate_mgr_animation\.script \(line: \d+\) in function ''process_special_action''\s*$'

function Test-StandAnimReleaseFrame([Microsoft.PowerShell.Commands.MatchInfo]$Hit) {
    if ($Hit.Line -notmatch $script:StandStackFrame) { return $false }
    $pre = @($Hit.Context.PreContext)
    for ($i = $pre.Count - 1; $i -ge 0; $i--) {
        $line = $pre[$i]
        if ($line -match $script:StandStackRule) {
            # the opening rule has the callstack's header right under it; any other rule closed a block before this frame
            if ($i + 1 -ge $pre.Count -or $pre[$i + 1] -notmatch $script:StandStackHeader) { return $false }
            $top = [Collections.Generic.List[string]]::new()
            for ($k = $i + 2; $k -lt $pre.Count -and $top.Count -lt 2; $k++) {
                if ($pre[$k] -match $script:StandStackFrame) { $top.Add($pre[$k]) }
            }
            # the hit itself is a caller below both
            return ($top.Count -eq 2 -and $top[0] -match $script:StandAnimRelease -and $top[1] -match $script:StandAnimDetach)
        }
        if ($line -notmatch $script:StandStackLine) { return $false }
    }
    return $false
}

$script:StandLuaContext = 8 # the debug header has up to seven [LUA] lines before its [SCRIPT ERROR] report (axr_main on_game_start: 3 frames, the detail, 3 frames)
# A report the end of the file cut anywhere after its tag; the text so far is in `text`.
$script:StandLuaReportCut = $script:StandBang + '\[SCRIPT ERROR\](?::(?: (?<text>.*))?)?$'

# -Live: the file's last line is a [SCRIPT ERROR] report the game is still writing: its text so far begins the message of a
# known GAMMA load error whose detail is the line above its frames. The log reaches the file in 4 KB pieces between the log
# thread's flushes (engine xrCore\log.cpp), so a read can end anywhere in a line.
function Test-StandGammaReportCut([Microsoft.PowerShell.Commands.MatchInfo]$Hit) {
    if ($Hit.Line -notmatch $script:StandLuaReportCut) { return $false }
    $text = [string]$Matches.text
    $pre = @($Hit.Context.PreContext)
    for ($i = $pre.Count - 1; $i -ge 0; $i--) {
        if ($pre[$i] -match $script:StandLuaFrame) { continue }
        return ($pre[$i] -match $script:StandGammaDetail -and $Matches.source.StartsWith($text, [StringComparison]::Ordinal))
    }
    return $false
}

# -Live: the log is read while the game writes it (a scenario polling its logs). A header block the end of the file cuts
# before a decision (a line cut short, a report not written yet) is left for the next read, and so is a cut report of a
# known GAMMA load error. The final read (no -Live) flags both.
function Test-StandLogNoise([Microsoft.PowerShell.Commands.MatchInfo]$Hit, [switch]$Live) {
    if ($Hit.Line -match $script:StandNoise) { return $true }
    if (Test-StandNpeReAddFrame $Hit) { return $true }
    if (Test-StandAnimReleaseFrame $Hit) { return $true }
    $post = @($Hit.Context.PostContext)
    if ($Live -and $post.Count -eq 0 -and (Test-StandGammaReportCut $Hit)) { return $true }
    if ($Hit.Line -notmatch $script:StandLuaHeader) { return $false }
    # CScriptStorage prints the error detail, then repeats it in the [SCRIPT ERROR] report.
    # Suppress the bare header only when both lines identify the same known load error.
    # The context reads one line past the longest block: fewer means the file ended inside this block, its report too.
    $cut = $Live -and $post.Count -le $script:StandLuaContext
    $detail = $null
    for ($i = 0; $i -lt $post.Count; $i++) {
        $line = $post[$i]
        if ($line -match $script:StandLuaFrame) { continue }
        if (-not $detail -and $line -match $script:StandGammaDetail) {
            $detail = $Matches.source
            continue
        }
        if ($detail -and $line -match $script:StandGammaReport -and $Matches.source -eq $detail) { return $true }
        return ($cut -and $i -eq $post.Count - 1) # only the file's last line, which may be cut short, waits
    }
    return $cut
}

function Select-StandLogLine([string]$Path, [string]$Pattern = '', [int]$Last = 0, [switch]$Live) {
    $patterns = @($script:ErrorPattern)
    if ($Pattern) { $patterns += $Pattern }
    $select = {
        Select-String -LiteralPath $Path -Pattern $patterns -Context $script:StandStackContext, ($script:StandLuaContext + 1) |
            Where-Object { -not (Test-StandLogNoise $_ -Live:$Live) }
    }
    if ($Last -le 0) { & $select; return }
    $hits = @(& $select)
    if ($hits.Count -le $Last) { $hits; return }
    # Keep the normal excerpt size without dropping an earlier error.
    $first = $hits[$hits.Count - $Last].LineNumber
    $hits | Where-Object { $_.LineNumber -ge $first -or (Test-StandErrorLine $_.Line) }
}

function Show-StandLogLines([string]$Path, [string]$Pattern, [int]$Last, [int]$ContextAfter = 0, [int]$MaxChars = 0) {
    if (-not (Test-Path -LiteralPath $Path)) { Write-Host "  no log $Path"; return }
    $hits = if ($MaxChars -gt 0 -or $ContextAfter -gt 0) {
        Select-String -LiteralPath $Path -Pattern $Pattern -Context 0, $ContextAfter | Select-Object -Last $Last
    } else { Select-StandLogLine $Path $Pattern -Last $Last }
    foreach ($hit in $hits) {
        foreach ($line in @($hit.Line) + @($hit.Context.PostContext | Where-Object { $ContextAfter -gt 0 })) {
            $safe = Hide-Hex $line
            if ($MaxChars -gt 0 -and $safe.Length -gt $MaxChars) { $safe = $safe.Substring(0, $MaxChars) }
            Write-Host "  $safe"
        }
    }
}

function Hide-Hex([string]$text) { return ($text -replace '[0-9a-fA-F]{32,}', '<hidden>') }

function Read-StandLogLines([string]$Path, [Text.Encoding]$Encoding = [Text.Encoding]::UTF8) {
    if (-not $Path -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) { return }
    try {
        $file = [IO.File]::Open($Path, 'Open', 'Read', [IO.FileShare]'ReadWrite, Delete')
    } catch {
        if ($_.Exception.InnerException -is [IO.FileNotFoundException] -or
            $_.Exception.InnerException -is [IO.DirectoryNotFoundException]) { return }
        throw
    }
    $reader = [IO.StreamReader]::new($file, $Encoding, $true)
    try { $content = $reader.ReadToEnd() } finally { $reader.Dispose() }
    $end = $content.LastIndexOf([char]10)
    if ($end -ge 0) {
        # The writer can split a record across flushes. Only a newline commits it as evidence.
        if ($end -gt 0 -and $content[$end - 1] -eq [char]13) { $end-- }
        $content.Substring(0, $end) -split '\r?\n'
    }
}

function Find-StandLogLine([string[]]$Paths, [string]$Pattern, [int]$After = 0, [switch]$Last) {
    $expression = [regex]::new($Pattern, [Text.RegularExpressions.RegexOptions]::IgnoreCase)
    foreach ($path in $Paths) {
        $lines = @(Read-StandLogLines $path)
        for ($offset = $After; $offset -lt $lines.Count; $offset++) {
            $index = if ($Last) { $lines.Count - 1 - ($offset - $After) } else { $offset }
            $match = $expression.Match($lines[$index])
            if (-not $match.Success) { continue }
            $hit = [Microsoft.PowerShell.Commands.MatchInfo]::new()
            $hit.Path = $path
            $hit.Line = $lines[$index]
            $hit.LineNumber = $index + 1
            $hit.Pattern = $Pattern
            $hit.IgnoreCase = $true
            $hit.Matches = @($match)
            return $hit
        }
    }
}

function Wait-StandLogLine([string[]]$Paths, [string]$Pattern, [datetime]$Deadline, [int]$After = 0,
    [int]$PollMs = 500, [Diagnostics.Process[]]$Processes = @(), [scriptblock]$Check,
    [switch]$Last, [switch]$CheckOnce) {
    $until = $Deadline.ToUniversalTime()
    while ($CheckOnce -or [datetime]::UtcNow -lt $until) {
        $CheckOnce = $false
        if ($Check) { $null = & $Check }
        $hit = Find-StandLogLine $Paths $Pattern $After -Last:$Last
        if ($hit) { return $hit }
        foreach ($process in $Processes) { if ($process -and $process.HasExited) { return } }
        $remaining = ($until - [datetime]::UtcNow).TotalMilliseconds
        if ($remaining -gt 0) { Start-Sleep -Milliseconds ([int][Math]::Min($PollMs, [Math]::Ceiling($remaining))) }
    }
}

# A path outside the stand folder (or none).
function Test-StandForeignPath([string]$Path, [string]$Stand) {
    $root = [IO.Path]::GetFullPath($Stand).TrimEnd('\', '/') + '\'
    return (-not $Path -or -not [IO.Path]::GetFullPath($Path).StartsWith($root, [StringComparison]::OrdinalIgnoreCase))
}

# The games of $Games that run outside the stand: the owner's game stops a stand run at once (tools\stand\run_guarded.ps1).
# A stand game that is closing has no readable path for a moment (the b57 Server stand, 2026-11-21: four scenarios stopped
# with no foreign game on the machine). A game without a path counts only while it still runs and the system names no
# path under the stand for it; what cannot be decided counts (the owner's game first). -PathOf / -IsAlive: for tests.
function Get-StandForeignGame {
    param([object[]]$Games, [Parameter(Mandatory = $true)][string]$Stand,
        [scriptblock]$PathOf = { param($id) (Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue).ExecutablePath },
        [scriptblock]$IsAlive = { param($id) [bool](Get-Process -Id $id -ErrorAction SilentlyContinue) })
    foreach ($g in @($Games)) {
        if (-not $g) { continue }
        $path = $g.Path
        if (-not $path) {
            $gone = $false
            try { $gone = [bool]$g.HasExited } catch { $gone = $false } # no access: maybe the owner's game, decide below
            if ($gone) { continue }
            $path = & $PathOf $g.Id
            if (-not $path -and -not (& $IsAlive $g.Id)) { continue }
        }
        if (Test-StandForeignPath $path $Stand) { $g }
    }
}

function Start-StandServer([string]$Stand, [string]$Exe, [string]$Arguments, [switch]$Dedicated, [switch]$CaptureStdout) {
    $root = Get-StandFullPath $Stand
    $file = Get-StandFullPath $Exe
    if (Test-StandForeignPath $file $root) { throw "executable is outside the stand: $file" }
    Assert-NoJunction -Dir ([IO.Path]::GetDirectoryName($file))
    $item = Get-Item -LiteralPath $file
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "expected a stand executable file: $file"
    }
    if (-not $Dedicated) {
        if ($CaptureStdout) { throw 'stdout capture requires a dedicated console' }
        $child = Start-Process -FilePath $file -WorkingDirectory $root -PassThru -ArgumentList $Arguments
    } else {
        $info = [Diagnostics.ProcessStartInfo]::new()
        $info.FileName = $file
        $info.WorkingDirectory = $root
        $info.Arguments = $Arguments
        $info.UseShellExecute = $false
        $info.CreateNoWindow = $true
        $info.RedirectStandardInput = $true
        if ($CaptureStdout) {
            $info.RedirectStandardOutput = $true
            $info.StandardOutputEncoding = [Text.UTF8Encoding]::new($false)
        }
        $child = [Diagnostics.Process]::Start($info)
    }
    $null = $child.Handle
    return $child
}

function Wait-StandHostPort([Diagnostics.Process]$Process, [int]$Port, [datetime]$Deadline,
    [int]$PollMs = 2000, [switch]$RequireOwner, [scriptblock]$Check) {
    if ($RequireOwner) {
        $testPort = { Get-NetUDPEndpoint -LocalPort $Port -OwningProcess $Process.Id -ErrorAction SilentlyContinue }
    } else {
        $testPort = { Get-NetUDPEndpoint -LocalPort $Port -ErrorAction SilentlyContinue }
    }
    $until = $Deadline.ToUniversalTime()
    while ($RequireOwner -or ([datetime]::UtcNow -lt $until -and -not $Process.HasExited)) {
        if (& $testPort) { return $true }
        if ($Check) { $null = & $Check }
        if ($Process.HasExited -or [datetime]::UtcNow -ge $until) { break }
        Start-Sleep -Milliseconds $PollMs
    }
    return $false
}

function Stop-StandClients([Diagnostics.Process[]]$Processes, [int]$WaitMs = 15000) {
    $pending = foreach ($process in $Processes) {
        if (-not $process) { continue }
        try { if (-not $process.HasExited) { $process.Kill() } } catch {
            # A process can exit while being signaled. The wait determines whether it survived.
        }
        $process
    }
    foreach ($process in $pending) {
        try {
            # HasExited can observe the exit code before Windows signals the process handle.
            if (-not $process.WaitForExit($WaitMs)) { [int]$process.Id }
        } catch {
            [int]$process.Id
        }
    }
}

function Stop-StandServer([Diagnostics.Process]$Process, [string]$DumpName, [string]$Log,
    [int]$QuitTimeoutMs = 150000, [int]$KillTimeoutMs = 15000, [IO.TextWriter]$InputWriter,
    [scriptblock]$RequestQuit) {
    $outcome = 'AlreadyExited'
    $inputError = $null
    $stuck = @()
    if (-not $Process.HasExited) {
        $outcome = 'Quit'
        $ownedWriter = $null
        try {
            if ($RequestQuit) { $null = & $RequestQuit }
            else {
                if (-not $InputWriter) {
                    $ownedWriter = [IO.StreamWriter]::new($Process.StandardInput.BaseStream, [Text.UTF8Encoding]::new($false), 1024, $true)
                    $ownedWriter.NewLine = "`n"
                    $InputWriter = $ownedWriter
                }
                $InputWriter.WriteLine('quit')
                $InputWriter.Flush()
            }
        } catch {
            $outcome = 'InputFailed'
            $inputError = $_
        }
        if ($outcome -eq 'Quit' -and -not $Process.WaitForExit($QuitTimeoutMs)) { $outcome = 'TimedOut' }
        if ($outcome -ne 'Quit' -and -not $Process.HasExited) {
            try {
                if (-not (Get-Command Save-StandDump -CommandType Function -ErrorAction SilentlyContinue)) {
                    . (Join-Path $script:ScenarioDir 'stand_dump.ps1')
                }
                Write-Host "world server $($Process.Id) is still up: $(Get-StandLogAge $Log)"
                $null = Save-StandDump -Process $Process -Name $DumpName
            } catch {
                Write-Host "dump: process $($Process.Id): $_"
            }
            $stuck = @(Stop-StandClients $Process -WaitMs $KillTimeoutMs)
            if ($stuck) { Write-Host "! server $($Process.Id) did not stop after the kill" }
        }
        if ($ownedWriter -and -not $inputError) { $ownedWriter.Dispose() }
    }
    return [pscustomobject]@{
        Outcome = $outcome
        ExitCode = $(if ($Process.HasExited) { $Process.ExitCode })
        InputError = $inputError
        Stuck = [bool]$stuck
    }
}

# ---- writing into a stand (TZ.md R21) -----------------------------------------------------------------------------------
# The launcher builds the stand (C:\RayLinkGames\stands\gamma-dev) from hard links to the mods' own files
# (C:\RayLinkGames\GAMMA\mo2\mods, about 60,700 of 61,800 files). Copy-Item -Force, [IO.File]::WriteAll*, Set-Content,
# Out-File and robocopy write INTO an existing file: through a link that changes the mod's file for everything that
# links it. Remove-Item -Force clears a read-only attribute, which every link shares. So every write into a stand
# (the scenarios of tools\stand, the runners, tools\deploy.ps1, tools\launch.ps1) goes through these helpers: the bytes
# go to a fresh file next to the target, the old name is deleted (FILE_DISPOSITION_FLAG_IGNORE_READONLY_ATTRIBUTE: the
# attribute stays as it is for the other links), the fresh file takes the name. tools\mo2_stand.py replace_file does
# the same in Python.
function Initialize-StandFiles {
    if ('RayLinkStand.Files' -as [type]) { return }
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
namespace RayLinkStand {
public static class Files {
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr sa, uint disposition,
                                             uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetFileInformationByHandle(SafeFileHandle handle, int infoClass, ref uint info, uint size);
    // one name of the file: DELETE | POSIX_SEMANTICS | IGNORE_READONLY_ATTRIBUTE (Windows 10 1809+, NTFS)
    public static void Delete(string path) {
        using (SafeFileHandle h = CreateFileW(path, 0x00010000, 7, IntPtr.Zero, 3, 0x00200000, IntPtr.Zero)) {
            if (h.IsInvalid) { throw new Win32Exception(Marshal.GetLastWin32Error(), "cannot delete " + path); }
            uint flags = 0x1 | 0x2 | 0x10;
            if (!SetFileInformationByHandle(h, 21, ref flags, 4)) {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "cannot delete " + path);
            }
        }
    }
}
}
'@
}

function Get-StandFullPath([string]$Path) {
    # relative to PowerShell's location, `..` collapsed (Get-ChildItem names files by their normalized path)
    return [System.IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path))
}

function Assert-GammaDevStand([string]$Path, [string]$Message = 'use the game-dev stand') {
    # scenarios that rewrite the stand's shared files run only on a G.A.M.M.A. Dev stand: the launcher's stand or
    # a RayLink Stands\GAMMA\dev-<build> folder
    $full = (Get-StandFullPath $Path).TrimEnd('\')
    if ($full -eq 'C:\RayLinkGames\stands\gamma-dev' -or $full -match '\\RayLink Stands\\GAMMA\\dev-[^\\]+$') { return $full }
    throw $Message
}

function Remove-StandFile {
    # deletes one name of a stand file; another hard link keeps its data and its read-only attribute. Refused (even
    # for a missing file) when any folder on the way is a junction: the name inside it is the mod's own file
    param([Parameter(Mandatory = $true)][string]$Path)
    $full = Get-StandFullPath $Path
    Assert-NoJunction -Dir ([System.IO.Path]::GetDirectoryName($full))
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { return }
    Initialize-StandFiles
    try { [RayLinkStand.Files]::Delete($full) }
    catch [System.ComponentModel.Win32Exception] {
        # 87: the volume does not know the flags (not NTFS): a plain delete, never by clearing the attribute
        if ($_.Exception.NativeErrorCode -ne 87) { throw }
        if ((Get-Item -LiteralPath $full -Force).Attributes -band [System.IO.FileAttributes]::ReadOnly) {
            throw "cannot delete the read-only $full without changing the attribute its links share"
        }
        [System.IO.File]::Delete($full)
    }
}

function Remove-StandTree {
    # Deletes files through Remove-StandFile and prunes empty folders so the next run has less to walk.
    # A file that cannot go (a process still maps or holds it) does not stop the others: the files left are said in one line
    # and stay for the next run's cleanup. Junctions are refused before walking or deleting a folder.
    param([Parameter(Mandatory = $true)][string]$Dir)
    $left = [System.Collections.Generic.List[string]]::new()
    $dirs = [System.Collections.Generic.Stack[string]]::new()
    $visited = [System.Collections.Generic.Stack[string]]::new()
    $dirs.Push((Get-StandFullPath $Dir))
    while ($dirs.Count) {
        $dir = $dirs.Pop()
        Assert-NoJunction -Dir $dir
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { continue }
        $visited.Push($dir)
        foreach ($entry in @(Get-ChildItem -LiteralPath $dir -Force)) {
            if ($entry.PSIsContainer) { $dirs.Push($entry.FullName); continue }
            try { Remove-StandFile -Path $entry.FullName }
            catch { $left.Add("$($entry.FullName): $($_.Exception.Message)") }
        }
    }
    if ($left.Count) {
        Write-Host "left for the next run's cleanup: $($left.Count) file(s) under $Dir (first: $($left[0]))"
    }
    while ($visited.Count) {
        $dir = $visited.Pop()
        Assert-NoJunction -Dir $dir
        # A non-recursive delete also leaves a folder alone if it fills during cleanup.
        try { [IO.Directory]::Delete($dir, $false) }
        catch [IO.IOException] {
            if ($_.Exception.HResult -ne 0x80070091) { throw } # ERROR_DIR_NOT_EMPTY
        }
    }
}

function Assert-NoJunction {
    # review 5 (S14): a stand folder that is a junction or symlink into a mod's folder; a write through it would delete
    # the mod's own file and put ours into the mod's folder. Review 6 (B1, round 7): not only $Dir itself but every
    # folder on the way, from the volume root down to $Dir: the game root, the folders above it and every folder below
    # it (the stand's gamedata as a junction into a mod's gamedata took Write-StandText on gamedata\configs\
    # axr_options.ltx into the mod). The helpers do not know the game root, so the whole path is checked
    # (tools\mo2_stand.py link_on_path walks the same way). The walk ends at the first name that does not exist:
    # nothing below it can be a link yet.
    param([Parameter(Mandatory = $true)][string]$Dir)
    $chain = [System.Collections.Generic.List[string]]::new()
    $cur = Get-StandFullPath $Dir
    while ($cur) { $chain.Insert(0, $cur); $cur = [System.IO.Path]::GetDirectoryName($cur) }
    foreach ($folder in $chain) {
        try { $attr = [System.IO.File]::GetAttributes($folder) }  # the link's own attributes, never its target's
        catch [System.IO.FileNotFoundException], [System.IO.DirectoryNotFoundException] { return }
        if ($attr -band [System.IO.FileAttributes]::ReparsePoint) {
            throw "refusing to write through a junction or symlink folder: $folder (on the way to $Dir; the launcher builds real folders)"
        }
    }
}

function Set-StandFile {
    # $Write fills a fresh file next to $Path (its argument: that file's path); then the old name goes and the fresh
    # file takes it. The stand's file is never opened for writing, and never through a junction folder anywhere on
    # its path (Assert-NoJunction walks from the volume root down; review 6, B1).
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][scriptblock]$Write)
    $full = Get-StandFullPath $Path
    $dir = [System.IO.Path]::GetDirectoryName($full)
    Assert-NoJunction -Dir $dir
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $tmp = Join-Path $dir ('.' + [System.IO.Path]::GetFileName($full) + '.' + $PID + '.new')
    Remove-StandFile -Path $tmp
    try {
        & $Write $tmp
        $attr = [System.IO.File]::GetAttributes($tmp)
        if ($attr -band [System.IO.FileAttributes]::ReadOnly) {
            [System.IO.File]::SetAttributes($tmp, $attr -bxor [System.IO.FileAttributes]::ReadOnly)  # our own new file
        }
        Remove-StandFile -Path $full
        [System.IO.File]::Move($tmp, $full)
    }
    catch { Remove-StandFile -Path $tmp; throw }
}

function New-StandClaimFile {
    # Claim a run once, without following a junction or replacing an existing marker.
    param([Parameter(Mandatory = $true)][string]$Path)
    $full = Get-StandFullPath $Path
    Assert-NoJunction -Dir ([System.IO.Path]::GetDirectoryName($full))
    [IO.File]::Open($full, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None).Dispose()
}

function Write-StandBytes {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][byte[]]$Bytes)
    Set-StandFile -Path $Path -Write { param($t) [System.IO.File]::WriteAllBytes($t, $Bytes) }.GetNewClosure()
}

function Write-StandText {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Text,
        [Parameter(Mandatory = $true)][System.Text.Encoding]$Encoding)
    Set-StandFile -Path $Path -Write { param($t) [System.IO.File]::WriteAllText($t, $Text, $Encoding) }.GetNewClosure()
}

function Write-StandLines {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][AllowEmptyCollection()][AllowEmptyString()][string[]]$Lines,
        [Parameter(Mandatory = $true)][System.Text.Encoding]$Encoding)
    Set-StandFile -Path $Path -Write { param($t) [System.IO.File]::WriteAllLines($t, $Lines, $Encoding) }.GetNewClosure()
}

function Copy-StandFile {
    # a copy of $From at $To (its time kept, never read-only), as a new file
    param([Parameter(Mandatory = $true)][string]$From, [Parameter(Mandatory = $true)][string]$To)
    $src = Get-StandFullPath $From
    if (-not (Test-Path -LiteralPath $src -PathType Leaf)) { throw "no file to copy: $src" }
    Set-StandFile -Path $To -Write { param($t) [System.IO.File]::Copy($src, $t, $false) }.GetNewClosure()
}

function Copy-StandTree {
    # robocopy $From $To /E /XF <ExcludeFiles> /XD <ExcludeDirs> without writing into an existing file: a file whose
    # size and time match is left alone (robocopy's "same"), any other goes through Copy-StandFile. Junctions are skipped.
    # -Mirror (robocopy /MIR): files under $To that $From does not have go too (Remove-StandFile; excluded names stay).
    param([Parameter(Mandatory = $true)][string]$From, [Parameter(Mandatory = $true)][string]$To,
        [string[]]$ExcludeFiles = @(), [string[]]$ExcludeDirs = @(), [switch]$Mirror)
    Assert-NoJunction -Dir $To  # every folder down to $To, before the mirror deletes anything (review 6, B1)
    if ($Mirror -and (Test-Path -LiteralPath $To -PathType Container)) {
        $srcRoot = (Get-StandFullPath $From).TrimEnd('\')
        $dstTop = (Get-StandFullPath $To).TrimEnd('\')
        $gone = [System.Collections.Generic.Stack[string]]::new()
        $gone.Push($dstTop)
        while ($gone.Count -gt 0) {
            $dir = $gone.Pop()
            foreach ($item in @(Get-ChildItem -LiteralPath $dir -Force)) {
                if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { continue }  # never through a junction
                $rel = $item.FullName.Substring($dstTop.Length + 1)
                if ($item.PSIsContainer) {
                    if (@($ExcludeDirs | Where-Object { $item.Name -like $_ }).Count -eq 0) { $gone.Push($item.FullName) }
                    continue
                }
                if (@($ExcludeFiles | Where-Object { $item.Name -like $_ }).Count -gt 0) { continue }
                if (-not (Test-Path -LiteralPath (Join-Path $srcRoot $rel) -PathType Leaf)) { Remove-StandFile -Path $item.FullName }
            }
        }
    }
    $src = (Get-StandFullPath $From).TrimEnd('\')
    $dstRoot = Get-StandFullPath $To
    if (-not (Test-Path -LiteralPath $src -PathType Container)) { throw "no folder to copy: $src" }
    Assert-NoJunction -Dir $dstRoot
    New-Item -ItemType Directory -Force -Path $dstRoot | Out-Null
    $todo = [System.Collections.Generic.Stack[string]]::new()
    $todo.Push($src)
    while ($todo.Count -gt 0) {
        $dir = $todo.Pop()
        foreach ($item in @(Get-ChildItem -LiteralPath $dir -Force)) {
            $dst = Join-Path $dstRoot $item.FullName.Substring($src.Length + 1)
            if ($item.PSIsContainer) {
                if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { continue }
                if (@($ExcludeDirs | Where-Object { $item.Name -like $_ }).Count -gt 0) { continue }
                Assert-NoJunction -Dir $dst  # a folder of the stand on the way: never through a junction
                New-Item -ItemType Directory -Force -Path $dst | Out-Null
                $todo.Push($item.FullName)
                continue
            }
            if (@($ExcludeFiles | Where-Object { $item.Name -like $_ }).Count -gt 0) { continue }
            if (Test-Path -LiteralPath $dst -PathType Leaf) {
                $have = Get-Item -LiteralPath $dst -Force
                if ($have.Length -eq $item.Length -and $have.LastWriteTimeUtc -eq $item.LastWriteTimeUtc) { continue }
            }
            Copy-StandFile -From $item.FullName -To $dst
        }
    }
}

function New-StandTestProfile([string]$Stand, [string]$Template, [string]$SeedAppdata, [string]$FsRelative,
    [string]$AppdataRelative, [string[]]$ExcludeFiles = @(), [string[]]$ExcludeDirs = @(),
    [scriptblock]$EditUser, [switch]$ExplicitFsRoot, [switch]$SeedConfigOnly) {
    $root = (Get-StandFullPath $Stand).TrimEnd('\')
    $templatePath = Get-StandFullPath (Join-Path $root $Template)
    $seed = Get-StandFullPath (Join-Path $root $SeedAppdata)
    $fs = Get-StandFullPath (Join-Path $root $FsRelative)
    $appdata = Get-StandFullPath (Join-Path $root $AppdataRelative)
    foreach ($path in @($templatePath, $seed, $fs, $appdata)) {
        if (Test-StandForeignPath $path $root) { throw "profile path is outside the stand: $path" }
    }
    if ($seed -eq $appdata -or $templatePath -eq $fs) { throw 'profile must have its own paths' }
    Assert-NoJunction -Dir ([IO.Path]::GetDirectoryName($templatePath))
    Assert-NoJunction -Dir ([IO.Path]::GetDirectoryName($fs))
    Assert-NoJunction -Dir $seed
    Assert-NoJunction -Dir $appdata
    $encoding = [Text.Encoding]::GetEncoding(1251)
    $text = [IO.File]::ReadAllText($templatePath, $encoding)
    $expectedRoot = if ($Template -eq 'fsgame.ltx') { 'appdata' } else { [IO.Path]::GetFileName($seed) }
    $tail = if ($ExplicitFsRoot) { '(?=[ \t]*\r?$)' } else { '(?=[ \t]*(?:;[^\r\n]*)?\r?$)' }
    $pattern = '(?im)^([ \t]*\$app_data_root\$[ \t]*=[^\r\n]*\|[ \t]*\$fs_root\$[ \t]*\|[ \t]*)' +
        [regex]::Escape($expectedRoot + '\') + $tail
    if ([regex]::Matches($text, $pattern).Count -ne 1 -or
        [regex]::Matches($text, '(?im)^[ \t]*\$app_data_root\$[ \t]*=').Count -ne 1) {
        throw "unexpected appdata path in $Template"
    }
    if ($ExplicitFsRoot) {
        if ($text -match '(?im)^[ \t]*\$fs_root\$[ \t]*=' -or
            $text -notmatch '(?im)^\$logs\$\s*=.*\|\s*\$app_data_root\$\s*\|\s*logs\\' -or
            $text -notmatch '(?im)^\$game_saves\$\s*=.*\|\s*\$app_data_root\$\s*\|\s*savedgames\\') {
            throw "unexpected fs root, log or save paths in $Template"
        }
    }
    $relative = $appdata.Substring($root.Length + 1)
    $text = $text -replace $pattern, ('$' + '{1}' + $relative.Replace('$', '$$') + '\')
    if ($ExplicitFsRoot) {
        # LocatorAPI would resolve a nested fsgame against its own directory.
        $text = ('$fs_root$ = false | false | ' + $root + '\') + [Environment]::NewLine + $text
    }
    $user = Join-Path $appdata 'user.ltx'
    $seedUser = Join-Path $seed 'user.ltx'
    if ($EditUser) { $lines = @(& $EditUser ([IO.File]::ReadAllLines($seedUser, $encoding))) }
    Write-StandText -Path $fs -Text $text -Encoding $encoding
    if ($SeedConfigOnly) {
        if (-not $EditUser) { Copy-StandFile -From $seedUser -To $user }
        $options = Join-Path $seed 'axr_options.ltx'
        if (Test-Path -LiteralPath $options -PathType Leaf) {
            Copy-StandFile -From $options -To (Join-Path $appdata 'axr_options.ltx')
        }
    } else {
        Copy-StandTree -From $seed -To $appdata -ExcludeFiles $ExcludeFiles -ExcludeDirs $ExcludeDirs
    }
    if ($EditUser) { Write-StandLines -Path $user -Lines $lines -Encoding $encoding }
    return [pscustomobject]@{
        FsRelative = $FsRelative
        Appdata = $appdata
        UserLtx = $user
        LogPath = Join-Path $appdata ('logs\xray_' + $env:USERNAME + '.log')
    }
}

function Get-StandStartKit([string]$Ltx, [string]$Faction = 'stalker', [switch]$NoMoney) {
    $own = @{}
    $parents = @{}
    $section = $null
    $encoding = [Text.Encoding]::GetEncoding(1251)
    foreach ($raw in [IO.File]::ReadAllLines($Ltx, $encoding)) {
        $line = ($raw -replace ';.*$', '').Trim()
        if ($line -match '^\[([^\]]+)\]\s*(?::\s*(.+))?$') {
            $section = $Matches[1]
            $own[$section] = [ordered]@{}
            $parents[$section] = if ($Matches[2]) { @($Matches[2].Split(',') | ForEach-Object { $_.Trim() }) }
        } elseif ($section -and $line -match '^([^=\s]+)\s*=\s*(.*)$') {
            $own[$section][$Matches[1]] = $Matches[2].Trim()
        }
    }
    $resolve = {
        param([string]$Name)
        $values = [ordered]@{}
        foreach ($parent in $parents[$Name]) {
            foreach ($entry in (& $resolve $parent).GetEnumerator()) { $values[$entry.Key] = $entry.Value }
        }
        if ($own.ContainsKey($Name)) {
            foreach ($entry in $own[$Name].GetEnumerator()) { $values[$entry.Key] = $entry.Value }
        }
        return $values
    }
    $loadout = foreach ($entry in (& $resolve "$($Faction)_loadout").GetEnumerator()) {
        $parts = $entry.Value.Split(',')
        if ($parts[0].Trim() -eq 'false') {
            for ($i = 0; $i -lt [int]$parts[1]; $i++) { $entry.Key }
        }
    }
    [pscustomobject]@{
        Loadout = $loadout -join ','
        Money = if (-not $NoMoney) { (& $resolve "$($Faction)_money")['money'] }
    }
}

function Get-StandPlayerExe([hashtable]$Spec, [ValidateSet('Host', 'Client')][string]$Role) {
    $key = $Role + 'Renderer'
    if (!$Spec.ContainsKey($key) -or $Spec[$key] -eq 'DX11') { return 'AnomalyCoopDX11AVX.exe' }
    if ($Spec[$key] -eq 'DX12') { return 'AnomalyCoopDX12AVX.exe' }
    throw "Unknown renderer for $Role"
}

function Get-StandSha256([string]$Path) {
    # Windows PowerShell started by Python can inherit a module path without Get-FileHash.
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $stream = [IO.File]::OpenRead((Get-StandFullPath $Path))
        try { return [BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
        finally { $stream.Dispose() }
    }
    finally { $hash.Dispose() }
}

function Copy-StandRenderer([string]$From, [string]$To) {
    Copy-StandFile -From $From -To $To
    if ((Get-StandSha256 $From) -ne (Get-StandSha256 $To)) {
        throw "client renderer copy differs from $From"
    }
}

function Sync-StandGroupBin([string]$Stand, [hashtable]$Spec) {
    # Only bin is authoritative. A previous run may have left a different build in bin_b.
    $ErrorActionPreference = 'Stop'
    $src = Join-Path $Stand 'bin'
    $dst = Join-Path $Stand 'bin_b'
    $nv = Join-Path $src 'RayLinkNv'
    $nvB = Join-Path $dst 'RayLinkNv'
    foreach ($dir in @($nv, $nvB)) { Assert-NoJunction -Dir $dir }
    $required = @((Get-StandPlayerExe $Spec Host), (Get-StandPlayerExe $Spec Client))
    $amd = 'amd_fidelityfx_dx12.dll'
    if ($required -contains 'AnomalyCoopDX12AVX.exe') { $required += $amd }
    foreach ($name in $required) {
        $path = Join-Path $src $name
        if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "missing stand binary: $path" }
    }
    # Refuse an extra DLL from an older variant without deleting unknown files.
    if (Test-Path -LiteralPath $nvB -PathType Container) {
        foreach ($dll in Get-ChildItem -LiteralPath $nvB -File -Force -Filter '*.dll') {
            if (!(Test-Path -LiteralPath (Join-Path $nv $dll.Name) -PathType Leaf)) {
                throw "unexpected private client DLL: $($dll.FullName)"
            }
        }
    }
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    foreach ($file in Get-ChildItem -LiteralPath $src -File -Force) {
        $target = Join-Path $dst $file.Name
        if ($file.Name -in @('AnomalyCoopDX11AVX.exe', 'AnomalyCoopDX12AVX.exe', $amd, 'libxess.dll', 'libxess_fg.dll', 'libxell.dll')) {
            Copy-StandRenderer -From $file.FullName -To $target
        } else {
            Remove-StandFile -Path $target
            New-Item -ItemType HardLink -Path $target -Target $file.FullName | Out-Null
        }
    }
    if (Test-Path -LiteralPath $nv -PathType Container) {
        foreach ($dll in Get-ChildItem -LiteralPath $nv -File -Force -Filter '*.dll') {
            Copy-StandRenderer -From $dll.FullName -To (Join-Path $nvB $dll.Name)
        }
    }
}

# The child publishes each input by a same-volume move. The guard can tell whether the
# move happened even if the child dies, and keeps the original options on a conflict.
function Get-SharedFiles($Stand, $Mode, $Id) {
    $root = Get-StandFullPath $Stand
    $paths = @("$root\gamedata\scripts\coop_zz_bolts.script", "$root\gamedata\scripts\coop_zz_sidor.script")
    if ($Mode -eq 'group') { $paths += "$root\gamedata\configs\axr_options.ltx" }
    else { $paths += "$root\appdata_server\zz_bolts_server_stage_$Id.ltx" }
    return @{ Dir = "$root\.shared_$Id"; Paths = $paths; Mode = $Mode }
}

function Assert-SharedStandFree($Stand) {
    $scripts = Join-Path $Stand 'gamedata\scripts'
    Assert-NoJunction -Dir $scripts
    if (Get-ChildItem -LiteralPath $Stand -Force -Directory -Filter '.shared_*') {
        throw "occupied stand: an active run or recovery directory remains in $Stand"
    }
    if ((Test-Path -LiteralPath $scripts) -and (Get-ChildItem -LiteralPath $scripts -Force -Filter 'coop_zz_*.script')) {
        throw "occupied stand: probes in $scripts"
    }
}

function New-SharedFiles($Stand, $Mode, $Id) {
    Assert-SharedStandFree $Stand
    $state = Get-SharedFiles $Stand $Mode $Id
    foreach ($path in $state.Paths) { Assert-NoJunction -Dir (Split-Path $path) }
    $last = $state.Paths[-1]
    if ($Mode -eq 'server' -and ((Test-Path -LiteralPath $last) -or (Test-Path -LiteralPath "$last.used"))) {
        throw "occupied stage: $last"
    }
    $original = if ($Mode -eq 'group') { Get-StandSha256 $last } else { 'server' }
    $null = New-Item -ItemType Directory -Path $state.Dir -ErrorAction Stop
    [IO.File]::WriteAllText("$($state.Dir)\$Mode", $original)
    return $state
}

function Assert-SharedGuard($Stand, $Mode) {
    $id = $env:RAYLINK_SHARED_ID
    $message = '-WithSidor requires run_guarded.ps1 for this stand and mode'
    if ($id -notmatch '^[a-f0-9]{32}$' -or -not $Stand) { throw $message }
    $state = Get-SharedFiles $Stand $Mode $id
    Assert-NoJunction -Dir $state.Dir
    if (-not (Test-Path -LiteralPath "$($state.Dir)\$Mode" -PathType Leaf)) { throw $message }
    try { $event = [Threading.EventWaitHandle]::OpenExisting("Local\RayLink_Stand_$id") }
    catch { throw $message }
    try { if (-not $event.WaitOne(0)) { throw $message } } finally { $event.Dispose() }
    return $state
}

function Set-SharedInput($State, $Path, [byte[]]$Bytes) {
    $path = Get-StandFullPath $Path
    if ($path -notin $State.Paths) { throw "unexpected shared input: $path" }
    Assert-NoJunction -Dir (Split-Path $path)
    Assert-NoJunction -Dir $State.Dir
    $base = Join-Path $State.Dir (Split-Path $path -Leaf)
    $stream = [IO.File]::Open("$base.new", 'CreateNew', 'Write')
    try { $stream.Write($Bytes, 0, $Bytes.Length) } finally { $stream.Dispose() }
    [IO.File]::WriteAllText("$base.sha", (Get-StandSha256 "$base.new"))
    if ($State.Mode -eq 'group' -and $path -eq $State.Paths[-1]) {
        if ((Get-StandSha256 $path) -ne [IO.File]::ReadAllText("$($State.Dir)\group")) { throw "options changed: $path" }
        [IO.File]::Copy("$base.new", "$base.prepared")
        [IO.File]::Move($path, "$base.original")
    }
    [IO.File]::Move("$base.new", $path)
}

# Compare the game's serialized LTX with this run's prepared input, ignoring layout only.
function Read-SharedOptions($Path) {
    $values = @{}
    $section = ''
    foreach ($line in [IO.File]::ReadAllLines($Path, [Text.Encoding]::GetEncoding(1251))) {
        if ($line -match '^\s*(;.*)?$') { continue }
        if ($line -match '^\s*\[([^\]]+)\]\s*$') { $section = $Matches[1]; continue }
        if (-not $section -or $line -notmatch '^\s*([^=]+?)\s*=\s*(.*?)\s*$') { return $null }
        $key = "$section/$($Matches[1])"
        if ($values.ContainsKey($key)) { return $null }
        $values[$key] = $Matches[2]
    }
    return $values
}

function Save-SharedGameOptions($State, $Base) {
    $started = Join-Path $State.Dir 'host.pid'
    if (-not (Test-Path -LiteralPath $started)) { return $false }
    $hostId = [IO.File]::ReadAllText($started)
    if ($hostId -notmatch '^[1-9]\d*$' -or
        (Get-StandSha256 "$Base.prepared") -ne [IO.File]::ReadAllText("$Base.sha")) { return $false }
    $before = Read-SharedOptions "$Base.prepared"
    $after = Read-SharedOptions "$Base.returned"
    if (-not $before -or -not $after) { return $false }
    if (-not $before['character_creation/new_game_map'] -or -not $before['character_creation/new_game_faction']) { return $false }
    # Plain Anomaly can have no MCM counters. If present, both must advance.
    $counters = @('mcm/session_id','mcm/session_start')
    $present = $counters | Where-Object { $before.ContainsKey($_) -or $after.ContainsKey($_) }
    if ($script:StandKind -ne 'anomaly' -or $present) {
        foreach ($key in $counters) {
            if ($before[$key] -notmatch '^\d+$' -or $after[$key] -notmatch '^\d+$' -or
                [long]$after[$key] -le [long]$before[$key]) { return $false }
            $before[$key] = $after[$key]
        }
    }
    # the exe stamps its build date into the options it writes: a newly built exe changes it on its first run
    if ($before.ContainsKey('modded_exes/version') -and $after['modded_exes/version'] -match '^\d{8}$') {
        $before['modded_exes/version'] = $after['modded_exes/version']
    }
    foreach ($key in 'mcm/safespawn/debug','mcm/safespawn/show_messages') {
        if ($after[$key] -match '^(true|false)$') { $before[$key] = $after[$key] }
    }
    if ($before.Count -ne $after.Count) { return $false }
    foreach ($key in $before.Keys) {
        if (-not $after.ContainsKey($key)) { return $false }
        if ($key -like 'character_creation/new_game_*') {
            if ($after[$key] -ne '') { return $false }
        } elseif ($before[$key] -cne $after[$key]) { return $false }
    }
    Assert-NoJunction -Dir $script:StandDir
    $archive = Join-Path $script:StandDir ('shared_options_' + [Guid]::NewGuid().ToString('N'))
    [IO.File]::Copy("$Base.returned", "$archive.ltx")
    $digest = Get-StandSha256 "$archive.ltx"
    if ($digest -ne (Get-StandSha256 "$Base.returned")) { throw "options archive mismatch: $archive.ltx" }
    [IO.File]::WriteAllLines("$archive.txt", [string[]]@(
        "run=$($State.Dir)", "host_pid=$hostId", "session_id=$($after['mcm/session_id'])",
        "session_start=$($after['mcm/session_start'])", "original_sha256=$(Get-StandSha256 "$Base.original")",
        "prepared_sha256=$(Get-StandSha256 "$Base.prepared")", "game_sha256=$digest"
    ))
    Write-Host "game options preserved in $archive.ltx (diagnostics in $archive.txt)"
    return $true
}

function Restore-SharedFiles($State) {
    Assert-NoJunction -Dir $State.Dir
    $errors = @()
    foreach ($path in $State.Paths) {
        try {
            Assert-NoJunction -Dir (Split-Path $path)
            $base = Join-Path $State.Dir (Split-Path $path -Leaf)
            if (Test-Path -LiteralPath "$base.new") {
                # Without a completed digest ownership is uncertain. Keep even a partial write.
                if (-not (Test-Path -LiteralPath "$base.sha") -or
                    (Get-StandSha256 "$base.new") -ne [IO.File]::ReadAllText("$base.sha")) {
                    throw "unclaimed or changed temporary file: $base.new"
                }
                Remove-StandFile "$base.new"
            } elseif (Test-Path -LiteralPath "$base.sha") {
                $target = $path
                if ($State.Mode -eq 'server' -and $path -eq $State.Paths[-1] -and (Test-Path -LiteralPath "$path.used")) {
                    if (Test-Path -LiteralPath $path) { throw "stage changed: both names exist at $path" }
                    $target = "$path.used"
                }
                if (Test-Path -LiteralPath $target) {
                    # Claim the exact file before comparing. A later replacement at the public path survives.
                    [IO.File]::Move($target, "$base.returned")
                    if ((Get-StandSha256 "$base.returned") -ne [IO.File]::ReadAllText("$base.sha")) {
                        $accepted = $false
                        try {
                            if ($State.Mode -eq 'group' -and $path -eq $State.Paths[-1]) {
                                $accepted = Save-SharedGameOptions $State $base
                            }
                        } finally {
                            if (-not $accepted) { [IO.File]::Move("$base.returned", $target) }
                        }
                        if (-not $accepted) { throw "shared input changed: $target" }
                    }
                    Remove-StandFile "$base.returned"
                }
            }
            if (Test-Path -LiteralPath "$base.original") { [IO.File]::Move("$base.original", $path) }
            Remove-StandFile "$base.sha"
        } catch { $errors += "$_" }
    }
    if ($errors.Count) { throw "recovery kept at $($State.Dir): $($errors -join ', ')" }
    if ($State.Mode -eq 'group') {
        Remove-StandFile "$($State.Dir)\host.pid"
        Remove-StandFile "$($State.Dir)\axr_options.ltx.prepared"
    }
    Remove-StandFile "$($State.Dir)\$($State.Mode)"
    [IO.Directory]::Delete($State.Dir, $false)
}

function Install-StandProbes($Spec, $Scripts) {
    if ($Spec.Shared) {
        if (Get-ChildItem -LiteralPath $Scripts -Force -Filter 'coop_zz_*.script') { throw "occupied stand: probes in $Scripts" }
        foreach ($file in @($Spec.ProbeScript, $Spec.ExtraProbe)) {
            Set-SharedInput $Spec.Shared (Join-Path $Scripts $file) ([IO.File]::ReadAllBytes((Join-Path $script:ScenarioDir $file)))
        }
        return
    }
    Get-ChildItem -LiteralPath $Scripts -Filter 'coop_zz_*.script' | ForEach-Object { Remove-StandFile -Path $_.FullName }
    Copy-StandFile -From (Join-Path $script:ScenarioDir $Spec.ProbeScript) -To (Join-Path $Scripts $Spec.ProbeScript)
}

function Invoke-GroupScenario([hashtable]$Spec) {
    $stand = Get-StandFullPath $Spec.Stand
    $exe = Join-Path (Join-Path $stand 'bin') (Get-StandPlayerExe $Spec Host)
    $clientExe = Get-StandPlayerExe $Spec Client
    $outDir = Join-Path $script:Root 'temp\stand'
    New-Item -ItemType Directory -Force -Path $outDir | Out-Null
    if (Get-Process -Name 'AnomalyCoop*', 'RayLinkServer*' -ErrorAction SilentlyContinue) { throw 'a game is running' }
    Sync-StandGroupBin $stand $Spec
    $exeB = Join-Path (Join-Path $stand 'bin_b') $clientExe
    if (!(Test-Path -LiteralPath $exeB -PathType Leaf)) { throw "missing client executable: $exeB" }
    if (Get-NetUDPEndpoint -LocalPort $Spec.Port -ErrorAction SilentlyContinue) { throw "UDP port $($Spec.Port) is taken" }
    if (-not (Test-Path -LiteralPath (Join-Path $stand 'fsgame_t.ltx'))) {
        throw 'no fsgame_t.ltx: run tools\stand\auto_world.ps1 -PrepareOnly'
    }

    $hostProfile = New-StandTestProfile $stand 'fsgame.ltx' 'appdata_t' 'fsgame_h.ltx' 'appdata_h' @(
        'coop_player.key', 'axr_options.ltx') @('savedgames', 'logs', 'raylink', 'screenshots') -EditUser {
        param([string[]]$SeedLines)
        $lines = [Collections.Generic.List[string]]::new()
        $lines.AddRange($SeedLines)
        $nick = $lines.FindIndex([Predicate[string]] { param($line) $line -match '^coop_nick\s' })
        if ($nick -ge 0) { $lines[$nick] = 'coop_nick hoster' } else { $lines.Add('coop_nick hoster') }
        $lines
    }
    $run = @{
        HostLog = $hostProfile.LogPath
        ClientLog = Join-Path $stand ('appdata_t\logs\xray_' + $env:USERNAME + '.log')
        GameHost = $null
        Client = $null
        Failure = ''
    }
    foreach ($log in @($run.HostLog, $run.ClientLog)) { Remove-StandFile -Path $log }
    $scripts = Join-Path $stand 'gamedata\scripts'
    if ($Spec.StepFileFilter) {
        Get-ChildItem -LiteralPath $stand -Filter $Spec.StepFileFilter | ForEach-Object { Remove-StandFile -Path $_.FullName }
    }

    $options = Join-Path $stand 'gamedata\configs\axr_options.ltx'
    $backup = Join-Path $outDir $Spec.OptionsBackup
    if (-not $Spec.Shared -and -not (Test-Path -LiteralPath $backup)) { Copy-Item -LiteralPath $options -Destination $backup }
    try {
        Install-StandProbes $Spec $scripts
        $kit = Get-StandStartKit (Join-Path $stand 'gamedata\configs\items\settings\new_game_loadouts.ltx') $Spec.Faction
        if (-not $kit.Loadout) { throw "no free kit for faction '$($Spec.Faction)'" }
        $encoding = [Text.Encoding]::GetEncoding(1251)
        $lines = [Collections.Generic.List[string]]::new()
        $lines.AddRange([IO.File]::ReadAllLines($options, $encoding))
        $start = $lines.FindIndex([Predicate[string]] { param($line) $line -match '^\[character_creation\]' })
        if ($start -ge 0) {
            $end = $lines.FindIndex($start + 1, [Predicate[string]] { param($line) $line -match '^\[' })
            if ($end -lt 0) { $end = $lines.Count }
            $lines.RemoveRange($start, $end - $start)
        }
        $lines.AddRange([string[]]@(
            '[character_creation]', 'new_game_difficulty = 1', 'new_game_economy = 1', 'new_game_economy_treasure = 1',
            'new_game_story_mode = true', "new_game_character_name = $($Spec.LoadoutPatch.CharacterName)",
            "new_game_faction = $($Spec.Faction)", "new_game_loadout = $($kit.Loadout)", "new_game_map = $($Spec.LoadoutPatch.Map)"
        ))
        if ($kit.Money) { $lines.Add("new_game_money = $($kit.Money)") }
        if ($Spec.Shared) {
            Set-SharedInput $Spec.Shared $options ($encoding.GetBytes(($lines -join [Environment]::NewLine) + [Environment]::NewLine))
        } else { Write-StandLines -Path $options -Lines $lines -Encoding $encoding }
        Write-Host "new game: $($Spec.Faction) at $($Spec.LoadoutPatch.Map), $($kit.Money) RU"

        try {
            $run.GameHost = Start-StandServer -Stand $stand -Exe $exe -Arguments $Spec.HostArguments
            if ($Spec.Shared) { [IO.File]::WriteAllText("$($Spec.Shared.Dir)\host.pid", "$($run.GameHost.Id)") }
            Write-Host "host pid $($run.GameHost.Id)"
            if (-not (Wait-StandHostPort $run.GameHost $Spec.Port ([datetime]::UtcNow.AddSeconds($Spec.UpTimeoutS)))) {
                if ($run.GameHost.HasExited) {
                    Write-Host ("the host's process ended by itself: exit code {0} (0x{0:X8})" -f $run.GameHost.ExitCode)
                }
                throw 'the host did not open its session'
            }
            Write-Host ("the host's session is up ({0:HH:mm:ss})" -f (Get-Date))
            Start-Sleep -Seconds 10
            $run.Client = Start-Process -FilePath $exeB -WorkingDirectory $stand -PassThru -ArgumentList $Spec.ClientArguments
            $null = $run.Client.Handle
            Write-Host "client pid $($run.Client.Id)"
            if (-not (Wait-StandLogLine $run.ClientLog '\[coop\] phase loading-world -> live' (
                [datetime]::UtcNow.AddSeconds($Spec.JoinTimeoutS)) -PollMs 2000 -Processes $run.Client)) {
                if ($run.Client.HasExited) {
                    Write-Host ("the client's process ended by itself: exit code {0} (0x{0:X8})" -f $run.Client.ExitCode)
                }
                throw 'the client did not get into the world'
            }
            Write-Host ("the client is in the world ({0:HH:mm:ss})" -f (Get-Date))
            $null = & $Spec.Steps $run $Spec.StepsTimeoutS
        } catch {
            if (-not $Spec.CaptureFailure) { throw }
            $run.Failure = "$_"
            Write-Host "! $($run.Failure)"
        }
    } finally {
        $stuck = @(Stop-StandClients @($run.Client, $run.GameHost) -WaitMs $Spec.StopTimeoutMs)
        if ($stuck) { Write-Host "! stand process $($stuck -join ', ') did not stop in $($Spec.StopTimeoutMs / 1000) s" }
        Get-Process -Name 'AnomalyCoop*' -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -and -not (Test-StandForeignPath $_.Path $stand) } |
            ForEach-Object { Write-Host "! left running: $($_.Id), stopped"; Stop-Process -Id $_.Id -Force }
        foreach ($pair in @(@($run.ClientLog, 'client'), @($run.HostLog, 'host'))) {
            if (Test-Path -LiteralPath $pair[0]) {
                Copy-Item -LiteralPath $pair[0] -Destination (Join-Path $outDir "$($Spec.Tag)_$($Spec.Name)_$($pair[1]).log") -Force
            }
        }
        if (-not $Spec.Shared) {
            Get-ChildItem -LiteralPath $scripts -Filter 'coop_zz_*.script' | ForEach-Object { Remove-StandFile -Path $_.FullName }
        }
        if ($Spec.StepFileFilter) {
            Get-ChildItem -LiteralPath $stand -Filter $Spec.StepFileFilter | ForEach-Object { Remove-StandFile -Path $_.FullName }
        }
        if (-not $Spec.Shared) { Copy-StandFile -From $backup -To $options }
    }
    return $run
}

function Get-ScenarioRun {
    # where one scenario's output goes and the arguments of the powershell.exe that runs it under tools\stand\run_guarded.ps1
    param(
        [Parameter(Mandatory = $true)][hashtable]$Scenario,
        [Parameter(Mandatory = $true)][string]$Tag,
        [Parameter(Mandatory = $true)][string]$Stand
    )
    $out = "${Tag}_stand_$($Scenario.Name).out"
    $scArgs = $Scenario.Args
    if ($Scenario.TagArg) { $scArgs = "$scArgs -Tag $Tag" }
    if ($Scenario.StandArg) { $scArgs = "$scArgs $($Scenario.StandArg) `"$Stand`"" }
    $guard = Join-Path $script:ScenarioDir 'run_guarded.ps1'
    $guardArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $guard, '-Script', $Scenario.Script, '-Out', $out,
        '-Stand', $Stand, '-OutDir', $script:StandDir)
    # Windows PowerShell hands a quote inside a native argument on unescaped, so the quoted stand path (it has spaces under
    # RayLink Stands) would reach run_guarded.ps1 in pieces: the quote is escaped for the command line here.
    if ($scArgs.Trim()) { $guardArgs += @('-ScriptArgs', $scArgs.Trim().Replace('"', '\"')) }  # an empty argument would vanish on the way
    return [pscustomobject]@{ Out = $out; OutPath = (Join-Path $script:StandDir $out); ScriptArgs = $scArgs; GuardArgs = $guardArgs }
}

function Invoke-Scenario {
    param(
        [Parameter(Mandatory = $true)][hashtable]$Scenario,
        [Parameter(Mandatory = $true)][string]$Tag,
        [Parameter(Mandatory = $true)][string]$Stand
    )
    $name = $Scenario.Name
    $planned = Get-ScenarioRun -Scenario $Scenario -Tag $Tag -Stand $Stand
    $out = $planned.Out
    $outPath = $planned.OutPath
    Write-Host ("=== {0} ({1:HH:mm:ss}): {2} {3}" -f $name, (Get-Date), $Scenario.Script, $planned.ScriptArgs)
    # the mode of every stand process comes from HEAD: the profiles' mode cvars, which the last run wrote back (S2)
    Invoke-HeadProfile -Stand $Stand
    $problems = [System.Collections.Generic.List[string]]::new()
    # review 4, B1: only this run's output is judged. The tag stays the same all cycle, so the output of an older run
    # of the same tag goes first; if it cannot (an orphaned scenario still holds it), this run is not judged at all.
    $errPath = $outPath + '.err'
    foreach ($old in @($outPath, $errPath)) {
        if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -ErrorAction SilentlyContinue }
    }
    foreach ($old in @($outPath, $errPath)) {
        if (Test-Path -LiteralPath $old) { $problems.Add("the output of an older run could not be removed: $old (is an older scenario still running?)") }
    }
    if ($problems.Count -gt 0) {
        Write-Host "  FAIL $name"; foreach ($p in $problems) { Write-Host "    $p" }
        return [pscustomobject]@{ Name = $name; Ok = $false; Problems = $problems; Out = $outPath }
    }
    $guardArgs = $planned.GuardArgs
    # The guard's stderr is this scenario's problem and never reaches the runner's own stderr: a caller that redirects the
    # runner's streams under $ErrorActionPreference Stop (Windows PowerShell 5.1 turns each stderr line into an error record)
    # ends at the first such line, and the scenarios after this one would never run.
    $guardOut = [System.Collections.Generic.List[string]]::new()
    $guardErr = [System.Collections.Generic.List[string]]::new()
    $eap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & powershell.exe @guardArgs 2>&1 | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $guardErr.Add("$_") } else { $guardOut.Add("$_") }
        }
        $guardCode = $LASTEXITCODE
    } finally { $ErrorActionPreference = $eap }
    if ($guardCode -ne 0) { $problems.Add("run_guarded.ps1 failed (exit $guardCode)") }
    if ($guardErr.Count) { $problems.Add('run_guarded.ps1 wrote to stderr: ' + (Hide-Hex $guardErr[0])) }
    $guardStop = $guardOut | Where-Object { $_ -match '^GUARD:' } | Select-Object -First 1
    if ($guardStop) { $problems.Add($guardStop) }
    if (-not ($guardOut | Where-Object { $_ -eq 'run finished' })) { $problems.Add("run_guarded.ps1 did not report 'run finished'") }
    $codeLine = $guardOut | Where-Object { $_ -match '^scenario exit code: (-?\d+)$' } | Select-Object -First 1
    if (-not $codeLine) { $problems.Add('run_guarded.ps1 did not report the scenario exit code') }
    elseif ($codeLine -ne 'scenario exit code: 0') { $problems.Add($codeLine) }
    if (-not (Test-Path -LiteralPath $outPath)) {
        $problems.Add('no output file')
        Write-Host "  FAIL $name"; foreach ($p in $problems) { Write-Host "    $p" }
        return [pscustomobject]@{ Name = $name; Ok = $false; Problems = $problems; Out = $outPath }
    }
    $lines = @(Get-Content -LiteralPath $outPath -Encoding UTF8)
    $text = $lines -join "`n"
    foreach ($l in $lines) {
        if (Test-StandErrorLine $l) { $problems.Add('error line: ' + (Hide-Hex $l.Trim())) }
    }
    $err = $errPath
    if ((Test-Path -LiteralPath $err) -and (Get-Item -LiteralPath $err).Length -gt 0) {
        $first = Get-Content -LiteralPath $err | Select-Object -First 1
        $problems.Add('stderr: ' + (Hide-Hex "$first"))
    }
    $guardLine = $lines | Where-Object { $_ -match '^GUARD:' } | Select-Object -First 1
    if ($guardLine) { $problems.Add($guardLine) }
    foreach ($judge in @($Scenario, $Scenario.Partner)) {
        if ($judge) { Get-ScenarioVerdict $judge $lines $text $problems $outPath }
    }
}

function Get-ScenarioVerdict($Scenario, $lines, $text, $common, $outPath) {
    $name = $Scenario.Name
    $problems = [System.Collections.Generic.List[string]]::new()
    foreach ($problem in $common) { $problems.Add($problem) }
    foreach ($p in $Scenario.Pass) {
        if ($text -notmatch $p) { $problems.Add("pass line missing: $p") }
    }
    foreach ($p in $Scenario.Bad) {
        $hit = $lines | Where-Object { $_ -match $p } | Select-Object -First 1
        if ($hit) { $problems.Add('bad line: ' + (Hide-Hex $hit.Trim())) }
    }
    $ok = $problems.Count -eq 0
    if ($ok) { Write-Host "  PASS $name" } else { Write-Host "  FAIL $name"; foreach ($p in $problems) { Write-Host "    $p" } }
    return [pscustomobject]@{ Name = $name; Ok = $ok; Problems = $problems; Out = $outPath }
}

function Get-DirtyProductCount {
    $n = 0
    foreach ($pair in @(@($script:Root, @('gamedata', 'gamedata_gamma')), @((Join-Path $script:Root 'engine'), @('src', 'gamedata')))) {
        $repo = $pair[0]
        $paths = $pair[1]
        # untracked files count too: a new script deployed to the stand but never committed is not in HEAD's build
        $lines = & git -C $repo -c core.quotePath=false status --porcelain --untracked-files=all -- $paths 2>$null
        $n += @($lines | Where-Object { $_ }).Count
    }
    return $n
}

function Get-HeadToolArgs {
    # python's arguments for tools\stand\stand_head.py <Command> on this process's stand kind. deploy and check name a kind
    # other than the default; profile writes the same cvars on every kind and only takes the kind's backup folder.
    param([Parameter(Mandatory = $true)][string]$Command, [Parameter(Mandatory = $true)][string]$Stand, [string]$Backup)
    $toolArgs = @('-I', $script:HeadTool, $Command, '--stand', $Stand)
    if ($Command -ne 'profile' -and $script:StandKind -ne 'gamma') { $toolArgs += @('--kind', $script:StandKind) }
    $toolArgs += @('--root', $script:Root)
    if ($Backup) { $toolArgs += @('--backup', $Backup) }
    return , $toolArgs
}

function Invoke-HeadTool {
    # tools\stand\stand_head.py deploy|check: its key=value lines as a hashtable; a refusal throws
    param([string]$Command, [string]$Stand, [string]$Backup)
    $toolArgs = Get-HeadToolArgs -Command $Command -Stand $Stand -Backup $Backup
    $out = @(& python @toolArgs)
    $code = $LASTEXITCODE
    foreach ($l in $out) { Write-Host "  $l" }
    if ($code -ne 0) { throw "stand_head $Command refused (exit $code): $(($out | Where-Object { $_ -match 'stand_head' }) -join ' ')" }
    $values = @{}
    foreach ($l in $out) { if ($l -match '^([a-z_0-9]+)=(.*)$') { $values[$Matches[1]] = $Matches[2] } }
    foreach ($k in $script:MarkKeys) {
        if (-not $values.ContainsKey($k)) { throw "stand_head $Command printed no $k" }
    }
    return $values
}

# what stand_head deploy / check print and the mark carries; none may change between the deploy and the check
$script:MarkKeys = @('mod_head', 'engine_head', 'scenarios_sha256', 'gamedata_sha256', 'exe_sha256', 'exe_source',
    'stand_fingerprint', 'stand_extra', 'stand_foreign', 'profile_sha256', 'stand_kind')

function Invoke-HeadProfile {
    # the mode cvars of tools\stand\stand_profile.ltx into the stand's profiles; a refusal throws
    param([Parameter(Mandatory = $true)][string]$Stand)
    $toolArgs = Get-HeadToolArgs -Command 'profile' -Stand $Stand -Backup $script:HeadBackup
    $out = @(& python @toolArgs)
    if ($LASTEXITCODE -ne 0) { throw "stand_head profile refused: $($out -join ' ')" }
}

function Invoke-HeadDeploy {
    # refuses a dirty tree (product or scenario files); deploys HEAD's gamedata to the stand before any scenario
    param([Parameter(Mandatory = $true)][string]$Stand, [string]$Backup = $script:HeadBackup)
    return Invoke-HeadTool -Command 'deploy' -Stand $Stand -Backup $Backup
}

function Invoke-HeadCheck {
    # after the scenarios: the stand still holds HEAD's gamedata and the tree is still clean
    param([Parameter(Mandatory = $true)][string]$Stand)
    return Invoke-HeadTool -Command 'check' -Stand $Stand
}

function Get-StandMarkPath([string]$Mode) {
    # the gamma stand's marks are the ones tools\check_gates.py counts (<mode>.ok); another kind's go beside them
    # (<mode>_<kind>.ok), so a run of one kind never removes or stands in for the other's
    $name = if ($script:StandKind -eq 'gamma') { "$Mode.ok" } else { "${Mode}_$($script:StandKind).ok" }
    return Join-Path $script:MarkDir $name
}

function Invoke-AnomalyStandCheck {
    # tools\anomaly_stand.py check: every archive of the plain stand is still a link to the install's own, untouched file
    param([Parameter(Mandatory = $true)][string]$Stand)
    $out = @(& python -I $script:AnomalyStandTool 'check' '--stand' $Stand)
    foreach ($l in $out) { Write-Host "  $l" }
    if ($LASTEXITCODE -ne 0) { throw "anomaly_stand check refused: $($out -join ' ')" }
}

function Write-GateMark {
    # $Head: what Invoke-HeadDeploy deployed (both HEAD ids and the two digests)
    param([string]$Mode, [string]$Exe, [string[]]$Names, [Parameter(Mandatory = $true)][hashtable]$Head)
    New-Item -ItemType Directory -Force -Path $script:MarkDir | Out-Null
    $mark = Get-StandMarkPath $Mode
    $lines = @(
        "mode=$Mode",
        "mod_head=$($Head['mod_head'])",
        "engine_head=$($Head['engine_head'])",
        "exe=$Exe",
        "exe_sha256=$(Get-StandSha256 $Exe)",
        "time=$((Get-Date).ToString('yyyy-MM-ddTHH:mm:sszzz'))",
        "scenarios=$($Names -join ',')",
        "dirty=$(Get-DirtyProductCount)",
        "scenarios_sha256=$($Head['scenarios_sha256'])",
        "gamedata_sha256=$($Head['gamedata_sha256'])",
        "exe_source=$($Head['exe_source'])",
        "stand_fingerprint=$($Head['stand_fingerprint'])",
        "stand_extra=$($Head['stand_extra'])",
        "stand_foreign=$($Head['stand_foreign'])",
        "profile_sha256=$($Head['profile_sha256'])"
    )
    if ($script:StandKind -ne 'gamma') { $lines += "stand_kind=$($Head['stand_kind'])" }
    [System.IO.File]::WriteAllLines($mark, $lines, [System.Text.Encoding]::ASCII)
    Write-Host "mark written: $mark"
}

function Assert-StandRootGiven([bool]$Given) {
    # only the gamma stand has a default root; a stand of another kind is wherever tools\anomaly_stand.py made it
    if ($script:StandKind -ne 'gamma' -and -not $Given) {
        throw "the $($script:StandKind) stand has no default root: pass -Stand (the folder tools\anomaly_stand.py made)"
    }
}

function Format-StandCommand([string]$Exe, [string[]]$Arguments) {
    # one command of a dry run: every argument in brackets, so its bounds survive the spaces inside it
    return (@($Exe) + @($Arguments | ForEach-Object { "[$_]" })) -join ' '
}

function Show-StandPlan {
    # -DryRun: what Invoke-Stand would run, from the same functions it runs them with; nothing is read or written
    param([string]$Mode, [object[]]$Picked, [string]$Tag, [string]$Stand, [string]$Exe, [switch]$NoMark)
    Write-Host "dry run: stand_${Mode}, kind $($script:StandKind), stand $Stand"
    Write-Host "dry run: exe $Exe"
    if ($script:StandKind -eq 'anomaly') {
        Write-Host ('dry run: links: ' + (Format-StandCommand 'python' @('-I', $script:AnomalyStandTool, 'check', '--stand', $Stand)))
    }
    Write-Host ('dry run: deploy: ' + (Format-StandCommand 'python' (Get-HeadToolArgs -Command 'deploy' -Stand $Stand -Backup $script:HeadBackup)))
    foreach ($s in $Picked) {
        if ($s.Partner) { Write-Host "dry run: $($s.Name) also checks $($s.Partner.Name)" }
        $planned = Get-ScenarioRun -Scenario $s -Tag $Tag -Stand $Stand
        Write-Host ("dry run: scenario $($s.Name) profile: " +
            (Format-StandCommand 'python' (Get-HeadToolArgs -Command 'profile' -Stand $Stand -Backup $script:HeadBackup)))
        Write-Host ("dry run: scenario $($s.Name) run: " + (Format-StandCommand 'powershell.exe' $planned.GuardArgs))
        Write-Host "dry run: scenario $($s.Name) output: $($planned.OutPath)"
    }
    if ($script:StandKind -eq 'anomaly') {
        Write-Host ('dry run: links: ' + (Format-StandCommand 'python' @('-I', $script:AnomalyStandTool, 'check', '--stand', $Stand)))
    }
    if ($NoMark) { Write-Host 'dry run: no mark (a part of the stand)'; return }
    Write-Host ('dry run: check: ' + (Format-StandCommand 'python' (Get-HeadToolArgs -Command 'check' -Stand $Stand)))
    Write-Host "dry run: mark $(Get-StandMarkPath $Mode)"
}

function Invoke-Stand {
    # The scenarios of this process's stand kind: every scenario on the gamma stand, on another kind those whose Kinds
    # name it (check_gates.KIND_SCENARIOS). -DryRun prints the commands and paths of the run and touches nothing.
    param([string]$Mode, [object[]]$Scenarios, [string]$Tag, [string]$Stand, [string[]]$Only, [switch]$NoMark,
        [switch]$DryRun)
    $exe = Join-Path $Stand 'bin\AnomalyCoopDX11AVX.exe'
    $mark = Get-StandMarkPath $Mode
    $ofKind = @($Scenarios | Where-Object { $script:StandKind -eq 'gamma' -or @($_.Kinds) -contains $script:StandKind })
    if ($Only) {
        $Only = @($Only -split "," | ForEach-Object { $_.Trim() })
        $available = @($ofKind | ForEach-Object { $_.Name })
        foreach ($name in $Only) {
            if ($name -notin $available) { throw "unknown or unavailable scenario in -Only: '$name'" }
        }
    }
    $picked = @($ofKind | Where-Object { -not $Only -or $Only -contains $_.Name })
    if ($picked.Count -eq 0) { throw "no scenario picked for the $($script:StandKind) stand (-Only $($Only -join ','))" }
    $partial = $Only -or $NoMark
    $expected = @($picked | ForEach-Object { $_.Name })
    $suffix = if ($Mode -eq 'hostplay') { 'group' } else { 'server' }
    $bolts = $picked | Where-Object Name -eq "bolts_$suffix"
    $board = $picked | Where-Object Name -eq "sidor_board_$suffix"
    if ($bolts -and $board) {
        $picked = @(foreach ($item in $picked) {
            if ($item -eq $board) { continue }
            if ($item -eq $bolts) {
                $item = $item.Clone()
                $item.Args = '-WithSidor'
                $item.Partner = $board
            }
            $item
        })
    }
    if ($DryRun) {
        Show-StandPlan -Mode $Mode -Picked $picked -Tag $Tag -Stand $Stand -Exe $exe -NoMark:$partial
        return 0
    }
    if (-not (Test-Path -LiteralPath $exe)) { throw "no stand exe: $exe" }
    if (Test-Path -LiteralPath $mark) { Remove-Item -LiteralPath $mark -Force } # an old mark never outlives a new run
    if ($bolts -and $board) { Assert-SharedStandFree $Stand }
    # a plain stand's archives are links to the install's own files: proven untouched before and after the run
    if ($script:StandKind -eq 'anomaly') { Invoke-AnomalyStandCheck -Stand $Stand }
    # the stand runs HEAD: refused while either working tree has a product change or a scenario differs from HEAD
    Write-Host "=== deploy HEAD's gamedata to $Stand"
    $head = Invoke-HeadDeploy -Stand $Stand
    if ($head['exe_source'] -eq 'none') {
        Write-Host '*****************************************************************************************************'
        Write-Host "stand_${Mode}: the stand's exe is not shown to be engine-ci's build of engine HEAD (lines above):"
        Write-Host '  a mark of this run will NOT count (python tools\ci_sync.py --committed, build, copy the exe, run again)'
        Write-Host '*****************************************************************************************************'
    }
    $results = @()
    foreach ($s in $picked) {
        # A scenario that throws here fails alone: the run goes on to the next one.
        try { $results += Invoke-Scenario -Scenario $s -Tag $Tag -Stand $Stand }
        catch {
            $why = 'the runner failed on it: ' + (Hide-Hex "$_")
            Write-Host "  FAIL $($s.Name)"; Write-Host "    $why"
            $results += [pscustomobject]@{ Name = $s.Name; Ok = $false; Problems = @($why); Out = $null }
        }
        # Later scenarios clear every probe. Stop before they can erase another run or a conflict.
        if ($s.Partner) { Assert-SharedStandFree $Stand }
    }
    # A guard/setup failure can end a shared run before either judge. Never infer a pass for its partner.
    foreach ($name in $expected) {
        if (@($results | Where-Object Name -eq $name).Count -ne 1) {
            $results += [pscustomobject]@{ Name = $name; Ok = $false; Problems = @('missing or duplicate verdict'); Out = $null }
        }
    }
    $failed = @($results | Where-Object { -not $_.Ok })
    Write-Host ''
    foreach ($r in $results) { Write-Host ("{0,-14} {1}" -f $r.Name, $(if ($r.Ok) { 'PASS' } else { 'FAIL' })) }
    if ($script:StandKind -eq 'anomaly') {
        try { Invoke-AnomalyStandCheck -Stand $Stand }
        catch {
            Write-Host "stand_${Mode}: FAIL ($(Hide-Hex "$_"))"
            return 1
        }
    }
    if ($failed.Count -gt 0) {
        Write-Host "stand_${Mode}: FAIL ($($failed.Count) of $($results.Count))"
        return 1
    }
    if ($partial) {
        Write-Host "stand_${Mode}: PASS (part of the stand: no mark written)"
        return 0
    }
    # nothing moved during the run: both HEADs, the scenario files, the stand's gamedata, its exe, its leftovers and
    # mod scripts, the profile template
    $after = Invoke-HeadCheck -Stand $Stand
    foreach ($k in $script:MarkKeys) {
        if ($after[$k] -ne $head[$k]) {
            Write-Host "stand_${Mode}: FAIL ($k changed during the run: no mark written)"
            return 1
        }
    }
    Write-GateMark -Mode $Mode -Exe $exe -Names $expected -Head $head
    Write-Host "stand_${Mode}: PASS ($($results.Count) scenarios)"
    return 0
}
