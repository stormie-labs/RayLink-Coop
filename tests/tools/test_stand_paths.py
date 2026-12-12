"""The player-path scenarios of tools/stand (tools/stand/player_paths.ps1): one scenario per path and mode, each in the
registry and in its mode's runner on the stand kinds its path exists on, with a probe of its own, and a judge that names
every real symptom of its path (the scenarios' -DryRun) in the lines the runner fails on."""
import json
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
    "hits": ("coop_zz_hits.script", {"group": ("hitsh", "hitsp"), "server": ("hitsp",)}, ("gamma", "anomaly"), 10),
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


HIT_SAMPLE = "[hits-stand] hit 1 by the shooter: {hp} off, bone {bone}, health 0.790000, dist {dist} m, ammo {ammo}, sample target {target}"
HIT_DEAD = "[hits-stand] dead after {hits} hit(s) by the shooter, {others} by others, at 15.1 m, difficulty 1, target {target}"
HIT_GROK = "[hits-stand] ballistics grok_bo"
HIT_PLACEMENT = "[hits-stand] firing line shooter -82.600 -21.700 -225.400, target -68.600 -21.500 -231.000"


def hit_samples(hp="0.210000", bone=12, count=5, dist="15.125", ammo="ammo_5.45x39_fmj", barrel=None):
    suffix = f", barrel {barrel}" if barrel is not None else ""
    return [HIT_SAMPLE.format(hp=hp, bone=bone, dist=dist, ammo=ammo, target=i) + suffix
            for i in range(1, count + 1)]


def hit_deaths(hits=5, targets=range(1, 6), contaminated=None):
    return [HIT_DEAD.format(hits=hits, target=target, others=int(target == contaminated)) for target in targets]


JUDGE_DRIVER = r"""
param($Root, $Fixture)
$ErrorActionPreference = 'Stop'
. (Join-Path $Root 'tools\stand_common.ps1')
. (Join-Path $Root 'tools\stand\player_paths.ps1')
$case = Get-Content -LiteralPath $Fixture -Raw | ConvertFrom-Json
if ($case.Mode -in @('Co-op', 'Server')) {
    Get-HitsProblems $case.Single $case.Lines $case.Mode
} else {
    $deciders = @{}
    foreach ($entry in $case.Deciders.PSObject.Properties) { $deciders[$entry.Name] = $entry.Value }
    Get-ThrowProblems $case.Lines $deciders
}
"""


@pytest.fixture
def judge(work):
    driver = work / "judge.ps1"
    driver.write_text(JUDGE_DRIVER, encoding="utf-8")

    def run(mode, lines, *, single=(), deciders=None):
        fixture = work / "fixture.json"
        fixture.write_text(json.dumps(dict(Mode=mode, Lines=lines, Single=single, Deciders=deciders or {})), encoding="utf-8")
        done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(driver), str(ROOT), str(fixture)],
                              capture_output=True, text=True, timeout=30)
        assert done.returncode == 0 and not done.stderr, done.stdout + done.stderr
        return done.stdout.splitlines()

    return run


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode,count", [("Co-op", 5), ("Server", 6)])
def test_hit_damage_agrees_on_the_same_bone_even_when_death_counts_differ(mode, count, judge):
    single = [HIT_PLACEMENT, *hit_samples(), *hit_deaths(7)]
    lines = [HIT_PLACEMENT, *hit_samples("0.210500", dist="15.225"), *hit_deaths(count)]
    assert judge(mode, lines, single=single) == []


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
def test_hit_damage_disagrees_on_the_same_bone_even_when_death_counts_match(mode, judge):
    single = [HIT_PLACEMENT, *hit_samples(), *hit_deaths()]
    lines = [HIT_PLACEMENT, *hit_samples("0.210501"), *hit_deaths()]
    assert judge(mode, lines, single=single) == [f"{mode}: bone 12 damage differs by up to 0.000501 HP (tolerance 0.000500 HP)"]


