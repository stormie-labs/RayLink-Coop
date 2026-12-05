"""tools/stand/perf_single.ps1 benchmarks a solo game or a Co-op host with an optional guest from fresh profiles. Its plan (-DryRun), its profile
safety, its recovery after a broken run (-RecoverOnly), its summary of a run's log (-Summarize) and its check of a run's
log (-Summarize with -Role) on a fixture stand; the stand-only probe tools/stand/coop_zz_perf_items.script by its text."""
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT

SCRIPT = ROOT / "tools" / "stand" / "perf_single.ps1"
PROBE = ROOT / "tools" / "stand" / "coop_zz_perf_items.script"
PROBES = ("coop_zz_perf.script", "coop_zz_perf_items.script")
POWERSHELL = shutil.which("powershell")
# a process that runs for as long as the test does: it stands for "a game is running" (-AlsoGuard only adds names)
THIS_PROCESS = Path(sys.executable).stem

FSGAME = "$app_data_root$ = false | false | $fs_root$| appdata\\\n$game_data$ = false| true| $fs_root$| gamedata\\\n"
OWN_OPTIONS = "[other]\nx = 1\n"
RUN_OPTIONS = "[character_creation]\nnew_game_map = rookie_village\n"
BACKUP_NAME = "perf_single_options_0123456789ab.ltx"



def needs_powershell(test):
    return pytest.mark.powershell(pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")(test))


def make_stand(root: Path) -> Path:
    stand = root / "stand"
    (stand / "appdata").mkdir(parents=True)
    (stand / "bin").mkdir()
    (stand / "gamedata" / "scripts").mkdir(parents=True)
    (stand / "gamedata" / "configs").mkdir(parents=True)
    (stand / "fsgame.ltx").write_text(FSGAME, encoding="cp1251")
    (stand / "appdata" / "user.ltx").write_text("coop_nick owner\nrs_v_sync on\n", encoding="cp1251")
    (stand / "bin" / "AnomalyCoopDX11AVX.exe").write_bytes(b"MZ")
    (stand / "gamedata" / "configs" / "axr_options.ltx").write_text(OWN_OPTIONS, encoding="cp1251")
    return stand


def run(*args: str, ok: bool = True) -> subprocess.CompletedProcess:
    done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), *args],
                          capture_output=True, text=True, timeout=120, check=False)
    if ok:
        assert done.returncode == 0, done.stdout + done.stderr
    return done


def ps_quote(value: object) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def functions(command: str, *, ok: bool = True) -> subprocess.CompletedProcess:
    """The scenario dot-sourced (its functions only, nothing runs) and one command; a throw ends as "perf_single: FAIL"."""
    script = (f". {ps_quote(SCRIPT)}; $ErrorActionPreference = 'Stop'; try {{ {command} }} "
              "catch { Write-Output ('perf_single: FAIL (' + $_.Exception.Message + ')'); exit 1 }")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                          capture_output=True, text=True, timeout=120, check=False)
    if ok:
        assert done.returncode == 0, done.stdout + done.stderr
    return done


def game_running() -> bool:
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command",
                           "[bool](Get-Process -Name 'Anomaly*', 'RayLinkServer*' -ErrorAction SilentlyContinue)"],
                          capture_output=True, text=True, timeout=60, check=True)
    return done.stdout.strip() == "True"


def plan(stand: Path, out: Path, *extra: str) -> dict[str, str]:
    done = run("-Stand", str(stand), "-OutDir", str(out), "-DryRun", *extra)
    return dict(line.split("=", 1) for line in done.stdout.splitlines() if re.match(r"^[a-z_]+=", line))


def snapshot(*roots: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for root in roots if root.exists() for p in root.rglob("*") if p.is_file()}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def junction(link: Path, target: Path) -> None:
    done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True,
                          check=False)
    if done.returncode != 0:
        pytest.skip("no junctions here: " + done.stdout + done.stderr)


