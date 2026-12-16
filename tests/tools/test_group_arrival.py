"""Run the client's ALife registration against the real placement rules and a sparse map."""
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, definition


@pytest.fixture(scope="module")
def landing(module_work):
    src = ROOT / "engine/src"
    body = definition(src / "xrGame/coop", "void on_alife_registered()\n")
    (module_work / "registration.inc").write_text(body, encoding="utf-8")
    fixture = Path(__file__).with_name("fixtures") / "group_arrival.cpp"
    return build(module_work, "cl /nologo /std:c++17 /EHsc /utf-8 /O2", [fixture],
                 module_work / "landing.exe", includes=[module_work, src / "xrCoop"])


@pytest.mark.parametrize("case", ["shortcut", "legacy", "bad", "road", "nearby", "saved"])
def test_group_arrival(landing, case):
    result = subprocess.run([landing, case], capture_output=True, timeout=10)
    assert result.returncode == 0, (case, result.returncode, result.stderr)
