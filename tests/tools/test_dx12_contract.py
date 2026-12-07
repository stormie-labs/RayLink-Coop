"""Build and launcher contracts. Exercise GPU work separately with dx12_warp.cpp."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / ("engine" if (ROOT / "engine/src").exists() else "engine-ci") / "src"


def source(path):
    return (SRC / path).read_text(encoding="latin1")


class RendererContract(unittest.TestCase):
    def test_dx12_is_opt_in_and_has_private_intermediates(self):
        for path, target in (
            ("xrEngine/xrEngine.vcxproj", "AnomalyDX12AVX"),
            ("Layers/xrRenderPC_R4/xrRender_R4.vcxproj", "xrRender_R4_DX12"),
        ):
            root = ET.parse(SRC / path).getroot()
            groups = [g for g in root if "$(RayLinkDX12)" in g.get("Condition", "")]
            self.assertTrue(groups, path)
            self.assertTrue(all("'true'" in g.get("Condition") for g in groups))
            values = {node.tag.split("}")[-1]: node.text for g in groups for node in g.iter()}
            self.assertEqual(values["TargetName"], target)
            self.assertIn("DX12", values["IntDir"])
            self.assertIn("RAYLINK_DX12", values["PreprocessorDefinitions"])
        links = source("xrEngine/EngineAPI.cpp")
        self.assertRegex(links, r'(?s)#ifdef RAYLINK_DX12\s+#pragma comment\(lib, "xrRender_R4_DX12.lib"\).*?d3d12.lib.*?#else\s+#pragma comment\(lib, "xrRender_R4.lib"\)')

    def test_probe_precedes_normal_startup(self):
        entry = source("xrEngine/x_ray.cpp").split("int APIENTRY WinMain(", 1)[1]
        probe = entry.split("XR_EARLY_INIT()", 1)[0]
        self.assertIn("-raylink_probe_dx12", probe)
        self.assertIn("dx12::Probe() ? 0 : 54034", probe)

    def test_requested_setting_persists_and_active_is_read_only(self):
        commands = source("xrEngine/xr_ioc_cmd.cpp")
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
