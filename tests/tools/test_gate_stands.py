"""Gate scenarios, PowerShell helpers and the stand writer policy."""
import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import check_gates as gates
from conftest import ROOT
from gate_support import STAND, ci_build, commit, init, mod_link, sh, untouched, write


@pytest.mark.parametrize(("mode", "scenario", "other_scenario"), [
    ("hostplay", "vehicle_group", "vehicle_server"),
    ("srv", "vehicle_server", "vehicle_group"),
    ("hostplay", "progress_group", "progress_server"),
    ("srv", "progress_server", "progress_group"),
    *[(mode, f"{path}_{own}", f"{path}_{other}")
      for path in ("bolts", "throw", "skinning", "hits", "sidor_board")
      for mode, own, other in (("hostplay", "group", "server"), ("srv", "server", "group"))],
])
def test_scenario_is_required_in_its_own_mode(work, mode, scenario, other_scenario):
    mark_path = work / f"{mode}.ok"
    mod_head, engine_head, exe_hash = "a" * 40, "b" * 40, "c" * 64
    fields = (f"mode={mode}\nmod_head={mod_head}\nengine_head={engine_head}\nexe_source={engine_head}\n"
              f"exe_sha256={exe_hash}\ndirty=0\nstand_extra=0\n")
    other_runs = [name for name in gates.SCENARIOS[mode] if name not in (scenario, other_scenario)]

    for ran in (other_runs, [*other_runs, other_scenario]):
        mark_path.write_text(fields + f"scenarios={','.join(ran)}\n", encoding="utf-8")
        ok, reason = gates.check_mark(mode, work, mod_head, engine_head, exe_hash)
        assert not ok and f"{scenario} did not run" in reason, reason

    mark_path.write_text(fields + f"scenarios={','.join([*other_runs, scenario])}\n", encoding="utf-8")
    ok, reason = gates.check_mark(mode, work, mod_head, engine_head, exe_hash)
    assert ok, reason


def test_stand_runners_list_the_scenarios_the_gate_demands():
    # the marks name the scenarios the runner ran; the gate demands every scenario of tools/stand_<mode>.ps1
    for mode, names in gates.SCENARIOS.items():
        text = (ROOT / "tools" / f"stand_{mode}.ps1").read_text(encoding="utf-8")
        assert tuple(re.findall(r"@\{ Name = '([^']+)'", text)) == names, mode


@pytest.mark.parametrize(("mode", "own", "foreign"), [
    ("hostplay", "progress_group", "progress_server"),
    ("srv", "progress_server", "progress_group"),
])
def test_progress_scenario_runs_only_in_its_own_stand(mode, own, foreign):
    text = (ROOT / "tools" / f"stand_{mode}.ps1").read_text(encoding="utf-8")
    names = re.findall(r"@\{ Name = '([^']+)'", text)
    assert names.count(own) == 1 and foreign not in names


PROGRESS_VERDICT_REPLAY = r"""
param($Path, $Name)
$ErrorActionPreference = 'Stop'
$tokens = $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors -join "`n") }
$main = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.TryStatementAst] -and
    $n.Body.Extent.Text.Contains("Set-ProgressStep 'walk'") }, $false)
$statements = $main.Body.Statements
$start = ($statements | Where-Object { $_.Extent.Text.Contains('client ready map=') } | Select-Object -First 1).Extent.StartOffset
$judge = [scriptblock]::Create($ast.Extent.Text.Substring($start, $main.Body.Extent.EndOffset - 1 - $start))
. ([scriptblock]::Create(($ast.Extent.Text -split '\r?\n' | Where-Object { $_ -match '^\$mark = ' }) -join "`n"))
function Assert-ProgressHealthy {}
function Start-Sleep {}
function Add-Log($File, $Line) { Add-Content -LiteralPath $File -Value $Line -Encoding Ascii }
function Wait-ProgressLine([string[]]$Files, [string]$Pattern, [int]$Seconds, [int]$After = 0) {
    if ($Pattern.Contains('progress_rank') -and $Seconds -ne 30) { throw 'rank timeout must be 30 seconds' }
    $hit = Select-String -LiteralPath $Files -Pattern $Pattern | Where-Object LineNumber -gt $After | Select-Object -First 1
    if ($hit) { return $hit }
    throw "waiting for $Pattern"
}
function Set-ProgressStep([string]$Step) {
    switch -Regex ($Step) {
        '^walk$' { Add-Log $clientLog '[progress-stand] client walked 15 steps, 300.0 m' }
        '^spawn$' { Add-Log $authority '[progress-stand] corpse map=l01_escape id=123' }
        '^search 123$' {
            $delta = if ($case -eq 'allowance') { '25.000000' } else { '45.000000' }
            Add-Log $clientLog "[progress-stand] client searched id=123 xp=56.000000 delta=$delta"
            $meters = if ($case -eq 'no_steps') { '0.0' } else { '295.0' }
            $searches = if ($case -eq 'no_search') { 0 } else { 1 }
            Add-Log $hostLog "[progress-stand] keeper facts peer=4 character=42 step_m=$meters corpse_search=$searches rank=veteran"
        }
        '^honest 56\.000000$' {
            Add-Log $clientLog '[progress-stand] client honest report xp=56.000000'
            if ($case -eq 'late_honest_warning') {
                Add-Log $hostLog '[progress-stand] honest accepted peer=4 character=42 xp=56.000000 checked=40 failed=1 refused=0'
            } else {
                Add-Log $hostLog '[progress-stand] honest accepted peer=4 character=42 xp=56.000000 checked=40 failed=0 refused=0'
            }
        }
        '^skills$' {
            if ($case -eq 'late_honest_warning') {
                Add-Log $hostLog '[coop-trust] ! progress_skills: progress check failed: survival: budget (would be refused: let through, 1 of 1 failed)'
            }
            Add-Log $clientLog '[progress-stand] client added 5000 scavenging XP and reported'
            Add-Log $hostLog '[coop-trust] ! progress_skills: progress check failed: scavenging: budget (would be refused: let through, 1 of 1 failed)'
            $delta = if ($case -eq 'wrong_xp_delta') { 4999 } else { 5000 }
            $peer = if ($case -eq 'wrong_skill_peer') { 7 } else { 4 }
            Add-Log $hostLog "[progress-stand] skills budget failed peer=$peer character=42 delta=$delta"
        }
        '^rank$' {
            Add-Log $clientLog '[progress-stand] client added 5000 rank'
            $peer = if ($case -eq 'wrong_rank_peer') { 7 } else { 4 }
            $character = if ($case -eq 'wrong_rank_character') { 43 } else { 42 }
            Add-Log $hostLog "[coop-trust] progress_rank would refuse: peer $peer, character ${character}: rank 0 -> 5000 (+5000), budget 25: let through (1 of 1 failed)"
        }
        default { throw "unexpected command $Step" }
    }
}
$hostLog = Join-Path $PSScriptRoot 'keeper.log'
$worldLog = $hostLog
$clientLog = Join-Path $PSScriptRoot 'client.log'
$mapLogs = @(Join-Path $PSScriptRoot 'map.log')
$authority = if ($Name -eq 'progress_server') { $mapLogs[0] } else { $hostLog }
foreach ($case in 'honest', 'allowance', 'no_steps', 'no_search', 'late_honest_warning', 'wrong_xp_delta',
                  'wrong_skill_peer', 'wrong_rank_peer', 'wrong_rank_character') {
    Set-Content -LiteralPath $hostLog '[progress-stand] keeper ready peer=4 character=42' -Encoding Ascii
    Set-Content -LiteralPath $clientLog '[progress-stand] client ready map=l01_escape' -Encoding Ascii
    Set-Content -LiteralPath $mapLogs[0] '' -Encoding Ascii
    try { $null = . $judge; Write-Output "$case accepted" }
    catch { Write-Output "$case rejected: $_" }
}
"""


PROGRESS_HEALTH_REPLAY = r"""
param($Path, $Root)
$ErrorActionPreference = 'Stop'
. (Join-Path $Root 'tools\stand_common.ps1')
$tokens = $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors -join "`n") }
$keeper = Join-Path $PSScriptRoot 'keeper.log'
$clientLog = Join-Path $PSScriptRoot 'client.log'
$worldLog = $hostLog = $keeper
$logs = @($keeper, $clientLog)
$world = $client = $hostGame = $null
$assignments = '^\$(mark|trust|badLine|keeperLog|expectedTrust|expectFrom) = '
. ([scriptblock]::Create(($ast.Extent.Text -split '\r?\n' | Where-Object { $_ -match $assignments }) -join "`n"))
foreach ($f in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true)) {
    if ($f.Name -in 'Test-ProgressExpected', 'Assert-ProgressHealthy', 'Write-ProgressExcerpt') { . ([scriptblock]::Create($f.Extent.Text)) }
}
$ready = '[progress-stand] keeper ready peer=4 character=42'
$honest = '[progress-stand] honest accepted peer=4 character=42 xp=72.000000 checked=262 failed=0 refused=0'
$deliberate = '[coop-trust] ! progress_skills: progress check failed: scavenging: budget (would be refused: let through, 1 of 116 failed)'
$cases = [ordered]@{
    deliberate = @{ Keeper = @($ready, $honest, $deliberate); From = 2 }
    timestamped = @{ Keeper = @($ready, $honest, "[08:13:16.700] $deliberate"); From = 2 }
    before_skills = @{ Keeper = @($ready, $honest, $deliberate); From = 0 }
    during_honest = @{ Keeper = @($ready, $deliberate, $honest); From = 3 }
    second_failure = @{ Keeper = @($ready, $honest, $deliberate.Replace('1 of 116', '2 of 117')); From = 2 }
    other_skill = @{ Keeper = @($ready, $honest, $deliberate.Replace('scavenging', 'survival')); From = 2 }
    refused = @{ Keeper = @($ready, $honest, $deliberate.Replace('would be refused: let through', 'refused')); From = 2 }
    client_log = @{ Keeper = @($ready, $honest); Client = @('a', 'b', 'c', $deliberate); From = 2 }
}
foreach ($case in $cases.Keys) {
    Set-Content -LiteralPath $keeper -Value $cases[$case].Keeper -Encoding Ascii
    $clientLines = if ($cases[$case].Client) { $cases[$case].Client } else { @('[progress-stand] client ready map=l01_escape') }
    Set-Content -LiteralPath $clientLog -Value $clientLines -Encoding Ascii
    $expectFrom = $cases[$case].From
    try { Assert-ProgressHealthy; Write-Output "$case ok" } catch { Write-Output "$case flagged" }
    if ($case -in 'deliberate', 'second_failure') {
        $excerpt = @(Write-ProgressExcerpt $keeper 6>&1 | ForEach-Object { "$_" })
        $flagged = @($excerpt | Where-Object { Test-StandErrorLine $_ }).Count
        $kept = @($excerpt | Where-Object { $_ -match '^\[coop-trust\] progress_skills: ' }).Count
        Write-Output "excerpt $case flagged=$flagged kept=$kept"
    }
}
"""


