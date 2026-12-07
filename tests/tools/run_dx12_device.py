"""Build and run the standalone DX12 checks with the repository's x64 MSVC tools."""

import argparse
from pathlib import Path
import shutil
import subprocess

from run_native_renderer import CASES, SCENE_UNITS
from native_slice import ROOT, msvc_env, scratch


HERE = Path(__file__).resolve().parent
ENGINE = ROOT / ("engine" if (ROOT / "engine/src").exists() else "engine-ci")
LAYERS = ENGINE / "src/Layers"


def run(hardware: bool) -> None:
    device = LAYERS / "xrRenderDX12"
    with scratch("dx12-device") as work:
        env = dict(msvc_env(), TEMP=str(work), TMP=str(work))
        compiler = shutil.which("cl.exe", path=env["PATH"])
        if not compiler:
            raise FileNotFoundError("cl.exe missing from the x64 MSVC environment")

        def execute(*args: str | Path) -> None:
            subprocess.run(args, cwd=work, env=env, check=True, timeout=300)

        execute(compiler, "/nologo", "/Zs", "/std:c++17", f"/I{LAYERS / 'RayLinkNv'}",
                HERE / "dx12_nv_policy.cpp")
        exe = work / "dx12_warp.exe"
        execute(compiler, "/nologo", "/EHsc", "/std:c++17", "/W4", "/WX",
                "/DRAYLINK_DX12", "/DRAYLINK_DX12_STANDALONE", f"/I{device}", f"/Fe{exe}",
                HERE / "dx12_warp.cpp", device / "Device.cpp",
                *(device / "Native" / f"{name}.cpp" for name in CASES["scene"]),
                *(device / "Scene" / f"{name}.cpp" for name in SCENE_UNITS["scene"]), "/link",
                "d3d12.lib", "windowscodecs.lib", "ole32.lib", "d3dcompiler.lib", "dxgi.lib", "user32.lib")
        execute(exe)
        if hardware:
            execute(exe, "--hardware")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true", help="also run on the primary monitor's GPU")
    run(parser.parse_args().hardware)
