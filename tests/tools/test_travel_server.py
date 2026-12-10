"""Check the dedicated travel probe uses the normal S7 trip and arrival paths."""
from conftest import ROOT


def test_server_travel_measures_only_confirmed_player_transitions():
    tools = ROOT / "tools/stand"
    creator = (tools / "creator10_server.ps1").read_text(encoding="utf-8")
    helpers = (tools / "ms_crash_server.ps1").read_text(encoding="utf-8")
    lua = (tools / "coop_zz_s7.script").read_text(encoding="utf-8")

    assert "[ValidateRange(2, 1000)][int]$Rounds" in creator
    assert "if ($measured) { 2 * $Rounds } else { 10 }" in creator
    assert "Exe = Join-Path $standPath 'bin\\AnomalyCoopDX11AVX.exe'" in helpers
    assert "Start-StandServer -Stand $Context.Stand -Exe $Context.Exe" in helpers
    assert "AnomalyCoopDX12AVX.exe" in helpers and "RAYLINK_TRAVEL_TIMINGS" in creator

    arrival = lua.index('elseif map == goal then')
    arrived = lua.index('travel_marker(run, step, source, goal, "arrived")')
    begin = lua.index('travel_marker(run, step, source, goal, "begin")')
    request = lua.index("if not travel(goal)", begin)
    assert arrival < arrived < begin < request
    validate = helpers.index("Assert-S7Player $new $Player $Trip.Goal")
    identity = helpers.index("[travel-map]", validate)
    assert "Get-S7MapProcess $Context $new -ActiveSlot" in helpers[validate:identity]


def test_server_travel_archives_guarded_logs_before_analysis():
    tools = ROOT / "tools/stand"
    creator = (tools / "creator10_server.ps1").read_text(encoding="utf-8")
    helpers = (tools / "ms_crash_server.ps1").read_text(encoding="utf-8")

    assert "if ($measured -and -not $env:RAYLINK_S7_GUARD_CLAIM)" in creator
    archive = helpers.index("New-StandClaimFile -Path $tagClaim")
    cleanup = helpers.index("Remove-S7OldRuns $standPath", archive)
    assert archive < cleanup
    assert "Write-StandLines -Path $Context.TravelMapLog" in helpers
    logs = helpers.index("Save-S7Logs $ctx")
    analysis = helpers.index("--rounds $ctx.TravelRounds --map-log $ctx.TravelMapLog $playerLog")
    exit_check = helpers.index("if ($LASTEXITCODE -ne 0)", analysis)
    assert logs < analysis < exit_check < helpers.index('Write-Host "$Name`: PASS"', exit_check)


def test_interrupted_guard_archives_before_removal_and_preserves_failed_archives(work):
    import shutil
    import subprocess

    import pytest

    powershell = shutil.which("powershell")
    if powershell is None:
        pytest.skip("Windows PowerShell required")

    tools = work / "tools"
    scenarios = tools / "stand"
    scenarios.mkdir(parents=True)
    for name in ("run_guarded.ps1", "ms_crash_server.ps1"):
        shutil.copyfile(ROOT / "tools/stand" / name, scenarios / name)
    shutil.copyfile(ROOT / "tools/stand_common.ps1", tools / "stand_common.ps1")
    code = r"""
$ErrorActionPreference = 'Stop'
. (Join-Path $PWD 'tools/stand_common.ps1')
New-Item -ItemType Directory -Path $script:StandDir -Force | Out-Null
$tokens = $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $script:ScenarioDir 'run_guarded.ps1'), [ref]$tokens, [ref]$errors)
foreach ($fn in $ast.FindAll({param($n)
    $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Clear-S7GuardClaim'
}, $false)) { . ([scriptblock]::Create($fn.Extent.Text)) }

foreach ($case in @('normal', 'good', 'failed', 'child', 'invalid')) {
    $stand = Join-Path $PWD "fixture_$case"
    $prefix = if ($case -in @('normal', 'invalid')) { 'zz_s7_' } else { 'zz_s7travel_' }
    $leaf = $prefix + [Guid]::NewGuid().ToString('N').Substring(0, 12)
    $run = Join-Path $stand $leaf
    $log = Join-Path $run "s7move/logs/xray_$($env:USERNAME).log"
    Write-StandText -Path $log -Text "player evidence $case" -Encoding ([Text.Encoding]::ASCII)
    $claim = Join-Path $script:StandDir "$case.claim"
    $retain = Join-Path $script:StandDir "$leaf.travel-preserve"
    $owner = "$leaf 1234"
    if ($case -ne 'normal') {
        New-StandClaimFile -Path $retain
        $owner += " $case"
    }
    Write-StandText -Path $claim -Text $owner -Encoding ([Text.Encoding]::ASCII)
    $out = Join-Path $script:StandDir "${case}_travel_server_s7move.log"
    if ($case -eq 'failed') { New-Item -ItemType Directory -Path $out | Out-Null }
    if ($case -eq 'child') {
        New-StandClaimFile -Path (Join-Path $script:StandDir "$leaf.travel-child-archive")
        Write-StandText -Path $out -Text 'previous archive' -Encoding ([Text.Encoding]::ASCII)
    }
    $errorText = $null
    try { Clear-S7GuardClaim $stand $claim } catch { $errorText = "$_" }
    if ($case -eq 'normal') {
        if ($errorText -or (Test-Path $run) -or (Test-Path $out)) {
            throw "ordinary cleanup changed: $errorText"
        }
    } elseif ($case -eq 'invalid') {
        if (-not $errorText -or -not (Test-Path $log) -or (Test-Path $out)) {
            throw 'guard accepted a tagged claim for a legacy run'
        }
    } elseif ($case -eq 'child') {
        if ($errorText -or -not (Test-Path $retain) -or (Get-Content $out -Raw) -ne 'previous archive' -or
            (Get-Content $log -Raw) -ne 'player evidence child') {
            throw "guard overwrote the child archive or removed its originals: $errorText"
        }
    } elseif ($case -eq 'good') {
        if ($errorText -or (Test-Path $run) -or (Test-Path $retain) -or (Get-Content $out -Raw) -ne 'player evidence good') {
            throw "guard did not archive before removal: $errorText"
        }
    } elseif (-not $errorText -or -not (Test-Path $retain) -or (Get-Content $log -Raw) -ne 'player evidence failed') {
        throw 'archive failure did not preserve the original and the protection marker'
    }
}

# The shared stand is also used by other copies with no marker in their own history.
. (Join-Path $script:ScenarioDir 'ms_crash_server.ps1') -DefinitionsOnly
$shared = Join-Path $PWD 'shared'
$prior = Join-Path $shared 'zz_s7_0123456789ab'
$measured = Join-Path $shared 'zz_s7travel_0123456789ab'
$unknown = Join-Path $shared 'zz_s7_unrecognized'
foreach ($dir in @($prior, $measured, $unknown)) {
    Write-StandText -Path (Join-Path $dir 'evidence.log') -Text 'original' -Encoding ([Text.Encoding]::ASCII)
}
Remove-S7OldRuns $shared
if ((Test-Path $prior) -or (Get-Content (Join-Path $measured 'evidence.log') -Raw) -ne 'original' -or
    (Get-Content (Join-Path $unknown 'evidence.log') -Raw) -ne 'original') {
    throw 'legacy run cleanup crossed the measured or unknown directory boundary'
}
"""
    result = subprocess.run(
        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", code],
        cwd=work, text=True, capture_output=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