@pytest.fixture(scope="module")
def progress_replays(module_work: Path) -> dict[str, list[str]]:
    """Replay both mode judges in one shell, with a separate log folder for each replay."""
    for replay, body in (("verdict", PROGRESS_VERDICT_REPLAY), ("health", PROGRESS_HEALTH_REPLAY)):
        for name in ("progress_group", "progress_server"):
            write(module_work, f"{replay}-{name}/replay.ps1", body)
    driver = module_work / "replays.ps1"
    driver.write_text(r"""
param($Root)
$ErrorActionPreference = 'Stop'
foreach ($replay in 'verdict', 'health') {
    foreach ($name in 'progress_group', 'progress_server') {
        $key = "$replay-$name"
        Write-Output "replay=$key"
        $argument = if ($replay -eq 'verdict') { $name } else { $Root }
        & (Join-Path $PSScriptRoot "$key/replay.ps1") (Join-Path $Root "tools/stand/$name.ps1") $argument
    }
}
""", encoding="utf-8")
    result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(driver),
                             str(ROOT)], capture_output=True, text=True, timeout=100)
    assert result.returncode == 0 and not result.stderr, result.stdout + result.stderr
    blocks: dict[str, list[str]] = {}
    key = ""
    for line in result.stdout.splitlines():
        if line.startswith("replay="):
            key = line.removeprefix("replay=")
            assert key not in blocks, result.stdout
            blocks[key] = []
        else:
            assert key, result.stdout
            blocks[key].append(line)
    return blocks


@pytest.mark.powershell
@pytest.mark.slow
@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("name", ["progress_group", "progress_server"])
def test_progress_stand_verdict_requires_correlated_evidence(name, progress_replays):
    lines = progress_replays[f"verdict-{name}"]
    verdicts = [line for line in lines if re.match(r"^\w+ (accepted|rejected:)", line)]
    assert len(verdicts) == 9 and verdicts[0] == "honest accepted", verdicts
    assert all(" rejected: " in line for line in verdicts[1:]), verdicts


@pytest.mark.powershell
@pytest.mark.slow
@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("name", ["progress_group", "progress_server"])
def test_progress_stand_expects_only_its_own_budget_failure(name, progress_replays):
    # The probe reports an extra 5000 scavenging XP in the skills step.
    # That one line is expected: the keeper's first progress_skills failure, after the honest report was accepted. Any
    # other trust failure, a second one, a refusal or the line in another log still fails the scenario.
    lines = progress_replays[f"health-{name}"]
    verdicts = dict(line.split(" ", 1) for line in lines if re.match(r"^\w+ (ok|flagged)$", line))
    assert verdicts == {"deliberate": "ok", "timestamped": "ok", "before_skills": "flagged", "during_honest": "flagged",
                        "second_failure": "flagged", "other_skill": "flagged", "refused": "flagged",
                        "client_log": "flagged"}, lines
    # the runner judges the excerpt: the expected line is kept without its "!", a second failure stays an error line
    assert "excerpt deliberate flagged=0 kept=1" in lines, lines
    assert "excerpt second_failure flagged=1 kept=0" in lines, lines


# A scenario of tools/stand that no runner runs is one the gate never demands. Only these are run by no gate runner, each
# with the reason; any other scenario belongs to tools/stand_<mode>.ps1.
NOT_A_GATED_SCENARIO = {
    "travel_group": "a separate timed round trip with multiple visits, outside the ordinary co-op release run",
    "soak_hour_server": "one hour: weekly batch, run alone through tools\\stand\\run_guarded.ps1",
    "inventory_patches": "an opt-in inventory diagnostic for a disposable GAMMA copy and separate fixtures, "
                         "with its own verdict and no release gate mark",
    "perf": "a measurement (docs/MEASURE.md), run by hand before and after an optimization: it measures, it judges nothing",
    "perf_frame_pair": "helpers loaded by perf_single to collect paired frame timings from the same process",
    "perf_single": "the one-process frame measurement (docs/MEASURE.md), solo or a host with no client, run by hand like "
                   "perf: it measures, it stands in for no gated scenario",
    "run_guarded": "the guard every scenario runs under (tools/stand_common.ps1 Invoke-Scenario)",
    "hybrid_save": "the hybrid's save scenario: the hybrid is removed (docs/plans/2026-11-18-two-modes.md), so is it",
    "stand_dump": "a helper scenarios dot-source (the dump of a process that hangs), not a scenario",
    "player_paths": "the helper the player-path scenarios dot-source (their sessions and judges), not a scenario",
    "auto_world": "manual Server scenario and profile preparation",
}


# docs/MODES.md section 10 sends the reader to T, both stand runners and tools/ded_check.ps1, and docs/DEBUG_DESIGN.md to the
# Lua exports list and the stand instructions, instead of copying their lists: one place holds each order, so every such
# link must resolve to a file that exists.
DOC_LINKS = {
    "docs/MODES.md": ("tools/run_all_tests.cmd", "tools/stand_hostplay.ps1", "tools/stand_srv.ps1", "tools/ded_check.ps1"),
    "docs/DEBUG_DESIGN.md": ("tests/lua_exports.txt", "docs/MODES.md"),
}


def test_mode_docs_link_to_the_files_that_hold_the_order():
    link = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
    for doc, need in DOC_LINKS.items():
        text = (ROOT / doc).read_text(encoding="utf-8")
        targets = {posixpath.normpath(posixpath.join(posixpath.dirname(doc), m)) for m in link.findall(text)
                   if "://" not in m}
        missing = sorted(t for t in targets if not (ROOT / t).exists())
        assert not missing, f"{doc}: links that resolve to nothing: {missing}"
        assert set(need) <= targets, f"{doc}: no link to {sorted(set(need) - targets)}"


def test_every_stand_scenario_is_run_by_a_runner_of_its_mode():
    ran = {}
    for mode in gates.SCENARIOS:
        text = (ROOT / "tools" / f"stand_{mode}.ps1").read_text(encoding="utf-8")
        for script in re.findall(r"Script = '([^']+)'", text):
            ran[Path(script).stem] = mode
    scenarios = {p.stem for p in (ROOT / "tools" / "stand").glob("*.ps1")}
    assert scenarios - set(ran) == set(NOT_A_GATED_SCENARIO), "a scenario no runner runs: add it to " \
        "tools/stand_<mode>.ps1 and check_gates.SCENARIOS (its mode: *_group co-op, *_server the server)"
    for stem, mode in ran.items():
        if stem.endswith("_group"):
            assert mode == "hostplay", stem
        elif stem.endswith("_server"):
            assert mode == "srv", stem


@pytest.mark.powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell is not here")
def test_stand_dirty_count_includes_untracked_product_files(work):
    # item 6: a new .script deployed to the stand but never committed makes the mark dirty
    root = work / "mod"
    (root / "tools").mkdir(parents=True)
    (root / "engine").mkdir()
    shutil.copy2(ROOT / "tools" / "stand_common.ps1", root / "tools" / "stand_common.ps1")
    for repo in (root, root / "engine"):
        init(repo)
    write(root, ".gitignore", "engine/\n__pycache__/\n")
    write(root, "gamedata/scripts/coop_items.script", "function f() end\n")
    write(root / "engine", "src/x.cpp", "int x;\n")
    commit(root, "base")
    commit(root / "engine", "base")
    write(root, "gamedata/scripts/coop_new.script", "function g() end\n")  # untracked
    write(root / "engine", "src/y.cpp", "int y;\n")                       # untracked
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                           f". '{root / 'tools' / 'stand_common.ps1'}'; Get-DirtyProductCount"],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().splitlines()[-1] == "2", done.stdout + done.stderr


def test_stand_scenarios_and_probes_are_tracked_in_tools_stand():
    # Scenarios, the guard and deployed probes are versioned with the stand tools.
    for mode, names in gates.SCENARIOS.items():
        text = (ROOT / "tools" / f"stand_{mode}.ps1").read_text(encoding="utf-8")
        for script in re.findall(r"Script = '([^']+)'", text):
            assert (STAND / script).resolve().is_file(), (mode, script)
    for name in ("run_guarded.ps1", "hybrid_save.ps1", "stand_head.py"):
        assert (STAND / name).is_file(), name
    for scenario in STAND.glob("*.ps1"):
        text = scenario.read_text(encoding="utf-8", errors="replace")
        for probe in re.findall(r"(coop_zz_\w+\.script)'", text):
            if re.search(rf"Copy-Item -LiteralPath \(Join-Path \$PSScriptRoot '{probe}'\)", text) or \
                    re.search(rf"\$p in @\([^)]*'{probe}'", text):
                assert (STAND / probe).is_file(), (scenario.name, probe)
        assert "Join-Path $PSScriptRoot \"${Tag}" not in text, scenario.name  # logs go to temp\stand, not here
    common = (ROOT / "tools" / "stand_common.ps1").read_text(encoding="utf-8")
    assert "tools\\stand" in common and "stand_head.py" in common


@pytest.mark.powershell
@pytest.mark.slow
@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell is not here")
def test_stand_runner_deploys_first_and_writes_the_digests_into_the_mark(scenario_repo):
    # B12/B13 through the runner's own functions (no game starts): Invoke-HeadDeploy, then Write-GateMark
    root, stand = scenario_repo
    exe = gates.stand_exe(stand)
    ci_build(root, root / "engine", exe)
    script = (f". '{root / 'tools' / 'stand_common.ps1'}'; $h = Invoke-HeadDeploy -Stand '{stand}'; "
              f"Write-GateMark -Mode srv -Exe '{exe}' -Names @({','.join(repr(s) for s in gates.SCENARIOS['srv'])}) -Head $h")
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    ok, text = gates.check_mark("srv", root / "temp" / "gates", sh(root, "rev-parse", "HEAD"),
                                sh(root / "engine", "rev-parse", "HEAD"), hashlib.sha256(exe.read_bytes()).hexdigest(),
                                root, root / "engine", stand)
    assert ok, text
    written = gates.read_mark(root / "temp" / "gates" / "srv.ok")
    assert written["exe_source"] == sh(root / "engine", "rev-parse", "HEAD") and written["stand_extra"] == "0", written
    write(root, "gamedata/scripts/coop_items.script", "function pick() return 9 end\n")
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                           f". '{root / 'tools' / 'stand_common.ps1'}'; Invoke-HeadDeploy -Stand '{stand}'"],
                          capture_output=True, text=True)
    assert done.returncode != 0 and "refused" in (done.stdout + done.stderr), done.stdout + done.stderr


PS_HELPERS = r"""
$ErrorActionPreference = 'Stop'
. '{common}'
$cp = [System.Text.Encoding]::GetEncoding(1251)
Write-StandLines -Path '{stand}\appdata_h\user.ltx' -Lines @('coop_nick hoster', 'bind jump kSPACE') -Encoding $cp
Write-StandText -Path '{stand}\fsgame_h.ltx' -Text "new fsgame`r`n" -Encoding $cp
Copy-StandFile -From '{src}\coop_zz_probe.script' -To '{stand}\gamedata\scripts\coop_zz_probe.script'
Remove-StandFile -Path '{stand}\gamedata\scripts\coop_zz_old.script'
Copy-StandTree -From '{src}\appdata_t\..\appdata_t' -To '{stand}\appdata_h2' -ExcludeFiles @('coop_player.key') -ExcludeDirs @('logs')
Write-StandBytes -Path '{stand}\gamedata\configs\axr_options.ltx' -Bytes ([byte[]](65, 66))
'helpers done'
"""