class Broken:
    """What a run that stopped in its window leaves: the stand's options changed, the probes in, the record and the copy."""

    def __init__(self, work: Path, *, hashed: bool, installed: tuple[str, ...] = PROBES, listed: tuple[str, ...] = PROBES):
        self.stand = make_stand(work)
        self.out = work / "out"
        self.out.mkdir(exist_ok=True)
        self.scripts = self.stand / "gamedata" / "scripts"
        self.options = self.stand / "gamedata" / "configs" / "axr_options.ltx"
        self.backup = self.out / BACKUP_NAME
        self.backup.write_bytes(self.options.read_bytes())
        self.options.write_text(RUN_OPTIONS, encoding="cp1251")
        self.probes = [self.scripts / n for n in listed]
        for name in installed:
            shutil.copyfile(ROOT / "tools" / "stand" / name, self.scripts / name)
        self.unrelated = self.scripts / "coop_zz_other.script"
        self.unrelated.write_text("-- theirs\n", encoding="ascii")
        self.other_log = self.out / "old_perf_single_solo.log"
        self.other_log.write_text("theirs\n", encoding="ascii")
        self.lines = [f"stand={self.stand}", f"options_backup={self.backup}", "options_existed=1"]
        for p in self.probes:
            source = ROOT / "tools" / "stand" / p.name
            self.lines.append(f"probe={p}|{sha256(source)}" if hashed else f"probe={p}")
        self.write()

    @property
    def pending(self) -> Path:
        return self.out / "perf_single.pending"

    def write(self) -> None:
        self.pending.write_text("\n".join(self.lines) + "\n", encoding="utf-8")

    def recover(self, *, ok: bool = True) -> subprocess.CompletedProcess:
        """The recovery itself (Restore-PerfStand), called as -RecoverOnly calls it once no game runs."""
        args = (self.stand, self.out, self.pending, self.options, self.scripts)
        return functions("if (Restore-PerfStand " + " ".join(ps_quote(a) for a in args)
                         + ") { Write-Output 'perf_single: recovered' }", ok=ok)


def test_the_scenario_and_probe_exist_and_name_no_owner_profile():
    text = SCRIPT.read_text(encoding="utf-8")
    probe = PROBE.read_text(encoding="utf-8")
    for name in ("fsgame_a", "appdata_a", "appdata_t", "fsgame_t", "fsgame_p", "appdata_p", "E:\\Programs", "$env:APPDATA",
                 "%APPDATA%", "mo2\\"):
        assert not re.search(re.escape(name) + r"(?![A-Za-z0-9_])", text, re.IGNORECASE), name
    assert "tools\\stand\\perf_single.ps1" in probe and "-coop_perf_items" in probe


@needs_powershell
def test_the_scenario_parses():
    path = str(SCRIPT).replace("'", "''")
    command = (f"$e=$null; $null=[Management.Automation.Language.Parser]::ParseFile('{path}',[ref]$null,[ref]$e);"
               " if ($e) { $e | ForEach-Object { $_.ToString() }; exit 1 }")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=60,
                          check=False)
    assert done.returncode == 0, done.stdout + done.stderr


@needs_powershell
def test_solo_and_host_share_every_setting_but_the_host_keys(work):
    stand = make_stand(work)
    before = snapshot(stand)
    solo = plan(stand, work / "out", "-Role", "solo", "-Label", "old")
    host = plan(stand, work / "out", "-Role", "host", "-Label", "old", "-Port", "27999")
    assert snapshot(stand) == before, "a dry run writes nothing into the stand"
    assert not (work / "out").exists() or not any((work / "out").iterdir())
    for p in (solo, host):
        assert p["fsltx"] == "fsgame_perf.ltx" and p["appdata"] == str(stand / "appdata_perf")
        assert p["exe"] == str(stand / "bin_perf" / "AnomalyCoopDX11AVX.exe") and p["bin_copy"] == str(stand / "bin")
        assert "-dbg" not in p["args"] and "-coop_connect" not in p["args"]
        assert "-start server(all/single/alife/new) client(localhost)" in p["args"]
        assert "-coop_perf" in p["args"] and "-coop_perf_lua" not in p["args"]
        assert p["map"] == "rookie_village" and p["window_s"] == "150" and p["samples"] == "15"
    assert "-coop_host" not in solo["args"] and "-coop_nick" not in solo["args"]
    assert "-coop_host 27999" in host["args"] and "-coop_nick perf_host" in host["args"]
    strip = re.compile(r" -coop_nick \S+| -coop_host \d+")
    assert strip.sub("", host["args"]) == solo["args"]
    assert solo["log_copy"].endswith("old_perf_single_solo.log") and host["log_copy"].endswith("old_perf_single_host.log")


@needs_powershell
def test_lua_and_items_timing_keys(work):
    stand = make_stand(work)
    p = plan(stand, work / "out", "-Role", "solo", "-Label", "new", "-Lua", "-Items")
    assert "-coop_perf -coop_perf_lua -coop_perf_items" in p["args"]


@needs_powershell
def test_a_supplied_exe_inside_the_stand_is_used_without_a_bin_copy(work):
    stand = make_stand(work)
    (stand / "bin_old").mkdir()
    exe = stand / "bin_old" / "AnomalyCoopDX11AVX.exe"
    exe.write_bytes(b"MZ")
    p = plan(stand, work / "out", "-Role", "host", "-Label", "old", "-Exe", str(exe))
    assert p["exe"] == str(exe) and p["bin_copy"] == "none"


