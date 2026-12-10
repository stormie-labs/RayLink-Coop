"""Check the dedicated travel probe uses the normal S7 trip and arrival paths."""
from conftest import ROOT


def test_server_travel_measures_only_confirmed_player_transitions():
    tools = ROOT / "tools/stand"
    creator = (tools / "creator10_server.ps1").read_text(encoding="utf-8")
    helpers = (tools / "ms_crash_server.ps1").read_text(encoding="utf-8")
    lua = (tools / "coop_zz_s7.script").read_text(encoding="utf-8")

    assert "[ValidateRange(2, 1000)][int]$Rounds" in creator
    assert "if ($measured) { 2 * $Rounds } else { 10 }" in creator
    assert "$serverExe = if ($travelTiming)" in helpers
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

    assert "if ($measured)" in creator and "$env:RAYLINK_S7_TRAVEL_ROOT" in creator
    archive = helpers.index("New-StandClaimFile -Path $tagClaim")
    cleanup = helpers.index("Remove-S7OldRuns $standPath", archive)
    assert archive < cleanup
    assert "Write-StandLines -Path $Context.TravelMapLog" in helpers
    logs = helpers.index("Save-S7Logs $ctx")
    analysis = helpers.index("--rounds $ctx.TravelRounds --map-log $ctx.TravelMapLog $playerLog")
    exit_check = helpers.index("if ($LASTEXITCODE -ne 0)", analysis)
    assert logs < analysis < exit_check < helpers.index('Write-Host "$Name`: PASS"', exit_check)


def test_server_travel_root_is_bound_by_guard_and_consumed_once():
    tools = ROOT / "tools/stand"
    guard = (tools / "run_guarded.ps1").read_text(encoding="utf-8")
    creator = (tools / "creator10_server.ps1").read_text(encoding="utf-8")
    helpers = (tools / "ms_crash_server.ps1").read_text(encoding="utf-8")

    assert "&&" not in guard
    assert "$Script -cne 'creator10_server.ps1'" in guard
    assert '$ScriptArgs = "-Rounds $ServerTravelRounds -Tag $ServerTravelTag"' in guard
    assert "$Stand = $env:RAYLINK_S7_TRAVEL_ROOT" in creator
    check_tag = guard.index("Server travel tag already used")
    reserve = guard.index("New-Item -ItemType Directory -Path $travelDirectory -ErrorAction Stop")
    assert check_tag < reserve
    assert "} else {\n        foreach ($old in @($outPath, $errPath))" in guard
    assert "RAYLINK_S7_TRAVEL_ROOT" in guard and "RAYLINK_S7_TRAVEL_ROOT" in creator
    verify = helpers.index("Assert-S7TravelStand $standPath")
    consume = helpers.index("New-StandClaimFile -Path (Join-Path $standPath 'travel_server.started')")
    assert verify < consume < helpers.index("Remove-S7OldRuns $standPath", consume)
    assert "Get-StandSha256 $file" in helpers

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