@pytest.mark.powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell is not here")
def test_powershell_stand_helpers_never_write_through_a_link(work):
    stand, src = work / "stand", work / "src"
    write(src, "coop_zz_probe.script", "-- the probe\n")
    write(src, "appdata_t/shaders.ltx", "[new shaders]\n")
    write(src, "appdata_t/coop_player.key", "secret\n")
    write(src, "appdata_t/logs/xray.log", "log\n")
    linked = {
        "appdata_h/user.ltx": b"coop_world_server 1\r\n",
        "fsgame_h.ltx": b"[fsgame of the mod]\r\n",
        "gamedata/scripts/coop_zz_probe.script": b"-- a mod's script of that name\n",
        "gamedata/scripts/coop_zz_old.script": b"-- a read-only link to remove\n",
        "appdata_h2/shaders.ltx": b"[the mod's shaders]\n",
        "gamedata/configs/axr_options.ltx": b"[the mod's options]\n",
    }
    (stand / ".raylink-stand.json").parent.mkdir(parents=True, exist_ok=True)
    (stand / ".raylink-stand.json").write_text(json.dumps({"format": 1, "entries": []}), encoding="utf-8")
    originals = {rel: mod_link(work, stand, rel, data) for rel, data in linked.items()}
    script = PS_HELPERS.format(common=ROOT / "tools" / "stand_common.ps1", stand=stand, src=src)
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                          capture_output=True, text=True)
    assert done.returncode == 0 and "helpers done" in done.stdout, done.stdout + done.stderr
    for rel, data in linked.items():
        assert untouched(originals[rel], data), rel
        assert os.stat(originals[rel]).st_nlink == 1, rel
    assert (stand / "appdata_h/user.ltx").read_bytes() == b"coop_nick hoster\r\nbind jump kSPACE\r\n"
    assert (stand / "fsgame_h.ltx").read_bytes() == b"new fsgame\r\n"
    assert (stand / "gamedata/scripts/coop_zz_probe.script").read_bytes() == b"-- the probe\n"
    assert os.access(stand / "gamedata/scripts/coop_zz_probe.script", os.W_OK)  # a copy of our own, writable
    assert not (stand / "gamedata/scripts/coop_zz_old.script").exists()
    assert (stand / "appdata_h2/shaders.ltx").read_bytes() == b"[new shaders]\n"
    assert not (stand / "appdata_h2/coop_player.key").exists() and not (stand / "appdata_h2/logs").exists()
    assert (stand / "gamedata/configs/axr_options.ltx").read_bytes() == b"AB"


PS_JUNCTION = r"""
$ErrorActionPreference = 'Stop'
. '{common}'
$cp = [System.Text.Encoding]::GetEncoding(1251)
foreach ($step in @(
    {{ Copy-StandTree -From '{src}' -To '{stand}\appdata_server' }},
    {{ Write-StandText -Path '{stand}\appdata_server\presets\a.ltx' -Text "ours" -Encoding $cp }})) {{
    try {{ & $step; 'wrote' }} catch {{ "refused: $($_.Exception.Message)" }}
}}
"""


@pytest.mark.powershell
@pytest.mark.skipif(shutil.which("powershell") is None or sys.platform != "win32", reason="Windows PowerShell")
def test_powershell_stand_helpers_never_write_through_a_junction(work):
    # review 5 (S14, hardening): a stand folder that is a junction into a mod's folder
    import _winapi

    stand, src = work / "stand", work / "src"
    write(src, "presets/a.ltx", "[new preset]\n")
    mod_presets = work / "mo2" / "mods" / "50- A mod" / "appdata" / "presets"
    write(mod_presets, "a.ltx", "[the mod's preset]\n")
    (stand / "appdata_server").mkdir(parents=True)
    _winapi.CreateJunction(str(mod_presets), str(stand / "appdata_server" / "presets"))
    script = PS_JUNCTION.format(common=ROOT / "tools" / "stand_common.ps1", stand=stand, src=src)
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = [l for l in done.stdout.splitlines() if l.startswith(("wrote", "refused"))]
    assert len(lines) == 2 and all(l.startswith("refused") and "junction" in l for l in lines), done.stdout
    assert (mod_presets / "a.ltx").read_text(encoding="utf-8") == "[the mod's preset]\n"
    os.rmdir(stand / "appdata_server" / "presets")


# Check every ancestor of the target for junctions so writes through a stand path cannot reach a mod's files.
PS_JUNCTION_ABOVE = r"""
$ErrorActionPreference = 'Stop'
. '{common}'
$cp = [System.Text.Encoding]::GetEncoding(1251)
$steps = [ordered]@{{
    'text' = {{ Write-StandText -Path '{stand}\gamedata\configs\axr_options.ltx' -Text "ours" -Encoding $cp }}
    'lines' = {{ Write-StandLines -Path '{stand}\gamedata\configs\deeper\new.ltx' -Lines @('ours') -Encoding $cp }}
    'bytes' = {{ Write-StandBytes -Path '{stand}\gamedata\scripts\coop_zz_new.script' -Bytes ([byte[]](65, 66)) }}
    'copy' = {{ Copy-StandFile -From '{src}\coop_zz_base.script' -To '{stand}\gamedata\scripts\coop_zz_base.script' }}
    'remove' = {{ Remove-StandFile -Path '{stand}\gamedata\scripts\coop_zz_base.script' }}
    'remove_missing' = {{ Remove-StandFile -Path '{stand}\gamedata\scripts\coop_zz_none.script' }}
    'tree' = {{ Copy-StandTree -From '{src}\tree' -To '{stand}\gamedata\configs\sub' }}
    'mirror' = {{ Copy-StandTree -From '{src}\tree' -To '{stand}\gamedata\scripts' -Mirror }}
    'tree_into' = {{ Copy-StandTree -From '{src}\withgamedata' -To '{stand}' }}
    'root_text' = {{ Write-StandText -Path '{stand_j}\fsgame_h.ltx' -Text "ours" -Encoding $cp }}
    'root_remove' = {{ Remove-StandFile -Path '{stand_j}\fsgame.ltx' }}
    'root_deep' = {{ Write-StandText -Path '{stand_j}\appdata\user.ltx' -Text "ours" -Encoding $cp }}
}}
foreach ($name in $steps.Keys) {{
    try {{ & $steps[$name]; "wrote ${{name}}" }} catch {{ "refused ${{name}}: $($_.Exception.Message)" }}
}}
"""


def folder_state(folder: Path) -> dict:
    """Every file and folder under folder: bytes and read-only attribute (folders: None)."""
    out = {}
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder).as_posix()
        out[rel] = None if path.is_dir() else (path.read_bytes(), not os.access(path, os.W_OK))
    return out


@pytest.mark.powershell
@pytest.mark.slow
@pytest.mark.skipif(shutil.which("powershell") is None or sys.platform != "win32", reason="Windows PowerShell")
def test_powershell_stand_helpers_refuse_a_junction_anywhere_above_the_target(work):
    import _winapi

    stand, src, stand_j = work / "stand", work / "src", work / "stand_j"
    write(src, "coop_zz_base.script", "-- our probe\n")
    write(src, "tree/a.ltx", "[ours a]\n")
    write(src, "withgamedata/gamedata/configs/axr_options.ltx", "[ours]\n")
    mod = work / "mo2" / "mods" / "60- A mod"
    write(mod, "gamedata/configs/axr_options.ltx", "[the mod's options]\n")
    write(mod, "gamedata/scripts/coop_zz_base.script", "-- the mod's script of that name\n")
    write(mod, "gamedata/scripts/other.script", "-- the mod's other script\n")
    root_mod = work / "mo2" / "mods" / "70- A root mod"
    write(root_mod, "fsgame.ltx", "[the mod's fsgame]\n")
    write(root_mod, "appdata/user.ltx", "[the mod's user]\n")
    for path in [*mod.rglob("*"), *root_mod.rglob("*")]:
        if path.is_file():
            os.chmod(path, stat.S_IREAD)
    before = {"mod": folder_state(mod), "root_mod": folder_state(root_mod)}
    stand.mkdir()
    _winapi.CreateJunction(str(mod / "gamedata"), str(stand / "gamedata"))  # one level above the target's folder
    _winapi.CreateJunction(str(root_mod), str(stand_j))  # the game root itself
    try:
        script = PS_JUNCTION_ABOVE.format(common=ROOT / "tools" / "stand_common.ps1", stand=stand, src=src,
                                          stand_j=stand_j)
        done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                              capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stdout + done.stderr
        lines = [l for l in done.stdout.splitlines() if l.startswith(("wrote", "refused"))]
        assert len(lines) == 12, done.stdout + done.stderr
        wrote = [l for l in lines if not (l.startswith("refused") and "junction" in l)]
        assert not wrote, "\n".join(wrote)
        assert {"mod": folder_state(mod), "root_mod": folder_state(root_mod)} == before
    finally:
        os.rmdir(stand / "gamedata")
        os.rmdir(stand_j)


# Every PowerShell file of tools/ is a stand writer (review 5, B1: tools/prepare_stand_server.ps1 was in no list, wrote
# fsgame_server.ltx with [IO.File]::WriteAllText and ran robocopy appdata -> appdata_server, and changed 2 mod files
# through hard links). Round 7 (review 6): the files are found when the test runs, not when pytest collects (a scenario
# added meanwhile, such as companions_group.ps1 or phantoms_server.ps1, is checked too), every *.ps1 / *.psm1 under
# tools/ counts whatever it names, and only NOT_A_GAME_ROOT_WRITER may leave one out, with its reason: never a file of
# tools/stand, never a file that takes or names a game root (GAME_ROOT_PS; stand_common.ps1 is the helpers' own file,
# tested by what it does).
GAME_ROOT_PS = re.compile(r"\$(?:Stand|GameDir|TestRoot|GameRoot|Game)\b|RayLinkGames|game-dev", re.I)
NOT_A_GAME_ROOT_WRITER = {
    "tools/package.ps1": "writes only inside the repository (Assert-Inside): the package's stage and releases\\",
    "tools/run_units.ps1": "runs executors of work units: writes only their prompts, logs and reports under the "
                           "caller's -OutputDir and never takes or opens a game root",
    "tools/stand_common.ps1": "the helpers' own file (test_powershell_stand_helpers_never_write_through_a_link, "
                              "..._refuse_a_junction_anywhere_above_the_target)",
}
PS_SUFFIXES = (".ps1", ".psm1")


def powershell_files(tools: Path) -> list[Path]:
    return sorted(p for p in tools.rglob("*") if p.suffix.lower() in PS_SUFFIXES and p.is_file()
                  and "__pycache__" not in p.parts)


def stand_writers(tools: Path) -> list[Path]:
    """Every PowerShell file under tools (found now) but the ones NOT_A_GAME_ROOT_WRITER names."""
    return [p for p in powershell_files(tools) if p.relative_to(tools.parent).as_posix() not in NOT_A_GAME_ROOT_WRITER]


def test_every_powershell_tool_is_a_stand_writer_unless_named_with_its_reason():
    tools = ROOT / "tools"
    writers = {p.relative_to(ROOT).as_posix() for p in stand_writers(tools)}
    every = {p.relative_to(ROOT).as_posix() for p in powershell_files(tools)}
    assert every - writers == set(NOT_A_GAME_ROOT_WRITER), "NOT_A_GAME_ROOT_WRITER names a missing file"
    assert {f"tools/stand/{p.name}" for p in (tools / "stand").glob("*.ps1")} <= writers  # every scenario, always
    assert {"tools/prepare_stand_server.ps1", "tools/ded_check.ps1", "tools/ded_probe.ps1",
            "tools/deploy.ps1", "tools/launch.ps1", "tools/stand_hostplay.ps1", "tools/stand_srv.ps1"} <= writers
    for rel in NOT_A_GAME_ROOT_WRITER:
        assert not rel.startswith("tools/stand/"), f"{rel}: a scenario is always linted"
        if rel != "tools/stand_common.ps1":
            assert not GAME_ROOT_PS.search((ROOT / rel).read_text(encoding="utf-8", errors="replace")), \
                f"{rel} takes or names a game root: it is a stand writer, not an exception"


