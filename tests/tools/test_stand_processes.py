"""Stand process and profile contracts exercised with inert fixtures."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
POWERSHELL = shutil.which("powershell")
pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell required")


def run_ps(command, *args):
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-Command",
         "$ErrorActionPreference = 'Stop'; . .\\tools\\stand_common.ps1; "
         "$fixture = ConvertFrom-Json ([Console]::In.ReadToEnd()); " + command],
        cwd=ROOT, input=json.dumps(args), text=True, capture_output=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not result.stderr, result.stderr
    return result.stdout.splitlines()


FAKE_PROCESS = r"""
Add-Type @'
public sealed class StandTestProcess : System.Diagnostics.Process {
    public new int Id { get; set; }
    public new bool HasExited { get; set; }
    public new int ExitCode { get { return 0; } }
    public new System.IntPtr Handle { get { return System.IntPtr.Zero; } }
    public bool Stuck { get; set; }
    public bool ExitOnKill { get; set; }
    public System.Collections.Generic.List<string> Calls;
    public new void Kill() {
        Calls.Add("kill " + Id);
        if (ExitOnKill) { HasExited = true; throw new System.InvalidOperationException("gone"); }
    }
    public new bool WaitForExit(int milliseconds) {
        Calls.Add("wait " + Id + " " + milliseconds);
        if (Stuck) return false;
        HasExited = true;
        return true;
    }
}
'@
$events = [Collections.Generic.List[string]]::new()
function New-TestProcess([int]$Id) {
    $p = [StandTestProcess]::new()
    $p.Id = $Id
    $p.Calls = $events
    $p
}
"""


@pytest.mark.parametrize("wait_ms", [15000, 30000], ids=["server-fallback", "coop-explicit"])
def test_stops_only_owned_clients_and_reports_a_stuck_client(wait_ms):
    invocation = "" if wait_ms == 15000 else " -WaitMs 30000"
    output = run_ps(
        FAKE_PROCESS
        + r"""
$stuck = New-TestProcess 21
$stuck.Stuck = $true
$owned = New-TestProcess 22
$race = New-TestProcess 23
$race.ExitOnKill = $true
$gone = New-TestProcess 24
$gone.HasExited = $true
$foreign = New-TestProcess 25
$failed = @(Stop-StandClients @($stuck, $owned, $race, $gone)
""".rstrip() + invocation + r""")
$events
"failed=$($failed -join ',')"
"foreign=$($foreign.HasExited)"
"""
    )
    assert output == [
        "kill 21", "kill 22", "kill 23",
        f"wait 21 {wait_ms}", f"wait 22 {wait_ms}", f"wait 23 {wait_ms}", f"wait 24 {wait_ms}",
        "failed=21", "foreign=False",
    ]


def test_waits_for_both_group_processes_when_has_exited_is_early():
    output = run_ps(
        r"""
$spec = @{ StopTimeoutMs = 30000 }
$run = @{ GameHost = $null; Client = $null }
try {
    $exe = Join-Path $PSHOME 'powershell.exe'
    $arguments = '-NoProfile -Command Start-Sleep -Seconds 60'
    $run.GameHost = Start-Process $exe -ArgumentList $arguments -PassThru -WindowStyle Hidden
    $run.Client = Start-Process $exe -ArgumentList $arguments -PassThru -WindowStyle Hidden
    foreach ($p in @($run.Client, $run.GameHost)) {
        $null = $p.Handle
        $p | Add-Member NoteProperty KillRequested $false
        # Model the exit code arriving before the handle is signaled, independent of timing.
        $p | Add-Member ScriptProperty HasExited { $this.KillRequested -or $this.psbase.HasExited } -Force
        $p | Add-Member ScriptMethod Kill {
            $this.psbase.Kill()
            $this.KillRequested = $true
        } -Force
        $p | Add-Member NoteProperty Waits ([Collections.Generic.List[int]]::new())
        $p | Add-Member ScriptMethod WaitForExit {
            param([int]$Milliseconds)
            $this.Waits.Add($Milliseconds)
            $this.psbase.WaitForExit($Milliseconds)
        } -Force
    }
    $stuck = @(Stop-StandClients @($run.Client, $run.GameHost) -WaitMs $spec.StopTimeoutMs)
    foreach ($p in @($run.Client, $run.GameHost)) {
        "killed=$($p.KillRequested) waited=$($p.Waits -join ',')"
    }
    "stuck=$($stuck.Count)"
} finally {
    foreach ($p in @($run.Client, $run.GameHost)) {
        if (-not $p) { continue }
        if (-not $p.KillRequested -and -not $p.psbase.WaitForExit(0)) { $p.psbase.Kill() }
        $null = $p.psbase.WaitForExit(3000)
        $p.Dispose()
    }
}
"""
    )
    assert output == ["killed=True waited=30000", "killed=True waited=30000", "stuck=0"]


@pytest.mark.parametrize("mode", ["coop", "server", "server-stdout-bom"])
def test_launch_contract_and_exe_containment(tmp_path, mode):
    stand = tmp_path / "stand"
    stand.mkdir()
    exe = stand / "probe.exe"
    shutil.copyfile(shutil.which("cmd"), exe)
    foreign = tmp_path / "foreign.exe"
    foreign.touch()
    output = run_ps(
        FAKE_PROCESS
        + r"""
