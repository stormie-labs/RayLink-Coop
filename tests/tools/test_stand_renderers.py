"""Player renderers can differ in the same co-op scenario without changing the defaults."""
import shutil
import subprocess

import pytest

from check_gates import STAND_EXE
from conftest import ROOT

PS = shutil.which("powershell")
pytestmark = pytest.mark.skipif(not PS, reason="requires Windows PowerShell")


@pytest.mark.parametrize(("host", "client"), [("DX11", "DX12"), ("DX12", "DX11"), ("", "")])
def test_group_renderers(host, client):
    script = """
$ErrorActionPreference = 'Stop'
. ./tools/stand_common.ps1
$cmd = Get-Command ./tools/stand/squads_group.ps1
foreach ($key in 'HostRenderer','ClientRenderer') {
    if (!$cmd.Parameters.ContainsKey($key)) { throw "missing $key" }
}
$spec = @{}
if ('HOST') { $spec.HostRenderer = 'HOST'; $spec.ClientRenderer = 'CLIENT' }
Get-StandPlayerExe $spec Host
Get-StandPlayerExe $spec Client
try { Get-StandPlayerExe @{ HostRenderer = '../other' } Host }
catch { exit 0 }
throw 'accepted arbitrary executable'
""".replace("'HOST'", repr(host)).replace("'CLIENT'", repr(client))
    result = subprocess.run([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                            cwd=ROOT, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        STAND_EXE[-1].replace("DX11", host or "DX11"),
        STAND_EXE[-1].replace("DX11", client or "DX11"),
    ]
