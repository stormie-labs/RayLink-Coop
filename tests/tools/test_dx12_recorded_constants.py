"""Exercise the hot shadow lookup across writes and command list boundaries."""
import subprocess
import unittest

from native_slice import ROOT, build, scratch


class RecordedConstants(unittest.TestCase):
    def test_recorded_constants(self):
        dx = ROOT / "engine/src/Layers/xrRenderDX12"
        native, scene = dx / "Native", dx / "Scene"
        units = [ROOT / "tests/tools/dx12_recorded_constants.cpp"]
        units.extend(native / f"{name}.cpp" for name in ("Frames", "Bindings", "Pipelines", "Texture", "Dds"))
        units.extend(scene / f"{name}.cpp" for name in ("Recorder", "Resources", "Transfers", "Constants"))
        with scratch("recorded_constants") as work:
            exe = work / "recorded.exe"
            build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", units, exe, [scene, native],
                  ["d3d12.lib", "dxgi.lib", "d3dcompiler.lib", "user32.lib"])
            subprocess.run([exe], cwd=work, check=True, timeout=120)


if __name__ == "__main__":
    unittest.main()
