import json
from pathlib import Path
import subprocess
import sys

import pytest

from inventory_patches_summary import summarize

COUNTS = {"empty": (0, 0), "same": (300, 1), "mixed": (300, 4)}


def log(fixture):
    items, sections = COUNTS[fixture]
    events = [f"ready fixture={fixture} items={items} sections={sections}"]
    for i, name in enumerate(("baseline_closed", "first_open", "first_close", "repeat_open", "repeat_close")):
        if i:
            events.append(f"transition={name} input_ms=0.100 detection_ms={i}.000 frame={i * 400}")
        events.append(f"window={name} visible={i % 2} duration_ms={5000 + 5*i} samples=250 missing=0 "
                      f"coverage=complete period_mean_ms={20+i*.020:.3f} period_max_ms=30")
    events.append(f"done fixture={fixture} items={items} sections={sections}")
    return [f"* [inventory-patches] {event}" for event in events]


def logs():
    return {fixture: log(fixture) for fixture in COUNTS}


def test_complete_comparisons():
    row = summarize(logs())["fixtures"]["mixed"]
    assert row["items"] == 300 and row["sections"] == 4
    comparisons = row["comparisons_ms"]
    assert comparisons["first_open_minus_baseline_closed"]["period_mean"] == 0.02
    assert comparisons["repeat_open_minus_first_close"]["period_mean"] == 0.02
    assert comparisons["repeat_open_minus_first_open"]["period_mean"] == 0.04
    assert comparisons["repeat_open_minus_first_open"]["detection"] == 2


def test_partial_window_suppresses_only_affected_period_comparisons():
    inputs = logs()
    inputs["same"][7] = inputs["same"][7].replace("missing=0 coverage=complete", "missing=1 coverage=partial")
    row = summarize(inputs)["fixtures"]["same"]
    assert row["windows"]["repeat_open"]["coverage"] == "partial"
    assert row["comparisons_ms"]["repeat_open_minus_first_open"]["period_mean"] is None
    assert row["comparisons_ms"]["repeat_open_minus_first_open"]["detection"] == 2


@pytest.mark.parametrize("kind", ["missing", "duplicate", "order", "error", "counts", "coverage", "clock", "fatal", "script", "overrun", "partial-low", "partial-high", "frame-gap"])
def test_invalid_evidence(kind):
    inputs = logs()
    events = inputs["mixed"]
    if kind == "missing":
        events.pop()
    elif kind == "duplicate":
        events.append(events[-1])
    elif kind == "order":
        events[2], events[3] = events[3], events[2]
    elif kind == "error":
        events.insert(4, "[inventory-patches] error=private data")
    elif kind == "counts":
        events[-1] = events[-1].replace("items=300", "items=299")
    elif kind == "coverage":
        events[1] = events[1].replace("missing=0", "missing=1")
    elif kind == "clock":
        events[4] = events[4].replace("frame=800", "frame=400")
    elif kind == "script":
        events.insert(4, "! SCRIPT ERROR: private data")
    elif kind == "overrun":
        events[1] = events[1].replace("duration_ms=5000", "duration_ms=5250").replace("20.000", "21.000")
    elif kind == "partial-low":
        events[1] = events[1].replace("samples=250 missing=0 coverage=complete", "samples=1 missing=2 coverage=partial")
    elif kind == "partial-high":
        events[1] = events[1].replace("samples=250 missing=0 coverage=complete", "samples=251 missing=2 coverage=partial")
    elif kind == "frame-gap":
        events[4] = events[4].replace("frame=800", "frame=650")
    else:
        events.append("FATAL ERROR")
    with pytest.raises(ValueError) as error:
        summarize(inputs)
    assert "private data" not in str(error.value)


def test_cli_does_not_emit_paths(tmp_path):
    paths = []
    for fixture in COUNTS:
        path = tmp_path / f"private-{fixture}.log"
        path.write_text("\n".join(log(fixture)), encoding="ascii")
        paths += [f"--{fixture}", str(path)]
    script = Path(__file__).with_name("inventory_patches_summary.py")
    result = subprocess.run([sys.executable, "-B", str(script), *paths],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert "private-" not in result.stdout
    assert set(json.loads(result.stdout)["fixtures"]) == set(COUNTS)




@pytest.mark.parametrize("next_frame, valid", [(652, False), (653, True)])
def test_partial_window_minimum_transition_frame(next_frame, valid):
    inputs = logs()
    events = inputs["same"]
    events[3] = events[3].replace("missing=0 coverage=complete", "missing=1 coverage=partial")
    events[4] = events[4].replace("frame=800", f"frame={next_frame}")
    events[6] = events[6].replace("frame=1200", "frame=1250")
    if valid:
        assert summarize(inputs)["fixtures"]["same"]["transitions"]["first_close"]["frame"] == next_frame
    else:
        with pytest.raises(ValueError, match="inconsistent transition first_close"):
            summarize(inputs)


def test_runtime_script_error_rejects_complete_log():
    inputs = logs()
    inputs["mixed"].insert(4, "! [LUA] SCRIPT RUNTIME ERROR: private data")
    with pytest.raises(ValueError, match="engine or script error") as error:
        summarize(inputs)
    assert "private data" not in str(error.value)