def aimed_after_strays(hp="0.210000", strays=(21, 0)):
    """Each target's sample is its first impact on the aimed bone, after impacts on other bones that are no samples."""
    lines = []
    for i, sample in enumerate(hit_samples(hp), start=1):
        for n, bone in enumerate(strays, start=1):
            lines.append(f"[hits-stand] hit {n} by the shooter: 0.150000 off, bone {bone}, health 0.850000, dist 15.125 m, "
                         "ammo ammo_5.45x39_fmj")
        lines.append(sample.replace("hit 1 by", f"hit {len(strays) + 1} by"))
    return [*lines, "[hits-stand] stray impacts: 10 on bone(s) 0, 21; 0 of 5 target(s) without an impact on the aimed bone"]


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
def test_hit_coverage_counts_only_the_aimed_bone_samples_and_not_the_stray_impacts(mode, judge):
    single = [HIT_PLACEMENT, *aimed_after_strays(strays=(0,)), *hit_deaths(7)]
    lines = [HIT_PLACEMENT, *aimed_after_strays(), *hit_deaths()]
    assert judge(mode, lines, single=single) == []


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
def test_hit_damage_on_the_aimed_bone_still_fails_behind_stray_impacts(mode, judge):
    single = [HIT_PLACEMENT, *aimed_after_strays(), *hit_deaths()]
    lines = [HIT_PLACEMENT, *aimed_after_strays("0.211000"), *hit_deaths()]
    assert judge(mode, lines, single=single) == [f"{mode}: bone 12 damage differs by up to 0.001000 HP (tolerance 0.000500 HP)"]


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
@pytest.mark.parametrize("other,expected", [
    (hit_samples(count=4), ["bone 12: 5 in single player, 4 in {mode}"]),
    (hit_samples(bone=21), ["bone 12: 5 in single player, 0 in {mode}", "bone 21: 0 in single player, 5 in {mode}"]),
    (["[hits-stand] hit 5 by the shooter: 1.000000 off, bone from_death_callback, health -1.000000"], [
        "bone 12: 5 in single player, 0 in {mode}"]),
    (hit_samples(dist="15.626"), ["bone 12: 0 comparable samples in {mode}, need 5 (same ammo and within 0.5 m)"]),
    (hit_samples(ammo="ammo_5.45x39_ap"), ["bone 12: 0 comparable samples in {mode}, need 5 (same ammo and within 0.5 m)"]),
])
def test_hit_damage_requires_complete_matched_bone_coverage(mode, other, expected, judge):
    single = [HIT_PLACEMENT, *hit_samples(), *hit_deaths()]
    lines = [HIT_PLACEMENT, *other, *hit_deaths()]
    assert judge(mode, lines, single=single) == [
        "incomplete hit coverage, " + problem.format(mode=mode) for problem in expected]


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
@pytest.mark.parametrize("targets", [(1, 2, 3, 4), (1, 2, 3, 4, 99)], ids=["missing-death", "wrong-target"])
def test_hit_trials_require_the_samples_own_death_summary(mode, targets, judge):
    single = [HIT_PLACEMENT, *hit_samples(), *hit_deaths()]
    lines = [HIT_PLACEMENT, *hit_samples(), *hit_deaths(targets=targets)]
    assert judge(mode, lines, single=single) == [
        f"{mode}: incomplete hit coverage, target 5 has no completed trial",
        f"incomplete hit coverage, bone 12: 5 in single player, 4 in {mode}",
    ]


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
def test_hit_trials_exclude_outside_hits_after_the_sample(mode, judge):
    single = [HIT_PLACEMENT, *hit_samples(), *hit_deaths()]
    lines = [HIT_PLACEMENT, *hit_samples(), *hit_deaths(contaminated=5)]
    assert judge(mode, lines, single=single) == [
        f"{mode}: 1 hit(s) on the dog by others: not the shooter's count",
        f"{mode}: incomplete hit coverage, target 5 took 1 hit(s) by others",
        f"incomplete hit coverage, bone 12: 5 in single player, 4 in {mode}",
    ]


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
@pytest.mark.parametrize("distance", ["1.125", "12.999999", "17.000002", "17.001"])
def test_hit_trials_use_impact_range_even_when_both_runs_match(mode, distance, judge):
    lines = [HIT_PLACEMENT, *hit_samples(dist=distance), *hit_deaths()]
    assert judge(mode, lines, single=lines) == [
        *(f"{run}: incomplete hit coverage, target {i} impact at {distance} m is outside 13-17 m"
          for run in ("single player", mode) for i in range(1, 6)),
        "incomplete hit coverage, no valid bone samples in either run",
    ]


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
@pytest.mark.parametrize("barrel,expected", [
    ("0.730000", ["incomplete hit coverage, bone 12: 0 comparable samples in {mode}, need 5 "
                  "(same ammo, within 0.5 m and barrel condition within 0.005)"]),
    ("0.729000", []),
    (None, ["{mode}: incomplete hit coverage, target 5 has no effective barrel reading",
            "incomplete hit coverage, bone 12: 5 in single player, 4 in {mode}"]),
    ("unavailable", ["{mode}: incomplete hit coverage, target 5 has no effective barrel reading",
                     "incomplete hit coverage, bone 12: 5 in single player, 4 in {mode}"]),
])
def test_hit_trials_require_matching_effective_barrel_in_gamma(mode, barrel, expected, judge):
    single = [HIT_GROK, HIT_PLACEMENT, *hit_samples(barrel="0.724000"), *hit_deaths()]
    samples = hit_samples(barrel=barrel)
    if barrel in (None, "unavailable"):
        samples[:4] = hit_samples(count=4, barrel="0.724000")
    lines = [HIT_GROK, HIT_PLACEMENT, *samples, *hit_deaths()]
    assert judge(mode, lines, single=single) == [problem.format(mode=mode) for problem in expected]


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
def test_hit_trials_cannot_treat_gamma_without_readings_as_stock(mode, judge):
    lines = [HIT_GROK, HIT_PLACEMENT, *hit_samples(), *hit_deaths()]
    assert judge(mode, lines, single=lines) == [
        *(f"{run}: incomplete hit coverage, target {i} has no effective barrel reading"
          for run in ("single player", mode) for i in range(1, 6)),
        "incomplete hit coverage, no valid bone samples in either run",
    ]


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
def test_hit_trials_pair_compatible_barrels_when_distance_order_differs(mode, judge):
    samples = hit_samples(barrel="0.724000")
    samples[-1] = samples[-1].replace("15.125 m", "15.225 m").replace("0.724000", "0.900000")
    other = samples[:]
    other[0] = other[0].replace("15.125 m", "15.325 m")
    assert judge(mode, [HIT_GROK, HIT_PLACEMENT, *other, *hit_deaths()],
                 single=[HIT_GROK, HIT_PLACEMENT, *samples, *hit_deaths()]) == []


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["Co-op", "Server"])
def test_hit_trials_reassign_a_pair_to_give_a_constrained_barrel_a_match(mode, judge):
    def run(barrels):
        samples = [f"{sample}, barrel {barrel}" for sample, barrel in zip(hit_samples(), barrels, strict=True)]
        return [HIT_GROK, HIT_PLACEMENT, *samples, *hit_deaths()]

    single = run(["0.724000", "0.730000", "0.800000", "0.900000", "1.000000"])
    other = run(["0.728000", "0.720000", "0.800000", "0.900000", "1.000000"])
    assert judge(mode, other, single=single) == []


