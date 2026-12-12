"""One paired capture with a fake launcher and the actual analyzer."""
import csv
import subprocess

import pytest

from dx12_trace_fixture import sample
from perf_single_fixture import Broken, POWERSHELL, SCRIPT, game_running, junction, make_stand, plan, ps_quote, run, snapshot

pytestmark = [pytest.mark.powershell, pytest.mark.skipif(not POWERSHELL, reason="Windows PowerShell required")]


@pytest.fixture
def idle_machine():
    if game_running():
        pytest.skip("the stand runner refuses launch and recovery while a game runs")


def prepare(work):
    stand = make_stand(work)
    exe = stand / "private bin" / "AnomalyCoopDX12AVX.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"fixture, never executable")
    with (stand / "fsgame.ltx").open("a") as stream:
        stream.write("$logs$ = true | false | $app_data_root$ | logs\\\n"
                     "$game_saves$ = true | false | $app_data_root$ | savedgames\\ | *.scop | Saves\n")
    kit = stand / "gamedata/configs/items/settings/new_game_loadouts.ltx"
    kit.parent.mkdir(parents=True)
    kit.write_text("[stalker_loadout]\nkit = false,1\n[stalker_money]\nmoney = 1\n")
    return stand, exe, work / "run output"


@pytest.mark.parametrize("role", ["solo", "host"])
def test_frame_plan_is_explicit_and_read_only(work, role):
    stand, exe, out = prepare(work)
    before = snapshot(work)
    p = plan(stand, out, "-FramePair", "-Role", role, "-Exe", str(exe))
    assert p["exe"] == str(exe) and p["bin_copy"] == "none"
    assert " -coop_perf -coop_perf_frames " in p["args"]
    assert (" -coop_host " in p["args"]) == (role == "host")
    assert "samples" not in p and "window_s" not in p
    assert "--rank --lua-log" in p["analysis"] and "--require-pair" in p["analysis"]
    assert not out.exists() and before == snapshot(work)


@pytest.mark.parametrize("role", ["solo", "host"])
def test_frame_plan_selects_one_registration_script(work, role):
    stand, exe, out = prepare(work)
    p = plan(stand, out, "-FramePair", "-Role", role, "-Exe", str(exe), "-LuaRegistrationScript", "drx_da_main")
    assert " -coop_perf_frames -coop_perf_registrations=drx_da_main " in p["args"]


@pytest.mark.parametrize("bad", ["exe", "stand", "outdir", "bin", "outside", "dx11", "occupied", "pending",
                                  "junction", "output_link", "inside", "redirect", "cmdline", "guest", "lua", "items",
                                  "move", "window", "summarize", "recover"])
def test_refuse_unsafe_or_mixed_plan(work, bad):
    stand, exe, out = prepare(work)
    extra = {"guest": ["-Guest"], "lua": ["-Lua"], "items": ["-Items"], "move": ["-Move"],
             "window": ["-WindowS", "60"], "summarize": ["-Summarize", "x"], "recover": ["-RecoverOnly"]}
    if bad == "bin":
        exe = stand / "bin/sub" / exe.name
        exe.parent.mkdir()
        exe.touch()
    elif bad in ("outside", "dx11"):
        exe = work / exe.name if bad == "outside" else exe.with_name("AnomalyCoopDX11AVX.exe")
        exe.touch()
    elif bad == "occupied":
        out.mkdir()
        (out / "frames_perf_host").touch()
    elif bad in ("junction", "output_link"):
        if bad == "junction":
            junction(stand / "alias", exe.parent)
            exe = stand / "alias" / exe.name
        else:
            junction(out, stand)
    elif bad == "inside":
        out = stand / "bin"
    elif bad == "cmdline":
        (stand / "commandline.txt").write_text("-fsltx other.ltx")
    elif bad == "redirect":
        fs = stand / "fsgame.ltx"
        fs.write_text(fs.read_text().replace("logs\\", "..\\logs\\"))
    elif bad == "pending":
        out.mkdir()
        (out / "perf_single.pending").touch()
    before = snapshot(work)
    args = [item for name, value in [("Stand", stand), ("OutDir", out), ("Exe", exe)]
            if name.lower() != bad for item in ("-" + name, str(value))]
    done = run("-FramePair", "-Role", "host", "-DryRun", *args, *extra.get(bad, []), ok=False)
    assert done.returncode and "perf_single: FAIL" in done.stdout, done
    expected = {
        "bin": "unsafe executable folder", "outside": "supply a DX12 executable", "dx11": "supply a DX12 executable",
        "occupied": "choose a fresh label", "pending": "recover the interrupted run", "junction": "junction or symlink",
        "output_link": "junction or symlink", "inside": "frame output must be outside",
        "redirect": "unsafe profile alias: logs", "cmdline": "additional engine arguments",
    }
    if bad in extra:
        assert "without sample or summary options" in done.stdout
    elif bad in ("exe", "stand", "outdir"):
        assert "requires explicit -Stand, -Exe and -OutDir" in done.stdout
    else:
        assert expected[bad] in done.stdout, done
    assert before == snapshot(work)