@needs_powershell
@pytest.mark.parametrize("where", ["outside", "own_bin"])
def test_an_exe_outside_the_stand_or_its_own_bin_is_refused(work, where):
    stand = make_stand(work)
    exe = work / "other" / "AnomalyCoopDX11AVX.exe" if where == "outside" else stand / "bin" / "AnomalyCoopDX11AVX.exe"
    exe.parent.mkdir(exist_ok=True)
    exe.write_bytes(b"MZ")
    done = run("-Stand", str(stand), "-OutDir", str(work / "out"), "-DryRun", "-Role", "solo", "-Label", "x",
               "-Exe", str(exe), ok=False)
    assert done.returncode != 0 and "perf_single: FAIL" in done.stdout + done.stderr


@needs_powershell
@pytest.mark.parametrize("foreign", ["appdata_perf/user.ltx", "fsgame_perf.ltx", "bin_perf/x.dll"])
def test_a_profile_or_bin_copy_not_made_by_the_scenario_is_never_touched(work, foreign):
    stand = make_stand(work)
    path = stand / foreign
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"theirs")
    done = run("-Stand", str(stand), "-OutDir", str(work / "out"), "-DryRun", "-Role", "solo", "-Label", "x", ok=False)
    assert done.returncode != 0 and "not made by perf_single" in done.stdout + done.stderr
    assert path.read_bytes() == b"theirs"


@needs_powershell
def test_its_own_earlier_profile_is_accepted(work):
    stand = make_stand(work)
    for d in ("appdata_perf", "bin_perf"):
        (stand / d).mkdir()
        (stand / d / "raylink_perf_single.owner").write_text("perf_single\n", encoding="ascii")
    (stand / "fsgame_perf.ltx").write_text(FSGAME, encoding="cp1251")
    assert plan(stand, work / "out", "-Role", "solo", "-Label", "x")["fsltx"] == "fsgame_perf.ltx"


@needs_powershell
def test_a_stand_without_its_seed_profile_is_refused(work):
    stand = make_stand(work)
    (stand / "appdata" / "user.ltx").unlink()
    done = run("-Stand", str(stand), "-OutDir", str(work / "out"), "-DryRun", "-Role", "solo", "-Label", "x", ok=False)
    assert done.returncode != 0 and "user.ltx" in done.stdout + done.stderr


# ---- recovery


@needs_powershell
@pytest.mark.parametrize("hashed", [False, True], ids=["previous_record", "record_with_hashes"])
def test_recovery_puts_back_what_a_broken_run_left(work, hashed):
    b = Broken(work, hashed=hashed)
    done = b.recover()
    assert "recovered" in done.stdout
    assert b.options.read_text(encoding="cp1251") == OWN_OPTIONS
    assert not any(p.exists() for p in b.probes) and b.unrelated.exists() and b.other_log.exists()
    assert not b.pending.exists() and not b.backup.exists()


@needs_powershell
def test_recovery_removes_a_read_only_record_and_copy(work):
    """The record and the copy go through Remove-StandFile: a read-only attribute does not leave them behind."""
    b = Broken(work, hashed=True)
    for p in (b.pending, b.backup):
        p.chmod(0o444)
    try:
        done = b.recover(ok=False)
        assert done.returncode == 0 and "recovered" in done.stdout, done.stdout + done.stderr
        assert b.options.read_text(encoding="cp1251") == OWN_OPTIONS
        assert not b.pending.exists() and not b.backup.exists()
    finally:
        for p in (b.pending, b.backup):
            if p.exists():
                p.chmod(0o644)


@needs_powershell
def test_recovery_of_a_previous_record_whose_run_stopped_before_the_items_probe(work):
    b = Broken(work, hashed=False, installed=PROBES[:1])
    b.recover()
    assert b.options.read_text(encoding="cp1251") == OWN_OPTIONS
    assert not any(p.exists() for p in b.probes) and b.unrelated.exists()
    assert not b.pending.exists() and not b.backup.exists()


@needs_powershell
@pytest.mark.parametrize("hashed", [False, True], ids=["previous_record", "record_with_hashes"])
def test_recovery_leaves_a_probe_that_is_not_the_copy_it_put_in(work, hashed):
    b = Broken(work, hashed=hashed)
    theirs = b.probes[1]
    theirs.write_text("-- another scenario's probe\n", encoding="ascii")
    done = b.recover()
    assert theirs.read_text(encoding="ascii") == "-- another scenario's probe\n"
    assert "left" in done.stdout and theirs.name in done.stdout
    assert not b.probes[0].exists() and b.options.read_text(encoding="cp1251") == OWN_OPTIONS
    assert not b.pending.exists()


