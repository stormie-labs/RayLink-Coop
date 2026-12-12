"""Stand build kinds: the G.A.M.M.A. stand keeps its commands, the plain Anomaly stand (tools/anomaly_stand.py) is made
from an install that stays untouched, gets only our Engine and Core layers, and runs only its own scenarios."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import check_gates as gates
from conftest import ROOT
from gate_support import stand_head, values

POWERSHELL = shutil.which("powershell")
TOOL = ROOT / "tools" / "anomaly_stand.py"
SIGN = ".raylink-anomaly-stand.json"
FSGAME = b"$app_data_root$ = true | false | $fs_root$ | appdata\\\r\n$game_data$ = false| true| $fs_root$| gamedata\\\r\n"
# a tiny plain install: two archives (one read-only, as an install unpacked from a read-only medium), the stock exe, the
# game's file system, a loose options file the game wrote, a profile with the player's own saves and logs
INSTALL = {
    "db/configs.db": b"archive: configs",
    "db/patches/levels.db0": b"archive: levels",
    "bin/AnomalyDX11AVX.exe": b"MZ the stock exe",
    "fsgame.ltx": FSGAME,
    "gamedata/configs/axr_options.ltx": b"[character_creation]\r\nnew_game_map = rookie_village\r\n",
    "appdata/user.ltx": b"vid_mode 1024x768\r\n",
    "appdata/savedgames/autosave.scop": b"the player's save",
    "appdata/logs/xray_player.log": b"the player's log",
}
READ_ONLY = "db/configs.db"
LOADOUTS = b"[stalker_loadout]\nwpn_pm = false, 1\n[stalker_money]\nmoney = 3000\n"


def ps(script: str, env: "dict | None" = None) -> subprocess.CompletedProcess:
    return subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], cwd=ROOT,
                          text=True, capture_output=True, timeout=180, env=env)


def ps_file(script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
                          cwd=ROOT, text=True, capture_output=True, timeout=180)


def lit(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def tool(*args: str, root: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(root / "tools" / "anomaly_stand.py"), *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def make_install(base: Path, files: "dict | None" = None) -> Path:
    source = base / "anomaly"
    for rel, data in (files or INSTALL).items():
        path = source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if (source / READ_ONLY).exists():
        os.chmod(source / READ_ONLY, stat.S_IREAD)
    return source


def state(folder: Path) -> dict:
    """Every file under folder: its bytes, size and time, read-only or not."""
    out = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            st = path.stat()
            out[path.relative_to(folder).as_posix()] = (path.read_bytes(), st.st_size, st.st_mtime_ns,
                                                         not os.access(path, os.W_OK))
    return out


def stock_configs(base: Path) -> Path:
    folder = base / "stock_configs"
    (folder / "items" / "settings").mkdir(parents=True, exist_ok=True)
    (folder / "items" / "settings" / "new_game_loadouts.ltx").write_bytes(LOADOUTS)
    return folder


def made(work: Path, **more: str) -> tuple[Path, Path, dict]:
    source = make_install(work)
    before = state(source)
    stand = work / "stand"
    args = ["make", "--source", str(source), "--stand", str(stand), "--stock-configs", str(stock_configs(work))]
    for k, v in more.items():
        args += [f"--{k}", v]
    done = tool(*args)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "source_unchanged=yes" in done.stdout, done.stdout
    return source, stand, before


# ---- tools/anomaly_stand.py make, check, remove ----------------------------------------------------------------------

def test_make_links_the_archives_copies_the_rest_and_leaves_the_install_untouched(work):
    exe = work / "built.exe"
    exe.write_bytes(b"MZ our engine build")
    source, stand, before = made(work, exe=str(exe))
    assert state(source) == before
    for rel in ("db/configs.db", "db/patches/levels.db0"):
        assert os.path.samefile(source / rel, stand / rel), rel                     # a hard link: the same file
    for rel in ("bin/AnomalyDX11AVX.exe", "fsgame.ltx", "gamedata/configs/axr_options.ltx", "appdata/user.ltx"):
        assert not os.path.samefile(source / rel, stand / rel), rel                 # a copy of its own
        assert (stand / rel).read_bytes() == INSTALL[rel], rel
    assert not (stand / "appdata/savedgames").exists() and not (stand / "appdata/logs").exists()
    assert (stand / "gamedata/configs/items/settings/new_game_loadouts.ltx").read_bytes() == LOADOUTS
    assert (stand / "appdata_a/user.ltx").read_bytes() == INSTALL["appdata/user.ltx"]
    assert (stand / "bin/AnomalyCoopDX11AVX.exe").read_bytes() == b"MZ our engine build"
    sign = json.loads((stand / SIGN).read_text(encoding="utf-8"))
    assert sign["kind"] == "anomaly" and Path(sign["source"]) == source
    assert sorted(sign["linked"]) == ["db/configs.db", "db/patches/levels.db0"]
    assert tool("check", "--stand", str(stand)).stdout.splitlines()[-1] == "anomaly_stand: links OK"


# Each refusal names its own rule: a case that only sees "refused" stays green when its rule is gone and another
# refusal (the stand exists) fires instead.
REFUSALS = {
    "stand_inside_source": "is inside the source install",
    "source_inside_stand": "is inside the stand",
    "stand_exists": "pass --refresh",
    "refresh_unsigned": "is no stand this tool made",
    "refresh_other_source": "was made from",
    "no_loose_configs": "--stock-configs gives none",
    "not_an_install": "is no Anomaly install",
    "source_is_a_stand": "is a stand (",
}


@pytest.mark.parametrize("case", list(REFUSALS))
def test_make_refuses_and_writes_nothing(work, case):
    source = make_install(work)
    stand = work / "stand"
    configs = ["--stock-configs", str(stock_configs(work))]
    extra: list[str] = []
    if case == "stand_inside_source":
        stand = source / "stand"
    elif case == "source_inside_stand":
        stand = work
    elif case == "stand_exists":
        stand.mkdir()
    elif case == "refresh_unsigned":
        stand.mkdir()
        extra = ["--refresh"]
    elif case == "refresh_other_source":
        other = make_install(work / "other")
        assert tool("make", "--source", str(other), "--stand", str(stand), *configs).returncode == 0
        extra = ["--refresh"]
    elif case == "no_loose_configs":
        configs = []
    elif case == "not_an_install":
        shutil.rmtree(source / "bin")
    elif case == "source_is_a_stand":
        (source / SIGN).write_text("{}", encoding="utf-8")
    before = state(source)
    stand_before = state(stand) if stand.is_dir() and case != "source_inside_stand" else None
    done = tool("make", "--source", str(source), "--stand", str(stand), *configs, *extra)
    assert done.returncode == 1 and "anomaly_stand: refused" in done.stdout, done.stdout + done.stderr
    assert REFUSALS[case] in done.stdout, done.stdout
    assert state(source) == before
    if stand_before is not None:
        assert state(stand) == stand_before, case
    elif case != "source_inside_stand":
        assert not stand.exists(), case


def test_refresh_follows_the_install_and_keeps_what_the_stand_added(work):
    source, stand, _ = made(work)
    (stand / "gamedata/scripts").mkdir(parents=True)
    (stand / "gamedata/scripts/coop_items.script").write_bytes(b"-- a deployed layer")
    (source / "db/patches/levels.db0").unlink()                    # the install dropped an archive
    (source / "db/new.db1").write_bytes(b"archive: new")
    (source / "fsgame.ltx").write_bytes(FSGAME + b"; patched\r\n")  # and changed a copied file
    before = state(source)
    done = tool("make", "--source", str(source), "--stand", str(stand), "--refresh")
    assert done.returncode == 0, done.stdout + done.stderr
    got = values(done.stdout)
    assert got["removed"] == "1" and not (stand / "db/patches/levels.db0").exists(), done.stdout
    assert os.path.samefile(source / "db/new.db1", stand / "db/new.db1")
    assert (stand / "fsgame.ltx").read_bytes() == FSGAME + b"; patched\r\n"
    assert (stand / "gamedata/scripts/coop_items.script").read_bytes() == b"-- a deployed layer"
    assert state(source) == before


@pytest.mark.parametrize("how", ["replaced", "written_through"])
def test_check_finds_an_archive_that_is_not_as_made(work, how):
    source, stand, _ = made(work)
    rel = "db/patches/levels.db0"
    if how == "replaced":
        (stand / rel).unlink()
        (stand / rel).write_bytes(b"archive: levels")             # the same bytes, but no longer the install's file
    else:
        with open(source / rel, "ab") as f:                       # what a write through the link would do
            f.write(b"!")
    done = tool("check", "--stand", str(stand))
    assert done.returncode == 1 and rel in done.stdout, done.stdout


def test_remove_deletes_only_the_stand_and_keeps_the_read_only_archive(work):
    source, stand, before = made(work)
    done = tool("remove", "--stand", str(stand))
    assert done.returncode == 0 and "source_unchanged=yes" in done.stdout, done.stdout + done.stderr
    assert not stand.exists()
    assert state(source) == before                               # the read-only archive kept its attribute
    plain = work / "plain"
    plain.mkdir()
    (plain / "keep.txt").write_bytes(b"x")
    done = tool("remove", "--stand", str(plain))
    assert done.returncode == 1 and (plain / "keep.txt").is_file(), done.stdout


# ---- the write guards on the plain stand ------------------------------------------------------------------------------

@pytest.mark.parametrize("helper", [
    "Write-StandBytes -Path {target} -Bytes ([byte[]](1, 2, 3))",
    "Copy-StandFile -From {other} -To {target}",
    "Remove-StandFile -Path {target}",
])
@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
def test_powershell_stand_helpers_never_write_through_an_archive_link(work, helper):
    source, stand, before = made(work)
    other = work / "other.bin"
    other.write_bytes(b"other bytes")
    target = stand / READ_ONLY
    script = (f"$ErrorActionPreference = 'Stop'; . {lit(ROOT / 'tools' / 'stand_common.ps1')}; "
              + helper.format(target=lit(target), other=lit(other)))
    done = ps(script)
    assert done.returncode == 0, done.stdout + done.stderr
    assert state(source) == before                               # the install's archive: its bytes and its attribute
    assert not target.exists() or not os.path.samefile(source / READ_ONLY, target)
    assert tool("check", "--stand", str(stand)).returncode == 1  # check names the archive that is no link any more


def test_python_stand_helper_never_writes_through_an_archive_link(work):
    import mo2_stand
    source, stand, before = made(work)
    assert mo2_stand.replace_file(stand / READ_ONLY, b"new bytes") == 2   # it was a link: a new file took the name
    assert state(source) == before


# ---- tools/stand/stand_head.py --kind --------------------------------------------------------------------------------

def anomaly_stand_of(work: Path) -> Path:
    source, stand, _ = made(work / "install")
    gates.stand_exe(stand).write_bytes(b"MZ stand exe")
    return stand


def test_stand_head_deploys_only_engine_and_core_on_the_anomaly_stand(work, scenario_repo):
    root, gamma_stand = scenario_repo
    stand = anomaly_stand_of(work)
    source = Path(json.loads((stand / SIGN).read_text(encoding="utf-8"))["source"])
    before = state(source)
    backup = work / "backup_anomaly"
    done = stand_head(root, "deploy", "--stand", str(stand), "--kind", "anomaly", "--backup", str(backup))
    assert done.returncode == 0, done.stdout + done.stderr
    got = values(done.stdout)
    assert got["stand_kind"] == "anomaly"
    plain = [(p, b) for p, b in gates.gamedata_entries(root, root / "engine", "HEAD", "HEAD")
             if not p.startswith("gamedata_gamma/")]
    assert got["gamedata_sha256"] == gates.digest(plain) != gates.gamedata_digest(root, root / "engine", "HEAD", "HEAD")
    assert (stand / "gamedata/scripts/coop_items.script").read_text(encoding="utf-8") == "function pick() return 1 end\n"
    assert (stand / "gamedata/scripts/axr_main.script").is_file()                 # the Engine layer
    assert not (stand / "gamedata/scripts/coop_menu_theme.script").exists()       # no G.A.M.M.A. part
    check = stand_head(root, "check", "--stand", str(stand), "--kind", "anomaly", "--backup", str(backup))
    assert check.returncode == 0 and values(check.stdout)["gamedata_sha256"] == got["gamedata_sha256"], check.stdout
    assert state(source) == before
    assert tool("check", "--stand", str(stand)).returncode == 0                  # every archive still the install's


@pytest.mark.parametrize(("which", "kind", "why"), [
    ("gamma", "anomaly", "is no anomaly stand"),
    ("anomaly", "gamma", "run it with --kind anomaly"),
    ("both", "anomaly", "the launcher's .raylink-stand.json"),
])
def test_stand_head_refuses_the_other_kinds_stand(work, scenario_repo, which, kind, why):
    root, gamma_stand = scenario_repo
    stand = gamma_stand if which == "gamma" else anomaly_stand_of(work)
    if which == "both":
        (stand / ".raylink-stand.json").write_text(json.dumps({"format": 1, "entries": []}), encoding="utf-8")
    before = state(stand)
    for command in ("deploy", "check", "links"):
        done = stand_head(root, command, "--stand", str(stand), "--kind", kind, "--backup", str(work / "b"))
        assert done.returncode == 1 and why in done.stdout, (command, done.stdout)
    assert state(stand) == before


def test_stand_head_names_the_gamma_kind_by_default(work, scenario_repo):
    root, stand = scenario_repo
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 0 and values(done.stdout)["stand_kind"] == "gamma", done.stdout
    assert (stand / "gamedata/scripts/coop_menu_theme.script").is_file()          # the G.A.M.M.A. layer, as before


# ---- the runners: -Kind, -DryRun --------------------------------------------------------------------------------------

ROW = re.compile(r"@\{ Name = '([^']+)'; Script = '([^']+)'; Args = '([^']*)'; TagArg = \$(true|false); "
                 r"StandArg = '([^']*)'")


def runner_rows(mode: str) -> dict[str, tuple[str, str, bool, str]]:
    text = (ROOT / "tools" / f"stand_{mode}.ps1").read_text(encoding="utf-8")
    return {m[0]: (m[1], m[2], m[3] == "true", m[4]) for m in ROW.findall(text)}


def dry_run(mode: str, *args: str) -> list[str]:
    done = ps_file(ROOT / "tools" / f"stand_{mode}.ps1", "-DryRun", *args)
    assert done.returncode == 0, done.stdout + done.stderr
    return [l for l in done.stdout.splitlines() if l.startswith("dry run: ")]


def command(lines: list[str], step: str) -> list[str]:
    hit = [l for l in lines if l.startswith(f"dry run: {step}: ")]
    assert len(hit) == 1, (step, lines)
    return re.findall(r"\[([^\]]*)\]", hit[0])


@pytest.mark.powershell
@pytest.mark.parametrize("mode,suffix", [("hostplay", "group"), ("srv", "server")])
def test_shared_paths_selection(mode, suffix):
    first, second = "bolts_" + suffix, "sidor_board_" + suffix
    for selection, expected in [(first, first), (second, second), (second + "," + first, first)]:
        lines = dry_run(mode, "-Only", selection)
        runs = [line for line in lines if " run: " in line[9:]]
        assert len(runs) == 1 and expected + ".ps1" in runs[0]
        assert ("-WithSidor" in runs[0]) == ("," in selection)
        assert "no mark" in lines[-1]


@pytest.mark.powershell
def test_shared_verdict_requires_each_pass_and_clean_guard():
    result = ps(r"""
