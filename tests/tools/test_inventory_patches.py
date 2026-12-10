import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools/stand/inventory_patches.ps1"


def run_plan(stand: Path) -> subprocess.CompletedProcess[str]:
    shell = shutil.which("powershell.exe")
    if shell is None:
        pytest.skip("Windows PowerShell required")
    return subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-Stand", str(stand), "-PlanOnly"],
        cwd=ROOT, capture_output=True, text=True, timeout=30, check=False,
    )


def test_dry_run_uses_fresh_profiles_without_writing(work: Path) -> None:
    stand = work / "stand"
    assert not stand.exists()
    result = run_plan(stand)
    assert result.returncode == 0, result.stderr
    for fixture in ("empty", "same", "mixed"):
        assert f"fsgame_inventory_{fixture}.ltx" in result.stdout
        assert f"-zz_inventory_patches {fixture}" in result.stdout
    assert not stand.exists()


def test_rejects_stand_outside_project_temp() -> None:
    result = run_plan(ROOT / "gamedata")
    assert result.returncode != 0
    assert "under the repository temp folder" in result.stderr


def test_game_guard_allows_only_the_current_probe() -> None:
    shell = shutil.which("powershell.exe")
    if shell is None:
        pytest.skip("Windows PowerShell required")
    script = r"""
        . ./tools/stand/inventory_patches.ps1 -Stand ./temp/guard-plan -PlanOnly
        function Get-Process { $script:games }
        $script:games = @()
        Assert-InventoryGameIdle
        $script:games = @([pscustomobject]@{ Id = 42 })
        Assert-InventoryGameIdle 42
        foreach ($allowed in @(0, 42)) {
            $script:games += [pscustomobject]@{ Id = 43 }
            try { Assert-InventoryGameIdle $allowed }
            catch { if ($_.Exception.Message -like '*game or server*') { continue }; throw }
            throw 'A second game did not stop the inventory stand'
        }
        exit 0
    """
    result = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        cwd=ROOT, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_result_reads_live_writer_and_rejects_script_errors(work: Path) -> None:
    shell = shutil.which("powershell.exe")
    if shell is None:
        pytest.skip("Windows PowerShell required")
    script = r"""
        . ./tools/stand/inventory_patches.ps1 -Stand ./temp/guard-plan -PlanOnly
        $path = $env:INVENTORY_TEST_LOG
        $writer = [IO.File]::Open($path, 'CreateNew', 'Write', [IO.FileShare]::Read)
        try {
            $encoding = [Text.Encoding]::ASCII
            $done = $encoding.GetBytes("[inventory-patches] done fixture=empty items=0 sections=0`n")
            $writer.Write($done, 0, $done.Length)
            $writer.Flush()
            Assert-InventoryResult $path empty $encoding
            $errorLine = $encoding.GetBytes("SCRIPT RUNTIME ERROR`n")
            $writer.Write($errorLine, 0, $errorLine.Length)
            $writer.Flush()
            try { Assert-InventoryResult $path empty $encoding }
            catch { if ($_.Exception.Message -like 'Inventory probe failed*') { exit 0 }; throw }
            throw 'Accepted an invalid run'
        } finally { $writer.Dispose() }
    """
    import os

    result = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        cwd=ROOT, capture_output=True, text=True, timeout=30, check=False,
        env=os.environ | {"INVENTORY_TEST_LOG": str(work / "live.log")},
    )
    assert result.returncode == 0, result.stderr


def test_prepared_plan_rejects_unvalidated_layout(work: Path) -> None:
    stand = work / "stand"
    stand.mkdir()
    shell = shutil.which("powershell.exe")
    if shell is None:
        pytest.skip("Windows PowerShell required")
    result = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-Stand", str(stand), "-Prepared", "-Reference", str(work / "reference"),
         "-Resources", str(work / "resource"), "-FsTemplate", "bench.ltx", "-PlanOnly"],
        cwd=ROOT, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode != 0
    assert "Prepared stand validation failed" in result.stderr
    assert not list(stand.iterdir())


