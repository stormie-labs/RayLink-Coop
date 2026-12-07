<#
.SYNOPSIS
  Builds the Mod Organizer 2 archive of Anomaly Coop: releases\anomaly-coop-<version>.zip

.DESCRIPTION
  Archive layout. Each top-level part folder is one ready MO2 mod; the FOMOD installer in fomod\ModuleConfig.xml
  creates ONE MO2 mod per run (the player runs it once per part and types the mod name in the installer). The parts,
  the project folders they come from and what each one is are the rows of tools\release.py PARTS; this script stages
  what release.print_layout gives it (see "the parts"):
    fomod\info.xml, fomod\ModuleConfig.xml          installer (info.xml gets the version)
    <part>\gamedata\                                the project folder of the part's row (an empty folder while that
                                                    folder is absent; the engine part's and the core part's must exist)
    <part>\<readme>                                 the packaging\ file the part's row names, if any
    <engine part>\bin\AnomalyCoopDX11AVX.exe        default engine
    Dual-renderer packages also include the DX12 engine, pinned FidelityFX runtime and licenses.
    -Nvidia explicitly selects the NVIDIA-enabled DX12 build and its private runtime. Verify with --nvidia.
    <core part>\raylink_parts.txt                   for the launcher: which part goes into which build of the game,
                                                    written by tools\release.py from tools\sets.txt (see "which builds
                                                    each part goes into")
    anomaly-coop-release.txt                        version, protocol, engine and project commits, exe hash
    readme_eng.txt, readme_rus.txt                  install and play (packaging\)
  Temp/runtime files are left out (*.bak, *.tmp, *.log, *.orig, axr_options.ltx, cache_dbg.ltx, temp\ ...).
  Reads and writes only in this project. -OutDir selects a separate output directory; default: releases\.
  Entries use "/" separators (written with System.IO.Compression, not Compress-Archive); empty folders get a
  directory entry ("<part>/gamedata/").

  Engine build (one number from build to package): the minor part of -Version is the build, 0.28.0 = build 28. The
  engine names its build itself (engine\src\xrCore\raylink_version.h: window title, main menu, log, console `version`,
  crash dialogs): "RayLink Engine b28" for a CI tree synced with `python tools\ci_sync.py --build 28`, "RayLink Engine
  dev" without --build. This script reads that stamp out of the exe and stops when it is not the package's build.
  Dual-renderer packages require both executables stamped with the package build. Omit -EngineBuild.
  For older single-renderer packages only, -EngineBuild <n> packs the exe of another build on purpose (a scripts-only build: 0.29.0 with the b28 exe),
  -EngineBuild dev a development exe, -EngineBuild any whatever the exe says (tests; also an exe without a stamp).
  The stamp goes into anomaly-coop-release.txt.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\package.ps1 -Version 0.28.0
  powershell -ExecutionPolicy Bypass -File tools\package.ps1 -Version 0.29.0 -EngineBuild 28
#>
param(
    [string]$Version = '0.1.0',
    [string]$BuiltExe = '',
    [string]$EngineBuild = '',
    [switch]$KeepStage,
    [switch]$Force,
    [string]$OutDir = '',
    [switch]$Nvidia
)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if ($BuiltExe -eq '') { $BuiltExe = Join-Path $Root 'engine-ci\_build\_game\bin_dbg\AnomalyDX11AVX.exe' }
$ExeName = 'AnomalyCoopDX11AVX.exe'
$FomodDir = Join-Path $Root 'fomod'
$PackDir = Join-Path $Root 'packaging'
if ($OutDir -eq '') { $OutDir = Join-Path $Root 'releases' }
else { $OutDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir) }
$ProtocolHeader = Join-Path $Root 'engine\src\xrCoop\coop_protocol.h'
# The packaged Lua scripts require the engine's role, save, debug, instrument, zone-path and talk bindings.
# tools\release.py verify reads this floor and refuses a release exe below it; dual packages also require matching stamps.
$MinimumEngineBuild = 57

function Assert-Path([string]$Path, [string]$What) {
    if (-not (Test-Path -LiteralPath $Path)) { throw "$What not found: $Path" }
}