$ErrorActionPreference = 'Stop'
. .\tools\stand_common.ps1
foreach ($name in 'bolts_group','sidor_board_group') {
    $judge = @{ Name=$name; Pass=@("(?m)^${name}: PASS$"); Bad=@('^! ', "^${name}: FAIL") }
    foreach ($case in @(
        @{ Lines=@('bolts_group: PASS'); Common=@() },
        @{ Lines=@('bolts_group: PASS','sidor_board_group: FAIL'); Common=@() },
        @{ Lines=@('bolts_group: PASS','sidor_board_group: PASS'); Common=@('guard stopped') },
        @{ Lines=@('bolts_group: PASS','sidor_board_group: PASS'); Common=@() }
    )) {
        $v = Get-ScenarioVerdict $judge $case.Lines ($case.Lines -join [char]10) $case.Common 'shared'
        "result $($v.Ok)"
    }
}
""")
    assert result.returncode == 0, result.stderr
    assert re.findall(r"result (True|False)", result.stdout) == [
        "True", "True", "False", "True", "False", "False", "False", "True"]


@pytest.mark.powershell
@pytest.mark.parametrize("mode,runner", [("group", "hostplay"), ("server", "srv")])
def test_shared_refuses_direct_and_unknown_selection(work, mode, runner):
    script = ROOT / "tools/stand" / f"bolts_{mode}.ps1"
    dry = ps_file(script, "-WithSidor", "-DryRun")
    assert dry.returncode == 0 and f"sidor_board_{mode} dry run:" in dry.stdout
    direct = ps_file(script, "-WithSidor", "-Stand", str(work))
    assert direct.returncode and "requires run_guarded" in direct.stderr
    bad = ps_file(ROOT / "tools" / f"stand_{runner}.ps1", "-DryRun", "-Only", f"bolts_{mode},unknown")
    assert bad.returncode and "unknown" in bad.stderr


@pytest.mark.powershell
@pytest.mark.parametrize("mode", ["group", "server"])
@pytest.mark.parametrize("conflict", ["none", "busy", "changed"])
def test_shared_recovery_restores_only_owned_files(work, mode, conflict):
    scripts = work / "gamedata/scripts"
    scripts.mkdir(parents=True)
    other = scripts / "coop_zz_old.script"
    if conflict == "busy":
        other.write_bytes(b"old")
    (scripts / ".coop_zz_bolts.script.12345.new").write_bytes(b"foreign")
    options = work / "gamedata/configs/axr_options.ltx"
    options.parent.mkdir()
    options.write_bytes(b"original")
    stage = work / "appdata_server/zz_bolts_server_stage_test.ltx"
    stage.parent.mkdir()
    (stage.parent / "other.ltx.used").write_bytes(b"unrelated")
    before = {p: p.read_bytes() for p in work.rglob("*") if p.is_file()}
    result = ps("$fixtureStand = " + lit(work) + f"\n$mode='{mode}'\n$conflict='{conflict}'\n" + r"""
