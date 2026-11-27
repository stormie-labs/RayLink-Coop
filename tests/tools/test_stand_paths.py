"""The player-path scenarios of tools/stand (tools/stand/player_paths.ps1): one scenario per path and mode, each in the
registry and in its mode's runner on the stand kinds its path exists on, with a probe of its own, and a judge that names
every real symptom of its path (the scenarios' -DryRun) in the lines the runner fails on."""
import re
import shutil
import subprocess

import pytest

import check_gates as gates
from conftest import ROOT

STAND = ROOT / "tools" / "stand"
POWERSHELL = shutil.which("powershell")
# path -> (its probe, the roles its scenarios start, the stand kinds it runs on, the fixtures its judge must reject)
PATHS = {
    "bolts": ("coop_zz_bolts.script", {"group": ("boltsh", "boltsp"), "server": ("boltsp",)}, ("gamma", "anomaly"), 4),
    "throw": ("coop_zz_throw.script", {"group": ("throwp",), "server": ("throwp",)}, ("gamma", "anomaly"), 6),
    "skinning": ("coop_zz_skin.script", {"group": ("skinp",), "server": ("skinp",)}, ("gamma",), 3),
    "hits": ("coop_zz_hits.script", {"group": ("hitsh", "hitsp"), "server": ("hitsp",)}, ("gamma", "anomaly"), 6),
    "sidor_board": ("coop_zz_sidor.script", {"group": ("sidorp",), "server": ("sidorp",)}, ("gamma", "anomaly"), 6),
}
MODES = {"group": "hostplay", "server": "srv"}
NAMES = [f"{path}_{kind}" for path in PATHS for kind in MODES]
ROW = re.compile(r"^\s*@\{ Name = '(?P<name>[^']+)'; Script = '(?P<script>[^']+)';.*?Pass = @\((?P<pass>.*?)\); "
                 r"Bad = @\((?P<bad>.*?)\)(?:; Kinds = @\((?P<kinds>[^)]*)\))? \},?[ \t]*$", re.M)


def runner_rows(mode: str) -> dict[str, dict[str, str]]:
    text = (ROOT / "tools" / f"stand_{mode}.ps1").read_text(encoding="utf-8")
    return {m["name"]: m.groupdict() for m in ROW.finditer(text)}


def literals(group: str) -> list[str]:
    return re.findall(r"'((?:[^']|'')*)'", group or "")


@pytest.mark.parametrize("name", NAMES)
def test_each_player_path_runs_once_in_its_own_mode_and_kinds(name):
    path, kind = name.rsplit("_", 1)
    mode, other = MODES[kind], MODES["server" if kind == "group" else "group"]
    assert gates.SCENARIOS[mode].count(name) == 1 and name not in gates.SCENARIOS[other]
    kinds = PATHS[path][2]
    assert (name in gates.KIND_SCENARIOS["anomaly"][mode]) == ("anomaly" in kinds), name
    row = runner_rows(mode)[name]
    assert row["script"] == f"{name}.ps1" and (STAND / row["script"]).is_file()
    assert literals(row["pass"]) == [f"(?m)^{name}: PASS$"]
    assert literals(row["bad"]) == ["^! ", rf"^{name}: FAIL\b"]
    assert tuple(literals(row["kinds"])) == (kinds if "anomaly" in kinds else ()), row


@pytest.mark.parametrize("name", NAMES)
def test_each_player_path_scenario_starts_its_probe_roles_and_has_no_stand_root(name):
    path, kind = name.rsplit("_", 1)
    probe, roles, _, _ = PATHS[path]
    text = (STAND / f"{name}.ps1").read_text(encoding="utf-8")
    probe_text = (STAND / probe).read_text(encoding="utf-8")
    assert re.search(rf"ProbeScript = '{re.escape(probe)}'", text), name
    # a Co-op scenario names each process's role on its command line, a Server scenario its player's (Spec.Probe)
    started = set(re.findall(r"-coop_probe (\w+)", text)) | set(re.findall(r"\bProbe = '(\w+)'", text))
    assert sorted(started) == sorted(roles[kind]), name
    for role in roles[kind]:
        assert re.search(rf"\b{role}\b", probe_text), (probe, role)
    assert f"tools/stand/{name}.ps1" in probe_text, f"{probe} names the scenarios that install it"
    # the runner passes the stand: a scenario names no stand root of its own, the stand of either kind is the runner's
    assert not re.search(r"[A-Za-z]:\\\\?[A-Za-z]", text) and re.search(r"^\s*\[string\]\$Stand,\s*$", text, re.M), name
    assert ". (Join-Path $PSScriptRoot 'player_paths.ps1')" in text and f"Write-PathVerdict '{name}' $problems" in text


