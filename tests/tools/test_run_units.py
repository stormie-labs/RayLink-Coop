import json
import os
import shutil
import subprocess
import time

import pytest

from native_slice import ROOT

POWERSHELL = shutil.which("powershell")
pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell required")
RUNNER = ROOT / "tools" / "run_units.ps1"

FAKE_CODEX = r"""
using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;

public static class FakeCodex {
    public static int Main(string[] args) {
        Console.InputEncoding = new UTF8Encoding(false);
        string report = args[Array.IndexOf(args, "-o") + 1];
        string id = Path.GetFileNameWithoutExtension(report);
        string trace = Environment.GetEnvironmentVariable("COOP_FAKE_CODEX_TRACE");
        string mode = Environment.GetEnvironmentVariable("COOP_FAKE_CODEX_MODE");
        string prompt = Console.In.ReadToEnd();
        File.WriteAllText(Path.Combine(trace, id + ".start"), Stopwatch.GetTimestamp().ToString());
        if (mode == "parallel" && id != "third") {
            string other = id == "first" ? "second" : "first";
            var clock = Stopwatch.StartNew();
            while (!File.Exists(Path.Combine(trace, other + ".start")) && clock.ElapsedMilliseconds < 6000)
                Thread.Sleep(20);
            Thread.Sleep(1000);
        }
        File.WriteAllText(report, prompt);
        if (mode == "timeout") Thread.Sleep(60000);
        File.WriteAllText(Path.Combine(trace, id + ".end"), Stopwatch.GetTimestamp().ToString());
        Console.WriteLine(String.Join("|", args));
        if (mode != "fail") return 0;
        Console.Error.WriteLine("fake Codex failure");
        return 7;
    }
}
"""


@pytest.fixture(scope="module")
def fake_codex(module_work):
    source = module_work / "fake.cs"
    executable = module_work / "fake Codex.exe"
    source.write_text(FAKE_CODEX, encoding="utf-8")
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-Command",
         "$ErrorActionPreference = 'Stop'; Add-Type -Path fake.cs -OutputAssembly 'fake Codex.exe' "
         "-OutputType ConsoleApplication"],
        cwd=module_work, capture_output=True, text=True, timeout=30,
        env=dict(os.environ, TEMP=str(module_work), TMP=str(module_work)),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return executable


def write_plan(work, hostplay=(), server=(), scheduled=()):
    plan = work / "plan data"
    plan.mkdir()
    (plan / "head_units.md").write_text("Unit {ID}\n{FILES}", encoding="utf-8")
    for name, units in (("f4_units.json", hostplay), ("f5_units.json", server)):
        (plan / name).write_text(json.dumps({"units": units}), encoding="utf-8")
    (plan / "schedule.json").write_text(json.dumps([{"wave": "W0", "units": scheduled}]), encoding="utf-8")
    return plan


def invoke(work, plan, executable, ids, *, mode="normal", options=()):
    output = work / "run output % local"
    trace = work / "trace"
    trace.mkdir(exist_ok=True)
    env = dict(os.environ, COOP_FAKE_CODEX_TRACE=str(trace), COOP_FAKE_CODEX_MODE=mode)
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(RUNNER),
         "-Ids", ids, "-PlanDir", str(plan), "-OutputDir", str(output), "-CodexExe", str(executable), *options],
        cwd=work, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=30,
    )
    return result, output, trace


@pytest.mark.parametrize("mode", ["Co-op", "Server"])
def test_run_resumes_completed_report_and_retries_empty_report(work, fake_codex, mode):
    unit = {"id": "new", "files": ["mode.script"], "brief": f"{mode} brief"}
    plan = write_plan(work, hostplay=[unit] if mode == "Co-op" else [],
                      server=[unit] if mode == "Server" else [])
    (plan / "prompts").mkdir()
    (plan / "prompts" / "extra_new.md").write_text("Уточнение", encoding="utf-8")
    reports = work / "run output % local" / "out"
    reports.mkdir(parents=True)
    (reports / "old.md").write_text("Completed", encoding="utf-8")
    (reports / "new.md").touch()

    result, output, trace = invoke(
        work, plan, fake_codex, "old,new,new", options=("-Parallel", "1", "-Model", "test-model", "-Effort", "low",
                                                       "-WorkspaceDir", str(work), "-AddDir", str(plan)),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "old : already has a report, skipped" in result.stdout
    assert "units to run: 1" in result.stdout
    assert (reports / "old.md").read_text(encoding="utf-8") == "Completed"
    assert not (trace / "old.start").exists()
    expected_prompt = f"Unit new\n- mode.script\n{mode} brief\n\nУточнение\n"
    assert (reports / "new.md").read_text(encoding="utf-8") == expected_prompt
    assert (output / "prompts" / "new.md").read_text(encoding="utf-8") == expected_prompt
    log = (output / "logs" / "new.log").read_text(encoding="utf-8")
    assert "|-m|test-model|" in log
    assert "|model_reasoning_effort=low|" in log
    assert f"|-C|{work}|" in log
    assert f"|--add-dir|{plan}|" in log


def test_run_diagnoses_missing_plan_input(work, fake_codex):
    plan = write_plan(work)
    (plan / "f5_units.json").unlink()
    result, output, trace = invoke(work, plan, fake_codex, "server")
    assert result.returncode != 0
    assert "Missing plan input" in result.stderr
    assert "f5_units.json" in result.stderr
    assert not output.exists()
    assert not list(trace.iterdir())


def test_run_keeps_two_slots_busy_and_waits_to_start_third_unit(work, fake_codex):
    plan = write_plan(work, scheduled=[{"id": unit, "title": unit, "brief_ref": "Plan brief", "files": []}
                                       for unit in ("first", "second", "third")])
    result, output, trace = invoke(work, plan, fake_codex, "first,second,third",
                                   mode="parallel", options=("-Parallel", "2"))
    assert result.returncode == 0, result.stdout + result.stderr

    def stamp(name):
        return int((trace / name).read_text(encoding="utf-8"))

    first_exit = min(stamp("first.end"), stamp("second.end"))
    assert max(stamp("first.start"), stamp("second.start")) < first_exit <= stamp("third.start")
    assert (output / "out" / "third.md").read_text(encoding="utf-8").endswith("\nPlan brief\n")


@pytest.mark.parametrize(("mode", "diagnostic"), [("fail", "exit 7"), ("timeout", "stopped after")])
def test_run_does_not_resume_a_partial_report_after_failure(work, fake_codex, mode, diagnostic):
    plan = write_plan(work)
    (plan / "prompts").mkdir()
    (plan / "prompts" / "full_retry.md").write_text("Full prompt", encoding="utf-8")
    start = time.monotonic()
    result, output, _ = invoke(work, plan, fake_codex, "retry", mode=mode, options=("-TimeoutMin", "0.04"))
    assert result.returncode != 0
    assert diagnostic in result.stdout
    assert time.monotonic() - start < 15
    assert not (output / "out" / "retry.md").exists()

    result, _, _ = invoke(work, plan, fake_codex, "retry")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (output / "out" / "retry.md").read_text(encoding="utf-8") == "Full prompt"
