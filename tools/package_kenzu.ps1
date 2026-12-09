param(
    [ValidatePattern('^[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?$')]
    [string]$Version = '0.73.29-dev-kenzu-radio-interference',
    [string]$EngineRoot = '',
    [string]$Python = ''
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $EngineRoot) { $EngineRoot = Join-Path (Split-Path -Parent $root) 'RayLink-Engine-kenzu' }
$EngineRoot = (Resolve-Path -LiteralPath $EngineRoot).Path
$built = Join-Path $EngineRoot '_build/_game/bin_dbg/AnomalyDX12AVX.exe'
if (-not (Test-Path -LiteralPath $built)) { throw "Build the engine first: $EngineRoot/src/build_kenzu.ps1" }
if (-not $Python) {
    $localPython = Join-Path $root '.venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $localPython) { $Python = $localPython }
    else {
        $uv = Get-Command uv.exe -ErrorAction SilentlyContinue
        if ($uv) {
            $found = & $uv.Source python find 3.12
            if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $found)) { $Python = $found }
        }
        if (-not $Python) {
            $candidate = Get-Command python.exe -ErrorAction SilentlyContinue
            if ($candidate -and $candidate.Source -notlike '*WindowsApps*') { $Python = $candidate.Source }
        }
    }
}
if (-not $Python -or -not (Test-Path -LiteralPath $Python)) { throw 'Python 3.12+ is required. Pass -Python <python.exe>.' }
& $Python -c 'import sys; assert sys.version_info >= (3,12), "Python 3.12+ required"'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.12+ is required.' }
$output = Join-Path $root 'releases'
$snapshotDirectory = Join-Path $root 'temp/kenzu-package'
# The template packer removes its temporary stage. Refuse redirected output folders.
foreach ($directory in @($root,$output,(Join-Path $root 'temp'),$snapshotDirectory,(Join-Path $output '_stage'),(Join-Path $output "_stage/anomaly-coop-$Version"))) {
    if (Test-Path -LiteralPath $directory) {
        if (((Get-Item -LiteralPath $directory -Force).Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Packaging output must be a real directory: $directory"
        }
    }
}
$wait = [Math]::Ceiling(60 - ((Get-Date).ToUniversalTime() - (Get-Item -LiteralPath $built).LastWriteTimeUtc).TotalSeconds)
if ($wait -gt 0) { Write-Host "Waiting $wait seconds for the template packer's executable age check..."; Start-Sleep -Seconds ([Math]::Min(60,$wait)) }
$previousPath = $env:PATH
Push-Location $root
try {
    $env:PATH = (Split-Path -Parent $Python) + ';' + $env:PATH
    # The template packer accepts inputs only inside its own project. Freeze the
    # sibling engine's executable here, keeping its age and checking the exact bytes.
    New-Item -ItemType Directory -Path $snapshotDirectory -Force | Out-Null
    $snapshot = Join-Path $snapshotDirectory 'AnomalyDX12AVX.exe'
    $sourceHash = (Get-FileHash -LiteralPath $built -Algorithm SHA256).Hash
    Copy-Item -LiteralPath $built -Destination $snapshot -Force
    if ($sourceHash -ne (Get-FileHash -LiteralPath $snapshot -Algorithm SHA256).Hash -or
        $sourceHash -ne (Get-FileHash -LiteralPath $built -Algorithm SHA256).Hash) { throw 'The engine executable changed during the snapshot.' }
    & (Join-Path $PSScriptRoot 'package.ps1') -Version $Version -BuiltExe $snapshot -OutDir $output
    $archive = Join-Path $output "anomaly-coop-$Version.zip"
    if (-not (Test-Path -LiteralPath $archive)) { throw 'The co-op package was not created.' }
    # The official launcher's engine asset keeps the template name, with a DX12 executable inside.
    $engineOutput = Join-Path $EngineRoot '_build/release'
    New-Item -ItemType Directory -Path $engineOutput -Force | Out-Null
    $engineAsset = Join-Path $engineOutput 'AnomalyCoopDX11AVX.exe'
    Copy-Item -LiteralPath $snapshot -Destination $engineAsset -Force
    $protocolHeader = Join-Path $EngineRoot 'src/xrCoop/coop_protocol.h'
    $protocolMatch = Select-String -LiteralPath $protocolHeader -Pattern 'kProtocolVersion\s*=\s*(\d+)' | Select-Object -First 1
    if (-not $protocolMatch) { throw 'Cannot read the engine protocol version.' }
    $manifest = [ordered]@{
        version = $Version
        renderer = 'Direct3D 12'
        protocol = [int]$protocolMatch.Matches[0].Groups[1].Value
        engine = [ordered]@{ path=$engineAsset; sha256=(Get-FileHash -LiteralPath $engineAsset -Algorithm SHA256).Hash.ToLowerInvariant() }
        coop = [ordered]@{ path=$archive; sha256=(Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() }
        publication = 'local candidate; runtime host/client testing is still required'
    }
    [System.IO.File]::WriteAllText((Join-Path $output "kenzu-$Version.json"), ($manifest | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "Engine asset: $engineAsset"
    Write-Host "Co-op archive: $archive"
} finally { $env:PATH=$previousPath; Pop-Location }