def test_server_travel_preflight_rejects_escaping_aliases_and_reuse(work):
    import hashlib
    import json
    import shutil
    import subprocess

    import pytest

    powershell = shutil.which("powershell")
    if powershell is None:
        pytest.skip("Windows PowerShell required")
    tools = work / "tools"
    scenarios = tools / "stand"
    scenarios.mkdir(parents=True)
    for name in ("ms_crash_server.ps1", "inventory_patches_prepare.py", "run_guarded.ps1"):
        shutil.copyfile(ROOT / "tools/stand" / name, scenarios / name)
    shutil.copyfile(ROOT / "tools/stand_common.ps1", tools / "stand_common.ps1")
    temp = work / "temp"
    stand = temp / "server-s05-spaced fixture"
    for name in ("bin", "appdata", "appdata_t", "appdata_server", "gamedata/scripts", "gamedata/configs"):
        (stand / name).mkdir(parents=True)
    inputs = {"bin/AnomalyCoopDX12AVX.exe": b"test binary", "bin/amd_fidelityfx_dx12.dll": b"fixture DLL"}
    resources = work / "resources"
    targets = {}
    for name in ("db", "gamedata/anims", "gamedata/db", "gamedata/levels",
                 "gamedata/meshes", "gamedata/Sounds", "gamedata/textures"):
        target = resources / name
        target.mkdir(parents=True)
        targets[name] = str(target.resolve())
        result = subprocess.run(
            [powershell, "-NoProfile", "-Command",
             f"New-Item -ItemType Junction -Path '{stand / name}' -Target '{target}'"],
            cwd=work, text=True, capture_output=True, timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
    for suffix in ("", "_t", "_server"):
        profile = "appdata" + suffix
        inputs[f"{profile}/user.ltx"] = b"fixture"
        inputs[f"fsgame{suffix}.ltx"] = (
            f"$app_data_root$ = true | false | $fs_root$ | {profile}\\n"
            "$logs$ = true | false | $app_data_root$ | logs\\n"
            "$game_saves$ = true | false | $app_data_root$ | savedgames\\n"
            "$game_data$ = true | false | $fs_root$ | gamedata\\n"
            "$game_config$ = true | false | $game_data$ | configs\\n"
            "$game_scripts$ = true | false | $game_data$ | scripts\\n"
        ).replace("\\n", "\\\n").encode("ascii")
    inputs["gamedata/configs/axr_options.ltx"] = b"fixture options"
    manifest = stand / "server_travel.inputs.json"
    for name, body in inputs.items():
        (stand / name).write_bytes(body)
    probe = scenarios / "coop_zz_s7.script"
    probe.write_bytes(b"fixture probe")
    script = stand / "gamedata/scripts/Coop_Mode.script"
    script.write_bytes(b"fixture mode")
    lua_report = stand / "server_travel.lua.json"
    hashes = {name: hashlib.sha256(body).hexdigest() for name, body in inputs.items()}
    for profile in ("appdata", "appdata_server", "appdata_t"):
        hashes[f"{profile}/axr_options.ltx"] = None
    hashes["probe_sha256"] = hashlib.sha256(probe.read_bytes()).hexdigest()
    lua_report.write_text(json.dumps({
        "files": {"gamedata/scripts/Coop_Mode.script": {"sha256": hashlib.sha256(script.read_bytes()).hexdigest()}},
        "runtime_probe": {"source_sha256": hashes["probe_sha256"]},
    }), encoding="ascii")
    hashes["resource_junctions"] = targets
    hashes[lua_report.name] = hashlib.sha256(lua_report.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(hashes), encoding="ascii")

    def preflight():
        return subprocess.run(
            [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
             f". '{scenarios / 'ms_crash_server.ps1'}' -DefinitionsOnly; Assert-S7TravelStand '{stand}'"],
            cwd=work, text=True, capture_output=True, timeout=30,
        )

    valid = preflight()
    assert valid.returncode == 0, valid.stdout + valid.stderr
    dll = stand / "bin/amd_fidelityfx_dx12.dll"
    dll.write_bytes(b"replaced fixture DLL")
    replaced_dll = preflight()
    assert replaced_dll.returncode != 0 and "amd_fidelityfx_dx12.dll" in replaced_dll.stderr
    dll.write_bytes(inputs["bin/amd_fidelityfx_dx12.dll"])
    link = stand / "db"
    link.rmdir()
    wrong_target = work / "other-resources"
    wrong_target.mkdir()
    for target in (wrong_target, resources / "db"):
        result = subprocess.run(
            [powershell, "-NoProfile", "-Command", f"New-Item -ItemType Junction -Path '{link}' -Target '{target}'"],
            cwd=work, text=True, capture_output=True, timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        if target == wrong_target:
            wrong = preflight()
            assert wrong.returncode != 0 and "resource junction" in wrong.stderr
            link.rmdir()
    config = stand / "fsgame_server.ltx"
    config.write_bytes(inputs[config.name].replace(b"$logs$", b" $logs$"))
    original_hash = hashes[config.name]
    hashes[config.name] = hashlib.sha256(config.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(hashes), encoding="ascii")
    indented = preflight()
    assert indented.returncode != 0 and "first column" in indented.stderr
    config.write_bytes(inputs[config.name].replace(b"\n", b" | *.ltx\n", 1))
    hashes[config.name] = hashlib.sha256(config.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(hashes), encoding="ascii")
    filtered = preflight()
    assert filtered.returncode != 0 and "four fields" in filtered.stderr
    config.write_bytes(inputs[config.name])
    hashes[config.name] = original_hash
    manifest.write_text(json.dumps(hashes), encoding="ascii")
    script.unlink()
    incomplete = preflight()
    assert incomplete.returncode != 0 and "Lua file set" in incomplete.stderr
    script.write_bytes(b"fixture mode")
    probe.write_bytes(b"replaced probe")
    replaced = preflight()
    assert replaced.returncode != 0 and "probe hash" in replaced.stderr
    probe.write_bytes(b"fixture probe")
    original_report = lua_report.read_bytes()
    lua_report.write_bytes(original_report + b" ")
    tampered = preflight()
    assert tampered.returncode != 0 and "Lua report hash" in tampered.stderr
    lua_report.write_bytes(original_report)
    unexpected_options = stand / "appdata_server/axr_options.ltx"
    unexpected_options.write_bytes(b"unexpected profile seed")
    seed = preflight()
    assert seed.returncode != 0 and "seed options changed" in seed.stderr
    unexpected_options.unlink()
    archive = temp / "stand"
    archive.mkdir()
    out = archive / "fixture.out"
    err = archive / "fixture.out.err"
    out.write_bytes(b"prior output")
    err.write_bytes(b"prior errors")
    (archive / "known_travel_server_tag.claim").touch()
    reused_tag = subprocess.run(
        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(scenarios / "run_guarded.ps1"),
         "-Script", "creator10_server.ps1", "-Out", out.name, "-OutDir", str(archive), "-Stand", str(stand),
         "-ServerTravelRounds", "2", "-ServerTravelTag", "known"],
        cwd=work, text=True, capture_output=True, timeout=30,
    )
    assert reused_tag.returncode != 0 and "tag already used: known" in reused_tag.stderr
    assert out.read_bytes() == b"prior output"
    assert err.read_bytes() == b"prior errors"
    ambiguous_tag = subprocess.run(
        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(scenarios / "run_guarded.ps1"),
         "-Script", "creator10_server.ps1", "-Out", out.name, "-OutDir", str(archive), "-Stand", str(stand),
         "-ServerTravelRounds", "2", "-ServerTravelTag", "known_TrAvEl_SeRvEr_another"],
        cwd=work, text=True, capture_output=True, timeout=30,
    )
    assert ambiguous_tag.returncode != 0 and "reserved tag separator" in ambiguous_tag.stderr
    assert len(list(archive.iterdir())) == 3

    (stand / "travel_server.started").touch()
    consumed = preflight()
    assert consumed.returncode != 0 and "unused disposable copy" in consumed.stderr
    (stand / "travel_server.started").unlink()
    file = stand / "fsgame_server.ltx"
    original = file.read_bytes()
    escaped = original + b"$bad$ = true | false | $fs_root$ | ..\\outside\n"
    file.write_bytes(escaped)
    # A mutable hash manifest alone must never authorize an escaping filesystem alias.
    hashes = json.loads(manifest.read_text(encoding="ascii"))
    hashes[file.name] = hashlib.sha256(escaped).hexdigest()
    manifest.write_text(json.dumps(hashes), encoding="ascii")
    invalid = preflight()
    assert invalid.returncode != 0 and "isolation checks" in invalid.stderr