@needs_powershell
@pytest.mark.parametrize("mode", ["recover_only", "run"])
def test_recovery_waits_while_a_game_runs(work, mode):
    b = Broken(work, hashed=True)
    before = snapshot(b.stand, b.out)
    extra = ("-RecoverOnly",) if mode == "recover_only" else ("-Role", "solo", "-Label", "x")
    done = run("-Stand", str(b.stand), "-OutDir", str(b.out), "-AlsoGuard", THIS_PROCESS, *extra, ok=False)
    assert done.returncode != 0 and "a game is running" in done.stdout + done.stderr
    assert snapshot(b.stand, b.out) == before, "nothing is put back under a running game"


def _outside(b: Broken, work: Path) -> None:
    elsewhere = work / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / BACKUP_NAME).write_text(OWN_OPTIONS, encoding="cp1251")
    b.lines[1] = f"options_backup={elsewhere / BACKUP_NAME}"


def _rename(b: Broken, name: str) -> None:
    (b.out / name).write_bytes(b.backup.read_bytes())
    b.lines[1] = f"options_backup={b.out / name}"


BAD_RECORDS = {
    "backup_outside_the_out_dir": _outside,
    "backup_of_another_name": lambda b, _: _rename(b, "axr_options.ltx"),
    "backup_with_a_short_token": lambda b, _: _rename(b, "perf_single_options_x.ltx"),
    "backup_by_a_relative_path": lambda b, _: b.lines.__setitem__(1, f"options_backup={BACKUP_NAME}"),
    "backup_gone": lambda b, _: b.backup.unlink(),
    "backup_without_options": lambda b, _: b.lines.__setitem__(2, "options_existed=0"),
    "options_without_backup": lambda b, _: b.lines.__setitem__(1, "options_backup="),
    "options_existed_unknown": lambda b, _: b.lines.__setitem__(2, "options_existed=2"),
    "no_options_existed": lambda b, _: b.lines.pop(2),
    "not_a_probe_last": lambda b, _: b.lines.append(f"probe={b.unrelated}"),
    "probe_outside_the_scripts": lambda b, _: b.lines.append(f"probe={b.stand / PROBES[0]}"),
    "probe_twice": lambda b, _: b.lines.append(b.lines[3]),
    "probe_hash_malformed": lambda b, _: b.lines.__setitem__(3, f"probe={b.probes[0]}|zz"),
    "guest_archive_outside": lambda b, _: b.lines.append(r"guest_label=..\outside"),
    "unknown_key": lambda b, _: b.lines.append("extra=1"),
    "stand_twice": lambda b, _: b.lines.append(b.lines[0]),
    "malformed_line": lambda b, _: b.lines.append("garbage"),
}


@needs_powershell
@pytest.mark.parametrize("bad", sorted(BAD_RECORDS))
def test_recovery_refuses_a_bad_record_before_changing_anything(work, bad):
    b = Broken(work, hashed=True)
    BAD_RECORDS[bad](b, work)
    b.write()
    before = snapshot(b.stand, b.out, work / "elsewhere")
    done = b.recover(ok=False)
    assert done.returncode != 0 and "perf_single: FAIL" in done.stdout, done.stdout + done.stderr
    assert snapshot(b.stand, b.out, work / "elsewhere") == before, "a bad record changes nothing"


@needs_powershell
def test_recovery_refuses_a_record_of_another_stand(work):
    b = Broken(work, hashed=True)
    b.lines[0] = f"stand={work / 'elsewhere'}"
    b.write()
    before = snapshot(b.stand, b.out)
    done = b.recover(ok=False)
    assert done.returncode != 0 and "another stand" in done.stdout + done.stderr
    assert snapshot(b.stand, b.out) == before


@needs_powershell
def test_recover_only_puts_back_a_previous_record_or_waits_for_the_game(work):
    """End to end: with no game on the machine the stand is put back; with one (a stand run going on) nothing changes."""
    b = Broken(work, hashed=False)
    before = snapshot(b.stand, b.out)
    busy = game_running()
    done = run("-Stand", str(b.stand), "-OutDir", str(b.out), "-RecoverOnly", ok=False)
    if busy and done.returncode != 0:
        assert "a game is running" in done.stdout and snapshot(b.stand, b.out) == before
        return
    assert done.returncode == 0 and "recovered" in done.stdout, done.stdout + done.stderr
    assert b.options.read_text(encoding="cp1251") == OWN_OPTIONS and not b.pending.exists()


@needs_powershell
def test_recovery_refuses_an_out_dir_through_a_junction(work):
    b = Broken(work, hashed=True)
    real = work / "real_out"
    b.out.rename(real)
    junction(b.out, real)
    before = snapshot(b.stand, real)
    done = b.recover(ok=False)
    assert done.returncode != 0 and "junction" in done.stdout
    assert snapshot(b.stand, real) == before


