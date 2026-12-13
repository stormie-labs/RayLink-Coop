"""Run the production request, verdict, receipt and save handlers with a lossy game link."""
import subprocess

import pytest

from native_slice import ROOT, build, definition


@pytest.fixture(scope="module")
def numbered(module_work):
    src = ROOT / "engine/src"
    core = src / "xrGame/coop"
    # Replace the game headers only. Keep the protocol and operation implementation intact.
    body = (core / "coop_numbered.cpp").read_text(encoding="utf-8-sig")
    (module_work / "numbered.inc").write_text(
        "\n".join(line for line in body.splitlines() if not line.startswith("#include ")), encoding="utf-8")
    return build(module_work, "cl /nologo /EHsc /std:c++17 /utf-8",
                 [ROOT / "tests/tools/fixtures/numbered.cpp", src / "xrCoop/coop_wire.cpp"],
                 module_work / "ops.exe", includes=[module_work, src, core, src / "xrCoop"])


CASES = {
    "host": ("cost", "after_apply", "after_closed"),
    "coop": ("request", "verdict", "receipt", "closed", "restart", "after_apply", "after_closed", "refuse_receipt", "cost"),
    "server": ("request", "proof", "verdict", "receipt", "closed", "restart", "registered",
               "after_apply", "after_closed", "refuse_receipt", "pause", "cost"),
}


@pytest.mark.parametrize(("role", "loss"), [(role, loss) for role, cases in CASES.items() for loss in cases])
def test_numbered(numbered, role, loss):
    run = subprocess.run([numbered, role, loss], capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, (role, loss, run.returncode, run.stdout, run.stderr)
    if loss == "cost":
        assert len(run.stdout.splitlines()) == 16
        print(run.stdout, end="")


@pytest.fixture(scope="module")
def gifts(module_work):
    src = ROOT / "engine/src"
    core = src / "xrGame/coop"
    moves = core / "coop_requests_moves.cpp"
    (module_work / "root_moves.inc").write_text(
        "\n".join(definition(moves, "bool " + name + "(") for name in ("plan_root_ready", "move_plan_root")),
        encoding="utf-8")
    body = (core / "coop_give.cpp").read_text(encoding="utf-8-sig")
    body = body[body.index("namespace coop"):body.index("int lua_give_plan(")]
    body = body.replace(definition(body, "bool queue(lua_State* L)"), "")
    (module_work / "gift.inc").write_text(body + "\n}\n}\n", encoding="utf-8")
    return build(module_work, "cl /nologo /EHsc /std:c++17 /utf-8",
                 [ROOT / "tests/tools/fixtures/gift.cpp", src / "xrCoop/coop_wire.cpp"],
                 module_work / "gift.exe", includes=[module_work, src, core, src / "xrCoop"])


@pytest.mark.parametrize("role", ["coop", "server"])
@pytest.mark.parametrize("fault", ["ok", "rule", "writer", "rate", "far", "spawn", "move", "reuse", "version", "changed"])
def test_mixed_plan(gifts, role, fault):
    run = subprocess.run([gifts, role, fault], capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, (role, fault, run.returncode, run.stdout, run.stderr)