function Start-Process($FilePath, $WorkingDirectory, $ArgumentList, [switch]$PassThru, $WindowStyle) {
    $events.Add("visible=$($WindowStyle -ne 'Hidden'); pass=$PassThru; args=$ArgumentList")
    New-TestProcess 1
}
$mode = $fixture[3]
if ($mode -eq 'coop') {
    $null = Start-StandServer -Stand $fixture[0] -Exe $fixture[1] -Arguments 'fixture args'
} else {
    $capture = $mode -eq 'server-stdout-bom'
    $p = Start-StandServer -Stand $fixture[0] -Exe $fixture[1] -Arguments '/d /q /c exit 0' -Dedicated -CaptureStdout:$capture
    try {
        $info = $p.StartInfo
        $events.Add("hidden=$($info.CreateNoWindow); stdin=$($info.RedirectStandardInput); " +
            "stdout=$($info.RedirectStandardOutput); encoding=$($info.StandardOutputEncoding.WebName)")
        if ($capture) {
            $writer = [IO.StreamWriter]::new([IO.MemoryStream]::new(), [Text.UTF8Encoding]::new($true))
            $writer.WriteLine('coop_status')
            $writer.Flush()
            $events.Add("BOM=$([BitConverter]::ToString($writer.BaseStream.ToArray(), 0, 3))")
            $writer.Dispose()
        }
        if (-not $p.WaitForExit(10000)) { throw 'fixture did not exit' }
    } finally { $p.Dispose() }
}
try { $null = Start-StandServer -Stand $fixture[0] -Exe $fixture[2] -Arguments 'refused' }
catch { $events.Add('outside refused') }
$events
""", str(stand), str(exe), str(foreign), mode,
    )
    expected = {
        "coop": ["visible=True; pass=True; args=fixture args"],
        "server": ["hidden=True; stdin=True; stdout=False; encoding="],
        "server-stdout-bom": ["hidden=True; stdin=True; stdout=True; encoding=utf-8", "BOM=EF-BB-BF"],
    }
    assert output == expected[mode] + ["outside refused"]


@pytest.mark.parametrize("existing", [False, True], ids=["clean", "preserve-user"])
def test_auto_world_prepare_only_uses_the_launcher_seed(tmp_path, existing):
    stand = tmp_path / "stand"
    defaults = stand / "appdata"
    launcher = stand / "appdata_a"
    defaults.mkdir(parents=True)
    launcher.mkdir()
    (stand / "fsgame.ltx").write_bytes(b"$app_data_root$ = true | false | $fs_root$ | appdata\\\r\n")
    (defaults / "defaults.ltx").write_bytes(b"seeded default")
    (defaults / "user.ltx").write_bytes(b"not the launcher profile")
    cvars = b"coop_max_map_servers 6\r\ncoop_map_servers_rev 1\r\ncoop_mapserver_linger 600\r\n"
    launcher_user = tmp_path / "launcher-owner-user.ltx"
    launcher_user.write_bytes(b"renderer renderer_r4\r\ncoop_nick owner\r\n" + cvars)
    os.link(launcher_user, launcher / "user.ltx")
    target = stand / "appdata_t"
    if existing:
        target.mkdir()
        os.link(launcher_user, target / "user.ltx")
    run_ps(
        "function Get-Process { }; & .\\tools\\stand\\auto_world.ps1 -Stand $fixture[0] -PrepareOnly",
        str(stand),
    )
    assert b"| appdata_t\\" in (stand / "fsgame_t.ltx").read_bytes()
    assert (target / "defaults.ltx").read_bytes() == b"seeded default"
    assert launcher_user.read_bytes() == b"renderer renderer_r4\r\ncoop_nick owner\r\n" + cvars
    user = (target / "user.ltx").read_bytes()
    if existing:
        assert user == launcher_user.read_bytes()
    else:
        assert b"renderer renderer_r4\r\n" in user
        assert b"coop_nick tester\r\n" in user
        assert b"coop_nick owner" not in user
        assert user.endswith(cvars)


def test_nested_profile_uses_the_stand_root_and_only_seeds_config(tmp_path):
    stand = tmp_path / "stand"
    seed = stand / "appdata_server"
    seed.mkdir(parents=True)
    run = stand / "run" / "world"
    run.mkdir(parents=True)
    fs = stand / "fsgame_server.ltx"
    original = (b"$app_data_root$ = true | false | $fs_root$ | appdata_server\\\r\n"
                b"$logs$ = true | false | $app_data_root$ | logs\\\r\n"
                b"$game_saves$ = true | false | $app_data_root$ | savedgames\\\r\n")
    fs.write_bytes(original)
    os.link(fs, run.parent / "fsgame_world.ltx")
    original_user = b"coop_nick server\r\ng_always_active off\r\n"
    (seed / "user.ltx").write_bytes(original_user)
    os.link(seed / "user.ltx", run / "user.ltx")
    (seed / "axr_options.ltx").write_bytes(b"options")
    (seed / "coop_player.key").write_bytes(b"seed identity")
    output = run_ps(
        r"""
