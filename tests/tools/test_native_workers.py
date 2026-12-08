"""Exercise the production worker pool and four-weight slice dispatcher with Win32 threads."""
import shutil
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build


@pytest.fixture(scope="module")
def workers(module_work):
    pipe = ROOT / "engine/src/xrCPU_Pipe"
    for name in ("ttapi.cpp", "ttapi.h", "BatchWorkers.h", "xrSkin2W_thread.cpp"):
        shutil.copyfile(pipe / name, module_work / name)
    (module_work / "stdafx.h").write_text('#pragma once\n#include "ttapi.h"\n', encoding="ascii")
    return build(module_work, "cl /nologo /EHsc /std:c++17 /O2 /DRAYLINK_DX12",
                 [Path(__file__).with_suffix(".cpp")], module_work / "workers.exe", [module_work])


@pytest.mark.parametrize(("count", "scenario"), [(1, "batches"), (4, "batches"), (4, "wait"), (4, "lifetime")])
def test_workers(workers, count, scenario):
    subprocess.run([workers, scenario, "-max-threads", str(count)], check=True, timeout=30)
