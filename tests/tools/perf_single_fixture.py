"""Temporary profiles, recovery records and PowerShell calls shared by the stand benchmark tests."""
import hashlib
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
