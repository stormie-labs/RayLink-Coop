"""Execute cmd_param (engine/src/xrGame/coop/coop_manager.cpp) with the real xrCoop/coop_text.h: the value of a co-op key keeps
the letters of the command line.

Core.Params is the command line lower-cased in place (xrCore.cpp), and the game read its keys from it: the launcher's
-coop_nick <profile name> became the nick in lower case ("StormIe" played as "stormie"). The value now takes its own letters
back from the raw command line at the same place (ascii::original_case); a key of commandline.txt, which only Core.Params
holds, stays as read. cmd_param is cut out and compiled with fixtures/command_line_case.cpp over stand-ins of Core.Params
and GetCommandLineA. Every game process reads its co-op keys so (Core).

  COOP_MANAGER_CPP=<file>  cut the function out of this copy instead (mutation checks)
"""
import os
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, definition

SOURCE = ROOT / "engine/src/xrGame/coop/coop_manager.cpp"
SCENARIOS = ["launcher_nick", "numbers", "key_without_value", "commandline_txt", "absent"]


@pytest.fixture(scope="module")
def param_runner(module_work):
    source = Path(os.environ.get("COOP_MANAGER_CPP") or SOURCE).read_text(encoding="utf-8-sig")
    (module_work / "command_line_case.inc").write_text(
        definition(source, "bool cmd_param(LPCSTR key, xr_string& value)") + "\n", encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/command_line_case.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8 /W3", [fixture],
                 module_work / "command_line_case.exe", includes=[module_work, ROOT / "engine/src/xrCoop"])


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_a_command_line_value_keeps_its_letters(param_runner, scenario):
    run = subprocess.run([str(param_runner), scenario], capture_output=True, text=True, timeout=10)
    assert run.returncode == 0, f"{scenario} exited {run.returncode:#x}\n{run.stdout}\n{run.stderr}"
