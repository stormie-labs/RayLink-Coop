"""Build and launcher contracts. Exercise GPU work separately with dx12_warp.cpp."""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / ("engine" if (ROOT / "engine/src").exists() else "engine-ci") / "src"


def source(path):
    return (SRC / path).read_text(encoding="latin1")


class RendererContract(unittest.TestCase):
    def test_device_runner_isolates_build_and_preserves_hardware_opt_in(self):
        import run_dx12_device as runner

        tool_env = {"PATH": "compiler"}
        with patch.object(runner, "msvc_env", return_value=tool_env), \
                patch.object(runner.shutil, "which", return_value="cl.exe"), \
                patch.object(runner.subprocess, "run") as run:
            for hardware in (False, True):
                run.reset_mock()
                runner.run(hardware)
                calls = run.call_args_list
                self.assertEqual(len(calls), 4 if hardware else 3)
                work = calls[0].kwargs["cwd"]
                for call in calls:
                    self.assertEqual(call.kwargs["cwd"], work)
                    self.assertEqual(call.kwargs["env"]["TMP"], str(work))
                    self.assertEqual(call.kwargs["env"]["TEMP"], str(work))
                    self.assertTrue(call.kwargs["check"])
                self.assertFalse(work.exists())
                self.assertIn("/Zs", calls[0].args[0])
                self.assertIn("/WX", calls[1].args[0])
                self.assertEqual(list(map(Path, calls[2].args[0])), [work / "dx12_warp.exe"])
                if hardware:
                    self.assertEqual(calls[3].args[0][-1], "--hardware")

            run.reset_mock()
            run.side_effect = subprocess.CalledProcessError(1, "cl.exe")
            with self.assertRaises(subprocess.CalledProcessError):
                runner.run(True)
            run.assert_called_once()
            self.assertFalse(run.call_args.kwargs["cwd"].exists())
            self.assertEqual(tool_env, {"PATH": "compiler"})

    def test_dx12_is_opt_in_and_has_private_intermediates(self):
        for path, target in (
            ("xrEngine/xrEngine.vcxproj", "AnomalyDX12AVX"),
            ("Layers/xrRenderPC_R4/xrRender_R4.vcxproj", "xrRender_R4_DX12"),
        ):
            root = ET.parse(SRC / path).getroot()
            groups = [g for g in root if "$(RayLinkDX12)" in g.get("Condition", "")
                      and all(flag not in g.get("Condition", "") for flag in ("$(RayLinkNvidia)", "$(RayLinkIntel)"))]
            self.assertTrue(groups, path)
            self.assertTrue(all("'true'" in g.get("Condition") for g in groups))
            values = {node.tag.split("}")[-1]: node.text for g in groups for node in g.iter()}
            self.assertEqual(values["TargetName"], target)
            self.assertIn("DX12", values["IntDir"])
            self.assertIn("RAYLINK_DX12", values["PreprocessorDefinitions"])
        engine = ET.parse(SRC / "xrEngine/xrEngine.vcxproj").getroot()
        intel = [g for g in engine if "$(RayLinkIntel)" in g.get("Condition", "")]
        self.assertTrue(intel)
        for group in intel:
            self.assertIn("'$(RayLinkDX12)'=='true'", group.get("Condition"))
            self.assertIn("'$(RayLinkIntel)'=='true'", group.get("Condition"))
            self.assertTrue(any("RAYLINK_INTEL;%(PreprocessorDefinitions)" in (n.text or "") for n in group.iter()))
        links = source("xrEngine/EngineAPI.cpp")
        self.assertRegex(links, r'(?s)#ifdef RAYLINK_DX12.*?#pragma comment\(lib, "xrRender_R4_DX12.lib"\).*?d3d12.lib.*?#else\s+#pragma comment\(lib, "xrRender_R4.lib"\)')

    def test_reshade_uses_the_current_present_image_after_hud(self):
        for file in ("xrEngine/x_ray.cpp", "xrEngine/Device_destroy.cpp", "Layers/xrRenderDX10/dx10HW.cpp"):
            body = source(file)
            self.assertNotIn("init_reshade()", body)
            self.assertIn("EnableManualReShade()", body)
        policy = source("Layers/xrRenderDX12/ReShade.h")
        self.assertRegex(policy, r"(?s)#ifdef RAYLINK_DX12.*?return false;.*?#else.*?return init_reshade")
        present = source("Layers/xrRenderDX12/Device.cpp").split("HRESULT Present(", 1)[1]
        self.assertLess(present.index("Submit(chain)"), present.index("chain->Present("))

    def test_all_attached_adapters_must_pass_before_profile_selection(self):
        code = source("Layers/xrRenderDX12/Device.cpp")
        probe = code.split("bool Probe()", 1)[1].split("HRESULT CreateSwapChain", 1)[0]
        self.assertNotIn("MONITOR_DEFAULTTOPRIMARY", probe, "probe only checks the primary display")
        self.assertIn("VisitDisplays(", probe)
        self.assertIn("AttachedToDesktop", code)
        hw = source("Layers/xrRenderDX10/dx10HW.cpp")
        self.assertIn("dx12::SelectOutput(m_pFactory, GetStartupMonitor()", hw, "profile monitor")
        self.assertNotIn("R_CHK(dx12::Create(", hw, "unsupported runtime must return a clear exit code")

    def test_output_uses_native_slots_and_retires_constants_on_the_same_queue(self):
        code = source("Layers/xrRenderDX12/Device.cpp")
        submit = code.split("HRESULT Submit(", 1)[1].split("HRESULT Present(", 1)[0]
        self.assertIn("GetCurrentBackBufferIndex()", submit)
        self.assertEqual(submit.count("CopyResource("), 1)
        self.assertLess(submit.index("KeepAlive(output.Get())"), submit.index("CopyResource("))
        self.assertLess(submit.index("CopyResource("), submit.index("rec.Submit(false)"))
        self.assertNotIn("ExecuteCommandLists", submit)
        self.assertNotIn("D3D11On12CreateDevice", code)
        recorder = source("Layers/xrRenderDX12/Scene/Recorder.cpp")
        self.assertLess(recorder.index("frames.Begin(index)"), recorder.index("slot.first.Reset()"))
        self.assertIn("frames.LastSubmission()", recorder)
        rotate = recorder.split("HRESULT Recorder::RotateBindings()", 1)[1].split("HRESULT Recorder::Submit", 1)[0]
        self.assertIn("++bindingGeneration", rotate)
        self.assertNotIn("Submit(", rotate)
        self.assertIn("rec.RotateBindings()", source("Layers/xrRenderDX12/Scene/Material.cpp"))

    def test_failed_drain_prevents_release_and_present(self):
        code = source("Layers/xrRenderDX12/Device.cpp")
        present = code.split("HRESULT Present(", 1)[1]
        self.assertLess(present.index("DX_TRY(RayLinkFsr::BeforePresent())"), present.index("Submit(chain)"))
        shutdown = code.split("HRESULT Shutdown()", 1)[1]
        for step in ("DX_TRY(BeforeResize())", "DX_TRY(RayLinkFsr::Shutdown())"):
            self.assertLess(shutdown.index(step), shutdown.index("gpu.reset()"))
        for file in ("Layers/xrRenderDX10/dx10HW.cpp", "Layers/xrRender/dxRenderDeviceRender.cpp"):
            self.assertNotIn("R_CHK(dx12::BeforeResize(", source(file), file)

    def test_probe_precedes_normal_startup(self):
        entry = source("xrEngine/x_ray.cpp").split("int APIENTRY WinMain(", 1)[1]
        probe = entry.split("XR_EARLY_INIT()", 1)[0]
        self.assertIn("GraphicsProbeResult()", probe)
        probe = source("Layers/xrRenderDX12/Startup.h")
        self.assertIn("-raylink_probe_dx12", probe)
        self.assertIn("dx12::Probe() ? 0 : 54034", probe)

    def test_requested_setting_persists_and_active_is_read_only(self):
        self.assertIn("RegisterGraphicsCommands()", source("xrEngine/xr_ioc_cmd.cpp"))
        commands = source("Layers/xrRenderDX12/GraphicsCommands.h")
        self.assertIn('CMD3(CCC_Token, "r__graphics_api"', commands)
        self.assertIn('CMD1(CCC_ActiveGraphicsApi, "r__graphics_api_active")', commands)
        self.assertIn('{"dx11", 0}', commands)
        self.assertIn('{"dx12", 1}', commands)
        active = commands.split("class CCC_ActiveGraphicsApi", 1)[1].split("\n};", 1)[0]
        self.assertIn("void Save(IWriter*) override {}", active)
        self.assertIn("void Execute(LPCSTR) override", active)
        self.assertIn("#ifdef RAYLINK_DX12", active)


if __name__ == "__main__":
    unittest.main()