# An alias takes precedence over the shared launcher. An exited shell provides a
# real process ID. The normal log poll reads the completed fixture.
LAUNCH = r"""
function Test-Capture($Stand, $Exe, $Arguments) {
    Add-Content -LiteralPath $calls -Value started
    $p = Start-Process powershell -WindowStyle Hidden -PassThru -ArgumentList '-NoProfile -Command exit'
    $p.WaitForExit()
    $dir = Join-Path $Stand 'appdata_perf\logs'
    $null = New-Item -ItemType Directory -Path $dir
    $id = if ($bad -eq 'pid') { 0 } else { $p.Id }
    $csv = Join-Path $dir "frame_probe_$($id)_123.csv"
    if ($Arguments -match '-coop_perf_series') {
        $csv = Join-Path $dir "frame_probe_$($id)_series_1.csv"
        Copy-Item -LiteralPath $fixture -Destination $csv
        $lines = @("command line ""$Exe"" $Arguments", '[coop-perf] series armed',
                   '* [frame-series] requested 120 seconds', "* [frame-probe] saved $csv",
                   '* [frame-series] complete')
        [IO.File]::WriteAllLines((Join-Path $dir "xray_$env:USERNAME.log"), $lines)
        return $p
    }
    if ($bad -ne 'missing') { Copy-Item -LiteralPath $fixture -Destination $csv }
    if ($bad -eq 'two') { Copy-Item -LiteralPath $fixture -Destination (Join-Path $dir 'frame_probe_1_2.csv') }
    if ($bad -eq 'path') { $csv = Join-Path $Stand ([IO.Path]::GetFileName($csv)) }
    if ($bad -eq 'keys') { $Arguments = $Arguments.Replace('-coop_perf_frames', '') }
    $csv = $csv.Replace($Stand, $Stand.Replace('\', '/')).ToLowerInvariant()
    $first = if ($bad -eq 'shift') { 2 } else { 1 }
    $last = if ($bad -eq 'window') { 3599 } elseif ($bad -eq 'tiny') { 40 } else { $first + 3599 }
    $lines = [Collections.Generic.List[string]]::new()
    $profiler = if ($Arguments -match ' -coop_perf_registrations=([a-z0-9_]+) ' -and $bad -ne 'reg_mismatch') {
        $count = if ($bad -eq 'reg_empty') { 0 } else { 1 }
        " profiler=registrations_v2:$($Matches[1]):256:0:$count"
    } else { '' }
    $lines.AddRange([string[]]@("command line ""$Exe"" $Arguments", "* [frame-probe] requested 3600 frames",
        '[coop-perf] paired capture armed; verify the frame-probe saved line in this process',
        "* [frame-probe] saved $csv", "[coop-lua-frame] begin first=$first last=$last$profiler"))
    foreach ($n in $first..$last) { $lines.Add("[coop-lua-frame] frame frame=$n calls=0 self_us=0 omitted=0 dropped=0 crossed=0") }
    if ($bad -eq 'invalid') { $lines.Add('[coop-perf] ! paired capture invalid') }
    if ($bad -eq 'parser') { $lines.Add('[coop-lua-frame] malformed') }
    if ($bad -ne 'short') { $lines.Add('[coop-lua-frame] end') }
    [IO.File]::WriteAllLines((Join-Path $dir "xray_$env:USERNAME.log"), $lines)
    return $p
}
Set-Alias Start-StandServer Test-Capture
function Get-NetUDPEndpoint($LocalPort, $OwningProcess) { if ($OwningProcess) { return $true } }
"""