$ErrorActionPreference = 'Stop'
. .\tools\stand_common.ps1
$state = New-SharedFiles $fixtureStand $mode 'test'
$scripts = Join-Path $fixtureStand 'gamedata\scripts'
foreach ($name in 'coop_zz_bolts.script','coop_zz_sidor.script') {
    Set-SharedInput $state (Join-Path $scripts $name) ([byte[]](1,2))
}
if ($mode -eq 'group') {
    $target = Join-Path $fixtureStand 'gamedata\configs\axr_options.ltx'
    Set-SharedInput $state $target ([byte[]](3,4))
} else {
    $target = Join-Path $fixtureStand 'appdata_server\zz_bolts_server_stage_test.ltx'
    Set-SharedInput $state $target ([byte[]](3,4))
    [IO.File]::Move($target, "$target.used")
    $target += '.used'
}
if ($conflict -eq 'changed') { [IO.File]::WriteAllBytes($target, [byte[]](9)) }
Restore-SharedFiles $state
""")
    if conflict == "none":
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode and ("occupied" if conflict == "busy" else "changed") in result.stderr
    if conflict == "changed" and mode == "group":
        assert (work / ".shared_test/axr_options.ltx.original").read_bytes() == b"original"
    if conflict == "changed":
        before[options if mode == "group" else Path(str(stage) + ".used")] = bytes([9])
    assert {p: p.read_bytes() for p in work.rglob("*") if p.is_file() and ".shared_test" not in p.parts} == before


@pytest.mark.powershell
@pytest.mark.parametrize("mode", ["group", "server"])
def test_shared_judges_read_the_same_logs_in_order(work, mode):
    result = ps("$folder = " + lit(work) + "\n$mode = '" + mode + "'\n" + r"""