# The rule for a write in a stand writer (round 7). The helpers of stand_common.ps1 (Write-Stand*, Copy-Stand*,
# Remove-StandFile) are the way into a stand. Any other write (Copy-Item, Set-/Add-/Clear-Content, Out-File, Tee-Object,
# Export-*, Remove-Item -Force, Move-/Rename-Item, [IO.File]::WriteAll* / AppendAll* / AppendText / Create* / Open* /
# Copy / Move / Replace, StreamWriter / FileStream / BinaryWriter, .Write() / .CopyTo() / .MoveTo() / .Delete() and
# the like, -OutFile, -RedirectStandardOutput / -Error, > and >>) is allowed only when what it writes, deletes or moves
# lies in the repository:
#   - a copy OUT of the stand into the repository is allowed: a copy's source may be a stand file (a copy only reads
#     it), its destination must be the repository's;
#   - "the repository's": a variable whose every assignment in the file (a parameter: its default) is a Join-Path from
#     $PSScriptRoot, from stand_common.ps1's repository folders ($script:Root, $script:StandDir, $script:MarkDir,
#     $script:ScenarioDir: only in a file that dot-sources stand_common.ps1 and does not assign them itself), or from
#     another such variable, and whose path stays inside the repository; or a Join-Path of such a variable and a child
#     that stays inside (a child's variables count as one plain name: the lint judges the code, not what a caller
#     passes); or such a path with a suffix ($outPath + '.err');
#   - a write into a process's standard input (a StreamWriter on .StandardInput, $in.WriteLine) is allowed;
#   - robocopy, xcopy and cmd's copy never are (Copy-StandTree).
# Round 8 (the review of round 7, R1 and R2): Remove-Item without -Force is a write too (through a junction folder it
# deleted the mod's own file; the scenarios use Remove-StandFile); so are New-Item of a file (or of a link with -Force),
# XmlDocument.Save, an attribute set (.IsReadOnly / .Attributes =, Set-ItemProperty IsReadOnly, attrib),
# [IO.Directory]::Delete / Move; code the lint cannot read (a [IO.File] kept in a variable, Invoke-Expression, a child
# PowerShell's -Command) is refused. A variable set by foreach, Set-Variable or as a parameter without a default is no
# repository folder, and a variable child that the file assigns a ".." is no plain name.

def ps_code(text: str) -> list[tuple[int, str]]:
    """(first line number, code) per logical line: comments and <# #> blocks out, here-strings emptied, a line ending
    in ` or | joined with the next. String literals stay as they are."""
    physical: list[str] = []
    state = None  # None | "block" | "'" / '"' (inside a here-string)
    for line in text.splitlines():
        code, i, n = [], 0, len(line)
        if state in ("'", '"'):
            if not line.startswith(state + "@"):
                physical.append("")
                continue
            code.append(state * 2)
            i, state = 2, None
        while i < n:
            if state == "block":
                j = line.find("#>", i)
                if j < 0:
                    break
                state, i = None, j + 2
                continue
            ch = line[i]
            if line.startswith("<#", i):
                state, i = "block", i + 2
                continue
            if ch == "#" and (i == 0 or line[i - 1] in " \t;({|"):
                break
            if ch == "@" and i + 1 < n and line[i + 1] in "'\"" and not line[i + 2:].strip():
                state = line[i + 1]
                code.append(state * 2)
                break
            if ch in "'\"":
                j = string_end(line, i)
                code.append(line[i:j])
                i = j
                continue
            code.append(ch)
            i += 1
        physical.append("".join(code))
    out: list[tuple[int, str]] = []
    start, acc = None, ""
    for number, code in enumerate(physical, 1):
        start = number if start is None else start
        acc += " " + code
        if blank_strings(code).rstrip().endswith(("`", "|")):
            acc = acc.rstrip().rstrip("`") + " "
            continue
        out.append((start, acc.strip()))
        start, acc = None, ""
    if start is not None:
        out.append((start, acc.strip()))
    return out


def string_end(s: str, i: int) -> int:
    """The index after the string literal that starts at s[i] ('...' with '' inside, "..." with `x and "")."""
    q, j = s[i], i + 1
    while j < len(s):
        if q == '"' and s[j] == "`":
            j += 2
            continue
        if s[j] == q:
            if j + 1 < len(s) and s[j + 1] == q:
                j += 2
                continue
            return j + 1
        j += 1
    return len(s)


def blank_strings(s: str) -> str:
    """s with every string literal's inside replaced by _ (same length: positions stay)."""
    out, i = [], 0
    while i < len(s):
        if s[i] in "'\"":
            j = string_end(s, i)
            out.append(s[i] + "_" * max(0, j - i - 2) + (s[i] if j - i >= 2 else ""))
            i = j
            continue
        out.append(s[i])
        i += 1
    return "".join(out)


def statements(code: str) -> list[str]:
    """The statements of a logical line: split at ; { } outside strings and parentheses."""
    out, depth, start, i = [], 0, 0, 0
    while i < len(code):
        ch = code[i]
        if ch in "'\"":
            i = string_end(code, i)
            continue
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif ch in ";{}" and depth == 0:
            out.append(code[start:i])
            start = i + 1
        i += 1
    out.append(code[start:])
    return [s.strip() for s in out if s.strip()]


def var_key(name: str) -> str:
    name = name.lower()
    for scope in ("script:", "local:", "private:"):
        if name.startswith(scope):
            return name[len(scope):]
    return name


def take_expr(s: str, i: int) -> tuple[str, int]:
    """The expression that starts at s[i] (spaces skipped): a $variable with its member / index tail, a (...) group, a
    [type]::call(...), a quoted string or a bare word; and the index after it."""
    while i < len(s) and s[i] in " \t":
        i += 1
    start = i
    if i >= len(s):
        return "", i
    if s[i] in "'\"":
        j = string_end(s, i)
        return s[start:j], j
    if s[i] in "$([":
        depth = 0
        while i < len(s):
            ch = s[i]
            if ch in "'\"":
                i = string_end(s, i)
                continue
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
                if depth == 0 and s[start] == "(" and ch == ")" and not s[i + 1:i + 2] in (".", "["):
                    return s[start:i + 1], i + 1
            elif depth == 0 and (ch in " \t,;|" or (ch == "-" and s[i - 1] in " \t")):
                break
            i += 1
        return s[start:i], i
    while i < len(s) and s[i] not in " \t,;)|":
        i += 1
    return s[start:i], i


def split_args(inner: str) -> list[str]:
    """The comma-separated arguments inside a call's parentheses (commas inside strings or groups do not count)."""
    args, depth, start, i = [], 0, 0, 0
    while i < len(inner):
        ch = inner[i]
        if ch in "'\"":
            i = string_end(inner, i)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            args.append(inner[start:i].strip())
            start = i + 1
        i += 1
    args.append(inner[start:].strip())
    return [a for a in args if a]


def unwrap(expr: str) -> str:
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        group, end = take_expr(expr, 0)
        if end != len(expr):
            return expr
        expr = group[1:-1].strip()
    return expr


def split_plus(expr: str) -> list[str]:
    """The terms of a top-level + concatenation (one term when there is none; [] when it is not one)."""
    terms, i = [], 0
    while True:
        term, j = take_expr(expr, i)
        if not term:
            return []
        terms.append(term)
        rest = expr[j:].lstrip()
        if not rest:
            return terms
        if not rest.startswith("+"):
            return []
        i = len(expr) - len(rest) + 1


CLIMB = "@climb"  # the key of `known` that holds the variables a ".." was assigned to (no variable name has an @)


def name_part(term: str, known: "dict | None" = None) -> "str | None":
    """One term of a child name as a "/"-path: a quoted literal ($var / $(...) inside it read as one plain name), or a
    variable ($x, $x.Name, $x.BaseName: one plain name, unless the file assigns it a text with ".."; round 8, R2);
    None otherwise."""
    term = term.strip()
    if len(term) >= 2 and term[0] in "'\"" and term[-1] == term[0]:
        body = term[1:-1]
        if term[0] == '"':
            body = re.sub(r"\$\((?:[^()]|\([^()]*\))*\)|\$\{[^}]*\}|\$[\w:]+(?:\.\w+)*", "x", body)
        return body.replace("\\", "/")
    m = re.fullmatch(r"\$([\w:]+)(?:\.(?:Name|BaseName))?", term)
    if m:
        return None if known and var_key(m.group(1)) in known.get(CLIMB, ()) else "x"
    return None


def literal_child(expr: str, known: "dict | None" = None) -> "str | None":
    """A Join-Path child: a name part or a (...) + concatenation of name parts."""
    terms = split_plus(unwrap(expr))
    parts = [name_part(t, known) for t in terms]
    return None if not parts or any(p is None for p in parts) else "".join(parts)


def repo_path(expr: "str | None", known: dict, root: str) -> "str | None":
    """The "/"-path expr names when it is a repository path by the rule above, else None."""
    if not expr:
        return None
    expr = unwrap(expr)
    terms = split_plus(expr)
    if len(terms) > 1:  # a path with a suffix ($outPath + '.err'): the suffix may not leave the file's folder
        base, tail = repo_path(terms[0], known, root), [name_part(t, known) for t in terms[1:]]
        return None if base is None or any(t is None or "/" in t for t in tail) else base + "".join(tail)
    m = re.fullmatch(r"\(Resolve-Path\s+(?:-LiteralPath\s+|-Path\s+)?(.+)\)\.(?:Path|ProviderPath)", expr, re.S | re.I)
    if m:
        return repo_path(m.group(1), known, root)
    m = re.fullmatch(r"\$([\w:]+)", expr)
    if m:
        return known.get(var_key(m.group(1)))
    m = re.match(r"Join-Path\s+(?:-Path\s+)?", expr, re.I)
    if not m:
        return None
    base_expr, i = take_expr(expr, m.end())
    rest = re.sub(r"^-ChildPath\s+", "", expr[i:].strip(), flags=re.I)
    child_expr, j = take_expr(rest, 0)
    if rest[j:].strip():
        return None  # more than one child, or a switch: not this rule's
    base, child = repo_path(base_expr, known, root), literal_child(child_expr, known)
    if base is None or child is None or re.match(r"^(?:[A-Za-z]:|/)", child):
        return None
    path = posixpath.normpath(posixpath.join(base, child))
    return path if path == root or path.startswith(root + "/") else None


ASSIGN = re.compile(r"\$([\w:]+)\s*([-+*/%]?)=(?!=)")


def assignment_rhs(s: str, i: int) -> str:
    """An assignment's right side: up to ; or an unmatched ) } ] at depth 0."""
    depth, j = 0, i
    while j < len(s):
        ch = s[j]
        if ch in "'\"":
            j = string_end(s, j)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif ch in ";," and depth == 0:
            break
        j += 1
    return s[i:j].strip()


STAND_COMMON_SOURCED = re.compile(r"^\s*\.\s+\(?\s*Join-Path\s+\$PSScriptRoot\s+'((?:\.\.\\)*stand_common\.ps1)'",
                                  re.I | re.M)


FOREACH_VAR = re.compile(r"\bforeach\s*\(\s*\$([\w:]+)\s+in\b", re.I)
SET_VARIABLE = re.compile(r"(?<![\w$@.:\\/-])(?:Set-Variable|sv|New-Variable|nv)(?![\w-])([^;|]*)", re.I)
PARAM_LIST = re.compile(r"\bparam\s*\(|\bfunction\s+[\w:-]+\s*\(", re.I)