@pytest.mark.parametrize(("role", "bad"), [("HOST", ""), ("solo", ""), ("host", "registrations"), *[("solo", case) for case in
                          ("short", "missing", "two", "pid", "path", "keys", "invalid", "parser",
                           "truncated", "window", "shift", "tiny", "duplicate", "reg_mismatch", "reg_empty")]])
def test_single_launch_archive_restore_and_real_analyzer(work, idle_machine, role, bad):
    stand, exe, out = prepare(work)
    fixture = work / "fixture.csv"
    with fixture.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=sample(1))
        writer.writeheader()
        count = {"truncated": 3599, "tiny": 40}.get(bad, 3600)
        for i in range(1, count + 1):
            row = sample(i)
            row["end"] = row["start"] + 8000 + i % 100
            if bad == "duplicate" and i == count:
                row["frame"] -= 1
            writer.writerow(row)
    original = snapshot(stand / "gamedata", stand / "appdata")
    calls = work / "calls"
    detail = " -LuaRegistrationScript drx_da_main" if bad in ("registrations", "reg_mismatch", "reg_empty") else ""
    command = (f"$calls={ps_quote(calls)}; $fixture={ps_quote(fixture)}; $bad={ps_quote(bad)};\n" + LAUNCH +
               f"& {ps_quote(SCRIPT)} -FramePair -Stand {ps_quote(stand)} -Exe {ps_quote(exe)} "
               f"-Role {role} -OutDir {ps_quote(out)}{detail}; exit $LASTEXITCODE")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
                          capture_output=True, text=True, timeout=60, check=False)
    assert calls.exists() and calls.read_text().splitlines() == ["started"], done
    assert original == snapshot(stand / "gamedata", stand / "appdata")
    assert not (out / "perf_single.pending").exists(), done
    archive = out / f"frames_perf_{role.lower()}"
    assert (archive / "game.log").is_file(), done
    if bad and bad != "registrations":
        assert done.returncode and "perf_single: FAIL" in done.stdout and "perf_single: PASS" not in done.stdout
        expected = {
            "short": "paired frame report did not finish", "path": "saved path does not match",
            "keys": "unexpected command line", "invalid": "paired capture invalid",
            "parser": "Malformed Lua record", "duplicate": "Need at least 40 distinct frames",
            "reg_mismatch": "paired log did not profile the selected Lua registration script",
            "reg_empty": "no calls from the selected Lua registration script in the capture window",
        }
        if bad in ("missing", "two", "pid"):
            reason = "expected one nonempty frame CSV"
        elif bad in ("truncated", "window", "shift", "tiny"):
            reason = "Require the same 3600 frame IDs"
        else:
            reason = expected[bad]
        assert reason in done.stdout + done.stderr, done
        assert not (archive / "selected.csv").exists()
    else:
        assert done.returncode == 0 and "perf_single: PASS" in done.stdout, done
        assert next(archive.glob("frame_probe_*.csv")).read_bytes() == fixture.read_bytes()
        assert "tail_frames" in (archive / "rank.txt").read_text()
        assert "lua_status" in (archive / "selected.csv").read_text()
        if detail:
            assert "registrations_v2:drx_da_main:256:0:1" in (archive / "selected.csv").read_text()


