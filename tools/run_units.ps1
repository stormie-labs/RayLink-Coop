# Runs the lead's selected units with a bounded number of Codex processes.
# PlanDir holds the brief sources and optional prompts/full_<id>.md and prompts/extra_<id>.md.
param(
    [Parameter(Mandatory = $true)][string[]]$Ids,
    [Parameter(Mandatory = $true)][string]$PlanDir,
    [Parameter(Mandatory = $true)][string]$OutputDir,
    [string]$CodexExe,
    [ValidateRange(1, [int]::MaxValue)][int]$Parallel = 9,
    [string]$Model = 'gpt-6.2-sol',
    [string]$Effort = 'high',
    [string]$WorkspaceDir,
    [string[]]$AddDir = @(),
    [ValidateRange(0.001, 10080.0)][double]$TimeoutMin = 120
)
$ErrorActionPreference = 'Stop'

function ConvertTo-ProcessArgument([string]$Value) {
    # Start-Process joins arguments into one Windows command line.
    '"' + ($Value -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
}

function Start-Unit($Job) {
    $id = $Job.Id
    $prompt = Join-Path $prompts "$id.md"
    if ($Job.FullPrompt) {
        $text = [IO.File]::ReadAllText($Job.FullPrompt, $utf8)
    } else {
        $unit = $Job.Unit
        $files = ($unit.files | ForEach-Object { "- $_" }) -join "`n"
        $body = if ($unit.brief) { [string]$unit.brief } else { "UNIT $id - $($unit.title)`n`n" + [string]$unit.brief_ref }
        $extra = Join-Path $planPrompts "extra_$id.md"
        if (Test-Path -LiteralPath $extra -PathType Leaf) {
            $body += "`n`n" + [IO.File]::ReadAllText($extra, $utf8)
        }
        $text = $head.Replace('{ID}', $id).Replace('{FILES}', $files) + "`n" + $body + "`n"
    }
    [IO.File]::WriteAllText($prompt, $text, $utf8)

    # Only a successful executor can put a report where the resume check looks.
    $pending = Join-Path $pendingReports "$id.md"
    [IO.File]::Delete($pending)
    $log = Join-Path $logs "$id.log"
    $errorLog = Join-Path $logs "$id.stderr.log"
    $arguments = @('exec', '--ephemeral', '-m', $Model, '-c', "model_reasoning_effort=$Effort", '-s', 'workspace-write')
    foreach ($folder in $extraWorkspaces) { $arguments += @('--add-dir', $folder) }
    $arguments += @('-C', $workspace, '--skip-git-repo-check', '-o', $pending, '-')
    $commandLine = ($arguments | ForEach-Object { ConvertTo-ProcessArgument $_ }) -join ' '
    $process = Start-Process -FilePath $codex -ArgumentList $commandLine -WorkingDirectory $workspace `
        -RedirectStandardInput $prompt -RedirectStandardOutput $log -RedirectStandardError $errorLog -WindowStyle Hidden -PassThru
    $null = $process.Handle
    if (-not $process.HasExited) {
        try { $process.PriorityClass = 'BelowNormal' } catch {
            if (-not $process.HasExited) { Write-Warning "${id}: could not set process priority: $_" }
        }
    }
    [pscustomobject]@{ Id = $id; Process = $process; Clock = [Diagnostics.Stopwatch]::StartNew(); Pending = $pending }
}

$utf8 = New-Object Text.UTF8Encoding $false
$plan = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($PlanDir)
$planPrompts = Join-Path $plan 'prompts'
foreach ($name in @('head_units.md', 'f4_units.json', 'f5_units.json', 'schedule.json')) {
    $path = Join-Path $plan $name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing plan input: $path" }
}
$head = [IO.File]::ReadAllText((Join-Path $plan 'head_units.md'), $utf8)
$briefs = @{}
foreach ($name in @('f4_units.json', 'f5_units.json')) {
    $data = [IO.File]::ReadAllText((Join-Path $plan $name), $utf8) | ConvertFrom-Json
    foreach ($unit in $data.units) { $briefs[$unit.id] = $unit }
}
$schedule = [IO.File]::ReadAllText((Join-Path $plan 'schedule.json'), $utf8) | ConvertFrom-Json
foreach ($wave in $schedule) {
    foreach ($unit in $wave.units) {
        if (-not $briefs.ContainsKey($unit.id) -and ($unit.brief -or $unit.brief_ref)) { $briefs[$unit.id] = $unit }
    }
}

$output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDir)
$reports = Join-Path $output 'out'
$pendingReports = Join-Path $reports '.pending'
$logs = Join-Path $output 'logs'
$prompts = Join-Path $output 'prompts'
$idsToRun = @($Ids | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if ($idsToRun.Count -eq 0) { throw 'Supply at least one unit ID with -Ids.' }
$seen = @{}
$queue = [Collections.Generic.Queue[object]]::new()
$failed = $false
foreach ($id in $idsToRun) {
    if ($id -notmatch '^[a-zA-Z0-9_-]+$') { throw "Invalid unit ID: $id" }
    if ($seen.ContainsKey($id)) { continue }
    $seen[$id] = $true
    $report = Join-Path $reports "$id.md"
    if ((Test-Path -LiteralPath $report -PathType Leaf) -and (Get-Item -LiteralPath $report).Length -gt 0) {
        Write-Host "$id : already has a report, skipped"
        continue
    }
    $full = Join-Path $planPrompts "full_$id.md"
    if (Test-Path -LiteralPath $full -PathType Leaf) {
        $queue.Enqueue([pscustomobject]@{ Id = $id; FullPrompt = $full })
    } elseif ($briefs.ContainsKey($id)) {
        $queue.Enqueue([pscustomobject]@{ Id = $id; Unit = $briefs[$id] })
    } else {
        Write-Host "! no brief for $id"
        $failed = $true
    }
}
Write-Host "units to run: $($queue.Count)"
if ($queue.Count -gt 0) {
    if (-not $CodexExe) {
        $app = Get-AppxPackage -Name OpenAI.Codex | Sort-Object Version -Descending | Select-Object -First 1
        if (-not $app) { throw 'Codex desktop app not found. Supply its executable with -CodexExe.' }
        $CodexExe = Join-Path $app.InstallLocation 'app\resources\codex.exe'
    }
    if (-not (Test-Path -LiteralPath $CodexExe -PathType Leaf)) { throw "Codex executable not found: $CodexExe" }
    $codex = (Resolve-Path -LiteralPath $CodexExe).Path
    if (-not $WorkspaceDir) { $WorkspaceDir = Join-Path $PSScriptRoot '..' }
    $workspace = (Resolve-Path -LiteralPath $WorkspaceDir).Path
    $extraWorkspaces = @($AddDir | ForEach-Object { (Resolve-Path -LiteralPath $_).Path })
    foreach ($path in @($pendingReports, $logs, $prompts)) { $null = [IO.Directory]::CreateDirectory($path) }
}

$running = @()
while ($queue.Count -gt 0 -or $running.Count -gt 0) {
    while ($running.Count -lt $Parallel -and $queue.Count -gt 0) {
        $job = $queue.Dequeue()
        try { $running += Start-Unit $job } catch {
            Write-Host "$($job.Id): could not start Codex: $_"
            $failed = $true
        }
    }
    $still = @()
    foreach ($run in $running) {
        $process = $run.Process
        $elapsed = $run.Clock.Elapsed.TotalMinutes
        if (-not $process.HasExited) {
            if ($elapsed -lt $TimeoutMin) { $still += $run; continue }
            $null = Start-Process -FilePath 'taskkill.exe' -ArgumentList '/PID', $process.Id, '/T', '/F' `
                -WindowStyle Hidden -Wait -PassThru
            if (-not $process.WaitForExit(5000)) { throw "$($run.Id): could not stop Codex after $TimeoutMin min" }
            Write-Host "$($run.Id): stopped after $TimeoutMin min"
            $failed = $true
        } else {
            $size = if ([IO.File]::Exists($run.Pending)) { ([IO.FileInfo]::new($run.Pending)).Length } else { 0 }
            $exitCode = $process.ExitCode
            if ($exitCode -eq 0 -and $size -gt 0) {
                $report = Join-Path $reports "$($run.Id).md"
                Move-Item -LiteralPath $run.Pending -Destination $report -Force
            } else {
                $failed = $true
            }
            Write-Host ("{0}: finished after {1:N1} min, exit {2}, report {3} bytes" -f $run.Id, $elapsed, $exitCode, $size)
        }
        $process.Dispose()
    }
    $running = $still
    if ($running.Count -gt 0) { Start-Sleep -Milliseconds 200 }
}
Write-Host 'done'
if ($failed) { exit 1 }