$ErrorActionPreference = 'Stop'
. .\tools\stand_common.ps1
. .\tools\stand\player_paths.ps1
$case = @(Get-PathCases 'sidor' $mode 'owner')[0]
$player = Join-Path $folder 'player.log'
$owner = Join-Path $folder 'owner.log'
$world = Join-Path $folder 'world.log'
$other = Join-Path $folder 'other.log'
$run = @{ ClientLog=$player; PlayerLog=$player; HostLog=$owner; WorldLog=$world; MapLogs=@($other,$owner) }
$case.Deciders.owner | Set-Content $owner
'world' | Set-Content $world
$done = '[bolts-stand] boltsp done: 5'
@($done) + $case.Lines | Set-Content $player
Write-SharedPaths $run $mode @('bad count')
$case.Lines + $done | Set-Content $player
Write-SharedPaths $run $mode @()
if ($mode -eq 'server') {
    @($done) + $case.Lines | Set-Content $player
    'offer generation failed for peer' | Set-Content $other
    Write-SharedPaths $run $mode @()
    'ok' | Set-Content $other
    'offer generation failed for peer' | Set-Content $world
    Write-SharedPaths $run $mode @()
}
""")
    assert result.returncode == 0, result.stderr
    verdicts = re.findall(r"^((?:bolts|sidor_board)_\w+): (PASS|FAIL)", result.stdout, re.M)
    bolts, board = f"bolts_{mode}", f"sidor_board_{mode}"
    assert verdicts == [(bolts, "FAIL"), (board, "PASS")] + [(bolts, "PASS"), (board, "FAIL")] * (
        3 if mode == "server" else 1)


@pytest.mark.powershell
@pytest.mark.parametrize("failure", ["cleanup", "exit", "stderr", "missing", "occupied", "none"])
def test_shared_runner_requires_clean_guard_before_mark(work, failure):
    (work / "bin").mkdir()
    (work / "bin/AnomalyCoopDX11AVX.exe").touch()
    scripts = work / "gamedata/scripts"
    scripts.mkdir(parents=True)
    if failure == "occupied":
        (scripts / "coop_zz_foreign.script").write_bytes(b"foreign")
    result = ps("$fixtureStand = " + lit(work) + f"\n$failure='{failure}'\n" + r"""
