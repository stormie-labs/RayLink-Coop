# Use a complete disposable GAMMA copy under the repository temp folder, with fsgame.ltx,
# appdata/user.ltx, gamedata and the test exe. -Prepared uses the isolated copy created by
# inventory_patches_prepare.py, retaining its seven validated resource junctions.
# Example: tools\stand\inventory_patches.ps1 -Stand $standCopy -NoSound
param(
    [Parameter(Mandatory = $true)][string]$Stand,
    [ValidatePattern('^[a-zA-Z0-9._-]+\.exe$')][string]$Exe = 'AnomalyCoopDX12AVX.exe',
    [ValidateRange(60, 1800)][int]$TimeoutS = 600,
    [switch]$NoSound,
    [switch]$Prepared,
    [string]$Reference,
    [string]$Resources,
    [string]$FsTemplate,
    [switch]$PlanOnly
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
$sourceRoot = (Get-StandFullPath $Stand).TrimEnd('\')
$tempRoot = Get-StandFullPath (Join-Path $PSScriptRoot '..\..\temp')
if ($sourceRoot -eq $tempRoot -or (Test-StandForeignPath $sourceRoot $tempRoot)) {
    throw 'The disposable GAMMA copy must be under the repository temp folder.'
}
Assert-NoJunction -Dir $sourceRoot
if ($Prepared) {
    if (-not ($Reference -and $Resources -and $FsTemplate)) {
        throw '-Prepared requires -Reference, -Resources and -FsTemplate.'
    }
    python -B (Join-Path $PSScriptRoot 'inventory_patches_prepare.py') $sourceRoot --check `
        --reference $Reference --resources $Resources --fs-template $FsTemplate
    if ($LASTEXITCODE) { throw 'Prepared stand validation failed.' }
}

$plan = foreach ($fixture in @('empty', 'same', 'mixed')) {
    $fs = "fsgame_inventory_$fixture.ltx"
    $arguments = "-fsltx $fs -zz_inventory_patches $fixture -silent_error_mode"
    if ($NoSound) { $arguments += ' -nosound' }
    [pscustomobject]@{
        Fixture = $fixture
        Fs = $fs
        Appdata = "appdata_inventory_$fixture"
        Arguments = "$arguments -start server(all/single/alife/new) client(localhost)"
    }
}

function Assert-InventoryGameIdle([int]$ProbeId = 0) {
    foreach ($running in Get-Process -Name 'Anomaly*', 'RayLinkServer*' -ErrorAction SilentlyContinue) {
        if ($running.Id -ne $ProbeId) { throw 'Another game or server is running.' }
    }
}

function Assert-InventoryResult([string]$Path, [string]$Fixture, [Text.Encoding]$Encoding) {
    $log = (Read-StandLogLines $Path $Encoding) -join [Environment]::NewLine
    if ($log -notmatch "\[inventory-patches\] done fixture=$Fixture items=" -or
        $log -match '\[inventory-patches\] error=|SCRIPT(?: RUNTIME)? ERROR|FATAL ERROR') {
        throw "Inventory probe failed for $Fixture, see $Path"
    }
}

if ($PlanOnly) {
    $plan | ForEach-Object { Write-Output $_.Arguments }
    return
}

Assert-InventoryGameIdle
$sourceExe = Join-Path $sourceRoot "bin\$Exe"
if (-not (Test-Path -LiteralPath $sourceExe -PathType Leaf)) { throw "No stand executable: $sourceExe" }
$standRoot = $sourceRoot
if (-not $Prepared) {
    $standRoot = Join-Path $tempRoot ('gamma-inventory-' + [Guid]::NewGuid().ToString('N'))
    Copy-StandTree -From $sourceRoot -To $standRoot -ExcludeDirs @(
        'savedgames', 'logs', 'raylink', 'screenshots', 'appdata_*'
    ) -ExcludeFiles @('coop_player.key', 'coop_zz_*.script', 'fsgame_inventory_*.ltx')
}
Write-Host "Disposable run and logs: $standRoot"
$exePath = Join-Path $standRoot "bin\$Exe"
$scripts = Join-Path $standRoot 'gamedata\scripts'
$options = Join-Path $standRoot 'gamedata\configs\axr_options.ltx'
$probe = Join-Path $scripts 'coop_zz_inventory_patches.script'
foreach ($folder in @((Split-Path $exePath), $scripts, (Split-Path $options), (Join-Path $standRoot 'appdata'))) {
    Assert-NoJunction -Dir $folder
}
if (-not (Test-Path -LiteralPath $exePath -PathType Leaf)) { throw "No stand executable: $exePath" }
$kit = Get-StandStartKit (Join-Path $standRoot 'gamedata\configs\items\settings\new_game_loadouts.ltx') 'stalker'
if (-not $kit.Loadout) { throw 'No GAMMA stalker start kit in the stand.' }

# Atomically claim this fresh path before writing settings; even failed attempts cannot overwrite a run.
New-StandClaimFile -Path (Join-Path $standRoot 'inventory_patches.started')

$encoding = [Text.Encoding]::GetEncoding(1251)
$settings = if (Test-Path -LiteralPath $options -PathType Leaf) { [IO.File]::ReadAllText($options, $encoding) } else { '' }
$settings = $settings -replace '(?im)^\s*\[character_creation\][^\r\n]*(?:\r?\n(?!\s*\[)[^\r\n]*)*', ''
$settings += [Environment]::NewLine + (@(
    '[character_creation]', 'new_game_difficulty = 1', 'new_game_economy = 1', 'new_game_economy_treasure = 1',
    'new_game_story_mode = true', 'new_game_character_name = InventoryTester', 'new_game_faction = stalker',
    "new_game_loadout = $($kit.Loadout)", 'new_game_map = rookie_village'
) -join [Environment]::NewLine)
Copy-StandFile -From (Join-Path $PSScriptRoot 'coop_zz_inventory_patches.script') -To $probe
$summaryArgs = @()
try {
    foreach ($case in $plan) {
        Write-StandText -Path $options -Text $settings -Encoding $encoding
        $profile = New-StandTestProfile $standRoot 'fsgame.ltx' 'appdata' $case.Fs $case.Appdata -ExplicitFsRoot -SeedConfigOnly -EditUser {
            param([string[]]$lines)
            @($lines | Where-Object { $_ -notmatch '^\s*(g_always_active|keypress_on_start|bind\s+inventory)\b' }) +
                'g_always_active on' + 'keypress_on_start off' + 'bind inventory kI'
        }
        $oldOptions = Join-Path $profile.Appdata 'axr_options.ltx'
        Remove-StandFile -Path $oldOptions
        Assert-InventoryGameIdle
        $game = Start-StandServer -Stand $standRoot -Exe $exePath -Arguments $case.Arguments
        try {
            $terminal = Wait-StandLogLine $profile.LogPath '\[inventory-patches\] (?:done fixture=|error=)' `
                ([datetime]::UtcNow.AddSeconds($TimeoutS)) -PollMs 1000 -Processes $game -Check {
                    Assert-InventoryGameIdle $game.Id
                }
            if (-not $terminal) { throw "No result for $($case.Fixture), see $($profile.LogPath)" }
            Assert-InventoryResult $profile.LogPath $case.Fixture $encoding
        } finally {
            Stop-StandClients -Processes @($game)
        }
        Show-StandLogLines $profile.LogPath '\[inventory-patches\]' 20
        $summaryArgs += @("--$($case.Fixture)", $profile.LogPath)
    }
    python -B (Join-Path $PSScriptRoot '..\..\tests\tools\inventory_patches_summary.py') @summaryArgs
    if ($LASTEXITCODE) { throw 'Inventory measurements are incomplete or inconsistent.' }
} finally {
    Remove-StandFile -Path $probe
}