def unknown_assignments(code: str) -> set[str]:
    """Variables a file sets without `$x = ...` (round 8, R2): a foreach variable, Set-Variable / New-Variable, and a
    parameter without a default (of the script's param() or of a function: the caller passes it)."""
    out = {var_key(m.group(1)) for m in FOREACH_VAR.finditer(blank_strings(code))}
    for m in SET_VARIABLE.finditer(code):
        args = m.group(1)
        named = re.search(r"-Name\s+['\"]?([\w:]+)", args, re.I)
        first = re.match(r"\s+(?!-)['\"]?([\w:]+)", args)
        if named or first:
            out.add(var_key((named or first).group(1)))
    blank = blank_strings(code)
    for m in PARAM_LIST.finditer(blank):
        group, _ = take_expr(blank, m.end() - 1)
        for arg in split_args(group[1:-1]):
            depth, name, i = 0, None, 0
            while i < len(arg):  # the parameter's name: the first $name outside [attributes]
                if arg[i] == "[":
                    depth += 1
                elif arg[i] == "]":
                    depth -= 1
                elif arg[i] == "$" and depth == 0:
                    name = re.match(r"\$([\w:]+)", arg[i:])
                    break
                i += 1
            if name and not re.match(r"\s*=", arg[i + len(name.group(0)):]):
                out.add(var_key(name.group(1)))
    return out


def repo_vars(lines: list[tuple[int, str]], script_dir: str, root: str, text: str) -> tuple[dict, set]:
    """(repository variables: name -> "/"-path, and under CLIMB the variables a ".." is assigned to; the variables
    that hold a process's standard input)."""
    assigned: dict[str, list[str]] = {}
    for _, code in lines:
        for m in ASSIGN.finditer(blank_strings(code)):  # never an "$x = " inside a string
            assigned.setdefault(var_key(m.group(1)), []).append("" if m.group(2) else assignment_rhs(code, m.end()))
    for name in unknown_assignments("\n".join(code for _, code in lines)):
        assigned.setdefault(name, []).append("")  # set in a way the lint does not follow: never a repository path
    bases = {"psscriptroot": script_dir}
    sourced = STAND_COMMON_SOURCED.search(text)  # the real stand_common.ps1, not a file of that name elsewhere
    if sourced and posixpath.normpath(posixpath.join(script_dir, sourced.group(1).replace("\\", "/"))) == \
            root + "/tools/stand_common.ps1":
        bases.update(root=root, standdir=root + "/temp/stand", markdir=root + "/temp/gates",
                     scenariodir=root + "/tools/stand")
    known: dict = {k: v for k, v in bases.items() if k not in assigned}
    known[CLIMB] = frozenset(name for name, rhss in assigned.items() if any(".." in r for r in rhss))
    changed = True
    while changed:
        changed = False
        for name, rhss in assigned.items():
            if name not in known:
                paths = [repo_path(r, known, root) for r in rhss]
                if paths and all(p is not None for p in paths):
                    known[name], changed = paths[0], True
    stdin = {name for name, rhss in assigned.items() if rhss and all(re.search(r"\.StandardInput\b", r) for r in rhss)}
    return known, stdin


# robocopy / xcopy / cmd's copy, also when the command line is a string (cmd /c "copy ...", Start-Process robocopy.exe);
# a statement that only prints or throws a text naming them is no copy
COPY_TOOL = re.compile(r"\b(?:robocopy|xcopy)\b|\bcmd(?:\.exe)?\b.*[\s'\"]/[ck]\b.*\b(?:copy|move|ren|rename|del|erase|"
                       r"type|echo|mklink)\b", re.I)
OUTPUT_ONLY = re.compile(r"^(?:Write-(?:Host|Output|Warning|Verbose|Error|Information|Debug)|throw)\b", re.I)
CMD = r"(?<![\w$@.:\\/-])"  # a command name starts here (not $copy, @copy, .Move, the tail of Copy-StandFile)
WRITES = {
    "copy-item": re.compile(CMD + r"(?:Copy-Item|copy|cp|cpi)(?![\w-])", re.I),
    "content": re.compile(CMD + r"(?:Set-Content|sc|Add-Content|ac|Clear-Content|clc|Out-File|Tee-Object|tee|"
                          r"Export-Csv|epcsv|Export-Clixml)(?![\w-])", re.I),
    # round 8 (R1): every delete counts, not only -Force (through a junction folder Remove-Item deleted a mod's file)
    "move": re.compile(CMD + r"(?:(?:Remove-Item|rm|del|erase|ri|rd|rmdir)(?![\w-])|"
                       r"(?:Move-Item|move|mv|mi|Rename-Item|ren|rni)(?![\w-]))", re.I),
    "file-method": re.compile(r"\[(?:System\.)?IO\.(?:File|FileInfo)\]::(WriteAll\w*|AppendAll\w*|AppendText|Create\w*|"
                              r"Open\w*|Copy|Move|Replace|Encrypt|Decrypt|SetAttributes|Delete)\s*\(", re.I),
    "stream": re.compile(r"\[(?:System\.)?IO\.(?:StreamWriter|FileStream|BinaryWriter)\]::new\s*\(|New-Object\s+"
                         r"(?:-TypeName\s+)?(?:System\.)?IO\.(?:StreamWriter|FileStream|BinaryWriter)\b", re.I),
    "member": re.compile(r"\.(Write|WriteLine|WriteAllText|CopyTo|MoveTo|Create|CreateText|AppendText|Delete|"
                         r"Encrypt|Decrypt|Save)\s*\(", re.I),
    # round 8 (R2): New-Item of a file (-ItemType File or none) truncates an existing one with -Force, a link with -Force
    # replaces the name; an attribute set on a file is set for every link of it; [IO.Directory] deletes and moves;
    # code the lint cannot read (a type kept in a variable, Invoke-Expression, a child PowerShell's -Command)
    "new-item": re.compile(CMD + r"(?:New-Item|ni)(?![\w-])", re.I),
    "attribute": re.compile(r"\.(?:IsReadOnly|Attributes)\s*(?:[-+*/]?=)(?!=)|" + CMD + r"attrib(?:\.exe)?(?![\w-])|"
                            + CMD + r"(?:Set-ItemProperty|sp)(?![\w-])(?=[^;|]*-Name\s+['\"]?(?:IsReadOnly|Attributes)\b)",
                            re.I),
    "dir-method": re.compile(r"\[(?:System\.)?IO\.(?:Directory|DirectoryInfo)\]::(Delete|Move)\s*\(", re.I),
    "unreadable": re.compile(r"=\s*\[(?:System\.)?IO\.(?:File|FileInfo|Directory|DirectoryInfo|StreamWriter|FileStream|"
                             r"BinaryWriter)\]\s*$|" + CMD + r"(?:Invoke-Expression|iex)(?![\w-])|" + CMD
                             + r"(?:powershell|pwsh)(?:\.exe)?(?![\w-])(?=[^;|]*\s-(?:Command|c|EncodedCommand|enc|e)\b)",
                             re.I),
    "out-param": re.compile(r"\s-(?:OutFile|RedirectStandardOutput|RedirectStandardError)\s*:?\s+", re.I),
    "redirect": re.compile(r"(?<![-<>=])(?:\d|\*)?>>?(?![>&])"),
}


def param_value(stmt: str, names: str, start: int = 0) -> "str | None":
    m = re.compile(rf"\s-(?:{names})\s*:?\s+", re.I).search(stmt, start)
    return take_expr(stmt, m.end())[0] if m else None


def call_args(stmt: str, at: int) -> list[str]:
    """The arguments of the call whose ( is at stmt[at]."""
    group, _ = take_expr(stmt, at)
    return split_args(group[1:-1]) if group.startswith("(") and group.endswith(")") else []


def write_problems(stmt: str, known: dict, stdin: set, root: str) -> list[str]:
    """Why each write of a statement is not allowed ([]: it writes only into the repository or a process's stdin)."""
    blank = blank_strings(stmt)
    ok = lambda expr: repo_path(expr, known, root) is not None  # noqa: E731
    out = []
    if COPY_TOOL.search(stmt) and not OUTPUT_ONLY.match(stmt):
        out.append("robocopy / xcopy / cmd copy write into existing files: use Copy-StandTree / Copy-StandFile")
    for kind, rx in WRITES.items():
        for m in rx.finditer(blank):
            if kind == "copy-item" and not ok(param_value(stmt, "Destination", m.end())):
                out.append("Copy-Item into a stand: Copy-StandFile (a copy OUT of the stand goes to a repository path)")
            elif kind == "content":
                if re.fullmatch(r"Tee-Object|tee", m.group(0), re.I) and re.search(r"\s-Variable\b", stmt[m.end():], re.I):
                    continue  # into a variable
                if not ok(param_value(stmt, "LiteralPath|Path|FilePath", m.end())):
                    out.append("writes a file in place: Write-StandText / Write-StandLines")
            elif kind == "move":
                paths = [param_value(stmt, "LiteralPath|Path", m.end())]
                if re.search(r"\s-Destination\b", stmt[m.end():], re.I):
                    paths.append(param_value(stmt, "Destination", m.end()))
                if not all(ok(p) for p in paths):
                    out.append("deletes or moves a stand file: Remove-StandFile")
            elif kind == "file-method":
                args, method = call_args(stmt, m.end() - 1), m.group(1).lower()
                targets = args[1:2] if method == "copy" else args[:2] if method in ("move", "replace") else args[:1]
                if not targets or not all(ok(t) for t in targets):
                    out.append(f"[IO.File]::{m.group(1)} into a stand: the helpers of stand_common.ps1")
            elif kind == "stream":
                if stmt[m.end() - 1] == "(":  # [IO.StreamWriter]::new(...)
                    args = call_args(stmt, m.end() - 1)
                else:  # New-Object IO.StreamWriter <arguments> / -ArgumentList <arguments>
                    given = param_value(stmt, "ArgumentList|Args", m.end()) or take_expr(stmt, m.end())[0]
                    args = split_args(unwrap(given)) if given.startswith("(") and "," in blank_strings(given) \
                        else [given]
                first = args[0] if args else ""
                if not (re.search(r"\.StandardInput\b", first) or ok(first)):
                    out.append("a stream written into a file: Write-StandBytes / Write-StandText")
            elif kind == "member":
                method = m.group(1).lower()
                receiver = re.search(r"(\$[\w:]+(?:\.\w+)*)$", blank[:m.start()])
                parts = receiver.group(1).split(".") if receiver else []
                if method in ("write", "writeline") and parts and (
                        var_key(parts[0][1:]) in stdin or "standardinput" in [p.lower() for p in parts[1:]]):
                    continue
                if method in ("copyto", "save"):  # FileInfo.CopyTo(destination), XmlDocument.Save(path): our file
                    args = call_args(stmt, m.end() - 1)
                    if args and ok(args[0]):
                        continue
                out.append(f".{m.group(1)}() of something that is not a process's standard input or a repository file")
            elif kind == "new-item":
                kind_ = (param_value(stmt, "ItemType|Type", m.end()) or "File").strip("'\"").lower()
                force = re.search(r"\s-Force\b", stmt[m.end():], re.I)
                if kind_ == "directory" or (kind_ in ("hardlink", "symboliclink", "junction") and not force):
                    continue  # a folder, or a new link name (a scenario's bin_b): no file's bytes change
                path = param_value(stmt, "LiteralPath|Path", m.end()) or take_expr(stmt, m.end())[0]
                if not ok(path):
                    out.append("New-Item makes or truncates a stand file: Write-StandText / Write-StandBytes")
            elif kind == "attribute":
                path = param_value(stmt, "LiteralPath|Path", m.end())
                if not (path and ok(path)):
                    out.append("sets a file's attributes, which every hard link of it shares: never on a stand file")
            elif kind == "dir-method":
                args, method = call_args(stmt, m.end() - 1), m.group(1).lower()
                targets = args[:2] if method == "move" else args[:1]
                if not targets or not all(ok(t) for t in targets):
                    out.append(f"[IO.Directory]::{m.group(1)} in a stand: Remove-StandFile")
            elif kind == "unreadable":
                out.append("code the lint cannot read (a type kept in a variable, Invoke-Expression, a child "
                           "PowerShell's -Command): write it out with the helpers of stand_common.ps1")
            elif kind == "out-param" and not ok(take_expr(stmt, m.end())[0]):
                out.append("a file written by -OutFile / -RedirectStandard*: point it into the repository")
            elif kind == "redirect":
                target = take_expr(stmt, m.end())[0]
                if target.lower() != "$null" and not ok(target):
                    out.append("a redirection into a file: Write-StandText")
    return out


