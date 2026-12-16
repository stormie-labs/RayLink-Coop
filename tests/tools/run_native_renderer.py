"""Run native renderer checks in isolation, without starting the game."""
import argparse
from itertools import product
from typing import Iterator
import os
from pathlib import Path
import shutil
import subprocess

from native_slice import ROOT, build, msvc_env, scratch

HERE = Path(__file__).resolve().parent
LAYERS = ROOT / "engine/src/Layers"
NATIVE = LAYERS / "xrRenderDX12/Native"
SCENE = NATIVE.parent / "Scene"
FSR = LAYERS / "RayLinkFsr"
IMGUI = LAYERS.parent / "3rd party/imgui"
RECORDING = ("Frames", "Bindings", "Pipelines")
RESOURCES = (*RECORDING, "Texture", "Dds")
SCENE_UNITS = {
    "recorder": ("Recorder",),
    "programs": ("Recorder", "Programs"),
    "resources": ("Recorder", "Resources", "Transfers"),
    "views": ("Recorder", "Resources", "Transfers", "Views"),
    "queries": ("Recorder", "Queries"),
    "images": ("Recorder", "Resources", "Transfers", "Views", "Images", "Encode"),
    "scene": ("Queries", "Images", "Encode", "Constants", "Recorder", "Resources", "Transfers", "Views", "Programs", "Context", "Material", "MaterialBindings"),
}
CASES = {
    "recorder": RECORDING,
    "programs": (*RECORDING, "Layout"),
    "resources": RESOURCES,
    "views": RESOURCES,
    "queries": RECORDING,
    "images": RESOURCES,
    "scene": (*RESOURCES, "Layout"),
    "dds": ("Dds", "Texture", "Frames"),
    "layout": ("Layout", "Pipelines"),
    "frames": ("Frames",),
    "texture": ("Texture", "Frames"),
    "bindings": ("Bindings",),
    "pipelines": ("Pipelines",),
    "display": ("Display", "Frames", "Texture"),
    "draw": ("Draw", "Bindings", "Frames", "Pipelines", "Texture"),
    "overlay": ("Overlay", "Draw", "Bindings", "Frames", "Pipelines", "Texture"),
    "motion": ("Frames", "Texture"),
}

SCENE_UNITS["rollover"] = SCENE_UNITS["scene"]
CASES["rollover"] = (*CASES["scene"], "OverlayScene", "Overlay", "Draw")


def imgui_objects(work: Path) -> list[Path]:
    env = msvc_env()
    compiler = shutil.which("cl.exe", path=env["PATH"])
    if not compiler:
        raise FileNotFoundError("MSVC compiler")
    units = [IMGUI / f"imgui{suffix}.cpp" for suffix in ("", "_draw", "_widgets", "_tables", "_custom")]
    subprocess.run([compiler, "/nologo", "/EHsc", "/std:c++17", "/c", f"/I{IMGUI}", *units],
                   cwd=work, env=env, check=True, timeout=300)
    return [work / unit.with_suffix(".obj").name for unit in units]


