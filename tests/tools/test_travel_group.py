"""Exercise the stand coordinator with two synthetic local logs and no game."""
from pathlib import Path
import shutil
import subprocess

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "tools/stand/travel_group.ps1"
SHELL = shutil.which("pwsh") or shutil.which("powershell")

COMMON = r"""
$script:Root = $PSScriptRoot
$script:StandDir = Join-Path $script:Root 'captures/stand'
function Get-StandFullPath($Path) { [IO.Path]::GetFullPath($Path) }
function Test-StandForeignPath($Path, $Stand) { !$Path.StartsWith($Stand + [IO.Path]::DirectorySeparatorChar) }
function Assert-NoJunction($Dir) {}
function New-StandClaimFile($Path) { [IO.File]::Open($Path, 'CreateNew').Dispose() }
function Write-StandLines($Path, $Lines, $Encoding) { Set-Content -LiteralPath $Path -Value $Lines }
function Read-StandLogLines($Path) { Get-Content -LiteralPath $Path }
function Invoke-GroupScenario($Spec) {
    New-Item 'started' -ItemType File | Out-Null
    if ($Spec.HostRenderer -ne 'DX12' -or $Spec.ClientRenderer -ne 'DX12' -or
        $env:RAYLINK_TRAVEL_TIMINGS -ne '1') { throw 'wrong capture settings' }
    $run = @{ HostLog = 'host.log'; ClientLog = 'client.log' }
    & $Spec.Steps $run $Spec.StepsTimeoutS
    foreach ($role in 'host','client') {
        Copy-Item "$role.log" (Join-Path $script:StandDir "$($Spec.Tag)_travel_group_$role.log")
    }
    return $run
}
function Write-StandText($Path, $Text, $Encoding) {
    $id, $phase = $Text.Trim() -split ' (?=prepare$|go$|finish$)'
    if ($phase -eq 'go') {
        foreach ($log in 'host.log','client.log') {
            if (!(Select-String -Quiet -SimpleMatch "$id edge=begin" $log)) { throw 'early jump' }
        }
        Add-Content host.log "[travel] pid=1 mode=coop role=host event=host_arrived reason=arrival"
        Add-Content client.log "[travel] pid=2 mode=coop role=client event=live reason=enter"
        return
    } elseif ($phase -eq 'finish') {
        $edge = 'arrived'
    } else { $edge = 'begin' }
    foreach ($log in 'host.log','client.log') {
        $line = "[travel-step] $id edge=$edge"
        if ($env:FAULT -eq 'missing' -and $log -eq 'client.log' -and $edge -eq 'arrived') { continue }
        Add-Content $log $line
        if ($env:FAULT -eq 'duplicate') { Add-Content $log $line }
    }
}
function Wait-StandLogLine($Paths, $Pattern, $Deadline, $Processes, $After = 0) {
    Select-String -Path $Paths -Pattern $Pattern | Where-Object LineNumber -gt $After
}
"""


@pytest.mark.skipif(not SHELL, reason="PowerShell required")
@pytest.mark.parametrize("fault", ["", "missing", "duplicate", "outside", "redirect", "bad_filter", "extra_field", "bad_path", "logs_filter", "probe", "claimed", "tag", "log", "analysis"])
def test_two_rounds_require_both_local_logs(work, monkeypatch, fault):
    stand = work / "stand"
    stand.mkdir()
    shutil.copy(SCRIPT, stand)
    (work / "stand_common.ps1").write_text(COMMON, encoding="ascii")
    game = work / ("elsewhere" if fault == "outside" else "captures") / "copy"
    scripts = game / "gamedata/scripts"
    scripts.mkdir(parents=True)
    for name, profile in (("fsgame.ltx", "appdata"), ("fsgame_t.ltx", "appdata_t")):
        # Exercise the unfiltered alias and the shipped GAMMA filter in every successful run.
        saves = "savedgames\\" + ("\t| *.scop;*.scoc" if name == "fsgame_t.ltx" else "")
        logs = "logs\\"
        if fault == "bad_filter":
            saves = "savedgames\\ | *.scop;*.scoc;*.other"
        elif fault == "extra_field":
            saves = "elsewhere\\ | $app_data_root$ | savedgames\\"
        elif fault == "bad_path":
            saves = "savedgames\\..\\elsewhere\\ | *.scop;*.scoc"
        elif fault == "logs_filter":
            logs += " | *.scop;*.scoc"
        (game / name).write_text(
            f"$app_data_root$ = true|false|$fs_root$|{profile}\\\n"
            f"$logs$ = true|false|$app_data_root$|{logs}\n"
            f"$game_saves$ = true|false|$app_data_root$|{saves}\n"
        )
    if fault == "redirect":
        (game / "fsgame_t.ltx").write_text("$app_data_root$ = true|false|$fs_root$|../personal")
    archive = work / "captures/stand"
    archive.mkdir(parents=True)
    protected = {
        "probe": scripts / "coop_zz_other.script",
        "claimed": game / "travel_group.started",
        "tag": archive / "T_1-a_travel_group.started",
        "log": archive / "T_1-a_travel_group_client.log",
    }
    if fault in protected:
        protected[fault].write_text("keep")
    analyzer = work / "tests/tools/travel_roundtrip.py"
    analyzer.parent.mkdir(parents=True)
    analyzer.write_text(
        "import os, sys, pathlib\n"
        "assert sys.argv[1:3] == ['--rounds', '2']\n"
        "assert all(pathlib.Path(p).is_file() for p in sys.argv[3:5])\n"
        "print('{}')\n"
        "sys.exit(2 if os.environ.get('FAULT') == 'analysis' else 0)\n"
    )
    monkeypatch.setenv("FAULT", fault)
    result = subprocess.run(
        [SHELL, "-NoProfile", "-File", str(stand / SCRIPT.name), "-Stand", str(game), "-Tag", "T_1-a"],
        cwd=work, capture_output=True, text=True, timeout=20,
    )
    if fault:
        assert result.returncode != 0
        if fault in protected or fault in ("outside", "redirect", "bad_filter", "extra_field", "bad_path", "logs_filter"):
            assert not (work / "started").exists()
        if fault in protected:
            assert protected[fault].read_text() == "keep"
        if fault == "analysis":
            assert (archive / "T_1-a_travel_group.json").is_file()
        return
    assert result.returncode == 0, result.stderr
    assert (archive / "T_1-a_travel_group.json").is_file()
    for role in ("host", "client"):
        expected = []
        source, goal = "l01_escape", "l02_garbage"
        for step in range(1, 5):
            for edge in ("begin", "arrived"):
                expected.append(f"[travel-step] run=T_1-a step={step} from={source} to={goal} edge={edge}")
            source, goal = goal, source
        lines = (work / f"{role}.log").read_text().splitlines()
        assert [line for line in lines if line.startswith("[travel-step]")] == expected
