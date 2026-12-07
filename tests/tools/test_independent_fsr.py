"""Independent FidelityFX integration contracts. No game launch or download."""
import hashlib
import json
import shutil
import subprocess

import pytest
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
LAYERS = ROOT / "engine/src/Layers"
FSR = LAYERS / "RayLinkFsr"


def read(path):
    return path.read_bytes().decode("latin1")


def test_official_runtime_is_pinned_and_not_linked():
    pins = json.loads(read(FSR / "sdk.json"))
    assert pins["commit"] == "c6efa6bf7f2027b3ec94f28578bb5965eabb9e55"
    dll = "PrebuiltSignedDLL/amd_fidelityfx_dx12.dll"
    assert pins["files"][dll] == "12a5081257ec95b0b53ad51b4a87fb3c03f97fe0bbb59f9496968f8d50ef93a6"
    assert all(len(bytes.fromhex(digest)) == 32 for digest in pins["files"].values())
    for path, digest in pins["files"].items():
        cached = FSR / "sdk" / path
        if cached.exists():
            assert hashlib.sha256(cached.read_bytes()).hexdigest() == digest
    props = FSR / "RayLinkFsr.props"
    ET.parse(props)
    assert "amd_fidelityfx_dx12.lib" not in read(props)
    assert "Get-FileHash" in read(FSR / "Acquire.ps1")
    assert "LOAD_LIBRARY_SEARCH_SYSTEM32" in read(FSR / "Fsr.cpp")


def test_scene_resolves_before_native_hud():
    render = read(LAYERS / "xrRenderPC_R4/r4_R_render.cpp")
    assert render.index("RayLinkFsr::BeginScene(true)") < render.index("Target->phase_scene_prepare")
    assert render.index("Target->phase_combine()") < render.index("RayLinkFsr::EndScene(true)")
    assert render.index("RayLinkFsr::EndScene(true)") < render.index("RenderActiveItemUIQuery")
    assert "Device.dwWidth =" not in read(FSR / "Scene.cpp")
    assert "RayLinkFsr::SceneWidth" in read(LAYERS / "xrRenderPC_R4/r4_rendertarget.cpp")


def test_temporal_and_frame_generation_inputs():
    source = read(FSR / "Fsr.cpp")
    for feature in ("GETJITTEROFFSET", "GETJITTERPHASECOUNT", "GETRENDERRESOLUTIONFROMQUALITYMODE",
                    "FRAMEGENERATION_PREPARE", "WAIT_FOR_PRESENTS", "HUDLessColor", "motionVectorScale",
                    "cameraFovAngleVertical", "enableSharpening", "frameGenerationCallback"):
        assert feature in source
    assert "ReleaseWrappedResources" in source
    assert "AcquireWrappedResources" in source
    assert "ExecuteCommandList" in source


def test_persisted_controls_and_nonpersistent_status():
    console = read(LAYERS / "xrRender/xrRender_console.cpp")
    settings = read(FSR / "Settings.h")
    for key in ("r4_upscaler", "r4_upscaler_quality", "r4_upscaler_sharpness", "r4_framegen",
                "r4_upscaler_active", "r4_framegen_active"):
        assert f'"{key}"' in console
    for option in ("native_aa", "quality", "balanced", "performance", "ultra_performance"):
        assert f'"{option}"' in settings
    assert "void Save(IWriter*)" in console


def test_offline_sdk_rejects_unpinned_and_modified_files(work):
    shell = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not shell or not (FSR / "sdk").is_dir():
        pytest.skip("requires PowerShell and a provisioned local SDK")
    for name in ("Acquire.ps1", "sdk.json"):
        shutil.copy2(FSR / name, work / name)
    command = [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(work / "Acquire.ps1")]

    def run(*args):
        return subprocess.run([*command, *args], cwd=work, capture_output=True, check=False)

    provision = run("-Source", str(FSR / "sdk"))
    assert provision.returncode == 0, provision.stderr
    assert run().returncode == 0
    shadow = work / "sdk/ffx-api/include/ffx_api/dx12/d3d12.h"
    shadow.write_text("// unexpected local header")
    rejected = run()
    assert rejected.returncode != 0 and b"Unexpected SDK file" in rejected.stderr
    shadow.unlink()
    (work / "sdk/LICENSE.txt").write_text("tampered")
    rejected = run()
    assert rejected.returncode != 0 and b"integrity check failed" in rejected.stderr
