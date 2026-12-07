"""Player renderers can differ in the same co-op scenario without changing the defaults."""
import os
import shutil
import subprocess

import pytest

import check_gates as gates
from check_gates import STAND_EXE
from conftest import ROOT
from gate_support import ci_build, mark, sh, stand_head, values, write

PS = shutil.which("powershell")
requires_ps = pytest.mark.skipif(not PS, reason="requires Windows PowerShell")


@requires_ps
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


DX11 = STAND_EXE[-1]
DX12 = "AnomalyCoopDX12AVX.exe"
AMD = "amd_fidelityfx_dx12.dll"
NV = "RayLinkNv/sl.common.dll"


def test_dual_mark_binds_exact_binary_set(repos):
    root, engine, exe = repos
    stand = exe.parent.parent
    marks = root / "temp/gates"
    args = ("srv", marks, sh(root, "rev-parse", "HEAD"), sh(engine, "rev-parse", "HEAD"), gates.sha256_of(exe))
    mark(root, engine, exe, "srv")
    for name in (DX12, AMD, NV):
        write(exe.parent, name, name)
    assert not gates.check_mark(*args, stand=stand)[0]  # legacy DX11-only mark
    mark(root, engine, exe, "srv")
    write(exe.parent, "RayLinkNv/license.txt", "notice")
    assert gates.check_mark(*args, stand=stand)[0]
    for name in (DX11, DX12, AMD, NV):
        path = exe.parent / name
        original = path.read_bytes()
        path.write_bytes(b"changed")
        assert not gates.check_mark(*args, stand=stand)[0], name
        path.unlink()
        assert not gates.check_mark(*args, stand=stand)[0], name
        path.write_bytes(original)
    write(exe.parent, "RayLinkNv/more.DLL", "extra")
    assert not gates.check_mark(*args, stand=stand)[0]


@pytest.mark.parametrize("nv", [False, True])
def test_dual_deploy_checks_both_ci_outputs_and_runtime(work, scenario_repo, nv):
    root, stand = scenario_repo
    exe = gates.stand_exe(stand)
    ci = ci_build(root, root / "engine", exe)
    folder = ci.joinpath(*gates.CI_EXE).parent
    output = gates.CI_DX12_NV_EXE if nv else gates.CI_DX12_EXE
    data = "RayLink NVIDIA Streamline" if nv else "dx12"
    write(folder, output[-1], data)
    write(exe.parent, DX12, data)
    write(folder, AMD, "amd")
    write(exe.parent, AMD, "amd")
    write(folder, NV, "nv")  # both variants can share a CI output directory
    if nv:
        write(exe.parent, NV, "nv")
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert values(done.stdout)["exe_source"] == sh(root / "engine", "rev-parse", "HEAD")
    for name in ([DX12, AMD, NV] if nv else [DX12, AMD]):
        path = exe.parent / name
        original = path.read_bytes()
        path.write_bytes(b"stale")
        check = stand_head(root, "check", "--stand", str(stand))
        assert values(check.stdout)["exe_source"] == "none", check.stdout
        path.write_bytes(original)


def sync_client(stand, host="DX11", client="DX12"):
    script = f"""
$ErrorActionPreference = 'Stop'
. ./tools/stand_common.ps1
Sync-StandGroupBin '{stand}' @{{HostRenderer='{host}';ClientRenderer='{client}'}}
"""
    return subprocess.run([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                          cwd=ROOT, text=True, capture_output=True)


@requires_ps
@pytest.mark.parametrize(("host", "client"), [("DX11", "DX12"), ("DX12", "DX11")])
def test_mixed_requires_selected_source_even_if_client_copy_exists(work, host, client):
    write(work / "bin", DX11, "host")
    write(work / "bin_b", DX12, "stale")
    done = sync_client(work, host, client)
    assert done.returncode != 0 and DX12 in done.stderr, done.stdout + done.stderr
    write(work / "bin", DX12, "dx12")
    write(work / "bin_b", AMD, "stale")
    done = sync_client(work, host, client)
    assert done.returncode != 0 and AMD in done.stderr, done.stdout + done.stderr


@requires_ps
def test_mixed_refreshes_private_runtime_without_writing_through_links(work):
    write(work, "original", "stale")
    write(work / "bin_b", "RayLinkNv/keep.txt", "keep")
    for name in (DX11, DX12, AMD, NV):
        write(work / "bin", name, "fresh")
        os.link(work / "original", work / "bin_b" / name)
    done = sync_client(work)
    assert done.returncode == 0, done.stdout + done.stderr
    for name in (DX11, DX12, AMD, NV):
        assert (work / "bin_b" / name).read_bytes() == b"fresh"
    assert (work / "original").read_bytes() == b"stale"
    assert (work / "bin_b/RayLinkNv/keep.txt").read_bytes() == b"keep"
    (work / "bin" / NV).unlink()
    done = sync_client(work)
    assert done.returncode != 0 and "unexpected private client DLL" in done.stderr
    assert (work / "bin_b" / NV).read_bytes() == b"fresh"
