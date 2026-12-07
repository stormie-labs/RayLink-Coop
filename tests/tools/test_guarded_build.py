"""The build guard owns the process it starts and checks each configuration's output."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest

import check_gates as gates


ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "tools" / "build_guarded_fast.ps1"
POWERSHELL = shutil.which("powershell")
OPTICK = "{4DDC8F7A-3B57-4250-9404-D2EE1991BE78}"
ENGINE = "{2578C6D8-660D-48AE-9322-7422F8664F06}"
NS = {"p": "http://schemas.microsoft.com/developer/msbuild/2003"}


def fake_resolver(tools: Path, msbuild: str) -> Path:
    """tools/check_gates.py of a fake repository: --msbuild answers msbuild; the file it returns records the call."""
    asked = tools / "check_gates.asked"
    (tools / "check_gates.py").write_text(
        "import sys\n"
        f"open({str(asked)!r}, 'w').write(' '.join(sys.argv[1:]))\n"
        f"print('msbuild=' + {msbuild!r})\n", encoding="ascii")
    return asked


def test_documented_guard_command_exists():
    usage = next(line for line in GUARD.read_text(encoding="ascii").splitlines() if "-File " in line)
    path = re.search(r"-File\s+(\S+)", usage).group(1)
    assert (ROOT / path).resolve() == GUARD


@pytest.mark.parametrize(("configuration", "output"), [
    ("DX11-AVX", "_game/bin_dbg/AnomalyDX11AVX.exe"),
    ("DX12-AVX", "_game/bin_dbg/AnomalyDX12AVX.exe"),
    ("DX12-NV-AVX", "_game/bin_dbg/AnomalyDX12NVAVX.exe"),
    ("ProfiledDX11", "_game_profiled/bin_dbg/AnomalyDX11.exe"),
])
@pytest.mark.parametrize(("case", "exit_code"), [
    ("success", 0), ("stale", 1), ("failure", 17), ("guard-before", 2), ("guard-mid", 2),
])
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell required")
def test_guarded_msbuild(tmp_path, configuration, output, case, exit_code):
    tools = tmp_path / "tools"
    tools.mkdir()
    shutil.copyfile(GUARD, tools / GUARD.name)
    for relative in (Path("stand_common.ps1"), Path("stand/stand_dump.ps1")):
        (tools / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "tools" / relative, tools / relative)
    ci = tmp_path / "engine-ci"
    solution = ci / "src/engine-vs2022.sln"
    solution.parent.mkdir(parents=True)
    solution.touch()
    artifact = ci / "_build" / output
    artifact.parent.mkdir(parents=True)
    artifact.write_text("old output", encoding="ascii")
    other_artifact = ci / "_build" / ("_game/bin_dbg/AnomalyDX11AVX.exe" if configuration == "ProfiledDX11"
                                      else "_game_profiled/bin_dbg/AnomalyDX11.exe")
    other_artifact.parent.mkdir(parents=True)
    other_artifact.write_text("other configuration", encoding="ascii")
    msbuild = tmp_path / "fake msbuild.exe"
    msbuild.touch()
    asked = fake_resolver(tools, str(msbuild))
    log = tmp_path / "build.log"
    state = tmp_path / "process.txt"
    kill_log = tmp_path / "kill.txt"
    harness = r"""