@needs_powershell
def test_recovery_refuses_a_scripts_folder_through_a_junction(work):
    b = Broken(work, hashed=True)
    mod = work / "mod_scripts"
    b.scripts.rename(mod)
    junction(b.scripts, mod)
    before = snapshot(b.stand, b.out, mod)
    done = b.recover(ok=False)
    assert done.returncode != 0 and "junction" in done.stdout
    assert snapshot(b.stand, b.out, mod) == before and (mod / PROBES[0]).exists()


# ---- the end of a run (Close-PerfRun): the game it started stopped, then the stand put back only once no game runs

# the stand-in for the run's game: a hidden child that the test ends itself; Stop-StandClients and Assert-PerfNoGame are
# replaced in each case, so the real processes of the machine never decide the outcome
CLOSE_GAME = ("$game = Start-Process -FilePath 'powershell' -ArgumentList '-NoProfile', '-Command', 'Start-Sleep 60' "
              "-WindowStyle Hidden -PassThru")
CLOSE_ENDS = {
    "game_stuck": ("function Stop-StandClients { @([int]$args[0][0].Id) }", "did not stop"),
    "stop_throws": ("function Stop-StandClients { throw 'kill refused' }", "kill refused"),
    "other_game": ("function Stop-StandClients { }; function Assert-PerfNoGame { throw 'a game is running: close it first' }",
                   "a game is running"),
}


def close_run(b: Broken, prelude: str, *, game: bool) -> subprocess.CompletedProcess:
    args = " ".join(ps_quote(a) for a in (b.stand, b.out, b.pending, b.options, b.scripts))
    start, stop = (CLOSE_GAME, "Stop-Process -Id $game.Id -Force -ErrorAction SilentlyContinue") if game else ("$game = $null", "")
    return functions(f"{prelude}; {start}; try {{ $f = @(Close-PerfRun $game $true {args} -CloseMs 0); "
                     f"Write-Output ('failures: ' + ($f -join ' | ')) }} finally {{ {stop} }}")


@needs_powershell
@pytest.mark.parametrize("end", sorted(CLOSE_ENDS))
def test_a_run_that_leaves_a_game_running_keeps_the_stand_and_its_record(work, end):
    b = Broken(work, hashed=True)
    before = snapshot(b.stand, b.out)
    prelude, why = CLOSE_ENDS[end]
    done = close_run(b, "function Assert-PerfNoGame { }; " + prelude, game=end != "other_game")
    assert why in done.stdout and "not restored" in done.stdout and "-RecoverOnly" in done.stdout, done.stdout + done.stderr
    assert snapshot(b.stand, b.out) == before, "nothing is put back under a running game; the record stays for -RecoverOnly"


@needs_powershell
def test_a_run_whose_game_stopped_puts_the_stand_back(work):
    b = Broken(work, hashed=True)
    done = close_run(b, "function Assert-PerfNoGame { }; function Stop-StandClients { }", game=True)
    assert done.stdout.strip().endswith("failures:"), done.stdout + done.stderr
    assert b.options.read_text(encoding="cp1251") == OWN_OPTIONS
    assert not any(p.exists() for p in b.probes) and not b.pending.exists() and not b.backup.exists()


# ---- the summary and the check of a run's log


LOG = """\
[coop] coop_mapserver_stats: private 5000 MB, working set 4000 MB, lua 300 MB, alife 9000 objects, 400 online, frame avg 30.0 ms, worst 900 ms, 600 frames
[coop-perf] armed
[coop] coop_mapserver_stats: private 5000 MB, working set 4000 MB, lua 300 MB, alife 9000 objects, 400 online, frame avg 25.0 ms, worst 700 ms, 10 frames
[coop-perf] sample 1
[coop] coop_mapserver_stats: private 5100 MB, working set 4100 MB, lua 310 MB, alife 9000 objects, 400 online, frame avg 20.0 ms, worst 40 ms, 500 frames
[coop] coop_mapserver_stats: frame parts, ms: engine 12.00 (scheduler 1.00), render 5.00 (calc 1.00); fps 50.0; objects updated 1 of 2 (active 1)
[coop-perf] sample 2
[coop] coop_mapserver_stats: private 5100 MB, working set 4100 MB, lua 312 MB, alife 9000 objects, 400 online, frame avg 10.0 ms, worst 48 ms, 1000 frames
[coop-route] timing by ms #1 route actor_on_update@coop_mods_item_state: 812.300 ms, 9000 calls, 90.26 us/call, 5.415 ms/s, 60.0 calls/s
[coop-perf-items] item_state actor_on_update update: 700.000 ms, 1500 calls, 466.67 us/call, 4.667 ms/s, window 150.0 s
"""
EXE = '"e:\\raylinkgames\\stand\\bin_perf\\anomalycoopdx11avx.exe"'
TAIL = "-silent_error_mode -coop_perf -start server(all/single/alife/new) client(localhost) "
HOST_LINE = f"command line {EXE} -fsltx fsgame_perf.ltx -coop_nick perf_host -coop_host 27995 {TAIL}\n"
SOLO_LINE = f"command line {EXE} -fsltx fsgame_perf.ltx {TAIL}\n"