# One PowerShell for every judge: each scenario's -DryRun, then a judge that misses a symptom, which its dry run must refuse.
DRIVER = r"""
param($Root)
$ErrorActionPreference = 'Continue' # a dry run that writes to stderr is judged by its lines, not stopped here
foreach ($name in $args) {
    $out = @(& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root "tools\stand\$name.ps1") -DryRun 2>&1)
    Write-Output "scenario=$name exit=$LASTEXITCODE"
    $out | ForEach-Object { Write-Output "$_" }
}
$ErrorActionPreference = 'Stop'
. (Join-Path $Root 'tools\stand_common.ps1')
. (Join-Path $Root 'tools\stand\player_paths.ps1')
function Get-ThrowProblems([string[]]$PlayerLines, [hashtable]$Deciders) { }
try { Test-PathJudge 'blind_throw' 'throw' 'Server'; Write-Output 'blind judge: passed' }
catch { Write-Output "blind judge: $_" }
# a judge that names a step with no press as a throw that did not fly as well: the case's Absent text refuses it
$nothing = @(Get-PathCases 'throw' 'Server' 'map server 1' | Where-Object { $_.Name -eq 'nothing to throw at the join' })
function Get-PathCases { $nothing }
function Get-ThrowProblems([string[]]$PlayerLines, [hashtable]$Deciders) {
    'the player: the early step threw nothing: no bolt in the inventory within 10 s'
    'the player: no bolt he threw right after the join flew (within 10 s)'
}
try { Test-PathJudge 'merged_throw' 'throw' 'Server'; Write-Output "merged judge: passed $($nothing.Count)" }
catch { Write-Output "merged judge: $_" }
Write-PathVerdict 'clean_path' @()
try { Write-PathVerdict 'broken_path' @('the player: a symptom') } catch { Write-Output "verdict threw: $_" }
"""


@pytest.fixture(scope="module")
def dry_runs(module_work) -> dict[str, list[str]]:
    driver = module_work / "paths_driver.ps1"
    driver.write_text(DRIVER, encoding="utf-8")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(driver), str(ROOT), *NAMES],
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0 and not done.stderr, done.stdout + done.stderr
    blocks: dict[str, list[str]] = {"": []}
    key = ""
    for line in done.stdout.splitlines():
        m = re.match(r"^scenario=(\S+) exit=(-?\d+)$", line)
        if m:
            key = m[1]
            blocks[key] = [f"exit={m[2]}"]
        elif line.startswith(("blind judge:", "merged judge:", "verdict threw:", "clean_path", "! ", "broken_path")):
            blocks[""].append(line)
        else:
            blocks[key].append(line)
    return blocks


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("name", NAMES)
def test_each_player_path_judge_names_every_symptom_of_its_fixtures(name, dry_runs):
    path = name.rsplit("_", 1)[0]
    lines = dry_runs[name]
    rejected = PATHS[path][3]
    assert lines[0] == "exit=0" and lines[1:] == [f"{name} dry run: {rejected + 1} passed, 0 failed"], lines


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
def test_a_judge_that_misses_a_symptom_fails_its_dry_run(dry_runs):
    blind = [line for line in dry_runs[""] if line.startswith("blind judge:")]
    assert len(blind) == 1 and "blind_throw dry run: FAIL (refused at the join: no problem names" in blind[0], dry_runs[""]


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
def test_a_judge_that_names_a_step_with_no_press_as_a_throw_that_did_not_fly_fails_its_dry_run(dry_runs):
    merged = [line for line in dry_runs[""] if line.startswith("merged judge:")]
    assert len(merged) == 1 and "merged_throw dry run: FAIL (nothing to throw at the join: a problem names " \
        "'no bolt he threw right after the join flew', which the case is not" in merged[0], dry_runs[""]


