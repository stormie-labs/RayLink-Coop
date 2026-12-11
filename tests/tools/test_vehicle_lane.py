"""The shared vehicle probe's lane geometry and runner contract (no game required)."""
import math
import re
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from conftest import ROOT


STAND = ROOT / "tools" / "stand"
PROBE = STAND / "coop_zz_vehicle.script"


def function_body(name: str) -> tuple[list[str], str]:
    text = PROBE.read_text(encoding="utf-8")
    match = re.search(rf"^(?:local )?function {re.escape(name)}\(([^)]*)\)\n(.*?)^end$", text, re.M | re.S)
    assert match, f"missing probe function {name}"
    return match[1].split(", "), match[2]


def pure_call(name: str, *args: object) -> object:
    """Read the actual straight-line Lua geometry, whose arithmetic also has Python syntax.

    Only local numeric assignments and the return expression are supported; no game API,
    Lua interpreter installation, or duplicated geometry implementation is needed.
    """
    parameters, body = function_body(name)
    assert len(parameters) == len(args)
    scope = dict(zip(parameters, args, strict=True))
    scope["math"] = SimpleNamespace(abs=abs, atan2=math.atan2, deg=math.degrees)
    for key, value in re.findall(r"^local (CREATURE_\w+) = (\d+)$", PROBE.read_text(encoding="utf-8"), re.M):
        scope[key] = int(value)
    for line in body.splitlines():
        if match := re.fullmatch(r"\s*local (\w+) = (.+)", line):
            scope[match[1]] = eval(match[2], {"__builtins__": {}}, scope)
        else:
            match = re.fullmatch(r"\s*return (.+)", line)
            assert match, f"unsupported geometry statement: {line}"
            return eval(match[1], {"__builtins__": {}}, scope)
    pytest.fail(f"{name} has no return")


def point(x: float, z: float) -> SimpleNamespace:
    return SimpleNamespace(x=x, y=0, z=z)


@pytest.mark.parametrize("along,side,inside", [
    (0, 0, True), (33, 3, True), (-3, -3, True),
    (33.01, 0, False), (-3.01, 0, False), (15, 3.01, False), (15, -3.01, False),
])
def test_creature_in_lane(along: float, side: float, inside: bool):
    # Along +X, side -Z; neither the lane nor the objects are at the world origin.
    assert pure_call("creature_in_lane", point(-20, 40), point(1, 0),
                     point(-20 + along, 40 - side), 30) is inside


def test_creature_corridor_rotates_and_uses_the_shorter_return_reach():
    origin, forward = point(12, 8), point(0, -1)
    assert pure_call("creature_in_lane", origin, forward, point(10, -5), 10) is True
    assert pure_call("creature_in_lane", origin, forward, point(10, -5.1), 10) is False
    assert pure_call("creature_in_lane", origin, forward, point(15.1, 2), 10) is False


def test_creature_corridor_diagonal():
    k = math.sqrt(0.5)
    forward = point(k, k)
    assert pure_call("creature_in_lane", point(0, 0), forward, point(31 * k, 27 * k), 30) is True
    assert pure_call("creature_in_lane", point(0, 0), forward, point(31 * k, 23 * k), 30) is False


@pytest.mark.parametrize("degrees", [0, 5, -10, 10, 10.1, -17, 90, 180])
def test_heading_deviation(degrees: float):
    angle = math.radians(degrees)
    # Magnitude and vertical tilt do not change the horizontal heading.
    direction = point(2 * math.cos(angle), 2 * math.sin(angle))
    direction.y = 0.7
    assert pure_call("heading_deviation", point(1, 0), direction) == pytest.approx(abs(degrees))


def test_probe_checks_creatures_on_candidates_and_again_before_driving():
    _, creature = function_body("is_lane_creature")
    assert "obj:is_stalker() or obj:is_monster()" in creature
    assert "obj:alive()" in creature and "ignore_id" in creature
    assert "coop_npc_players.is_player_id" in creature and '"coop_player_avatar"' in creature
    _, lane = function_body("lane_creature")
    assert "level.iterate_nearest(" in lane and "creature_in_lane(" in lane
    assert 'creature_description(obj, "in the lane")' in lane
    _, find = function_body("find_lane")
    assert find.index("lane_creature(") < find.index("return pos, lv, h")
    assert re.search(r"if creature then\s+blocker = blocker or creature\s+else\s+if wide", find)
    assert "return first, first_lv, first_h, blocker" in find
    for name in ("authority_steps.prepare", "client_steps.drive", "host_drive"):
        _, body = function_body(name)
        assert "lane_creature(" in body and "wait_for_lane(" in body
    _, wait = function_body("wait_for_lane")
    assert "CREATURE_WAIT_MS" in wait and "assert(" in wait
    _, describe = function_body("creature_description")
    assert "creature %d %s %s at %.3f %.3f %.3f" in describe


