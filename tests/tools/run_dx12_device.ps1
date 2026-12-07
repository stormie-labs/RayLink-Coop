# Run in an x64 Visual Studio developer shell with Windows SDK 10.0.26100.0.
param([switch]$Hardware)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$engine = Join-Path $root 'engine'
if (!(Test-Path "$engine\src")) { $engine = Join-Path $root 'engine-ci' }
$device = Join-Path $engine 'src\Layers\xrRenderDX12'
$work = Join-Path (Join-Path $root 'temp') ([guid]::NewGuid().ToString('N'))
[void](New-Item -ItemType Directory -Force -Path $work)
$oldTemp = $env:TEMP
$oldTmp = $env:TMP
Push-Location -LiteralPath $work
try {
    $env:TEMP = $env:TMP = $work
    & cl.exe /nologo /Zs /std:c++17 "/I$engine\src\Layers\RayLinkNv" "$PSScriptRoot\dx12_nv_policy.cpp"
    if ($LASTEXITCODE) { throw "Multiplier policy checks failed ($LASTEXITCODE)" }
    & cl.exe /nologo /EHsc /std:c++17 /W4 /WX /DRAYLINK_DX12 /DRAYLINK_DX12_STANDALONE "/I$device" "$PSScriptRoot\dx12_warp.cpp" "$device\Device.cpp" /link d3d12.lib d3d11.lib dxgi.lib user32.lib
    if ($LASTEXITCODE) { throw "DX12 device test compilation failed ($LASTEXITCODE)" }
    & .\dx12_warp.exe
    if ($LASTEXITCODE) { throw "WARP device test failed ($LASTEXITCODE)" }
    if ($Hardware) {
        & .\dx12_warp.exe --hardware
        if ($LASTEXITCODE) { throw "Hardware device test failed ($LASTEXITCODE)" }
    }
}
finally {
    Pop-Location
    $env:TEMP = $oldTemp
    $env:TMP = $oldTmp
}