$ErrorActionPreference = 'Stop'
$c = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
$script:polls = 0
function Get-Process {
    param($Name)
    $script:polls++
    if ($c.case -eq 'guard-before' -or ($c.case -eq 'guard-mid' -and $script:polls -gt 1)) {
        [pscustomobject]@{ Id = 123; HasExited = $false; Path = ($c.stand + '-other\AnomalyDX11.exe') }
    }
}
function Start-Process {
    param($FilePath, $ArgumentList, $WorkingDirectory, [switch]$PassThru, $WindowStyle,
          $RedirectStandardOutput, $RedirectStandardError)
    "$FilePath`n$ArgumentList`n$WindowStyle`ncl=$env:_CL_" | Set-Content -LiteralPath $c.state
    'fake MSBuild' | Set-Content -LiteralPath $RedirectStandardOutput
    if ($c.case -in @('success', 'failure')) {
        [IO.File]::SetLastWriteTimeUtc($c.artifact, [datetime]::UtcNow.AddSeconds(5))
    } elseif ($c.case -eq 'stale') {
        [IO.File]::SetLastWriteTimeUtc($c.other_artifact, [datetime]::UtcNow.AddSeconds(5))
    }
    $exitCode = if ($c.case -eq 'failure') { 17 } else { 0 }
    $process = [pscustomobject]@{ Id = 456; PriorityClass = 'Normal'; Handle = 1; HasExited = ($c.case -ne 'guard-mid'); ExitCode = $exitCode }
    $process | Add-Member ScriptMethod WaitForExit { param($Milliseconds) $this.HasExited }
    $process
}
function taskkill.exe { $args -join ' ' | Set-Content -LiteralPath $c.kill_log }
$env:MSBUILD = $c.unused  # check_gates.py reads the variable; the guard takes its answer
$background = $c.configuration -eq 'DX12-AVX'
$oldFlags = $env:_CL_
& $c.guard -Log $c.log -Stand $c.stand -Configuration $c.configuration -BackgroundBuild:$background
if ($env:_CL_ -ne $oldFlags) { throw 'compiler flags leaked into the parent process' }
exit $LASTEXITCODE
"""
    done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", harness],
                          input=json.dumps({"case": case, "configuration": configuration,
                                            "guard": str(tools / GUARD.name), "stand": str(tmp_path / "stand"),
                                            "unused": str(tmp_path / "not msbuild.exe"), "artifact": str(artifact),
                                            "other_artifact": str(other_artifact), "log": log.name,
                                            "state": str(state), "kill_log": str(kill_log)}),
                          cwd=tmp_path, text=True, capture_output=True, timeout=30)
    assert done.returncode == exit_code, done.stdout + done.stderr
    assert asked.read_text(encoding="ascii") == "--msbuild"
    if case == "guard-before":
        assert not state.exists()
        assert not log.exists()
    else:
        executable, args, style, flags = state.read_text().splitlines()
        assert Path(executable) == msbuild
        assert str(solution) in args
        dx12 = configuration in ("DX12-AVX", "DX12-NV-AVX")
        solution_config = "DX11-AVX" if dx12 else configuration
        assert f"-p:Configuration={solution_config}" in args
        assert ("-p:RayLinkDX12=true" in args) == dx12
        assert ("-p:RayLinkNvidia=true" in args) == (configuration == "DX12-NV-AVX")
        assert "-nr:false" in args
        assert style == "Hidden"
        if configuration == "DX12-AVX":
            assert " -m:3 " in args
            assert flags.endswith("/MP2")
        else:
            assert " -m " in args
    if case == "guard-mid":
        assert kill_log.read_text().strip() == "/PID 456 /T /F"
    else:
        assert not kill_log.exists()
    if case.startswith("guard"):
        assert "GUARD:" in done.stdout
    else:
        assert "build ended after" in done.stdout
        assert f"exe written: {case != 'stale'}" in done.stdout


@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell required")
def test_guard_refuses_a_log_outside_the_repository(tmp_path):
    # the stand lint can prove only a repository-relative log path, so a rooted -Log stops before any build
    tools = tmp_path / "tools"
    for relative in (Path("build_guarded_fast.ps1"), Path("stand_common.ps1"), Path("stand/stand_dump.ps1")):
        (tools / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "tools" / relative, tools / relative)
    log = tmp_path / "elsewhere" / "build.log"
    done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tools / GUARD.name),
                           "-Log", str(log), "-Stand", str(tmp_path / "stand"), "-MSBuild", str(tmp_path / "none.exe")],
                          cwd=tmp_path, text=True, capture_output=True, timeout=30)
    assert done.returncode != 0
    assert "-Log must be relative to the repository" in done.stdout + done.stderr
    assert not log.exists()


@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell required")
def test_guard_stops_when_check_gates_names_no_msbuild(tmp_path):
    # no -MSBuild and no MSBuild from the one Visual Studio lookup: the guard names both ways and starts nothing
    tools = tmp_path / "tools"
    for relative in (Path("build_guarded_fast.ps1"), Path("stand_common.ps1"), Path("stand/stand_dump.ps1")):
        (tools / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "tools" / relative, tools / relative)
    asked = fake_resolver(tools, "")
    solution = tmp_path / "engine-ci" / "src" / "engine-vs2022.sln"
    solution.parent.mkdir(parents=True)
    solution.touch()
    done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tools / GUARD.name),
                           "-Log", "build.log", "-Stand", str(tmp_path / "stand")],
                          cwd=tmp_path, text=True, capture_output=True, timeout=30)
    assert done.returncode != 0
    assert "MSBuild.exe not found. Set MSBUILD or pass -MSBuild" in done.stdout + done.stderr
    assert asked.read_text(encoding="ascii") == "--msbuild"
    assert not (tmp_path / "build.log").exists()


def installed(install: Path, *parts: tuple[str, ...]) -> None:
    for rel in parts:
        path = install.joinpath(*rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def test_msbuild_and_vcvars_come_from_one_visual_studio_lookup(tmp_path, monkeypatch, capsys):
    install = tmp_path / "Visual Studio"
    installed(install, gates.MSBUILD_IN_VS, gates.VCVARS_IN_VS)
    calls = []

    def vswhere(args, **kwargs):
        calls.append(list(args[1:]))
        return subprocess.CompletedProcess(args, 0, stdout=f"{install}\n", stderr="")

    monkeypatch.delenv("MSBUILD", raising=False)
    monkeypatch.delenv("VCVARS", raising=False)
    monkeypatch.setattr(gates.subprocess, "run", vswhere)
    assert gates.msbuild() == install.joinpath(*gates.MSBUILD_IN_VS)
    assert gates.vcvars() == install.joinpath(*gates.VCVARS_IN_VS)
    assert calls == [["-latest", "-products", "*", "-requires", gates.VS_CXX_TOOLS, "-property", "installationPath"]] * 2
    assert gates.main(["--msbuild"]) == 0
    assert capsys.readouterr().out == f"msbuild={install.joinpath(*gates.MSBUILD_IN_VS)}\n"
    install.joinpath(*gates.MSBUILD_IN_VS).unlink()  # an install without MSBuild names none
    assert gates.msbuild() is None and gates.vcvars() == install.joinpath(*gates.VCVARS_IN_VS)
    named = tmp_path / "named" / "MSBuild.exe"
    monkeypatch.setenv("MSBUILD", str(named))
    assert gates.msbuild() == named


def test_msbuild_is_empty_without_visual_studio(monkeypatch, capsys):
    def missing(args, **kwargs):
        raise FileNotFoundError(args[0])

    monkeypatch.delenv("MSBUILD", raising=False)
    monkeypatch.setattr(gates.subprocess, "run", missing)
    assert gates.msbuild() is None
    assert gates.main(["--msbuild"]) == 0
    assert capsys.readouterr().out == "msbuild=\n"


def test_optick_solution_and_project_configuration_matrix():
    src = ROOT / "engine" / "src"
    solution = (src / "engine-vs2022.sln").read_text(encoding="utf-8-sig")
    def mappings(project, key):
        return dict(re.findall(re.escape(project) + rf"\.([^|]+)\|x64\.{key} = ([^|]+)\|x64", solution))

    expected = {"ProfiledDX11": "ProfiledDX11", "Verified": "Verified", "VerifiedDX11": "Verified",
                "VerifiedDX11ASAN": "VerifiedDX11ASAN", "VerifiedDX8": "Verified", "VerifiedDX9": "Verified"}
    active = mappings(OPTICK, r"ActiveCfg")
    assert len(active) == 16
    assert mappings(OPTICK, r"Build\.0") == expected
    assert active | expected == active
    project = ET.parse(src / "xrEngine" / "xrEngine.vcxproj")
    reference, = [ref for ref in project.findall(".//p:ProjectReference", NS)
                  if ref.attrib["Include"].endswith("\\optick.vcxproj")]
    condition = reference.attrib["Condition"]
    assert condition.startswith("'$(Platform)' == 'x64' And (")
    matching = set(re.findall(r"'\$\(Configuration\)' == '([^']+)'", condition))
    defines = {group.attrib["Condition"].split("==")[1].strip("'").split("|")[0]
               for group in project.findall("p:ItemDefinitionGroup", NS)
               if any("XRCORE_PROFILER" in item.text.split(";")
                      for item in group.findall("p:ClCompile/p:PreprocessorDefinitions", NS))}
    assert matching == defines == set(mappings(ENGINE, r"ActiveCfg")[name] for name in expected)