def lint_ps(text: str, script_dir: str, root: str) -> list[tuple[int, str, str]]:
    """(line, statement, why) for every write in a stand writer that the rule above does not allow."""
    lines = ps_code(text)
    known, stdin = repo_vars(lines, script_dir, root, text)
    return [(number, stmt, why) for number, code in lines for stmt in statements(code)
            for why in write_problems(stmt, known, stdin, root)]


def stand_writer_problems(tools: Path) -> list[str]:
    root = tools.parent.as_posix()
    return [f"{p.relative_to(tools.parent).as_posix()}:{number}: {why}: {stmt[:160]}"
            for p in stand_writers(tools)
            for number, stmt, why in lint_ps(p.read_text(encoding="utf-8", errors="replace"), p.parent.as_posix(), root)]


def test_stand_scripts_write_into_the_stand_only_through_the_helpers():
    bad = stand_writer_problems(ROOT / "tools")
    assert not bad, "a write into a stand that is not one of stand_common.ps1's helpers (docs/MODES.md section 5):\n" \
        + "\n".join(bad)


# The lint's own cases (round 7): each text is a scenario of tools\stand that dot-sources stand_common.ps1 (HEADER).
HEADER = "param([string]$Stand = '.\\fixture-stand', [string]$Tag = 'fixture')\n" \
         ". (Join-Path $PSScriptRoot '..\\stand_common.ps1')\n"
LINT_BAD = {
    "by-name": "$fixture = Join-Path $Stand 'zz.txt'\n"
               "Copy-Item -LiteralPath $a -Destination (Join-Path $fixture 'y') -Force\n",
    "outdir-moved": "$OutDir = Join-Path $PSScriptRoot '..\\..\\temp\\stand'\n$OutDir = $Stand\n"
                    "Copy-Item -LiteralPath $a -Destination (Join-Path $OutDir 'x.log') -Force\n",
    "outdir-escapes": "$OutDir = Join-Path $PSScriptRoot '..\\..\\..\\..\\elsewhere'\n"
                      "Copy-Item -LiteralPath $a -Destination (Join-Path $OutDir 'x.log') -Force\n",
    "child-climbs": "$OutDir = Join-Path $PSScriptRoot '..\\..\\temp\\stand'\n"
                    "Copy-Item -LiteralPath $a -Destination (Join-Path $OutDir '..\\..\\..\\x.log')\n",
    "redirect": "'ours' > (Join-Path $Stand 'gamedata\\configs\\axr_options.ltx')\n",
    "append": "$log = Join-Path $Stand 'appdata\\logs\\x.log'\n'ours' >> $log\n",
    "tee": "Get-Content $a | Tee-Object -FilePath (Join-Path $Stand 'fsgame_h.ltx')\n",
    "streamwriter": "$w = [System.IO.StreamWriter]::new((Join-Path $Stand 'user.ltx'))\n",
    "new-object": "$w = New-Object System.IO.StreamWriter (Join-Path $Stand 'user.ltx')\n",
    "create": "[System.IO.File]::Create((Join-Path $Stand 'd.txt')).Close()\n",
    "createtext": "$w = [IO.File]::CreateText((Join-Path $Stand 'd.txt'))\n",
    "appendtext": "$w = [IO.File]::AppendText((Join-Path $Stand 'd.txt'))\n",
    "writeall": "[IO.File]::WriteAllText(\"$Stand\\x.ltx\", 'y')\n",
    "cmd-copy": "cmd /c copy /y a.txt \"$Stand\\x.txt\"\n",
    "xcopy": "xcopy $src $Stand /e /y\n",
    "robocopy": "robocopy $src $Stand /E\n",
    "copy-into": "Copy-Item -LiteralPath $a -Destination $Stand\n",
    "split-line": "Copy-Item -LiteralPath $a `\n    -Destination (Join-Path $Stand 'x')\n",
    "set-content": "Set-Content -Path (Join-Path $Stand 'x') -Value 1\n",
    "remove-force": "Remove-Item -LiteralPath (Join-Path $Stand 'x') -Force\n",
    "move": "Move-Item -LiteralPath $a -Destination (Join-Path $Stand 'x')\n",
    "outfile": "Invoke-WebRequest -Uri $u -OutFile (Join-Path $Stand 'x')\n",
    "copyto": "$f = Get-Item (Join-Path $Stand 'x')\n$f.CopyTo((Join-Path $Stand 'y'), $true)\n",
    "after-block-comment": "<# a note #> Copy-Item -LiteralPath $a -Destination $Stand\n",
    "redirect-stdout": "Start-Process x -RedirectStandardOutput (Join-Path $Stand 'o.txt')\n",
}
LINT_GOOD = {
    "copy-out": "$OutDir = Join-Path $PSScriptRoot '..\\..\\temp\\stand'\n"
                "Copy-Item -LiteralPath (Join-Path $Stand 'appdata\\logs\\x.log') -Destination "
                "(Join-Path $OutDir \"${Tag}_x_$($pair[1]).log\") -Force\n",
    "copy-out-concat": "$OutDir = Join-Path $PSScriptRoot '..\\..\\temp\\stand'\n"
                       "Copy-Item -LiteralPath $l -Destination (Join-Path $OutDir (\"${Tag}_h_\" + $_.Name + '.log'))\n",
    "copy-out-keep": "$keep = Join-Path $script:StandDir 'axr_options.before.ltx'\n"
                     "if (-not (Test-Path -LiteralPath $keep)) { Copy-Item -LiteralPath $opt -Destination $keep }\n",
    "stdin": "$in = [System.IO.StreamWriter]::new($p.StandardInput.BaseStream, $enc)\n"
             "foreach ($l in @('a', 'b')) { $in.WriteLine($l); Start-Sleep 1 }\n$in.Close()\n",
    "stdin-direct": "$server.StandardInput.WriteLine('quit')\n",
    "null": "& git status 2>$null\n$x = foo 2>&1\nbar *>&1 | Out-Null\nbaz > $null\n",
    "strings": "Write-Host \"a -> b > c\"\n$l = $l -replace '[0-9a-f]{32,}', '<hidden>'\n",
    "comments": "# Copy-Item -Force into $Stand, robocopy\n<# robocopy $a $Stand\n Set-Content x #>\n",
    "here-string": "$t = @'\nSet-Content -Path $Stand\nrobocopy a b\n'@\n",
    "fixture": "$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\\..')).Path\n"
               "$fixture = Join-Path $repo \"tests\\fixtures\\saves\\$Save\"\n"
               "[System.IO.File]::WriteAllLines((Join-Path $fixture 'README.md'), $lines, $enc)\n"
               "foreach ($f in $files) { Copy-Item -LiteralPath $f.FullName -Destination (Join-Path $fixture $f.Name) -Force }\n",
    "param-default": "param([string]$OutDir = (Join-Path $PSScriptRoot '..\\..\\temp\\stand'), [string]$Out = 'o')\n"
                     "$outPath = Join-Path $OutDir $Out\n$errPath = $outPath + '.err'\n"
                     "Start-Process x -RedirectStandardOutput $outPath -RedirectStandardError $errPath\n",
    "helpers": "Write-StandText -Path (Join-Path $Stand 'fsgame_h.ltx') -Text 'x' -Encoding $cp\n"
               "Copy-StandFile -From $log -To (Join-Path $Stand 'y')\nRemove-StandFile -Path $probe\n"
               "Copy-StandTree @copy\n$copy = @{ From = $a; To = $b }\n",
    "split-line-out": "$OutDir = Join-Path $PSScriptRoot '..\\..\\temp\\stand'\n"
                      "Copy-Item -LiteralPath $log `\n    -Destination (Join-Path $OutDir 'x.log') -Force\n",
    "two-writes": "$OutDir = Join-Path $PSScriptRoot '..\\..\\temp\\stand'\n"
                  "foreach ($p in $pairs) { Copy-Item -LiteralPath $p -Destination (Join-Path $OutDir 'a'); "
                  "Copy-Item -LiteralPath $p -Destination (Join-Path $OutDir 'b') }\n",
    "tee-variable": "$x = Get-Content $a | Tee-Object -Variable seen\n",
    "string-text": "Write-Host \"$OutDir = $Stand; Copy-Item -Destination $Stand\"\n",
}
LINT_BAD["second-write"] = ("$OutDir = Join-Path $PSScriptRoot '..\\..\\temp\\stand'\n"
                            "foreach ($p in $pairs) { Copy-Item -LiteralPath $p -Destination (Join-Path $OutDir 'a'); "
                            "Copy-Item -LiteralPath $p -Destination (Join-Path $Stand 'b') }\n")
LINT_BAD["string-assignment"] = ("$OutDir = Join-Path $PSScriptRoot '..\\..\\temp\\stand'\n$OutDir = \"$Stand\"\n"
                                 "Copy-Item -LiteralPath $a -Destination (Join-Path $OutDir 'x')\n")
LINT_BAD["alias"] = "copy $a (Join-Path $Stand 'x')\ndel (Join-Path $Stand 'y') -Force\nsc -Path $Stand -Value 1\n"
LINT_BAD["cmd-quoted"] = "cmd /c \"copy /y a.txt $Stand\\x.txt\"\n"
LINT_BAD["start-robocopy"] = "Start-Process -FilePath 'robocopy.exe' -ArgumentList \"$a $Stand /E\" -Wait\n"
LINT_BAD["start-cmd"] = "Start-Process cmd -ArgumentList '/c copy a b' -Wait\n"
LINT_GOOD["message"] = "Write-Host 'robocopy is not used here: Copy-StandTree'\nif ($x) { throw \"no xcopy\" }\n"
# Guard round 8 (the review of round 7, R1): Remove-Item without -Force deleted a mod's read-write file through a
# junction folder; every delete is a write now, and a stand file goes through Remove-StandFile
OUT_DIR = "$OutDir = Join-Path $PSScriptRoot '..\\..\\temp\\stand'\n"
LINT_BAD["remove-plain"] = "Remove-Item -LiteralPath (Join-Path $Stand 'x')\n"
LINT_BAD["remove-test-path"] = ("$log = Join-Path $Stand 'appdata\\logs\\x.log'\n"
                                "if (Test-Path -LiteralPath $log) { Remove-Item -LiteralPath $log }\n")
