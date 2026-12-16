"""Execute the engine's own binder router and the frame probe's lifecycle with the binder update counts.

binder_action (xrGame/coop/coop_router.cpp) counts every binder update the router decides while the frame probe (r4_frame_probe)
has a row open: per frame and script_binding the attempts and the decisions Run and HostOnly, written after the probe has saved
its capture to $logs$\\binder_counts_<pid>_<capture_start_qpc>.csv. The router's decision and its own state must not change.
The router functions, the binder method enum, the probe's Capture (FrameTrace.h), its BeginFrame / EndFrame
(frame_trace_output.h) and frame_measurements::Begin / End are cut out of the engine and compiled with
fixtures/binder_trace.cpp over the real headers xrGame/coop/coop_binder_trace.h, xrEngine/frame_binder_trace.h and
xrCoop/coop_binder_trace_rules.h. Both modes: the co-op host and a map server decide without a rule (Run at once), a player's
machine in either mode reads the [binder_host] rules.

  COOP_ENGINE_SRC=<dir>  cut the functions out of this copy of engine/src instead (mutation checks)
"""
import fnmatch
import os
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, definition

ENGINE = Path(os.environ.get("COOP_ENGINE_SRC") or ROOT / "engine/src")
COOP = ENGINE / "xrGame/coop"
ACTION = "routes::BinderAction binder_action(const char* binding, BinderMethod method)\n{"
# the router's source: the file of xrGame/coop that defines binder_action (install has a namesake in other modules)
ROUTER = next(p for p in sorted(COOP.rglob("*.cpp")) if ACTION in p.read_text(encoding="utf-8-sig"))

SCENARIOS = [
    "host-known", "host-empty", "client-run", "client-host-only", "map-server", "other-method", "off",
    "lifecycle-sparse", "lifecycle-repeat", "lifecycle-series", "lifecycle-open-fails", "lifecycle-overflow",
]


def _template(path: Path, head: str) -> str:
    """A template definition from its `head` (the template line) through its closing brace."""
    source = path.read_text(encoding="utf-8-sig")
    start = source.index(head)
    return definition(source[start:], head)


@pytest.fixture(scope="module")
def trace_runner(module_work):
    inc = {
        "capture.inc": _template(ENGINE / "Layers/xrRenderDX12/FrameTrace.h", "template<unsigned Count") + ";",
        "probe_frame.inc": "\n".join(definition(ENGINE / "xrEngine/frame_trace_output.h", s)
                                     for s in ("inline void BeginFrame()", "inline void EndFrame(DWORD frame)")),
        "measurements.inc": "template<class Ready>\n"
                            + definition(ENGINE / "xrEngine/frame_measurements.h", "inline void Begin(Ready ready)") + "\n"
                            + definition(ENGINE / "xrEngine/frame_measurements.h", "inline void End(DWORD frame)"),
        "binder_method.inc": definition(COOP, "enum class BinderMethod : u8") + ";",
        "router.inc": definition(COOP, "routes::BinderAction binder_decision(") + "\n" + definition(COOP, ACTION),
    }
    for name, text in inc.items():
        (module_work / name).write_text(text, encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/binder_trace.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8 /W3", [fixture], module_work / "binder_trace.exe",
                 includes=[module_work, ENGINE])


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_binder_counts_follow_the_router_and_the_probe(trace_runner, module_work, scenario):
    cwd = module_work / scenario
    cwd.mkdir()
    run = subprocess.run([str(trace_runner), scenario], cwd=cwd, capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, f"exit {run.returncode:#x}\n" + run.stdout + run.stderr
    written = sorted(p.name for p in cwd.iterdir())
    # the probe's tools read exactly one frame_probe_*.csv per capture: the counts never match that mask
    assert not [n for n in written if fnmatch.fnmatch(n, "frame_probe_*.csv")]
    # one file per capture written: other-method makes one capture per method, open-fails loses its first one
    expected = {"other-method": 7, "lifecycle-repeat": 2, "off": 0, "lifecycle-series": 0}.get(scenario, 1)
    assert len([n for n in written if fnmatch.fnmatch(n, "binder_counts_*_*.csv")]) == expected, written


def test_the_router_registers_the_listener_once_per_process():
    body = definition(ROUTER, "void install()")
    assert body.count("frame_binder_trace::listener.store(&g_binder_trace") == 1


def test_an_unsampled_binder_call_is_one_check_away_from_the_stock_decision():
    body = definition(COOP, ACTION)
    first = body.index("if (")
    assert body.startswith("if (!g_binder_trace.on())", first), body
    assert body.index("return binder_decision(binding, method);") < body.index("g_binder_trace.attempt(")
    assert body.count("binder_decision(") == 2  # one decision per path


def test_the_probe_counts_binders_only_between_its_row_and_its_save():
    measurements = (ENGINE / "xrEngine/frame_measurements.h").read_text(encoding="utf-8-sig")
    begin = definition(measurements, "inline void Begin(Ready ready)")
    assert begin.index("dx12::trace::BeginFrame();") < begin.index("frame_binder_trace::BeginFrame(dx12::trace::capture);")
    end = definition(measurements, "inline void End(DWORD frame)")
    assert "frame_binder_trace::EndFrame(dx12::trace::capture, frame," in end
    assert end.index("frame_binder_trace::EndFrame(") < end.index("dx12::compare::EndComparison();")
