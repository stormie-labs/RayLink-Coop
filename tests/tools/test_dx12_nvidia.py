import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / ("engine" if (ROOT / "engine/src").exists() else "engine-ci") / "src"
NV = SRC / "Layers/RayLinkNv"


class NvidiaContract(unittest.TestCase):
    def test_production_allowlist_and_integrity(self):
        manifest = json.loads((NV / "sdk.json").read_text())
        dlls = {name for name in manifest["runtime"] if name.endswith(".dll")}
        self.assertEqual(dlls, set("sl.interposer.dll sl.common.dll sl.dlss.dll sl.dlss_g.dll "
                                   "sl.reflex.dll sl.pcl.dll nvngx_dlss.dll nvngx_dlssg.dll".split()))
        script = (NV / "Acquire.ps1").read_text()
        self.assertIn("Get-AuthenticodeSignature", script)
        self.assertIn("NVIDIA Corporation", script)
        self.assertIn("Get-FileHash", script)

    def test_frame_count_is_sampled_even_between_generated_frames(self):
        present = (NV / "Nvidia.cpp").read_text().split("void PresentEnd()", 1)[1]
        self.assertLess(present.index("slDLSSGGetState("), present.index("if (sdk.generation)"))

    def test_failed_provider_release_keeps_runtime_loaded(self):
        code = (NV / "Nvidia.cpp").read_text()
        shutdown = code.split("HRESULT Shutdown()", 1)[1].split("void SimulationStart()", 1)[0]
        self.assertLess(shutdown.index("FAILED(ReleaseTemporal())"), shutdown.index("FreeLibrary("))
        self.assertLess(shutdown.index("sdk.slShutdown() != ok"), shutdown.index("FreeLibrary("))
        self.assertIn("DX_TRY(RayLinkNv::Shutdown())", (NV.parent / "xrRenderDX12/Device.cpp").read_text())

    def test_manual_hooks_and_actual_evaluation(self):
        code = (NV / "Nvidia.cpp").read_text()
        for item in ("eUseManualHooking", "slSetTagForFrame", "slEvaluateFeature",
                     "slDLSSGetOptimalSettings", "slDLSSGGetState", "slReflexSleep",
                     "numFramesActuallyPresented", "kBufferTypeHUDLessColor"):
            self.assertIn(item, code)
        self.assertLess(code.index("VerifyRuntime("), code.index("LoadLibraryExW("))


if __name__ == "__main__":
    unittest.main()