$ErrorActionPreference = 'Stop'
. .\tools\stand_common.ps1
$script:StandDir = $script:MarkDir = $fixtureStand
$script:StandKind = 'gamma'
function Invoke-HeadDeploy { Write-Host 'deployed'; return @{} }
function Invoke-HeadProfile {}
function Invoke-HeadCheck { return @{} }
function Write-GateMark { param($Names) Write-Host "marked $Names" }
function powershell.exe {
    $global:LASTEXITCODE = 0
    $out = Join-Path $fixtureStand 'test_stand_bolts_group.out'
    'bolts_group: PASS' | Set-Content $out
    if ($failure -ne 'missing') { 'sidor_board_group: PASS' | Add-Content $out }
    if ($failure -eq 'stderr') { 'error' | Set-Content "$out.err" }
    if ($failure -eq 'cleanup') { 'GUARD: cleanup failed' }
    'run finished'
    if ($failure -eq 'exit') { 'scenario exit code: 17' } else { 'scenario exit code: 0' }
}
$rows = foreach ($name in 'bolts_group','sidor_board_group') {
    @{ Name=$name; Script="$name.ps1"; Pass=@("(?m)^${name}: PASS$"); Bad=@('^! ', "^${name}: FAIL") }
}
exit (Invoke-Stand -Mode hostplay -Scenarios $rows -Tag test -Stand $fixtureStand)
""")
    if failure == "none":
        assert result.returncode == 0 and "marked bolts_group sidor_board_group" in result.stdout, result
    else:
        assert result.returncode != 0 and "marked " not in result.stdout, result
        if failure == "occupied":
            assert "deployed" not in result.stdout and "occupied" in result.stderr
        elif failure != "missing":
            assert "FAIL bolts_group" in result.stdout and "FAIL sidor_board_group" in result.stdout


@pytest.mark.powershell
def test_shared_requires_live_admission_for_matching_mode(work):
    result = ps("$fixtureStand = " + lit(work) + r"""
