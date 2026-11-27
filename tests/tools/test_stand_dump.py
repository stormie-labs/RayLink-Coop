"""A stand process that hangs is dumped before the kill (tools\\stand\\stand_dump.ps1, Stop-S7World).

A world server that stopped answering and did not quit in 150 s was killed with nothing left to tell which thread held what:
its log file had stopped 47 s before the process went silent. Stop-S7World now writes a minidump of it first; this test proves
the helper writes a real dump of a live process, says a dead one has none, and that Stop-S7World calls it before the kill.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
POWERSHELL = shutil.which("powershell")
pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell required")


def run_ps(script: str) -> subprocess.CompletedProcess:
    return subprocess.run([POWERSHELL, "-NoProfile", "-Command", script], cwd=ROOT, text=True, capture_output=True,
                          timeout=120, check=False)


def test_dump_of_a_live_process(tmp_path):
    dump = tmp_path / "live.dmp"
    script = (
        "$ErrorActionPreference = 'Stop'; . .\\tools\\stand\\stand_dump.ps1; "
        "$p = Start-Process -FilePath $env:ComSpec -ArgumentList '/c','ping -n 30 127.0.0.1 >nul' -WindowStyle Hidden -PassThru; "
        "$script:StandDumpDir = '" + str(tmp_path) + "'; "
        "try { $ok = Save-StandDump -Process $p -Name 'live' } finally { $p.Kill(); $null = $p.WaitForExit(10000) }; "
        "Write-Output \"result=$ok\""
    )
    done = run_ps(script)
    assert done.returncode == 0, done.stderr
    assert "result=True" in done.stdout, done.stdout
    data = dump.read_bytes()
    assert data[:4] == b"MDMP"
    assert len(data) > 4096


def test_no_dump_of_an_exited_process(tmp_path):
    dump = tmp_path / "gone.dmp"
    script = (
        "$ErrorActionPreference = 'Stop'; . .\\tools\\stand\\stand_dump.ps1; "
        "$p = Start-Process -FilePath $env:ComSpec -ArgumentList '/c','exit 0' -WindowStyle Hidden -PassThru; "
        "$null = $p.WaitForExit(10000); "
        "$script:StandDumpDir = '" + str(tmp_path) + "'; "
        "$ok = Save-StandDump -Process $p -Name 'gone'; Write-Output \"result=$ok\""
    )
    done = run_ps(script)
    assert done.returncode == 0, done.stderr
    assert "result=False" in done.stdout, done.stdout
    assert not dump.exists()


def test_log_age_names_the_last_write(tmp_path):
    log = tmp_path / "x.log"
    log.write_text("line\n")
    done = run_ps(". .\\tools\\stand\\stand_dump.ps1; Write-Output (Get-StandLogAge '" + str(log) + "')")
    assert done.returncode == 0, done.stderr
    assert re.search(r"log last written \d\d:\d\d:\d\d\.\d{3}, [\d.,]+ s ago", done.stdout), done.stdout


@pytest.mark.parametrize("case", ["timeout", "broken-input", "already-exited"])
def test_shared_shutdown_dumps_before_kill(case):
    from test_stand_processes import FAKE_PROCESS

    script = (
        "$ErrorActionPreference = 'Stop'; . .\\tools\\stand_common.ps1; "
        + FAKE_PROCESS
        + f"\n$case = '{case}'\n"
        + r"""
function Get-StandLogAge($Log) { $events.Add("age $Log"); 'fixture log age' }
function Save-StandDump($Process, $Name) { $events.Add("dump $($Process.Id) $Name"); $Process.Stuck = $false }
$p = New-TestProcess 41
$p.Stuck = $true
$p.HasExited = $case -eq 'already-exited'
$result = Stop-StandServer $p 'hung' 'fixture.log' -QuitTimeoutMs 7 -KillTimeoutMs 9 -RequestQuit {
    $events.Add('quit')
    if ($case -eq 'broken-input') { throw 'input closed' }
}
$events | ForEach-Object { "event=$_" }
"outcome=$($result.Outcome) exit=$($result.ExitCode)"
"""
    )
    done = run_ps(script)
    assert done.returncode == 0, done.stderr
    assert not done.stderr, done.stderr
    events = [line for line in done.stdout.splitlines() if line.startswith("event=")]
    if case == "already-exited":
        assert events == []
        assert "outcome=AlreadyExited exit=0" in done.stdout
    else:
        expected = ["event=quit"] + (["event=wait 41 7"] if case == "timeout" else [])
        assert events == expected + ["event=age fixture.log", "event=dump 41 hung", "event=kill 41", "event=wait 41 9"]
        outcome = "TimedOut" if case == "timeout" else "InputFailed"
        assert f"outcome={outcome} exit=0" in done.stdout


def test_stop_world_supplies_the_run_named_dump_and_log():
    text = (ROOT / "tools" / "stand" / "ms_crash_server.ps1").read_text(encoding="utf-8")
    assert 'Stop-StandServer -Process $world -DumpName "$($Context.Tag)_$($Context.Name)_world_hung"' in text
    assert "-Log $Context.Logs.world -RequestQuit" in text