LINT_BAD["remove-alias"] = "del (Join-Path $Stand 'y')\nri -Path (Join-Path $Stand 'z')\n"
LINT_GOOD["remove-own"] = OUT_DIR + "Remove-Item -LiteralPath (Join-Path $OutDir 'x.out') -ErrorAction SilentlyContinue\n"
# R2: writes the lint did not see (each one changed a hard-linked mod file in the review's harness, or could)
LINT_BAD["new-item-file"] = "New-Item -ItemType File -Force -Path (Join-Path $Stand 'gamedata\\configs\\x.ltx') | Out-Null\n"
LINT_BAD["new-item-default"] = "New-Item -Path (Join-Path $Stand 'x.txt') -Value 'ours' -Force\n"
LINT_BAD["new-link-force"] = "New-Item -ItemType HardLink -Force -Path (Join-Path $Stand 'x') -Target $a\n"
LINT_BAD["xml-save"] = "$xml = [xml](Get-Content $a)\n$xml.Save((Join-Path $Stand 'gamedata\\configs\\x.xml'))\n"
LINT_BAD["isreadonly"] = "(Get-Item (Join-Path $Stand 'x')).IsReadOnly = $false\n"
LINT_BAD["set-itemproperty"] = "Set-ItemProperty -LiteralPath (Join-Path $Stand 'x') -Name IsReadOnly -Value $false\n"
LINT_BAD["attrib"] = "attrib -r (Join-Path $Stand 'x')\n"
LINT_BAD["attributes"] = "$f = Get-Item (Join-Path $Stand 'x')\n$f.Attributes = 'Normal'\n"
LINT_BAD["directory-delete"] = "[System.IO.Directory]::Delete((Join-Path $Stand 'gamedata\\x'), $true)\n"
LINT_BAD["directory-move"] = "[IO.Directory]::Move((Join-Path $Stand 'a'), (Join-Path $Stand 'b'))\n"
LINT_BAD["foreach-reassign"] = (OUT_DIR + "foreach ($OutDir in @($Stand)) "
                                "{ Copy-Item -LiteralPath $a -Destination (Join-Path $OutDir 'x') }\n")
LINT_BAD["set-variable"] = (OUT_DIR + "Set-Variable -Name OutDir -Value $Stand\n"
                            "Copy-Item -LiteralPath $a -Destination (Join-Path $OutDir 'x')\n")
LINT_BAD["function-parameter"] = ("function Put([string]$StandDir) "
                                  "{ Copy-Item -LiteralPath $a -Destination (Join-Path $StandDir 'x') }\nPut $Stand\n")
LINT_BAD["param-in-function"] = ("function Put {\n    param([string]$StandDir)\n"
                                 "    Copy-Item -LiteralPath $a -Destination (Join-Path $StandDir 'x')\n}\n")
LINT_BAD["child-var-climbs"] = (OUT_DIR + "$up = '..\\..\\..\\..\\game-dev\\gamedata\\x.ltx'\n"
                                "Copy-Item -LiteralPath $a -Destination (Join-Path $OutDir $up)\n")
LINT_BAD["io-file-in-variable"] = "$f = [IO.File]\n$f::WriteAllText((Join-Path $Stand 'x'), 'y')\n"
LINT_BAD["iex"] = "iex \"Set-Content -Path $Stand\\x -Value 1\"\n"
LINT_BAD["invoke-expression"] = "Invoke-Expression $cmd\n"
LINT_BAD["child-powershell"] = "powershell -NoProfile -Command \"Set-Content -Path '$Stand\\x' -Value 1\"\n"
LINT_BAD["child-pwsh-encoded"] = "pwsh -EncodedCommand $b64\n"
LINT_GOOD["new-item-dir"] = "New-Item -ItemType Directory -Force -Path (Join-Path $Stand 'appdata_t') | Out-Null\n"
LINT_GOOD["new-link"] = "New-Item -ItemType HardLink -Path (Join-Path $Stand 'bin_b\\x.dll') -Target $a | Out-Null\n"
LINT_GOOD["new-item-own-file"] = OUT_DIR + "New-Item -ItemType File -Force -Path (Join-Path $OutDir 'x.txt') | Out-Null\n"
LINT_GOOD["xml-save-own"] = OUT_DIR + "$xml.Save((Join-Path $OutDir 'x.xml'))\n"
LINT_GOOD["child-var-plain"] = OUT_DIR + "$name = 'x.log'\nCopy-Item -LiteralPath $a -Destination (Join-Path $OutDir $name)\n"
LINT_GOOD["powershell-file"] = "$o = @(& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $guard -Script $s)\n"
LINT_GOOD["function-parameter-own"] = ("function Put([string]$Name) "
                                       "{ Copy-StandFile -From $a -To (Join-Path $Stand $Name) }\nPut 'x'\n")


@pytest.mark.parametrize("case", sorted(LINT_BAD))
def test_powershell_write_lint_catches(case):
    script_dir = (ROOT / "tools" / "stand").as_posix()
    bad = lint_ps(HEADER + LINT_BAD[case], script_dir, ROOT.as_posix())
    assert bad, f"the lint let this write into the stand pass:\n{LINT_BAD[case]}"


@pytest.mark.parametrize("case", sorted(LINT_GOOD))
def test_powershell_write_lint_allows_the_repository_and_stdin(case):
    script_dir = (ROOT / "tools" / "stand").as_posix()
    assert lint_ps(HEADER + LINT_GOOD[case], script_dir, ROOT.as_posix()) == []


def test_powershell_write_lint_needs_stand_common_for_its_folders():
    # without the dot-sourced stand_common.ps1, $script:Root / $script:StandDir name nothing known
    text = "param([string]$Root)\nCopy-Item -LiteralPath $a -Destination (Join-Path $Root 'temp\\x')\n" \
           "Copy-Item -LiteralPath $a -Destination (Join-Path $script:StandDir 'x')\n"
    assert len(lint_ps(text, (ROOT / "tools").as_posix(), ROOT.as_posix())) == 2
    # a stand_common.ps1 that is not tools\stand_common.ps1 (a file of that name next to a scenario) names nothing
    other = ". (Join-Path $PSScriptRoot 'stand_common.ps1')\n" \
            "Copy-Item -LiteralPath $a -Destination (Join-Path $script:StandDir 'x')\n"
    assert len(lint_ps(other, (ROOT / "tools" / "stand").as_posix(), ROOT.as_posix())) == 1
    assert lint_ps(other, (ROOT / "tools").as_posix(), ROOT.as_posix()) == []


def test_a_new_stand_script_is_linted_without_being_listed(work):
    # a scenario nobody added to any list: found and checked when the test runs (not when pytest collected)
    tools = work / "tools"
    (tools / "stand").mkdir(parents=True)
    (tools / "stand" / "zz_new_scenario.ps1").write_text(HEADER + LINT_BAD["redirect"], encoding="utf-8")
    (tools / "new_tool.ps1").write_text("param([string]$Game)\nSet-Content -Path (Join-Path $Game 'x') -Value 1\n",
                                        encoding="utf-8")
    (tools / "sub").mkdir()
    (tools / "sub" / "helper.psm1").write_text("function f { robocopy a b }\n", encoding="utf-8")
    found = {p.relative_to(work).as_posix() for p in stand_writers(tools)}
    assert found == {"tools/stand/zz_new_scenario.ps1", "tools/new_tool.ps1", "tools/sub/helper.psm1"}
    bad = stand_writer_problems(tools)
    assert {line.split(":", 1)[0] for line in bad} == found, bad


# The Python tools of tools/ that can write into a game root (they take --stand / --game / an output root, name the
# stand, or write through tools/mo2_stand.py): no in-place write. A stand file goes through mo2_stand.replace_file /
# remove_file; what stays below writes into our own folders or a file it has just made, each line named with its reason.
GAME_ROOT_PY = re.compile(r"--stand\b|--game\b|RayLinkGames|game-dev|import mo2_stand", re.I)
IN_PLACE_PY = re.compile(r"\.write_(?:bytes|text)\(|\bopen\([^\n]*['\"](?![^'\"]*x)[rbt]*[wa+][rbt+]*['\"]|"
                         r"\bshutil\.(?:copy\w*|move)\(|\bos\.(?:chmod|utime|truncate)\(|\.(?:chmod|touch)\(")
RELEASE_WRITE_REASON = ("the release's own files in the repository or under its temp folder. "
                        "release.py passes --stand to check_gates for a read-only check.")
PY_WRITES_ALLOWED = [
    ("check_gates.py", r"^mark\.write_text\(", "the tests mark in the repository's temp\\gates"),
    ("mo2_stand.py", r"^shutil\.copy2\(src, dst\)$", "_place: the old name went first (_unlink): a new file"),
    ("mo2_stand.py", r"^os\.chmod\(dst, stat\.S_IWRITE \| stat\.S_IREAD\)", "_place: our own fresh copy"),
    ("mo2_stand.py", r"^tmp\.write_text\(json\.dumps\(state", "its manifest's temp file, unlinked first, then os.replace"),
    ("mo2_stand.py", r"^Path\(args\.report\)\.write_text\(", "the report, under the repository's temp"),
    ("release.py", r'^\(root / PARTS_FILE\)\.write_bytes\(text\.encode\("utf-8"\)\)$', RELEASE_WRITE_REASON),
    ("release.py", r"^shutil\.copy2\(exe, asset\)$", RELEASE_WRITE_REASON),
    ("release.py", r'^\(work / "verified\.json"\)\.write_text\(json\.dumps\(result, ensure_ascii=False, indent=2\), '
                   r'encoding="utf-8"\)$', RELEASE_WRITE_REASON),
    ("release.py", r'^\(work / f"\{repo\}-stable-before\.json"\)\.write_text\(json\.dumps\(latest, ensure_ascii=False, indent=2\), '
                   r'encoding="utf-8"\)$', RELEASE_WRITE_REASON),
    ("release.py", r'^message\.write_text\(f"\{n\.engine_title\}', RELEASE_WRITE_REASON),
    ("release.py", r'^\(work / "source-targets\.json"\)\.write_text\(', RELEASE_WRITE_REASON),
    ("release.py", r'^\(work / "release\.json"\)\.write_text\(json\.dumps\(asdict\(n\)', RELEASE_WRITE_REASON),
    ("release.py", r'^path\.write_text\("", encoding="utf-8"\)$', "prepare: the empty release notes under its temp folder"),
    ("stand_overlay.py", r"^keep\.write_bytes\(", "the backup folder (never a stand file)"),
    ("stand_overlay.py", r"^listed\.write_text\(", "the backup folder's list of added files"),
    ("stand_head.py", r"^\(backup / name\)\.write_text\(", "a list of the backup folder (the run history)"),
    ("stand_head.py", r"^keep\.write_bytes\(data\)$", "keep_copy: the backup folder"),
]
def py_stand_writers(tools: Path) -> list[Path]:
    """Found when the test runs (round 7), as the PowerShell ones are."""
    return sorted(p for p in tools.rglob("*.py") if "__pycache__" not in p.parts
                  and (p.name == "mo2_stand.py" or GAME_ROOT_PY.search(p.read_text(encoding="utf-8", errors="replace"))))


