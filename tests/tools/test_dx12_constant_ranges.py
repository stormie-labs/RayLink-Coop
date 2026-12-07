"""Exercise the renderer upload path for immutable, generation-scoped snapshots."""
import subprocess
import unittest
from native_slice import ROOT, build, scratch


class ConstantUploads(unittest.TestCase):
    def test_all_binding_paths_restore_the_range(self):
        layers = ROOT / "engine/src/Layers"
        dx = layers / "xrRenderDX10"
        for path in (dx / "dx10r_constants_cache.cpp", dx / "dx10R_Backend_Runtime.h"):
            source = path.read_text(encoding="latin1")
            for stage in ("VS", "PS", "GS", "HS", "DS", "CS"):
                self.assertIn(f"BindRange(i, &ID3D11DeviceContext1::{stage}SetConstantBuffers1, &ID3D11DeviceContext::{stage}SetConstantBuffers)", source)
        dispatch = (layers / "xrRenderPC_R4/ComputeShader.cpp").read_text(encoding="latin1")
        restore = dispatch.index("BindRange(i, &ID3D11DeviceContext1::CSSetConstantBuffers1, &ID3D11DeviceContext::CSSetConstantBuffers)")
        self.assertLess(dispatch.index("handler->setup"), dispatch.rindex("->Flush()", 0, restore))
        ui = (layers / "xrRender/dxImGuiRender.cpp").read_text(encoding="latin1")
        self.assertLess(ui.index("VSGetConstantBuffers1"), ui.index("ImGui_ImplDX11_RenderDrawData"))
        self.assertLess(ui.index("ImGui_ImplDX11_RenderDrawData"), ui.index("VSSetConstantBuffers1"))
        self.assertLess(restore, dispatch.index("HW.pContext->Dispatch("))

    def test_ranges(self):
        include = ROOT / "engine/src/Layers/xrRenderDX10"
        with scratch("constant_ranges") as work:
            source = work / "ranges.cpp"
            source.write_text(r"""
#include <d3d11_1.h>
#include <cassert>
#include <cstring>
#include "dx10ConstantRanges.h"
int main() {
    unsigned char page[1024];
    std::memset(page, 0xa5, sizeof page);
    unsigned char shadow[272]{};
    shadow[271] = 42;
    UINT used = 0;
    dx12::ConstantRange a{}, b{};
    assert(!a.current(1));
    assert(a.append(1, page, sizeof page, used, shadow, sizeof shadow));
    assert(a.current(1) && !a.current(2));
    assert(a.first == 0 && a.count == 32 && used == 512);
    shadow[0] = 7;
    assert(b.append(1, page, sizeof page, used, shadow, sizeof shadow));
    assert(b.first == 32 && b.count == 32 && used == 1024);
    assert(page[0] == 0 && page[512] == 7);
    assert(page[271] == 42 && page[783] == 42);
    for (unsigned i = sizeof shadow; i < 512; ++i)
        assert(page[i] == 0 && page[512 + i] == 0);
    assert(!b.append(1, page, sizeof page, used, shadow, sizeof shadow));
    assert(used == 1024 && page[0] == 0);
    used = 0;
    assert(!a.append(2, page, sizeof page, used, shadow, 0));
    assert(!a.append(2, page, sizeof page, used, shadow, 65537));
    assert(a.append(2, page, sizeof page, used, shadow, sizeof shadow));
    assert(a.current(2) && page[0] == 7 && page[271] == 42);
}
""", encoding="ascii")
            exe = work / "ranges.exe"
            build(work, "cl /nologo /EHsc /std:c++17", [source], exe, [include])
            subprocess.run([exe], check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()