@pytest.mark.parametrize("mapping", [
    "$screenshots$ = true|false|$fs_root$|appdata\\screenshots\\",
    "$downloads$ = false|false|$fs_root$|appdata\\",
    "$mcmlogs$ = true|false|$fs_root$|appdata\\logs\\mcm\\",
])
def test_optional_write_alias_follows_private_profile(work: Path, mapping: str) -> None:
    import runpy

    module = runpy.run_path(str(SCRIPT.with_name("inventory_patches_prepare.py")))
    template = work / "test.ltx"
    config = (
        "$app_data_root$ = true|false|$fs_root$|appdata\\\n"
        "$game_data$ = true|false|$fs_root$|gamedata\\\n"
        "$game_config$ = true|false|$game_data$|configs\\\n"
        "$game_scripts$ = true|false|$game_data$|scripts\\\n"
        "$logs$ = true|false|$app_data_root$|logs\\\n"
        "$game_saves$ = true|false|$app_data_root$|savedgames\\\n"
    )
    template.write_text(config + mapping + "\n")
    with pytest.raises(ValueError, match="direct profile mapping"):
        module["fs_template"](template)


def test_prepare_copies_only_local_inputs_and_rejects_reuse(work: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.util
    import os

    if os.name != "nt":
        pytest.skip("NTFS junctions required")
    spec = importlib.util.spec_from_file_location("inventory_patches_prepare", SCRIPT.with_name("inventory_patches_prepare.py"))
    assert spec is not None and spec.loader is not None
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    monkeypatch.delattr(os.path, "isreserved", raising=False)
    assert helper.template_name("bench.ltx") == Path("bench.ltx")
    for name in ("NUL.ltx", "con.ltx", "LPT9.ltx", "bad?.ltx", "trailing.ltx "):
        with pytest.raises(ValueError):
            helper.template_name(name)

    reference = work / "reference"
    resources = work / "resource"
    prepared = work / "prepared"
    template = "bench.ltx"
    (reference / "GameData").mkdir(parents=True)
    (reference / "Bin").mkdir()
    for link in helper.LINKS:
        target = resources / link
        target.mkdir(parents=True)
        (reference / link).parent.mkdir(parents=True, exist_ok=True)
        helper.junction(reference / link, target)
    for relative in (
        "appdata/user.ltx", "appdata/savedgames/profile.scop", "appdata/coop_player.key",
        "gamedata/scripts/regular.script", "gamedata/scripts/coop_zz_leftover.script",
        "bin/module.dll", "bin/old.exe", template,
    ):
        source = reference / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(relative)

    config = (
        "$app_data_root$ = true|false|$fs_root$|appdata\\\n"
        "$game_data$ = true|false|$fs_root$|gamedata\\\n"
        "$game_config$ = true|false|$game_data$|configs\\\n"
        "$game_scripts$ = true|false|$game_data$|scripts\\|*.script|Script files\n"
        "$logs$ = true|false|$app_data_root$|logs\\\n"
        "$game_saves$ = true|false|$app_data_root$|savedgames\\|*.scop;*.scoc\n"
    )
    fs = reference / template
    for extra in (
        f"$bad$ = true|false|{work / 'unsafe'}", "$bad$ = true|false|$missing$|unsafe",
        "$bad$ = true|false|$fs_root$|child\\.. \\unsafe",
        "$bad$ = true|false|$fs_root$|safe|..\\*.ltx",
        "$bad$ = true|false|$fs_root$|NUL .txt", "$bad$ = true|false|$fs_root$|COM1.txt",
        "$bad$ = true|false|$fs_root$|bad?name", "$bad$ = true|false|$fs_root$|bad.",
        "$bad$ = true|false|$fs_root$|child \\file",
        "$bad$ = true|maybe|$fs_root$|safe", "$logs$ = false|false|$fs_root$|Logs",
        "$bad$ = true|false|$fs_root$|safe|*.ltx|Caption|extra",
    ):
        fs.write_text(config + extra + "\n")
        with pytest.raises(ValueError):
            helper.fs_template(fs)
    fs.write_text(config)
    helper.prepare(prepared, reference, resources, template, plan=True)
    assert not prepared.exists()
    helper.prepare(prepared, reference, resources, template, plan=False)
    helper.check_prepared(prepared, reference, resources, template)
    assert (prepared / "bin/module.dll").is_file()
    assert (prepared / "gamedata/scripts/regular.script").is_file()
    for relative in ("appdata/savedgames", "appdata/coop_player.key", "bin/old.exe",
                     "gamedata/scripts/coop_zz_leftover.script"):
        assert not (prepared / relative).exists()
        assert (reference / relative).exists()
    for link in helper.LINKS:
        assert (prepared / link).is_junction()
        assert (prepared / link).resolve() == (resources / link).resolve()
    with pytest.raises(ValueError, match="destination already exists"):
        helper.prepare(prepared, reference, resources, template, plan=False)
    (prepared / "inventory_patches.started").touch()
    with pytest.raises(ValueError, match="already been used"):
        helper.check_prepared(prepared, reference, resources, template)