# Everything this script touches must be inside the project.
function Assert-Inside([string]$Path) {
    $full = [System.IO.Path]::GetFullPath($Path)
    if (-not $full.StartsWith($Root + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing a path outside the project ($Root): $full"
    }
}

if ($Version -notmatch '^\d+\.\d+\.\d+([-+][0-9A-Za-z.\-]+)?$') { throw "Version must look like 1.2.3 (got '$Version')" }
# tools\release.py lists the parts (see "the parts") and writes raylink_parts.txt (see "which builds each part goes
# into")
Assert-Path (Join-Path $PSScriptRoot 'release.py') 'tools\release.py'
$Python = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $Python) { throw 'python not found on PATH: tools\release.py lists the parts of the package and writes its raylink_parts.txt' }

# --- the parts: tools\release.py PARTS is the one map of the parts and the project folders they come from, so a new
# part (a new build set's) is one row there and this script stages it without a change
$layoutReader = 'import sys; sys.path.insert(0, sys.argv[1]); import release; sys.exit(release.print_layout())'
$layoutSaid = @(& $Python.Source -I -B -c $layoutReader $PSScriptRoot) -join "`n"
if ($LASTEXITCODE -ne 0) { throw "tools\release.py gave no layout of the parts: $layoutSaid" }
$layout = $layoutSaid | ConvertFrom-Json
$EngineMod = $layout.engine
$CoreMod = $layout.core
$Parts = @($layout.parts | ForEach-Object {
    [pscustomobject]@{ Folder = $_.folder; Source = (Join-Path $Root $_.source.Replace('/', '\')); Readme = $_.readme; Note = $_.note; Inventory = $layout.inventory.($_.folder); Files = $null }
})

foreach ($p in @($BuiltExe, $FomodDir, $PackDir, $OutDir) + @($Parts | ForEach-Object { $_.Source })) { Assert-Inside $p }
Assert-Path $BuiltExe 'Built exe'
foreach ($part in $Parts) {
    # every build takes the engine part and the core part: neither is staged empty
    if (@($EngineMod, $CoreMod) -contains $part.Folder) { Assert-Path $part.Source "$($part.Folder) gamedata" }
    if ($part.Readme) { Assert-Path (Join-Path $PackDir $part.Readme) "packaging\$($part.Readme)" }
}
Assert-Path (Join-Path $FomodDir 'ModuleConfig.xml') 'fomod\ModuleConfig.xml'
Assert-Path (Join-Path $FomodDir 'info.xml') 'fomod\info.xml'
Assert-Path $ProtocolHeader 'coop_protocol.h'

# --- the exe: a complete PE file, not one the linker is still writing
$exe = Get-Item -LiteralPath $BuiltExe
$head = New-Object byte[] 2
$fs = [System.IO.File]::OpenRead($exe.FullName)
try { [void]$fs.Read($head, 0, 2) } finally { $fs.Close() }
if ($head[0] -ne 0x4D -or $head[1] -ne 0x5A) { throw "Not an exe (no MZ header): $BuiltExe" }
if (-not $Force) {
    if ($exe.Length -lt 8MB) { throw "Exe is only $([math]::Round($exe.Length / 1MB, 1)) MB - a build still running? (-Force to pack anyway)" }
    $age = (Get-Date) - $exe.LastWriteTime
    if ($age.TotalSeconds -lt 60) { throw "Exe was written $([int]$age.TotalSeconds) s ago - a build still running? (-Force to pack anyway)" }
}

# The zero-terminated version literal identifies the build independently of window titles and crash messages.
$packageBuild = [int]($Version.Split('.')[1])
$dual = $packageBuild -ge $layout.dual_renderer_build
if ($dual -and $EngineBuild -and $EngineBuild -ne "$packageBuild") {
    throw "-EngineBuild cannot override a dual-renderer package. Both executables must be stamped b$packageBuild."
}
$latin1 = [System.Text.Encoding]::GetEncoding(28591)   # one char per byte
$stamps = @([regex]::Matches($latin1.GetString([System.IO.File]::ReadAllBytes($exe.FullName)), 'RayLink Engine (b[1-9][0-9]*|dev)\x00') |
    ForEach-Object { $_.Groups[1].Value } | Sort-Object -Unique)
if ($stamps.Count -gt 1) { throw "Exe names more than one RayLink Engine build ($($stamps -join ', ')): $BuiltExe" }
$engineLabel = if ($stamps.Count -eq 1) { $stamps[0] } else { '' }
switch -Regex ($EngineBuild) {
    '^$' { $wantLabel = "b$packageBuild"; break }
    '^any$' { $wantLabel = ''; break }
    '^dev$' { $wantLabel = 'dev'; break }
    '^[1-9][0-9]*$' { $wantLabel = "b$EngineBuild"; break }
    default { throw "-EngineBuild must be a build number, dev or any (got '$EngineBuild')" }
}
if ($wantLabel -and $engineLabel -ne $wantLabel) {
    $has = if ($engineLabel) { "RayLink Engine $engineLabel" } else { 'no RayLink Engine build stamp (an exe from before build 28?)' }
    if ($dual) { throw "Exe says $has. Build both renderers with stamp $wantLabel for $Version." }
    throw ("Exe says $has, package $Version needs RayLink Engine $wantLabel ($BuiltExe). Number the build: " +
        "python tools\ci_sync.py --build $packageBuild, then MSBuild in engine-ci; or pass -EngineBuild <n> to pack " +
        "another build's exe on purpose (scripts-only build).")
}
$engineName = if ($engineLabel) { "RayLink Engine $engineLabel" } else { 'RayLink Engine (exe without a build stamp)' }

# --- facts for the release text
$protocol = (Select-String -LiteralPath $ProtocolHeader -Pattern 'kProtocolVersion\s*=\s*(\d+)' | Select-Object -First 1).Matches[0].Groups[1].Value
function Git-Describe([string]$Dir) {
    $git = Get-Command git -ErrorAction SilentlyContinue
    if (-not $git) { return 'unknown (no git)' }
    $sha = (& git -C $Dir rev-parse --short HEAD 2>$null)
    if (-not $sha) { return 'unknown' }
    $dirty = (& git --no-optional-locks -C $Dir status --porcelain --untracked-files=no 2>$null)
    if ($dirty) { return "$sha + uncommitted changes" }
    return "$sha"
}
$engineCommit = Git-Describe (Join-Path $Root 'engine')
$projectCommit = Git-Describe $Root
$exeHash = (Get-FileHash -LiteralPath $exe.FullName -Algorithm SHA256).Hash.ToLowerInvariant()

# release.py checks the exact renderer pair and pinned runtime before touching an existing archive.
$rendererReader = 'import sys; sys.path.insert(0, sys.argv[1]); import release; sys.exit(release.package_renderers(*sys.argv[2:]))'
$variant = if ($Nvidia) { 'nvidia' } else { 'standard' }
$payload = @(& $Python.Source -I -B -c $rendererReader $PSScriptRoot $packageBuild $exeHash $variant) -join ' '
if ($LASTEXITCODE -ne 0) { throw "Renderer package refused: $payload" }
$extraFiles = $payload | ConvertFrom-Json
$extraNotes = ''

# --- staging
$name = "anomaly-coop-$Version"
$stage = Join-Path $OutDir "_stage\$name"
$zip = Join-Path $OutDir "$name.zip"
Assert-Inside $stage
Assert-Inside $zip
$madeOutDir = -not (Test-Path -LiteralPath $OutDir)
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null

# The stage goes once the archive is checked and when the package is refused (unless -KeepStage); _stage\ and an output
# folder this run made go with it while empty, so a refused package leaves nothing behind.
function Remove-Stage {
    Remove-Item -LiteralPath $stage -Recurse -Force
    $stageRoot = Join-Path $OutDir '_stage'
    if ((Test-Path -LiteralPath $stageRoot) -and -not (Get-ChildItem -LiteralPath $stageRoot -Force)) { Remove-Item -LiteralPath $stageRoot -Force }
    if ($madeOutDir -and -not (Get-ChildItem -LiteralPath $OutDir -Force)) { Remove-Item -LiteralPath $OutDir -Force }
}

function Copy-Tree([string]$From, [string]$To, $Inventory) {
    foreach ($rel in $Inventory.included) {
        $dst = Join-Path $To $rel
        $dstDir = Split-Path -Parent $dst
        if (-not (Test-Path -LiteralPath $dstDir)) { New-Item -ItemType Directory -Force -Path $dstDir | Out-Null }
        Copy-Item -LiteralPath (Join-Path $From $rel) -Destination $dst -Force
    }
    return [pscustomobject]@{ Count = $Inventory.included.Count; Skipped = $Inventory.skipped }
}

# every part: gamedata\ from its project folder (an empty gamedata\ folder while that folder is absent: the part's place
# is ready before its files are) and the readme its row names
foreach ($part in $Parts) {
    $partData = Join-Path $stage "$($part.Folder)\gamedata"
    New-Item -ItemType Directory -Force -Path $partData | Out-Null
    if (Test-Path -LiteralPath $part.Source) {
        $part.Files = Copy-Tree $part.Source $partData $part.Inventory
    } else {
        $part.Files = [pscustomobject]@{ Count = 0; Skipped = (New-Object System.Collections.Generic.List[string]) }
    }
    if ($part.Readme) { Copy-Item -LiteralPath (Join-Path $PackDir $part.Readme) -Destination (Join-Path $stage "$($part.Folder)\$($part.Readme)") -Force }
}
# the engine part also carries the exe
New-Item -ItemType Directory -Force -Path (Join-Path $stage "$EngineMod\bin") | Out-Null
Copy-Item -LiteralPath $exe.FullName -Destination (Join-Path $stage "$EngineMod\bin\$ExeName") -Force

foreach ($file in $extraFiles) {
    Assert-Inside $file.source
    $target = Join-Path $stage $file.destination
    Assert-Inside $target
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
    Copy-Item -LiteralPath $file.source -Destination $target -Force
    if ($file.digest) {
        $extraNotes += "runtime       $($file.destination)  sha256 $($file.digest)`n"
    }
}

# fomod: ModuleConfig as is, info.xml with this version
New-Item -ItemType Directory -Force -Path (Join-Path $stage 'fomod') | Out-Null
Copy-Item -LiteralPath (Join-Path $FomodDir 'ModuleConfig.xml') -Destination (Join-Path $stage 'fomod\ModuleConfig.xml') -Force
$utf8 = New-Object System.Text.UTF8Encoding($false)
$info = [System.IO.File]::ReadAllText((Join-Path $FomodDir 'info.xml'), $utf8)
$info = [regex]::Replace($info, '<Version>[^<]*</Version>', "<Version>$Version</Version>")
[System.IO.File]::WriteAllText((Join-Path $stage 'fomod\info.xml'), $info, $utf8)

# readmes
foreach ($r in @('readme_eng.txt', 'readme_rus.txt')) {
    $src = Join-Path $PackDir $r
    if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src -Destination (Join-Path $stage $r) -Force }
}

# --- which builds each part goes into: raylink_parts.txt in the Core part tells the launcher, which installs the "*"
# parts and the parts of the chosen build and never another build's part (a plain Anomaly install takes the "*" parts
# only).
# tools\release.py parts_text is the one writer of that text and verify compares the archive's file with it; write_parts
# gives every top-level part folder of the stage its line from tools\sets.txt. A declaration it refuses or a part it
# cannot place refuses the package: a guessed line would hand one build's set to another build.
$partsWriter = 'import sys; sys.path.insert(0, sys.argv[1]); import release; sys.exit(release.write_parts(sys.argv[2]))'
$partsSaid = @(& $Python.Source -I -B -c $partsWriter $PSScriptRoot $stage) -join ' '
if ($LASTEXITCODE -ne 0) {
    if (-not $KeepStage) { Remove-Stage }
    throw "tools\release.py refused the package: $partsSaid"
}

# release text
$built = $exe.LastWriteTime.ToString('yyyy-MM-dd HH:mm')
$partNames = @($Parts | ForEach-Object { if ($_.Note) { "$($_.Folder) ($($_.Note))" } else { $_.Folder } }) -join ', '
$partFiles = @($Parts | ForEach-Object { "$($_.Folder)\gamedata $($_.Files.Count)" }) -join ', '
$release = @"
Anomaly Coop $Version

protocol      $protocol
engine        $engineName, commit $engineCommit (xray-monolith fork, built $built)
project       $projectCommit
exe           $EngineMod\bin\$ExeName  $([math]::Round($exe.Length / 1MB, 1)) MB  sha256 $exeHash
${extraNotes}parts         $($Parts.Count) MO2 mods, one installer run per part: $partNames
files         $partFiles
packed        $((Get-Date).ToString('yyyy-MM-dd HH:mm'))
game          S.T.A.L.K.E.R. Anomaly 1.5.3 (also G.A.M.M.A.); every player of a session needs this same version.
not included  MCM, FDDA, xrMPE NPC animations (optional, separate mods - see readme)
"@
[System.IO.File]::WriteAllText((Join-Path $stage 'anomaly-coop-release.txt'), $release.Replace("`r`n", "`n").Replace("`n", "`r`n"), $utf8)

# --- zip with "/" entry names
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
$stream = [System.IO.File]::Open($zip, [System.IO.FileMode]::CreateNew)
$archive = New-Object System.IO.Compression.ZipArchive($stream, [System.IO.Compression.ZipArchiveMode]::Create)
$entries = 0
try {
    Get-ChildItem -LiteralPath $stage -Recurse -File -Force | Sort-Object FullName | ForEach-Object {
        $rel = $_.FullName.Substring($stage.Length + 1).Replace('\', '/')
        $entry = $archive.CreateEntry($rel, [System.IO.Compression.CompressionLevel]::Optimal)
        $entry.LastWriteTime = $_.LastWriteTime
        $out = $entry.Open()
        $in = [System.IO.File]::OpenRead($_.FullName)
        try { $in.CopyTo($out) } finally { $in.Close(); $out.Close() }
        $script:entries++
    }
    # empty folders (e.g. the gamedata/ of a part whose project folder is absent) become directory entries
    Get-ChildItem -LiteralPath $stage -Recurse -Directory | Sort-Object FullName | ForEach-Object {
        if (-not (Get-ChildItem -LiteralPath $_.FullName -Force)) {
            $rel = $_.FullName.Substring($stage.Length + 1).Replace('\', '/') + '/'
            [void]$archive.CreateEntry($rel)
            $script:entries++
        }
    }
} finally {
    $archive.Dispose()
    $stream.Close()
}

# --- check what was written
$check = [System.IO.Compression.ZipFile]::OpenRead($zip)
try {
    $names = @($check.Entries | ForEach-Object { $_.FullName })
} finally { $check.Dispose() }
$musts = @('fomod/ModuleConfig.xml', 'fomod/info.xml', "$EngineMod/bin/$ExeName",
           "$CoreMod/gamedata/scripts/coop_main.script", $layout.parts_file, 'anomaly-coop-release.txt') +
    @($Parts | Where-Object { $_.Readme } | ForEach-Object { "$($_.Folder)/$($_.Readme)" })
foreach ($must in $musts) {
    if ($names -notcontains $must) { throw "Archive misses $must" }
}
foreach ($part in $Parts) {
    $prefix = "$($part.Folder)/gamedata/"
    if (-not @($names | Where-Object { $_.StartsWith($prefix, [System.StringComparison]::Ordinal) }).Count) { throw "Archive misses $prefix" }
}
if (@($names | Where-Object { $_ -match '\\' }).Count -gt 0) { throw 'Archive has backslash entry names' }

if ($extraFiles) {
    $checked = @(& $Python.Source -I -B -c $rendererReader $PSScriptRoot $packageBuild $exeHash $variant $zip) -join ' '
    if ($LASTEXITCODE -ne 0) {
        Remove-Item -LiteralPath $zip -Force
        if (-not $KeepStage) { Remove-Stage }
        throw "Renderer archive refused: $checked"
    }
}
if (-not $KeepStage) { Remove-Stage }

$skippedAll = @($Parts | ForEach-Object { $_.Files.Skipped })
Write-Host "Packed $zip"
Write-Host ("  {0} entries, {1:N1} MB; protocol {2}; {3}, engine {4}; project {5}" -f $names.Count, ((Get-Item -LiteralPath $zip).Length / 1MB), $protocol, $engineName, $engineCommit, $projectCommit)
Write-Host ("  exe {0:N1} MB; files: {1}" -f ($exe.Length / 1MB), $partFiles)
Write-Host "  $partsSaid"
if ($skippedAll.Count -gt 0) { Write-Host ("  left out: {0}" -f ($skippedAll -join ', ')) }