def test_probe_samples_heading_on_the_authority_during_drive_and_coast():
    _, sample = function_body("sample_drive_heading")
    assert "heading_deviation(state.forward, dir)" in sample
    assert "car turned %.2f deg during the drive" in sample
    # A slope turns a coasting car too: only a turn with a living creature near the car fails, and it names it.
    assert "assert(angle <= 10 or not state.last_creature," in sample
    assert 'state.last_creature = creature_description(obj, "near the car")' in sample
    for name in ("authority_steps.drive_sample", "authority_steps.replica_sample", "update"):
        assert "sample_drive_heading(" in function_body(name)[1]


@pytest.mark.parametrize("runner", ["vehicle_group", "vehicle_server"])
def test_runner_archives_logs_with_the_same_unique_stamp_for_each_role(runner: str, work):
    text = (STAND / f"{runner}.ps1").read_text(encoding="utf-8")
    assert re.search(r"(?m)^\$runStamp = .*UtcNow.*ToString\('yyyyMMddTHHmmssfffffffZ'\).*\$PID", text)
    assert '"$($Tag)_$($scenario)_$($Label)_$runStamp.log"' in text
    assert text.count("$runStamp =") == 1

    # Execute only the archive helper and the stamp assignment, never the runner or a real stand.
    powershell = shutil.which("powershell")
    if powershell is None:
        pytest.skip("Windows PowerShell required")
    script_path = str(STAND / f"{runner}.ps1").replace("'", "''")
    code = rf"""
$ErrorActionPreference = 'Stop'
$tokens = $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile('{script_path}', [ref]$tokens, [ref]$errors)
if ($errors) {{ throw ($errors -join '; ') }}
$stamp = $ast.Find({{param($n) $n -is [Management.Automation.Language.AssignmentStatementAst] -and
    $n.Left.Extent.Text -eq '$runStamp'}}, $false)
$keeper = $ast.Find({{param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and
    $n.Name -eq 'Keep-VehicleLog'}}, $false)
. ([scriptblock]::Create($keeper.Extent.Text))
function Copy-StandFile([string]$From, [string]$To) {{ [IO.File]::Copy($From, $To, $true) }}
function Select-StandLogLine {{}}
$Tag = 'repeat'
$scenario = '{runner}'
$script:StandDir = (Get-Location).Path
$sourceLog = Join-Path $script:StandDir 'source.log'
foreach ($run in 1, 2) {{
    . ([scriptblock]::Create($stamp.Extent.Text))
    foreach ($label in 'authority', 'client') {{
        [IO.File]::WriteAllText($sourceLog, "$run-$label")
        Keep-VehicleLog $sourceLog $label
    }}
    Start-Sleep -Milliseconds 20
}}
"""
    done = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", code],
                          cwd=work, capture_output=True, text=True, errors="replace", timeout=30)
    assert done.returncode == 0, done.stdout + done.stderr
    prefix = f"repeat_{runner}_"
    archives = sorted(work.glob(f"{prefix}*.log"))
    assert len(archives) == 4
    for run in (1, 2):
        authority, = [p for p in archives if p.read_text() == f"{run}-authority"]
        client, = [p for p in archives if p.read_text() == f"{run}-client"]
        stamp = authority.stem.removeprefix(prefix + "authority_")
        assert client.stem == f"{prefix}client_{stamp}"
        assert re.fullmatch(r"\d{8}T\d{13}Z_\d+", stamp)


def test_lane_creature_is_taken_out_where_the_world_runs_once_each():
    _, lane = function_body("lane_creature")
    assert "return blocked, blocked_id" in lane
    _, wait = function_body("wait_for_lane")
    assert "if id and not sent_away[id] and alife and alife() then" in wait
    assert "sent_away[id] = true" in wait and "pcall(alife_release_id, id)" in wait
    # The two authority waits at rest pass the blocker's id; the player's machine only waits (its ALife mirror cannot
    # release another's creature), and the spawn and placement waits have no creature object.
    for name in ("authority_steps.prepare", "host_drive"):
        assert "wait_for_lane(blocker, now, blocker_id)" in function_body(name)[1], name
    _, drive = function_body("client_steps.drive")
    assert "wait_for_lane(blocker, now)" in drive and "blocker_id" not in drive