def write_log(work: Path, text: str, name: str = "b61_perf_single_host.log") -> Path:
    log = work / name
    log.write_text(text, encoding="cp1251")
    return log


@needs_powershell
def test_summary_weighs_the_window_samples_only(work):
    done = run("-Summarize", str(write_log(work, LOG)))
    out = done.stdout
    # samples after "[coop-perf] sample 1": 500 frames at 20 ms and 1000 at 10 ms -> 13.33 ms, worst 48 ms
    assert re.search(r"b61_perf_single_host: samples 2, frames 1500, avg 13\.33 ms \(75\.0 fps\), worst 48 ms, "
                     r"sample avg 10\.0\.\.20\.0 ms", out), out
    assert "[coop-route] timing by ms #1 route actor_on_update@coop_mods_item_state" in out
    assert "[coop-perf-items] item_state actor_on_update update" in out
    assert "frame parts" in out


# tools/stand/coop_zz_perf.script marks the window each of its own dumps (coop_status, coop_ini_stats, coop_memory_map) stalls:
# the probe's stall is not the game's, so that window is left out of the worst frame (its frames still count in the average)
DUMP_MARK = "[coop-perf] probe dump in window 2: coop_status took 120.5 ms\n"
DUMP_LOG = (LOG.replace("frame avg 10.0 ms, worst 48 ms, 1000 frames", "frame avg 10.0 ms, worst 160 ms, 1000 frames")
            .replace("[coop-perf] sample 2\n", DUMP_MARK + "[coop-perf] sample 2\n"))


@needs_powershell
def test_summary_leaves_a_window_with_a_probe_dump_out_of_the_worst_frame(work):
    out = run("-Summarize", str(write_log(work, DUMP_LOG))).stdout
    assert re.search(r"samples 2, frames 1500, avg 13\.33 ms \(75\.0 fps\), worst 40 ms, sample avg 10\.0\.\.20\.0 ms", out), out
    assert "probe dumps left out of worst: window 2 worst 160 ms (coop_status 120.5 ms)" in out, out


@needs_powershell
def test_summary_with_a_probe_dump_in_every_window_takes_the_worst_of_all(work):
    log = DUMP_LOG.replace("[coop-perf] sample 1\n", "[coop-perf] probe dump in window 1: coop_memory_map took ? ms\n"
                           "[coop-perf] sample 1\n")
    out = run("-Summarize", str(write_log(work, log))).stdout
    assert re.search(r"samples 2, frames 1500, avg 13\.33 ms \(75\.0 fps\), worst 160 ms, ", out), out
    assert ("probe dumps in every window, worst is over all of them: window 1 worst 40 ms (coop_memory_map ? ms); "
            "window 2 worst 160 ms (coop_status 120.5 ms)") in out, out


@needs_powershell
def test_summary_ignores_a_probe_dump_after_the_requested_window(work):
    log = HOST_LINE + DUMP_LOG
    done = run("-Summarize", str(write_log(work, log)), "-Role", "host", "-WindowS", "10")
    assert re.search(r"samples 1, frames 500, avg 20\.00 ms \(50\.0 fps\), worst 40 ms", done.stdout), done.stdout
    assert "probe dumps" not in done.stdout
    assert done.stdout.rstrip().endswith("perf_single: PASS")


@needs_powershell
def test_summary_of_a_log_with_no_window_says_so(work):
    done = run("-Summarize", str(write_log(work, "[coop-perf] armed\n", "x.log")), ok=False)
    assert done.returncode != 0 and "no window samples" in done.stdout + done.stderr


@needs_powershell
@pytest.mark.parametrize(("line", "args"), [
    (HOST_LINE, ("-Role", "host", "-WindowS", "20")),
    (SOLO_LINE, ("-Role", "solo", "-WindowS", "20")),
], ids=["host", "solo"])
def test_a_check_passes_with_the_requested_window_and_role(work, line, args):
    done = run("-Summarize", str(write_log(work, line + LOG)), *args)
    assert done.stdout.rstrip().endswith("perf_single: PASS"), done.stdout


@needs_powershell
def test_a_check_weighs_only_the_requested_window(work):
    done = run("-Summarize", str(write_log(work, HOST_LINE + LOG)), "-Role", "host", "-WindowS", "10")
    assert re.search(r"samples 1, frames 500, avg 20\.00 ms", done.stdout), done.stdout