# The Server player's character comes from the staging file, and the world gives him exactly its loadout (his character
# spawns no supplies): the throw scenario must stage the stalker's free kit of the stand, which holds his bolt, as the Co-op
# client gets it. The scenario's Spec is read from its file (the keys with constant values) and staged on a fixture stand.
LOADOUTS = """[shared]
medkit                  = true,2,75
[stalker_loadout]:shared
wpn_pm                  = false,1,0
bolt                    = false,1,0
bread                   = false,2,0
wpn_svt40               = true,1,550,1
[stalker_money]
money                   = 1000
"""
STAGE_DRIVER = r"""
param($Root, $Stand, $Scenario)
$ErrorActionPreference = 'Stop'
. (Join-Path $Root 'tools\stand_common.ps1')
. (Join-Path $Root 'tools\stand\player_paths.ps1')
function Get-ScenarioSpec([string]$Path) {
    $ast = [Management.Automation.Language.Parser]::ParseFile($Path, [ref]$null, [ref]$null)
    $call = $ast.Find({ param($n) $n -is [Management.Automation.Language.CommandAst] -and $n.GetCommandName() -eq 'Invoke-PathServerScenario' }, $true)
    $spec = @{}
    foreach ($pair in $call.CommandElements[1].KeyValuePairs) {
        $expr = $pair.Item2.PipelineElements[0].Expression
        $spec[$pair.Item1.Value] = if ($expr -is [Management.Automation.Language.StringConstantExpressionAst]) { $expr.Value } else { '<expr>' }
    }
    return $spec
}
$spec = Get-ScenarioSpec (Join-Path $Root "tools\stand\$Scenario.ps1")
Write-Output ("keys=" + (@($spec.Keys | Sort-Object) -join ','))
Write-Output '--- staged'
Write-Output (Get-PathStageText $spec $Stand)
Write-Output '--- given'
Write-Output (Get-PathStageText @{ Name = 'given'; Nick = 'given_tester'; Loadout = 'medkit' } $Stand)
"""


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
def test_the_server_thrower_is_staged_with_the_free_kit_and_its_bolt(module_work):
    stand = module_work / "stage_stand"
    kit = stand / "gamedata" / "configs" / "items" / "settings"
    kit.mkdir(parents=True, exist_ok=True)
    (kit / "new_game_loadouts.ltx").write_text(LOADOUTS, encoding="cp1251")
    driver = module_work / "stage_driver.ps1"
    driver.write_text(STAGE_DRIVER, encoding="utf-8")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(driver), str(ROOT), str(stand),
                           "throw_server"], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and not done.stderr, done.stdout + done.stderr
    out = done.stdout.splitlines()
    keys = out[0].removeprefix("keys=").split(",")
    assert out[0].startswith("keys=") and "Loadout" not in keys and {"Name", "Nick", "Probe"} <= set(keys), out
    staged = out[out.index("--- staged") + 1:out.index("--- given")]
    given = out[out.index("--- given") + 1:]
    assert "name = throw_tester" in staged and "map = rookie_village" in staged, staged
    assert "loadout = wpn_pm,bolt,bread,bread" in staged and "money = 1000" in staged, staged
    assert "loadout = medkit" in given and "money = 3000" in given, given


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
def test_the_verdict_lines_are_the_ones_the_runner_judges(dry_runs):
    # the runner's rows: Pass "(?m)^<name>: PASS$", Bad "^! " and "^<name>: FAIL\b" (one shape for every path)
    out = dry_runs[""]
    assert "clean_path: PASS" in out
    assert out.index("! the player: a symptom") < out.index("broken_path: FAIL (1 problem(s))"), out
    assert any(line == "verdict threw: broken_path: FAIL (1 problem(s))" for line in out), out
    assert re.search(r"(?m)^clean_path: PASS$", "\n".join(out)) and not re.search(r"(?m)^broken_path: PASS$", "\n".join(out))