$paths = @{
    Stand = $fixture[0]; Template = 'fsgame_server.ltx'; SeedAppdata = 'appdata_server'
    FsRelative = 'run\fsgame_world.ltx'; AppdataRelative = 'run\world'
}
$new = New-StandTestProfile @paths -ExplicitFsRoot -SeedConfigOnly -EditUser {
    param([string[]]$lines)
    ($lines -replace '^g_always_active off$', 'g_always_active on')
}
$new.FsRelative
$new.LogPath.EndsWith("\run\world\logs\xray_$env:USERNAME.log")
""", str(stand),
    )
    assert output == [r"run\fsgame_world.ltx", "True"]
    assert fs.read_bytes() == original
    assert (seed / "user.ltx").read_bytes() == original_user
    assert (run.parent / "fsgame_world.ltx").read_bytes().startswith(
        (f"$fs_root$ = false | false | {stand}\\\r\n"
         "$app_data_root$ = true | false | $fs_root$ | run\\world\\\r\n").encode("cp1251")
    )
    assert (run / "user.ltx").read_bytes() == b"coop_nick server\r\ng_always_active on\r\n"
    assert (run / "axr_options.ltx").read_bytes() == b"options"
    assert not (run / "coop_player.key").exists()


def test_faction_kit_uses_ordered_inheritance_and_free_counts(tmp_path):
    ltx = tmp_path / "loadouts.ltx"
    ltx.write_text(
        "[first]\nbandage = false,1\nmedkit = false,1\n"
        "[second]\nbandage = false,2\nwater = false,1\n"
        "[stalker_loadout]: first,second\nmedkit = true,9\n"
        "[stalker_money]\nmoney = 1500 ; starting cash\n",
        encoding="ascii",
    )
    output = run_ps(
        "$kit = Get-StandStartKit $fixture[0]; "
        '"kit=$($kit.Loadout) money=$($kit.Money)"; '
        "'no-money=' + ($null -eq (Get-StandStartKit $fixture[0] -NoMoney).Money)",
        str(ltx),
    )
    assert output == ["kit=bandage,bandage,water money=1500", "no-money=True"]


@pytest.mark.parametrize(
    ("probe", "scenarios"),
    [
        ("base", ("base_group", "base_server")),
        ("carry", ("carry_group",)),
        ("cs", ("carry_server",)),
        ("sil", ("sil_group",)),
        ("sp", ("sp_smoke",)),
        ("squads", ("squads_group",)),
        ("tb", ("taskboard_ws",)),
    ],
)
def test_probe_header_names_its_tracked_scenarios(probe, scenarios):
    stand = ROOT / "tools" / "stand"
    header = (stand / f"coop_zz_{probe}.script").read_text(encoding="utf-8").splitlines()[0]
    for scenario in scenarios:
        assert f"tools/stand/{scenario}.ps1" in header
        script = stand / f"{scenario}.ps1"
        assert f"coop_zz_{probe}.script" in script.read_text(encoding="utf-8")
        if scenario in ("carry_group", "sil_group"):
            opening = script.read_text(encoding="utf-8").split("param(", 1)[0]
            assert rf"-File tools\stand\{scenario}.ps1" in opening
            assert "night_group" not in opening