@needs_powershell
@pytest.mark.parametrize(("line", "args", "why"), [
    (HOST_LINE, ("-Role", "solo", "-WindowS", "20"), "role"),
    (SOLO_LINE, ("-Role", "host", "-WindowS", "20"), "role"),
    (HOST_LINE, ("-Role", "host", "-WindowS", "20", "-Port", "27999"), "role"),
    (HOST_LINE.replace("fsgame_perf.ltx", "fsgame.ltx"), ("-Role", "host", "-WindowS", "20"), "profile"),
    (HOST_LINE, ("-Role", "host", "-WindowS", "30"), "2 of 3 samples"),
    (HOST_LINE, ("-Role", "host", "-WindowS", "20", "-Lua"), "-coop_perf_lua"),
    (HOST_LINE.replace("-coop_perf ", "-coop_perf -coop_perf_lua "), ("-Role", "host", "-WindowS", "20"), "-coop_perf_lua"),
    ("", ("-Role", "host", "-WindowS", "20"), "command line"),
], ids=["host_as_solo", "solo_as_host", "other_port", "other_profile", "short_window", "lua_missing", "lua_extra",
        "no_command_line"])
def test_a_check_fails_without_the_requested_window_or_role(work, line, args, why):
    done = run("-Summarize", str(write_log(work, line + LOG)), *args, ok=False)
    last = done.stdout.rstrip().splitlines()[-1]
    assert done.returncode != 0 and last.startswith("perf_single: FAIL") and why in last, done.stdout


@needs_powershell
@pytest.mark.parametrize(("probe_line", "reason"), [
    ("", "no [coop-perf-items] line"),
    ("[coop-perf-items] ! no profile_timer in this exe: no item_state timing\n", "no profile_timer in this exe"),
], ids=["silent", "said_why"])
def test_missing_item_timing_is_reported_and_does_not_fail_the_run(work, probe_line, reason):
    log = LOG.replace("[coop-perf-items] item_state actor_on_update update", "[other] x")
    line = HOST_LINE.replace("-coop_perf ", "-coop_perf -coop_perf_items ")
    done = run("-Summarize", str(write_log(work, line + probe_line + log)), "-Role", "host", "-WindowS", "20", "-Items")
    assert "item_state timing: missing" in done.stdout and reason in done.stdout, done.stdout
    assert done.stdout.rstrip().endswith("perf_single: PASS")


@needs_powershell
@pytest.mark.parametrize(("role", "options"), [
    ("host", ["-Guest"]), ("solo", ["-Move"]), ("host", ["-Items"]), ("host", ["-Guest", "-Move", "-Items"]),
])
def test_guest_move_items_plan_writes_nothing(work, role, options):
    stand = make_stand(work)
    before = snapshot(work)
    p = plan(stand, work / "out", "-Role", role, "-Port", "28001", "-Faction", "ecolog", "-Label", "bar", *options)
    assert snapshot(work) == before and not (work / "out").exists()
    for option, key in [("-Move", "-coop_perf_move"), ("-Items", "-coop_perf_items"), ("-Guest", "-coop_perf_wait_peer")]:
        assert (key in p["args"].split()) == (option in options)
    if "-Guest" in options:
        assert p["guest_appdata"] == str(stand / "appdata_perf_guest")
        assert "-fsltx fsgame_perf_guest.ltx -coop_nick perf_guest -coop_autochoose ecolog -coop_connect 127.0.0.1:28001" in p["guest_args"]
        assert p["guest_log_copy"] == str(work / "out" / "bar_perf_single_guest.log")
        assert "-coop_perf" in p["guest_args"].split() and "-coop_perf_move" not in p["guest_args"]
    else:
        assert "guest_args" not in p


@needs_powershell
def test_guest_requires_host(work):
    stand = make_stand(work)
    done = run("-Stand", str(stand), "-Role", "solo", "-Guest", "-DryRun", ok=False)
    assert done.returncode and "-Guest requires -Role host" in done.stdout


GUEST_KEYS = HOST_LINE.replace("-coop_perf ", "-coop_perf -coop_perf_wait_peer -coop_perf_move ")
LIVE = "[coop] phase loading-world -> live\n"
MOVE = "[coop-perf] move a=<0.0,0.0,0.0> b=<150.0,0.0,0.0>\n"
THROUGH = "[coop-perf] guest live through sample 2\n"
BOOK = ("[coop]   sync frame costs (this session): 1000 frames, 0.120 ms avg, peak 3.123 ms\n"
        "[coop]     entities  1000 runs, 0.010 ms avg per run, 0.010 ms per frame, peak 1.400 ms\n"
        "[coop]     snapshots  120 runs, 0.050 ms avg per run, 0.005 ms per frame, peak 0.900 ms\n")