$ErrorActionPreference = 'Stop'
. .\tools\stand_common.ps1
$id = $env:RAYLINK_SHARED_ID = [guid]::NewGuid().ToString('N')
$state = New-SharedFiles $fixtureStand server $id
$event = [Threading.EventWaitHandle]::new($false, 'ManualReset', "Local\RayLink_Stand_$id")
try {
    try { Assert-SharedGuard $fixtureStand server } catch { Write-Host 'closed refused' }
    $null = $event.Set()
    try { Assert-SharedGuard $fixtureStand group } catch { Write-Host 'wrong mode refused' }
    $null = Assert-SharedGuard $fixtureStand server
} finally { $event.Dispose() }
try { Assert-SharedGuard $fixtureStand server } catch { Write-Host 'stale refused' }
Restore-SharedFiles $state
""")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["closed refused", "wrong mode refused", "stale refused"]


@pytest.mark.powershell
def test_shared_recovery_keeps_unclaimed_temporary_file(work):
    result = ps("$fixtureStand = " + lit(work) + r"""
$ErrorActionPreference = 'Stop'
. .\tools\stand_common.ps1
$state = New-SharedFiles $fixtureStand server 'test'
[IO.File]::WriteAllText("$($state.Dir)\coop_zz_bolts.script.new", 'foreign')
Restore-SharedFiles $state
""")
    assert result.returncode != 0
    assert (work / ".shared_test/coop_zz_bolts.script.new").read_bytes() == b"foreign"


@pytest.mark.powershell
@pytest.mark.parametrize("change", ["game", "exe_stamp", "plain", "start_only", "stale", "foreign", "duplicate",
                                    "not_started"])
def test_shared_game_options(work, change):
    options = work / "gamedata/configs/axr_options.ltx"
    options.parent.mkdir(parents=True)
    original = b"; original bytes\r\n"
    options.write_bytes(original)
    session = "" if change == "plain" else "[mcm]\nsession_id=7\nsession_start=123\n"
    if change == "start_only":
        session = "[mcm]\nsession_start=123\n"
    staged = "[character_creation]\nnew_game_map=village\nnew_game_faction=stalker\n[options]\nvolume=4\n" + session
    saved = staged.replace("village", "").replace("stalker", "")
    if change not in ("plain", "start_only"):
        saved = saved.replace("=7", "=8").replace("=123", "=456") + "safespawn/debug=false\n"
    if change == "exe_stamp":
        # a newly built exe stamps its build date into the options it writes back
        staged += "[modded_exes]\nversion=20261209\n"
        saved += "[modded_exes]\nversion=20261211\n"
    if change == "stale":
        saved = saved.replace("=456", "=123")
    if change == "foreign":
        saved = saved.replace("volume=4", "volume=5")
    if change == "duplicate":
        saved += "session_id=9\n"
    (work / "prepared").write_bytes(staged.encode())
    (work / "written").write_bytes(saved.encode())
    result = ps("$fixtureStand = " + lit(work) + f"\n$change='{change}'\n" + r"""