def compile_temporal(work: Path, name: str, intel: bool = False) -> Path:
    sources = [HERE / f"test_independent_fsr_{name}.cpp", FSR / "SkinMotion.cpp", FSR / "Motion.cpp",
               *(NATIVE / f"{unit}.cpp" for unit in CASES["scene"]),
               *(SCENE / f"{unit}.cpp" for unit in SCENE_UNITS["scene"])]
    if name == "native":
        sources.append(FSR / "Fsr.cpp")
    if intel:
        subprocess.run([shutil.which("pwsh") or "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                        "-File", FSR / "Acquire.ps1", "-Intel"], check=True, timeout=120)
        sources.extend([FSR / "XeSS.cpp", FSR / "XeFrameGeneration.cpp"])
    libs = ["d3d12.lib", "windowscodecs.lib", "ole32.lib", "d3dcompiler.lib", "dxgi.lib", "user32.lib"]
    flags = " /DRAYLINK_INTEL" if intel else ""
    return build(work, "cl /nologo /EHsc /std:c++17" + flags, sources, work / f"{name}.exe", [NATIVE, SCENE, FSR], libs=libs)


def run_temporal_lifetime(work: Path) -> None:
    if not (FSR / "sdk/ffx-api/include/ffx_api/ffx_framegeneration.h").is_file():
        raise FileNotFoundError(f"Provision the pinned FidelityFX headers with {FSR / 'Acquire.ps1'}")
    subprocess.run([compile_temporal(work, "lifetime")], cwd=work, check=True, timeout=120)


def temporal_integration(hardware: bool, intel: bool = False) -> None:
    """Exercise temporal inputs and presentation on the production scene recorder."""
    subprocess.run([shutil.which("pwsh") or "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    FSR / "Acquire.ps1"], check=True, timeout=120)
    with scratch("temporal-integration") as work:
        run_temporal_lifetime(work)
        skin = compile_temporal(work, "skin")
        subprocess.run([skin], cwd=work, check=True, timeout=120)
        exe = compile_temporal(work, "native", intel)
        subprocess.run([exe, "missing"], cwd=work, check=True, timeout=120)
        shutil.copy2(FSR / "sdk/PrebuiltSignedDLL/amd_fidelityfx_dx12.dll", work)
        subprocess.run([exe, "warp"], cwd=work, check=True, timeout=120)
        if intel:
            if hardware:
                subprocess.run([exe, "xess", "missing"], cwd=work, check=True, timeout=120)
            shutil.copy2(FSR / "intel-sdk/bin/libxess.dll", work)
            subprocess.run([exe, "xess", "warp"], cwd=work, check=True, timeout=120)
            libraries = ("libxell.dll", "libxess_fg.dll")
            if hardware:
                # Check no generation runtime, latency only, and the generator without latency.
                for name in (None, *libraries):
                    if name:
                        shutil.copy2(FSR / f"intel-sdk/bin/{name}", work)
                    subprocess.run([exe, "xess", "fg-missing"], cwd=work, check=True, timeout=120)
                    if name:
                        (work / name).unlink()
            for name in libraries:
                shutil.copy2(FSR / f"intel-sdk/bin/{name}", work)
        if not hardware:
            return
        subprocess.run([skin, "--hardware"], cwd=work, check=True, timeout=120)
        for options in ([], ["fg"]):
            subprocess.run([exe, *options], cwd=work, check=True, timeout=300)
        if intel:
            subprocess.run([exe, "xess"], cwd=work, check=True, timeout=300)
            subprocess.run([exe, "xess", "fg"], cwd=work, check=True, timeout=300)


def variants(name: str) -> Iterator[dict[str, str]]:
    bits = ("0", "1")
    tables = bits if name in ("scene", "rollover") else ("0",)
    timings = bits if name in ("scene", "pipelines", "recorder") else ("0",)
    for shared, direct, timing in product(tables, tables, timings):
        yield dict(os.environ, RAYLINK_DX12_SHARED_TABLES=shared, RAYLINK_DX12_DIRECT_CBV=direct,
                   RAYLINK_DX12_SHADER_TIMINGS=timing)


def run(names: list[str], hardware: bool) -> None:
    with scratch("native-renderer") as work:
        for name in names:
            print(f"Building {name}", flush=True)
            sources = [HERE / f"native_{name}.cpp", *(NATIVE / f"{unit}.cpp" for unit in CASES[name])]
            sources.extend(SCENE / f"{unit}.cpp" for unit in SCENE_UNITS.get(name, ()))
            if name == "motion":
                sources.append(FSR / "Motion.cpp")
            if name in ("overlay", "rollover"):
                sources.extend(imgui_objects(work))
            exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", sources, work / f"{name}.exe",
                        [NATIVE, SCENE, FSR, IMGUI], ["d3d12.lib", "dxgi.lib", "user32.lib", "d3dcompiler.lib",
                                               "shell32.lib", "imm32.lib", "windowscodecs.lib", "ole32.lib"])
            for env in variants(name):
                print(f"{name} shared={env['RAYLINK_DX12_SHARED_TABLES']} direct={env['RAYLINK_DX12_DIRECT_CBV']} "
                      f"timing={env['RAYLINK_DX12_SHADER_TIMINGS']}", flush=True)
                subprocess.run([exe], cwd=work, check=True, timeout=120, env=env)
                if hardware and name in ("display", "motion", "draw", "overlay", "scene"):
                    print(f"Hardware {name}", flush=True)
                    subprocess.run([exe, "--hardware"], cwd=work, check=True, timeout=120, env=env)
            print(f"Passed {name}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true")
    parser.add_argument("--case", action="append", choices=CASES)
    parser.add_argument("--integration", action="store_true", help="also test the current game handoff and pinned SDK")
    parser.add_argument("--xess", action="store_true", help="include the pinned XeSS SDK in the integration checks")
    args = parser.parse_args()
    run(args.case or list(CASES), args.hardware)
    if args.integration or args.xess:
        temporal_integration(args.hardware, args.xess)