@needs_powershell
def test_guest_summary_uses_last_book_and_companion_frames(work):
    path = write_log(work, GUEST_KEYS + LOG + MOVE + THROUGH + BOOK.replace("120 runs", "99 runs") + BOOK)
    write_log(work, LIVE + LOG.replace("worst 48 ms", "worst 89 ms"), "b61_perf_single_guest.log")
    out = run("-Summarize", str(path), "-Role", "host", "-WindowS", "20", "-Guest", "-Move").stdout
    assert "120 runs, 0.050 ms avg per run" in out and "peak 0.900 ms" in out and "99 runs" not in out
    assert "entities peak 1.400 ms" in out
    assert re.search(r"guest.*avg 13\.33 ms.*worst 89 ms", out)
    assert out.rstrip().endswith("perf_single: PASS")


@needs_powershell
@pytest.mark.parametrize(("guest_lines", "host_evidence", "why"), [
    ("", MOVE + THROUGH, "guest"), (LIVE, MOVE, "guest"), (LIVE, THROUGH, "move"),
    (LIVE, MOVE + THROUGH.replace("sample 2", "sample 1"), "guest"),
])
def test_guest_or_move_missing_evidence_fails(work, guest_lines, host_evidence, why):
    path = write_log(work, GUEST_KEYS + LOG + host_evidence)
    if guest_lines:
        write_log(work, guest_lines, "b61_perf_single_guest.log")
    done = run("-Summarize", str(path), "-Role", "host", "-WindowS", "20", "-Guest", "-Move", ok=False)
    assert done.returncode and why in done.stdout.rstrip().splitlines()[-1]


@needs_powershell
@pytest.mark.parametrize(("at_sample", "passed"), [(1, False), (2, True)])
def test_guest_loss_invalidates_only_the_measured_window(work, at_sample, passed):
    loss = f"[coop-perf] guest lost after sample {at_sample}\n"
    evidence = loss + THROUGH if at_sample == 1 else THROUGH + loss
    path = write_log(work, GUEST_KEYS + LOG + MOVE + evidence)
    write_log(work, LIVE, "b61_perf_single_guest.log")
    done = run("-Summarize", str(path), "-Role", "host", "-WindowS", "20", "-Guest", "-Move", ok=False)
    assert (done.returncode == 0) == passed, done.stdout


@needs_powershell
def test_unowned_guest_profile_blocks_recovery_before_any_changes(work):
    b = Broken(work, hashed=True)
    b.lines.append("guest_label=bar")
    b.write()
    (b.stand / "appdata_perf_guest").mkdir()
    before = snapshot(b.stand, b.out)
    done = b.recover(ok=False)
    assert done.returncode and "not made by perf_single" in done.stdout
    assert snapshot(b.stand, b.out) == before


@needs_powershell
@pytest.mark.parametrize("guest_created", [True, False])
def test_guest_recovery_archives_logs_and_removes_only_owned_profiles(work, guest_created):
    b = Broken(work, hashed=True)
    b.lines.append("guest_label=bar")
    b.write()
    for suffix, role in [("", "host"), ("_guest", "guest")]:
        if role == "guest" and not guest_created:
            continue
        data = b.stand / ("appdata_perf" + suffix)
        (data / "logs").mkdir(parents=True)
        (data / "raylink_perf_single.owner").write_text("perf_single\n")
        (data / "logs" / ("xray_" + os.environ["USERNAME"] + ".log")).write_text(role)
        (b.stand / ("fsgame_perf" + suffix + ".ltx")).write_text(FSGAME)
    b.recover()
    assert not any(b.stand.glob("appdata_perf*")) and not any(b.stand.glob("fsgame_perf*"))
    assert (b.out / "bar_perf_single_host.log").read_text() == "host"
    if guest_created:
        assert (b.out / "bar_perf_single_guest.log").read_text() == "guest"
    assert not b.pending.exists() and b.unrelated.exists()


def test_probe_guest_warmup_movement_and_spawn_bursts():
    runner = ROOT / "temp" / "lua" / "runlua.exe"
    if not runner.is_file():
        pytest.skip("the engine Lua test runner is unavailable")
    fixture = Path(__file__).parent / "fixtures" / "perf_single" / "window.lua"
    done = subprocess.run([str(runner), str(fixture)], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stdout + done.stderr


def test_probe_times_item_state_handlers_by_name_without_touching_the_dispatch_it_runs_in():
    text = PROBE.read_text(encoding="utf-8")
    assert text.splitlines()[0].startswith("--")
    assert 'handlers_from(callback, "coop_mods_item_state")' in text
    assert '"actor_on_update", "game_object_on_net_spawn"' in text
    # the swap happens on actor_on_first_update: never while axr_main walks the actor_on_update table
    assert re.search(r'RegisterScriptCallback\("actor_on_first_update"', text)
    assert "pcall(" in text and "error(" in text, "a failing handler raises its own error again"
    assert "profile_timer" in text and "[coop-perf-items]" in text
    assert "loadstring" not in text and "setfenv" not in text
