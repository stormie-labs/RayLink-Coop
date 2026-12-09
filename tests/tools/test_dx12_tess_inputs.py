"""Check packaged tessellation rules and reflect the winter shader chain."""
import os
from pathlib import Path
import re
import subprocess

import pytest

from native_slice import ROOT, build


def test_tessellation_and_static_surface_share_layout_and_consumer() -> None:
    rules = ROOT / "gamedata_gamma/shaders/r3"
    tess = (rules / "tess.dx12").read_text(encoding="ascii").rstrip("\r\n")
    vertex = (rules / "deffer_base_bump.vs.dx12").read_text(encoding="ascii").rstrip("\r\n")
    assert re.fullmatch(r"tess_surface1(?: [0-9a-f]{64}){4}", tess)
    assert re.fullmatch(r"surface1(?: [0-9a-f]{64}){3}", vertex)
    # AdaptTessSurface rejects the pair if either shared digest differs.
    assert tess.split(" ")[3:] == vertex.split(" ")[2:]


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