def test_python_stand_tools_never_write_in_place():
    writers = py_stand_writers(ROOT / "tools")
    names = {p.name for p in writers}
    assert {"stand_head.py", "stand_overlay.py", "mo2_stand.py", "check_gates.py"} <= names, names
    bad, used = [], set()
    for path in writers:
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            code = line.strip()
            if code.startswith("#") or not IN_PLACE_PY.search(code):
                continue
            hit = [i for i, (name, rx, _) in enumerate(PY_WRITES_ALLOWED) if name == path.name and re.search(rx, code)]
            if hit:
                used.update(hit)
            else:
                bad.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {code}")
    assert not bad, "an in-place write in a tool that writes into a game root (use mo2_stand.replace_file):\n" + \
        "\n".join(bad)
    stale = [PY_WRITES_ALLOWED[i][:2] for i in range(len(PY_WRITES_ALLOWED)) if i not in used]
    assert not stale, f"PY_WRITES_ALLOWED names lines that are gone: {stale}"


SERVER_FSGAME = "$app_data_root$ = true | false | $fs_root$ | appdata\\\r\n$game_data$ = false| true| $fs_root$| gamedata\\\r\n"


@pytest.mark.powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell is not here")
def test_stand_server_never_writes_through_a_link(work):
    # review 5, B1: fsgame_server.ltx and appdata_server\ of a launcher-made stand may be hard links to the mods' files
    stand = work / "stand"
    (stand / "bin").mkdir(parents=True)
    (stand / ".raylink-stand.json").write_text(json.dumps({"format": 1, "entries": []}), encoding="utf-8")
    (stand / "fsgame.ltx").write_bytes(SERVER_FSGAME.encode("cp1251"))
    write(stand, "appdata/shaders.ltx", "[the mods' new shaders]\n")
    write(stand, "appdata/presets/a.ltx", "[preset a]\n")
    write(stand, "appdata/user.ltx", "coop_nick the player\n")
    linked = {
        "fsgame_server.ltx": b"[an old fsgame_server of a mod]\r\n",
        # Copy-StandTree keeps equal size and time, so use different sizes for files written in the same clock tick.
        "appdata_server/shaders.ltx": b"[the mod's old shaders, the first ones]\n",
        "appdata_server/presets/a.ltx": b"[the mod's preset a]\n",
    }
    originals = {rel: mod_link(work, stand, rel, data) for rel, data in linked.items()}
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "prepare_stand_server.ps1"),
            "-Stand", str(stand)]
    done = subprocess.run(args, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    for rel, data in linked.items():
        assert untouched(originals[rel], data), rel
        assert os.stat(originals[rel]).st_nlink == 1, rel
    server = (stand / "fsgame_server.ltx").read_bytes().decode("cp1251")
    assert "appdata_server\\" in server and "$game_data$" in server, server
    assert (stand / "appdata_server/shaders.ltx").read_text(encoding="utf-8") == "[the mods' new shaders]\n"
    assert (stand / "appdata_server/presets/a.ltx").read_text(encoding="utf-8") == "[preset a]\n"
    user = (stand / "appdata_server/user.ltx").read_bytes()
    assert b"coop_nick server" in user and b"the player" not in user
    # again: the same bytes stay, user.ltx is kept
    (stand / "appdata_server/user.ltx").write_bytes(b"coop_nick server two\r\n")
    again = subprocess.run(args, capture_output=True, text=True, timeout=120)
    assert again.returncode == 0, again.stdout + again.stderr
    assert (stand / "appdata_server/user.ltx").read_bytes() == b"coop_nick server two\r\n"


# --- Scenario verdicts use only this run's output -------------------------------------------------------------------

B1_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
. '{tools}\stand_common.ps1'
function Invoke-HeadProfile {{ param([string]$Stand) }}  # no stand here: a no-op
$s = @{{ Name = 'fake_group'; Script = '{script}'; Args = ''; TagArg = $false; StandArg = $null;
    Pass = @('steps done: host True, client True', 'squads: PASS'); Bad = @('squads: FAIL') }}
$stale = Join-Path $script:StandDir 'b57_stand_fake_group.out'
New-Item -ItemType Directory -Force -Path $script:StandDir | Out-Null
[System.IO.File]::WriteAllLines($stale, [string[]]@('steps done: host True, client True', 'squads: PASS (an older run)'))
$lock = $null
if ('{lock}' -eq 'yes') {{ $lock = [System.IO.File]::Open($stale, 'Open', 'Write', 'Read') }}  # an orphaned scenario
try {{ $r = Invoke-Scenario -Scenario $s -Tag 'b57' -Stand '{stand}' }} finally {{ if ($lock) {{ $lock.Close() }} }}
"verdict Ok=$($r.Ok); problems: $($r.Problems -join ' | ')"
"""


@pytest.mark.powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize(("script", "body", "lock", "ok", "why"), [
    # the older output of the same tag is held open: this run is not judged (before: Ok=True from the old .out)
    ("fake_group.ps1", "Write-Output 'squads: FAIL (this run)'\nexit 1\n", "yes", False, "could not be removed"),
    # the scenario fails and exits 1; the older PASS output must not count
    ("fake_group.ps1", "Write-Output 'squads: FAIL (this run)'\nexit 1\n", "no", False, "scenario exit code: 1"),
    # the scenario prints every pass line but throws at the end: a failed run
    ("fake_group.ps1", "Write-Output 'steps done: host True, client True'\nWrite-Output 'squads: PASS'\n"
                       "$ErrorActionPreference = 'Stop'\nthrow 'the server did not quit'\n", "no", False,
     "scenario exit code: 1"),
    # the guard cannot start the scenario (no such script): no 'run finished' from this run's file either
    ("missing_group.ps1", "", "no", False, "stderr"),
    # control: a passing scenario passes
    ("fake_group.ps1", "Write-Output 'steps done: host True, client True'\nWrite-Output 'squads: PASS'\n", "no", True, ""),
])
def test_scenario_verdict_is_bound_to_this_run(work, script, body, lock, ok, why):
    tools = work / "tools"
    (tools / "stand").mkdir(parents=True)
    shutil.copy2(ROOT / "tools" / "stand_common.ps1", tools / "stand_common.ps1")
    shutil.copy2(ROOT / "tools" / "stand" / "run_guarded.ps1", tools / "stand" / "run_guarded.ps1")
    write(tools, "stand/fake_group.ps1", body)
    code = B1_SCRIPT.format(tools=tools, script=script, lock=lock, stand=work / "nostand")
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", code],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    line = next(l for l in done.stdout.splitlines() if l.startswith("verdict"))
    assert line.startswith(f"verdict Ok={ok}"), done.stdout
    assert why in line, line


SPACED_STAND_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
. '{tools}\stand_common.ps1'
function Invoke-HeadProfile {{ param([string]$Stand) }}  # no stand here: a no-op
$s = @{{ Name = 'fake_group'; Script = 'fake_group.ps1'; Args = ''; TagArg = $true; StandArg = '-Stand';
    Pass = @('fake_group: PASS'); Bad = @('fake_group: FAIL') }}
New-Item -ItemType Directory -Force -Path $script:StandDir | Out-Null
$r = Invoke-Scenario -Scenario $s -Tag 'b57' -Stand '{stand}'
"verdict Ok=$($r.Ok); problems: $($r.Problems -join ' | ')"
"""


@pytest.mark.powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell is not here")
def test_a_stand_path_with_spaces_reaches_the_scenario_whole(work):
    # Stands live under "RayLink Developing\RayLink Stands": the path the runner hands a scenario has spaces, and
    # Windows PowerShell passes a quote inside a native argument unescaped, so the scenario got the path in pieces.
    tools = work / "tools"
    (tools / "stand").mkdir(parents=True)
    shutil.copy2(ROOT / "tools" / "stand_common.ps1", tools / "stand_common.ps1")
    shutil.copy2(ROOT / "tools" / "stand" / "run_guarded.ps1", tools / "stand" / "run_guarded.ps1")
    write(tools, "stand/fake_group.ps1",
          "param([string]$Tag, [string]$Stand)\nWrite-Output \"stand=[$Stand] tag=[$Tag]\"\nWrite-Output 'fake_group: PASS'\n")
    stand = work / "RayLink Stands" / "GAMMA" / "dev b78"
    stand.mkdir(parents=True)
    code = SPACED_STAND_SCRIPT.format(tools=tools, stand=stand)
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", code],
                          capture_output=True, text=True)
    assert "verdict Ok=True" in done.stdout, done.stdout + done.stderr
    outs = list(work.rglob("b57_stand_fake_group.out"))
    assert outs, done.stdout + done.stderr
    text = outs[0].read_text(encoding="utf-8", errors="replace")
    assert f"stand=[{stand}] tag=[b57]" in text, text


@pytest.mark.powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("profile", [False, True], ids=["stock", "profile"])
def test_deploy_ps1_never_builds_over_the_launchers_stand(work, profile):
    # R21: deploy.ps1's robocopy /MIR (stock) would purge the launcher's stand and write through its links
    game = work / "game"
    (game / "bin").mkdir(parents=True)
    (game / "fsgame.ltx").write_text("$app_data_root$ = true | false | $fs_root$ | appdata\\\r\n", encoding="cp1251")
    exe = work / "AnomalyDX11AVX.exe"
    exe.write_bytes(b"MZ")
    stand = work / "game-dev"
    (stand / "gamedata" / "scripts").mkdir(parents=True)
    (stand / ".raylink-stand.json").write_text(json.dumps({"format": 1, "entries": []}), encoding="utf-8")
    items = mod_link(work, stand, "gamedata/scripts/e.script", b"a GAMMA mod's file")
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "deploy.ps1"),
            "-TestRoot", str(stand), "-SkipGameBin", "-GameDir", str(game), "-BuiltExe", str(exe),
            "-EngineGamedata", str(work), "-ModGamedata", str(work / "none")]
    if profile:
        args += ["-Profile", "G.A.M.M.A", "-Mo2Dir", str(work / "mo2")]
    done = subprocess.run(args, capture_output=True, text=True, timeout=120)
    assert done.returncode != 0 and "launcher's stand" in done.stdout + done.stderr, done.stdout + done.stderr
    assert untouched(items, b"a GAMMA mod's file") and (stand / "gamedata/scripts/e.script").is_file()


def test_scenarios_name_the_world_stage_file_without_its_folder():
    # The engine takes -coop_stage as one token and reads it from the server's app data: a full stand path breaks
    # on the spaces of a stand under RayLink Stands, so a scenario passes only the file name.
    bad = []
    for script in sorted((ROOT / "tools" / "stand").glob("*.ps1")):
        for number, line in enumerate(script.read_text(encoding="utf-8-sig").splitlines(), 1):
            for value in re.findall(r"-coop_stage\s+([^\s'\"]+)", line):
                if not re.fullmatch(r"\$\w*[Nn]ame|\$\(\$\w+\.StageName\)|[\w.-]+\.ltx", value):
                    bad.append(f"{script.name}:{number}: {value}")
    assert bad == []


@pytest.mark.powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell is not here")
def test_shared_file_scenarios_take_a_dev_stand_under_raylink_stands(work):
    # Stands moved under RayLink Stands\GAMMA\dev-<build>; scenarios that rewrite shared stand files took only the
    # launcher's old stand and refused every stand there.
    dev = work / "RayLink Stands" / "GAMMA" / "dev-b78"
    other = work / "RayLink Stands" / "GAMMA" / "stable-b77"
    code = (f". '{ROOT / 'tools' / 'stand_common.ps1'}'\n"
            f"Assert-GammaDevStand '{dev}'\n"
            f"try {{ Assert-GammaDevStand '{other}' }} catch {{ \"refused: $($_.Exception.Message)\" }}\n")
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", code],
                          capture_output=True, text=True)
    assert done.stdout.splitlines() == [str(dev), "refused: use the game-dev stand"], done.stdout + done.stderr
