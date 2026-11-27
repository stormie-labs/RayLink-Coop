import json
import subprocess
import sys

import pytest

from native_slice import ROOT

FIXTURES = ROOT / "tests" / "tools" / "fixtures" / "schedule"
GENERATOR = ROOT / "tools" / "make_schedule.py"


def run_schedule(work, plan, *, suffix="", optional=False):
    output_json = work / f"schedule{suffix}.json"
    output_md = work / f"schedule{suffix}.md"
    cmd = [sys.executable, "-I", str(GENERATOR), "--plan-dir", str(plan), "--output-json", str(output_json),
           "--output-markdown", str(output_md)]
    if optional:
        cmd += ["--output-raw-json", str(work / "raw.json"),
                "--output-waves-markdown", str(work / "waves.md"),
                "--output-conflicts-markdown", str(work / "conflicts.md")]
    result = subprocess.run(cmd, cwd=work, capture_output=True, encoding="utf-8", timeout=15)
    return result, output_json, output_md


@pytest.mark.parametrize(("prefix", "title"), [("coop", "Кооп"), ("srv", "Сервер")], ids=["Co-op", "Server"])
def test_schedule_orders_shared_file_owners_and_writes_deterministic_outputs(work, prefix, title):
    plan = (FIXTURES / "ordered").relative_to(ROOT)
    result, output_json, output_md = run_schedule(work, plan, optional=True)
    assert result.returncode == 0, result.stdout + result.stderr
    waves = json.loads(output_json.read_text(encoding="utf-8"))
    first, later = f"{prefix}-first", f"{prefix}-later"
    assert [wave["wave"] for wave in waves] == ["W0", "W1"]
    assert first in {unit["id"] for unit in waves[0]["units"]}
    assert later in {unit["id"] for unit in waves[1]["units"]}
    second = next(unit for unit in waves[1]["units"] if unit["id"] == later)
    assert second["after"] == [first]
    assert waves[1]["start_after"] == ["W0"]
    assert f"scripts/{prefix}.script :: {first}(W0) -> {later}(W1)" in output_md.read_text(encoding="utf-8")
    assert json.loads((work / "raw.json").read_text(encoding="utf-8"))["units"][later]["wave"] == 1
    assert f"{title}, integration" in (work / "waves.md").read_text(encoding="utf-8")
    assert f"{first} (W0) → {later} (W1)" in (work / "conflicts.md").read_text(encoding="utf-8")

    rerun, second_json, second_md = run_schedule(work, plan, suffix="-second")
    assert rerun.returncode == 0, rerun.stdout + rerun.stderr
    assert second_json.read_bytes() == output_json.read_bytes()
    assert second_md.read_bytes() == output_md.read_bytes()


@pytest.mark.parametrize(("defect", "diagnostic"), [
    ("coop-unordered", "UNORDERED scripts/coop.script"),
    ("srv-unordered", "UNORDERED scripts/srv.script"),
    ("cycle", "cycle at coop-"),
    ("missing-dependency", "depends on unknown absent"),
    ("overbooked-pin", "W0 pins 6 opus units; limit 5"),
])
def test_schedule_refuses_invalid_inputs_before_writing_outputs(work, defect, diagnostic):
    data = json.loads((FIXTURES / "ordered" / "plan.json").read_text(encoding="utf-8"))
    if defect.endswith("-unordered"):
        del data["file_order"][f"scripts/{defect.split('-')[0]}.script"]
    elif defect == "cycle":
        data["units"][2]["after"] = ["coop-later"]
    elif defect == "missing-dependency":
        data["units"][2]["after"] = ["absent"]
    else:
        for index in range(5):
            unit_id = f"extra-{index}"
            data["units"].append({"id": unit_id, "stream": "A", "executor": "opus", "hours": 1,
                                  "title": unit_id, "files": []})
            data["pinned_waves"][0].append(unit_id)
    (work / "plan.json").write_text(json.dumps(data), encoding="utf-8")

    result, output_json, output_md = run_schedule(work, work, optional=True)
    assert result.returncode != 0
    assert diagnostic in result.stderr
    assert not output_json.exists()
    assert not output_md.exists()
    assert not (work / "raw.json").exists()
    assert not (work / "waves.md").exists()
    assert not (work / "conflicts.md").exists()
