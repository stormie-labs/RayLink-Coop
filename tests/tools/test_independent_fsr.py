"""Independent FidelityFX integration contracts. No game launch or download."""
import hashlib
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from native_slice import code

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
    assert 'LoadAdjacentRuntime(this, L"amd_fidelityfx_dx12.dll")' in read(FSR / "Fsr.cpp")
    assert "LOAD_LIBRARY_SEARCH_SYSTEM32" in read(FSR / "RuntimeLibrary.h")


@pytest.mark.external_input
def test_queued_generation_finishes_before_context_release(work):
    from run_native_renderer import run_temporal_lifetime

    run_temporal_lifetime(work)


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
    for unit in ("Fsr.cpp", "SkinMotion.cpp", "Scene.cpp", "Fsr.h", "SkinMotion.h", "GeometrySampler.h"):
        native = read(FSR / unit)
        assert "ID3D11" not in native
        assert "WrappedResource" not in native
        assert "d3d11on12" not in native.lower()
    assert "s.prepareMotion.Record(" in source
    assert "s.frames->Submit()" in source
    assert "CreateRenderTargetView(s.input.Get()" in source
    assert "CopyResource(s.input." not in source
    assert "CopyResource(s.output" not in source
    assert "s.output = s.input" in source
    assert "PrepareScene()" in read(FSR / "Scene.cpp")
    assert "CSSetShader(" not in source
    assert "Motion.cpp" in read(FSR / "RayLinkFsr.props")


def test_persisted_controls_and_nonpersistent_status():
    assert "coop_render::register_console();" in read(LAYERS / "xrRender/xrRender_console.cpp")
    assert "RegisterTemporalCommands();" in read(LAYERS / "xrRender/coop/render_console.h")
    console = read(FSR / "Console.h")
    settings = read(FSR / "Settings.h")
    for key in ("r4_upscaler", "r4_upscaler_quality", "r4_upscaler_sharpness", "r4_framegen",
                "r4_upscaler_active", "r4_framegen_active"):
        assert f'"{key}"' in console
    for option in ("native_aa", "quality", "balanced", "performance", "ultra_performance"):
        assert f'"{option}"' in settings
    assert "void Save(IWriter*)" in console


def test_offline_sdk_rejects_unpinned_and_modified_files(work):
    shell = shutil.which("pwsh") or shutil.which("powershell.exe")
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


def test_shared_vendor_selection_and_camera_handoff():
    assert "coop_render::register_console();" in read(LAYERS / "xrRender/xrRender_console.cpp")
    assert "RegisterTemporalCommands();" in read(LAYERS / "xrRender/coop/render_console.h")
    console = read(FSR / "Console.h")
    for key in ("r4_reflex", "r4_dlss_multiplier", "r4_reflex_active", "r4_dlss_available",
                "r4_dlss_fg_max", "r4_reflex_available", "r4_nvidia_build"):
        assert f'"{key}"' in console
    source = read(FSR / "Fsr.cpp")
    assert "RequestedGeneration() != Fsr" in source
    assert "RayLinkNv::InitializeTemporal" in source
    assert "RayLinkNv::DispatchTemporal" in source
    assert "RayLinkNv::ReleaseTemporal" in source
    assert "RAYLINK_NVIDIA" in source
    assert "camera.projection" in read(FSR / "Scene.cpp")

def test_character_motion_is_gbuffer_only_and_does_not_depend_on_shader_pack():
    skeleton = read(LAYERS / "xrRender/SkeletonX.cpp")
    assert "RayLinkFsr::RecordSkin(Parent" in skeleton
    hook = read(FSR / "Scene.cpp").split("void RecordSkin(", 1)[1].split("void Allocate()", 1)[0]
    assert "get_ZB() == HW.pBaseZB" in hook and "rt_Position->pRT" in hook
    assert "LL_GetTransform_R" in hook and "ssfx" not in hook
    assert "SkinMotion.cpp" in read(FSR / "RayLinkFsr.props")
    assert "skinVelocity.Load" in read(FSR / "Temporal.hlsl.inl")
    assert "sceneDepth.Load" in read(FSR / "SkinMotion.hlsl.inl")

def test_depth_and_failed_detach_reach_the_renderer():
    scene = read(FSR / "Scene.cpp")
    assert "ResolveDepth(HW.pBaseZB, temporal)" in scene
    source = read(FSR / "Fsr.cpp")
    assert "CopyResource(display->Target(), s.depth.Get())" in source
    assert "D3D11_CLEAR_DEPTH | D3D11_CLEAR_STENCIL" in source
    assert "SV_Depth" in read(FSR / "Temporal.hlsl.inl")
    device = read(LAYERS / "xrRenderDX12/Device.cpp")
    for operation in ("BeforePresent", "BeforeResize", "Suspend", "Shutdown"):
        assert f"HRESULT {operation}();" in read(FSR / "Fsr.h")
        assert f"RayLinkFsr::{operation}()" in device


def test_generation_reuses_color_only_on_the_same_ordered_queue():
    assert "cfg.allowAsyncWorkloads = false" in code(FSR, "bool configure(bool enabled)")
    assert "proxyQueue = queue" in code(FSR, "bool CreateSwapChain(IDXGIFactory* factory,")
    assert "proxyQueue == queue" in code(FSR, "Targets Initialize(Context* device,")
    for signature in ("HRESULT PrepareScene()\n{", "bool dispatch(RenderTargetView* display)"):
        body = code(FSR, signature)
        assert "waitForOutput(" not in body and "waitForPresents(" not in body
    detach = code(FSR, "HRESULT disableGeneration(")
    assert detach.count("waitForPresents()") == 2
    assert detach.index("waitForPresents()") < detach.index("configure(false)") < detach.rindex("waitForPresents()")


def test_xess_composes_hud_after_interpolation():
    runtime = code(FSR, "struct Runtime\n{")
    load = code(runtime, "bool Load()")
    create = code(FSR, "HRESULT CreateSwapChain(IDXGIFactory2* factory,")
    tag = code(FSR, "bool Tag(const RayLinkFsr::NativeFrame& frame)")
    assert 'Bind(fg, setUiComposition, "xefgSwapChainSetUiCompositionState") &&' in load
    assert "init.uiMode = XEFG_SWAPCHAIN_UI_MODE_BACKBUFFER_HUDLESS;" in create
    assert "XEFG_SWAPCHAIN_RES_HUDLESS_COLOR, frame.output" in tag
    # The SDK ignores the UI mode until composition is explicitly enabled.
    enable = "api.setUiComposition(context, XEFG_SWAPCHAIN_UI_COMPOSITION_STATE_ENABLED) < 0 ||"
    assert enable in create
    assert create.index("api.init(context,") < create.index(enable) < create.index("api.getSwap(context,")
