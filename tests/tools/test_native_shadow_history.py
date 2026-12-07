"""Check far-sun eligibility and WARP depth reuse. Pass --hardware for the physical adapter."""
from pathlib import Path
import argparse
import subprocess

from native_slice import ROOT, build, scratch

LAYERS = ROOT / "engine/src/Layers"
HERE = Path(__file__).parent


def run(gpu=False, hardware=False):
    sources = [HERE / "test_native_shadow_history.cpp"]
    includes = [LAYERS / "xrRender"]
    libs = []
    flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
    if gpu:
        from run_native_renderer import CASES, SCENE_UNITS, NATIVE, SCENE
        flags += " /DTEST_DEPTH"
        sources += [NATIVE / f"{name}.cpp" for name in CASES["scene"]]
        sources += [SCENE / f"{name}.cpp" for name in SCENE_UNITS["scene"]]
        includes += [NATIVE, SCENE]
        libs = ["d3d12.lib", "dxgi.lib", "user32.lib", "d3dcompiler.lib", "windowscodecs.lib", "ole32.lib"]
    with scratch("sun-history") as work:
        exe = build(work, flags, sources, work / "sun.exe", includes, libs)
        subprocess.run([exe], check=True, timeout=60)
        if hardware:
            subprocess.run([exe, "--hardware"], check=True, timeout=60)


def test_far_sun_eligibility():
    run()


def test_far_sun_depth_on_warp():
    run(gpu=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--hardware", action="store_true")
    run(True, parser.parse_args().hardware)
