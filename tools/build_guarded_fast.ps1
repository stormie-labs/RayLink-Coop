# Build the CI solution and stop its process tree if a game outside the stand starts.
#   powershell -ExecutionPolicy Bypass -File tools\build_guarded_fast.ps1 -Log <build-log>
# MSBuild: -MSBuild <path>, else the one `python -I tools\check_gates.py --msbuild` names (MSBUILD, else the Visual
# Studio install the native tests take vcvars64.bat from).
param(
    [Parameter(Mandatory = $true)][string]$Log,
    [string]$Stand = 'C:\RayLinkGames\stands\gamma-dev',
    [ValidateSet('DX11-AVX', 'DX12-AVX', 'DX12-NV-AVX', 'ProfiledDX11')][string]$Configuration = 'DX11-AVX',
    [switch]$Intel,
    [switch]$BackgroundBuild,
    [string]$MSBuild = ''
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'stand_common.ps1')

$root = Split-Path -Parent $PSScriptRoot
$ci = Join-Path $root 'engine-ci'
$sln = Join-Path $ci 'src\engine-vs2022.sln'
$outputs = @{
    'DX11-AVX' = '_game\bin_dbg\AnomalyDX11AVX.exe'
    'DX12-AVX' = '_game\bin_dbg\AnomalyDX12AVX.exe'
    'DX12-NV-AVX' = '_game\bin_dbg\AnomalyDX12NVAVX.exe'
    'ProfiledDX11' = '_game_profiled\bin_dbg\AnomalyDX11.exe'
}
$exe = Join-Path (Join-Path $ci '_build') $outputs[$Configuration]
if ([IO.Path]::IsPathRooted($Log)) { throw "-Log must be relative to the repository: $Log" }
$logPath = Join-Path (Join-Path $PSScriptRoot '..') $Log
$errPath = $logPath + '.err'

if (-not $MSBuild) {
    $answer = @(& python -I (Join-Path $PSScriptRoot 'check_gates.py') --msbuild)
    if ($LASTEXITCODE -eq 0) {
        $line = $answer | Where-Object { $_ -like 'msbuild=*' } | Select-Object -First 1
        if ($line) { $MSBuild = $line.Substring('msbuild='.Length) }
    }
}
if (-not $MSBuild -or -not (Test-Path -LiteralPath $MSBuild -PathType Leaf)) {
    throw 'MSBuild.exe not found. Set MSBUILD or pass -MSBuild with its path.'
}
$MSBuild = (Resolve-Path -LiteralPath $MSBuild).Path
if (-not (Test-Path -LiteralPath $sln -PathType Leaf)) {
    throw "CI solution not found: $sln. Sync engine-ci before building."
}

$before = if (Test-Path -LiteralPath $exe) { (Get-Item -LiteralPath $exe).LastWriteTime } else { [datetime]::MinValue }
$gameNames = @('AnomalyCoop*', 'RayLinkServer*', 'AnomalyDX*')
$foreign = @(Get-StandForeignGame -Games @(Get-Process -Name $gameNames -ErrorAction SilentlyContinue) -Stand $Stand)
if ($foreign.Count) {
    Write-Host 'GUARD: a game outside the stand is running, the build was not started'
    exit 2
}

$started = Get-Date
$properties = "-p:Configuration=$Configuration -p:RayLinkDX12=false -p:RayLinkNvidia=false"
if ($Configuration -eq 'DX12-AVX') {
    $properties = '-p:Configuration=DX11-AVX -p:RayLinkDX12=true -p:RayLinkNvidia=false'
} elseif ($Configuration -eq 'DX12-NV-AVX') {
    $properties = '-p:Configuration=DX11-AVX -p:RayLinkDX12=true -p:RayLinkNvidia=true'
}
if ($Intel -and $Configuration.StartsWith('DX12-')) {
    $properties += ' -p:RayLinkIntel=true'
}
$arguments = "`"$sln`" $properties -p:Platform=x64 -m -nr:false -nologo -v:minimal"
$oldCompilerFlags = $env:_CL_
try {
    if ($BackgroundBuild) {
        $arguments = $arguments.Replace(' -m ', ' -m:3 -p:PreferredToolArchitecture=x64 ')
        # MSBuild nodes and parallel C++ compilers are independent. _CL_ follows
        # project flags, so an unqualified /MP cannot undo this per-node limit.
        $env:_CL_ = "$oldCompilerFlags /MP2"
    }
    $process = Start-Process -FilePath $MSBuild -ArgumentList $arguments -WorkingDirectory (Split-Path -Parent $sln) `
        -PassThru -WindowStyle Hidden -RedirectStandardOutput $logPath -RedirectStandardError $errPath
} finally {
    if ($BackgroundBuild) { $env:_CL_ = $oldCompilerFlags }
}
$null = $process.Handle
try {
    if ($BackgroundBuild -and -not $process.HasExited) {
        try { $process.PriorityClass = [Diagnostics.ProcessPriorityClass]::BelowNormal }
        catch {
            if (-not $process.HasExited) { Write-Warning "Could not lower build priority: $_" }
        }
    }
    while (-not $process.HasExited) {
        $foreign = @(Get-StandForeignGame -Games @(Get-Process -Name $gameNames -ErrorAction SilentlyContinue) -Stand $Stand)
        if ($foreign.Count) { break }
        $null = $process.WaitForExit(3000)
    }
} finally {
    if (-not $process.HasExited) {
        & taskkill.exe /PID $process.Id /T /F | Out-Null
    }
}
$took = [int]((Get-Date) - $started).TotalSeconds
if ($foreign.Count) {
    Write-Host "GUARD: a game outside the stand started, the build was stopped after $took s"
    exit 2
}

$after = if (Test-Path -LiteralPath $exe) { (Get-Item -LiteralPath $exe).LastWriteTime } else { [datetime]::MinValue }
$text = Get-Content -LiteralPath $logPath
$errors = @($text | Select-String -Pattern ': (fatal )?error ')
$fresh = $after -gt $before
Write-Host "build ended after $took s; exe written: $fresh ($after); error lines: $($errors.Count)"
$errors | Select-Object -First 20 | ForEach-Object { Write-Host $_.Line }
$text | Select-Object -Last 6 | ForEach-Object { Write-Host $_ }
if ($process.ExitCode -ne 0) { exit $process.ExitCode }
if (-not $fresh) {
    Write-Host "Expected fresh output: $exe"
    exit 1
}
exit 0
