"""Reflect the actual winter tessellation chain with archived includes as fallback."""
import os
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build


@pytest.mark.external_input
def test_winter_tessellation_links(work):
    roots = []
    for key in ("RAYLINK_TEST_WINTER_R3", "RAYLINK_TEST_STOCK_R3"):
        if not os.environ.get(key):
            pytest.skip(f"Set {key} to the isolated shader directory")
        path = Path(os.environ[key]).absolute()
        assert path.is_dir(), path
        roots.append(path)
    unit = Path(__file__).with_name("fixtures") / "dx12_tess_inputs.cpp"
    exe = build(work, "cl /nologo /std:c++17 /EHsc /DNOMINMAX", [unit], work / "tess.exe",
                [ROOT / "engine/src/Layers/xrRenderPC_R4"], [Path("d3dcompiler.lib")])
    subprocess.run([exe, *roots, ROOT / "gamedata_gamma/shaders/r3"], cwd=work, check=True,
                   timeout=120, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