$ErrorActionPreference = 'Stop'
. .\tools\stand_common.ps1
$script:StandDir = $fixtureStand
if ($change -in 'plain','start_only') { $script:StandKind = 'anomaly' }
$state = New-SharedFiles $fixtureStand group 'test'
Set-SharedInput $state $state.Paths[-1] ([IO.File]::ReadAllBytes("$fixtureStand\prepared"))
if ($change -ne 'not_started') { [IO.File]::WriteAllText("$($state.Dir)\host.pid", '42') }
[IO.File]::Copy("$fixtureStand\written", $state.Paths[-1], $true)
Restore-SharedFiles $state
""")
    if change in ("game", "exe_stamp", "plain"):
        assert result.returncode == 0, result.stderr
        assert options.read_bytes() == original
        archived, = work.glob("shared_options_*.ltx")
        assert archived.read_bytes() == saved.encode() and archived.with_suffix(".txt").is_file()
    else:
        assert result.returncode != 0 and "shared input changed" in result.stderr, result.stderr
        assert options.read_bytes() == saved.encode()
        assert (work / ".shared_test/axr_options.ltx.original").read_bytes() == original


def gamma_commands(mode: str, stand: str, tag: str) -> dict[str, list[str]]:
    """The gamma stand's commands, spelled out here apart from the runner's own functions: stand_head.py with no kind
    and the backup temp/stand/head_backup, each scenario through run_guarded.ps1 with its tag and stand arguments."""
    head = str(ROOT / "tools" / "stand" / "stand_head.py")
    backup = str(ROOT / "temp" / "stand" / "head_backup")
    out = {"deploy": ["-I", head, "deploy", "--stand", stand, "--root", str(ROOT), "--backup", backup],
           "check": ["-I", head, "check", "--stand", stand, "--root", str(ROOT)]}
    rows = runner_rows(mode)
    for name in gates.SCENARIOS[mode]:
        if name.startswith("sidor_board_"):
            continue
        script, args, tag_arg, stand_arg = rows[name]
        if name.startswith("bolts_"):
            args = "-WithSidor"
        if tag_arg:
            args += f" -Tag {tag}"
        if stand_arg:
            args += f' {stand_arg} "{stand}"'
        run = ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "stand" / "run_guarded.ps1"),
               "-Script", script, "-Out", f"{tag}_stand_{name}.out", "-Stand", stand, "-OutDir",
               str(ROOT / "temp" / "stand")]
        if args.strip():
            # the quote is escaped for the native command line (Windows PowerShell passes it on unescaped)
            run += ["-ScriptArgs", args.strip().replace('"', '\\"')]
        out[f"scenario {name} profile"] = ["-I", head, "profile", "--stand", stand, "--root", str(ROOT), "--backup",
                                           backup]
        out[f"scenario {name} run"] = run
    return out


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["hostplay", "srv"])
def test_a_gamma_run_keeps_its_commands_and_paths(work, mode):
    stand = str(work / "game-dev")
    lines = dry_run(mode, "-Stand", stand, "-Tag", "t7")
    want = gamma_commands(mode, stand, "t7")
    for step, args in want.items():
        assert command(lines, step) == args, step
    ran = [m for l in lines for m in re.findall(r"^dry run: scenario (\S+) run: ", l)]
    assert ran == [n for n in gates.SCENARIOS[mode] if not n.startswith("sidor_board_")]
    assert lines[-1] == f"dry run: mark {ROOT / 'temp' / 'gates' / f'{mode}.ok'}"
    assert not [l for l in lines if "--kind" in l or "head_backup_anomaly" in l or "anomaly_stand" in l], lines


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("mode", ["hostplay", "srv"])
def test_an_anomaly_run_runs_its_scenarios_with_its_kind_backup_and_mark(work, mode):
    stand = str(work / "plain")
    lines = dry_run(mode, "-Kind", "anomaly", "-Stand", stand, "-Tag", "t7")
    ran = [m for l in lines for m in re.findall(r"^dry run: scenario (\S+) run: ", l)]
    assert ran == [n for n in gates.KIND_SCENARIOS["anomaly"][mode] if not n.startswith("sidor_board_")]
    backup = str(ROOT / "temp" / "stand" / "head_backup_anomaly")
    head = str(ROOT / "tools" / "stand" / "stand_head.py")
    assert command(lines, "deploy") == ["-I", head, "deploy", "--stand", stand, "--kind", "anomaly", "--root", str(ROOT),
                                        "--backup", backup]
    assert command(lines, "check") == ["-I", head, "check", "--stand", stand, "--kind", "anomaly", "--root", str(ROOT)]
    for name in ran:
        assert command(lines, f"scenario {name} profile")[-1] == backup
    links = [l for l in lines if l.startswith("dry run: links: ")]
    assert len(links) == 2 and all(str(TOOL) in l and stand in l for l in links), lines
    assert lines[-1] == f"dry run: mark {ROOT / 'temp' / 'gates' / f'{mode}_anomaly.ok'}"


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("script", ["stand_hostplay.ps1", "stand_srv.ps1", "stand/run_guarded.ps1"])
def test_the_anomaly_kind_has_no_default_stand(script):
    args = ["-Kind", "anomaly"] + (["-DryRun"] if "run_guarded" not in script else
                                   ["-Script", "x.ps1", "-Out", "x.out", "-OutDir", str(ROOT / "temp" / "stand")])
    done = ps_file(ROOT / "tools" / script, *args)
    assert done.returncode != 0 and "has no default root" in done.stdout + done.stderr, done.stdout + done.stderr


# ---- tools/stand_common.ps1: the kind's error patterns and marks -----------------------------------------------------

GAMMA_LOAD_ERROR = (r"! [19:10:45.210]  [SCRIPT ERROR]: .../gamma/game-dev\gamedata\scripts\a_faction_prices.script:16: "
                    r"attempt to index global 'faction_stocks' (a nil value)")


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize(("kind", "error"), [("gamma", False), ("anomaly", True), ("", False)])
def test_gamma_load_errors_are_noise_on_the_gamma_stand_only(kind, error):
    env = dict(os.environ)
    env.pop("RAYLINK_STAND_KIND", None)
    if kind:
        env["RAYLINK_STAND_KIND"] = kind
    line = GAMMA_LOAD_ERROR.replace("'", "''")
    done = ps(f". {lit(ROOT / 'tools' / 'stand_common.ps1')}; Write-Output \"error=$(Test-StandErrorLine '{line}')\"",
              env=env)
    assert done.returncode == 0, done.stderr
    assert f"error={error}" in done.stdout, done.stdout


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
def test_an_unknown_kind_is_refused():
    env = dict(os.environ, RAYLINK_STAND_KIND="Gamma")
    done = ps(f". {lit(ROOT / 'tools' / 'stand_common.ps1')}; Write-Output loaded", env=env)
    assert "loaded" not in done.stdout and "unknown stand kind" in done.stdout + done.stderr, done.stdout


@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
@pytest.mark.parametrize(("kind", "name", "kind_line"), [("gamma", "srv.ok", None),
                                                         ("anomaly", "srv_anomaly.ok", "stand_kind=anomaly")])
def test_each_kind_writes_its_own_mark(work, kind, name, kind_line):
    exe = work / "x.exe"
    exe.write_bytes(b"MZ")
    env = dict(os.environ, RAYLINK_STAND_KIND=kind)
    head = "@{ " + "; ".join(f"{k} = '{k}-value'" for k in ("mod_head", "engine_head", "scenarios_sha256",
                                                          "gamedata_sha256", "exe_source", "stand_fingerprint",
                                                          "stand_extra", "stand_foreign", "profile_sha256")) \
        + f"; stand_kind = '{kind}' }}"
    done = ps(f"$ErrorActionPreference = 'Stop'; . {lit(ROOT / 'tools' / 'stand_common.ps1')}; "
              f"$script:MarkDir = {lit(work)}; Write-GateMark -Mode srv -Exe {lit(exe)} -Names @('a') -Head {head}",
              env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    marks = sorted(p.name for p in work.glob("*.ok"))
    assert marks == [name], marks
    mark = gates.read_mark(work / name)
    assert mark["mode"] == "srv" and mark.get("stand_kind") == (kind_line.split("=")[1] if kind_line else None), mark


# ---- tools/prepare_stand_server.ps1 on the plain stand ---------------------------------------------------------------

@pytest.mark.powershell
@pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
def test_the_server_profile_is_prepared_on_the_anomaly_stand_without_touching_the_install(work):
    source, stand, before = made(work)
    done = ps_file(ROOT / "tools" / "prepare_stand_server.ps1", "-Stand", str(stand))
    assert done.returncode == 0, done.stdout + done.stderr
    assert b"appdata_server\\" in (stand / "fsgame_server.ltx").read_bytes()
    assert (stand / "appdata_server" / "user.ltx").is_file()
    assert state(source) == before
    assert tool("check", "--stand", str(stand)).returncode == 0


# ---- the registry ----------------------------------------------------------------------------------------------------

def test_each_kinds_scenarios_are_the_runners_rows_that_name_it():
    assert set(gates.KIND_SCENARIOS) <= set(gates.STAND_KINDS) and gates.STAND_KINDS[0] == "gamma"
    for kind, modes in gates.KIND_SCENARIOS.items():
        assert set(modes) == set(gates.SCENARIOS), kind
        for mode, names in modes.items():
            text = (ROOT / "tools" / f"stand_{mode}.ps1").read_text(encoding="utf-8")
            rows = re.findall(r"@\{ Name = '([^']+)';[^\n]*?Kinds = @\(([^)]*)\)", text)
            have = tuple(name for name, kinds in rows if f"'{kind}'" in kinds)
            assert have == names, (kind, mode)
            assert all("'gamma'" in kinds for _, kinds in rows), (mode, rows)   # the gamma stand runs every row