THROW_LIVE = "[throw-stand] live map=l01_escape"
THROW_STALL = "device: frames run again after 7487 ms without one"
THROW_MISS = "[throw-stand] FAIL early: no thrown bolt flew within 10 s (2 press(es); in hand: bolt 36898)"
THROW_FLOWN = "[throw-stand] early bolt 36900 flew 6.0 m, 1.2 s after live"
THROW_END = ["[throw-stand] late bolt 37036 flew 7.5 m, 70.0 s after live", "[throw-stand] done"]
THROW_REFUSAL = "! [coop] throw of item 36898 by #1 refused: not in the player's inventory"
INCONCLUSIVE = "the player: early throw inconclusive, player frames stalled for 7487 ms"
NO_EARLY_FLIGHT = "the player: no bolt he threw right after the join flew (within 10 s)"


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("early,refused,problems", [
    ([THROW_LIVE, THROW_STALL, THROW_MISS], False, [INCONCLUSIVE]),
    ([THROW_LIVE, THROW_STALL, THROW_MISS], True, [INCONCLUSIVE, "map server 1: " + THROW_REFUSAL]),
    ([THROW_LIVE, THROW_MISS, THROW_STALL], False, [NO_EARLY_FLIGHT, "the player: " + THROW_MISS]),
    ([THROW_STALL, THROW_LIVE, THROW_MISS], False, [NO_EARLY_FLIGHT, "the player: " + THROW_MISS]),
    ([THROW_LIVE, THROW_STALL, THROW_FLOWN], False, []),
])
def test_server_throw_judges_only_frame_stalls_inside_the_early_window(early, refused, problems, judge):
    deciders = {"map server 1": [THROW_REFUSAL] if refused else []}
    if refused:
        deciders["the world server"] = []
    assert judge("throw", [*early, *THROW_END], deciders=deciders) == problems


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