@pytest.mark.parametrize("bad", ["", "escape", "collision", "link", "ambiguous", "early", "resume"])
def test_interrupted_pair_recovery_is_bounded_and_retryable(work, idle_machine, bad, monkeypatch):
    b = Broken(work, hashed=True, installed=("coop_zz_perf.script",), listed=("coop_zz_perf.script",))
    data = b.stand / "appdata_perf"
    logs = data / "logs"
    logs.mkdir(parents=True)
    (data / "raylink_perf_single.owner").touch()
    monkeypatch.setenv("USERNAME", "another_user")
    if bad != "early":
        (logs / "xray_tester.log").write_bytes(b"partial")
    if bad == "ambiguous":
        (logs / "xray_second.log").write_bytes(b"other")
    csv_path = logs / "frame_probe_1_2.csv"
    if bad != "early":
        csv_path.write_bytes(b"trace")
    archive = b.out / "frames_perf_solo"
    if bad == "link":
        junction(archive, b.scripts)
    elif bad not in ("", "early"):
        archive.mkdir()
        (archive / "game.log").write_bytes(b"unrelated" if bad == "collision" else b"partial")
    b.lines.append("frame_run=" + ("../frames_x_solo" if bad == "escape" else archive.name))
    b.write()
    before = snapshot(work)
    refused = bad not in ("", "early", "resume")
    done = run("-Stand", str(b.stand), "-OutDir", str(b.out), "-RecoverOnly", ok=not refused)
    if refused:
        assert done.returncode and snapshot(work) == before
        expected = {"escape": "bad frame_run", "collision": "archive collision",
                    "link": "junction or symlink", "ambiguous": "ambiguous engine logs"}
        assert expected[bad] in done.stdout, done
    else:
        assert not b.pending.exists() and not b.probes[0].exists()
        if bad != "early":
            assert (archive / "game.log").read_bytes() == b"partial"
            assert (archive / csv_path.name).read_bytes() == b"trace"
        assert b.options.read_text().startswith("[other]")


@pytest.mark.parametrize("state", ["empty", "foreign", "profile_file", "junction"])
def test_interrupted_before_profile_marker_never_claims_the_directory(work, idle_machine, state):
    b = Broken(work, hashed=True, installed=("coop_zz_perf.script",), listed=("coop_zz_perf.script",))
    b.lines.append("frame_run=frames_perf_solo")
    b.write()
    data = b.stand / "appdata_perf"
    if state == "junction":
        target = work / "outside"
        target.mkdir()
        junction(data, target)
    else:
        data.mkdir()
    if state == "foreign":
        (data / "unrelated").touch()
    if state == "profile_file":
        (b.stand / "fsgame_perf.ltx").touch()
    before = snapshot(work)
    done = run("-Stand", str(b.stand), "-OutDir", str(b.out), "-RecoverOnly", ok=state == "empty")
    assert data.is_dir() and not (data / "raylink_perf_single.owner").exists()
    if state == "empty":
        assert not list(data.iterdir()) and not b.pending.exists()
        assert b.options.read_text().startswith("[other]") and not b.probes[0].exists()
    else:
        why = "junction or symlink" if state == "junction" else "no raylink_perf_single.owner"
        assert done.returncode and why in done.stdout and snapshot(work) == before, done

@pytest.mark.parametrize("role", ["solo", "host"])
def test_series_plan(work, role):
    stand, exe, out = prepare(work)
    p = plan(stand, out, "-FrameSeries", "-Role", role, "-Exe", str(exe))
    assert " -coop_perf_series " in p["args"]
    assert "-coop_perf_frames" not in p["args"]
    assert "dx12_series.py" in p["analysis"]


@pytest.mark.parametrize("role,seconds,start", [("host", 120, 1), ("solo", 119, 1), ("solo", 120, 2)])
def test_series_archive(work, idle_machine, role, seconds, start):
    import json
    stand, exe, out = prepare(work)
    fixture = work / "series.csv"
    fixture.write_text(f"qpc_hz,1,2\nframe,start_qpc\n1,{start}\n2,{seconds + start}\n")
    command = (f"$calls={ps_quote(work / 'calls')}; $fixture={ps_quote(fixture)}; $bad='';\n" + LAUNCH +
               f"& {ps_quote(SCRIPT)} -FrameSeries -Stand {ps_quote(stand)} -Exe {ps_quote(exe)} "
               f"-Role {role} -OutDir {ps_quote(out)}; exit $LASTEXITCODE")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
                          capture_output=True, text=True, timeout=60, check=False)
    archive = out / f"frames_perf_{role}"
    assert (archive / "game.log").exists(), done
    report = archive / "series.json"
    if seconds < 120 or start != 1:
        assert done.returncode and not report.exists(), done
        assert "incomplete" in done.stdout + done.stderr, done
    else:
        assert done.returncode == 0, done.stdout
        assert json.loads(report.read_text(encoding="utf-8-sig"))["elapsed_s"] == seconds
