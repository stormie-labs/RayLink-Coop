"""Exercise the renderer upload path with a context that rejects overlapping writes."""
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
                self.assertIn(f"BindRange(i, &ID3D11DeviceContext1::{stage}SetConstantBuffers1)", source)
        dispatch = (layers / "xrRenderPC_R4/ComputeShader.cpp").read_text(encoding="latin1")
        restore = dispatch.index("BindRange(i, &ID3D11DeviceContext1::CSSetConstantBuffers1)")
        self.assertLess(dispatch.index("CSSetConstantBuffers("), restore)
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
struct Context {
    unsigned char bytes[65536]{};
    unsigned maps = 0, discards = 0, unmaps = 0;
    bool fail = false;
    HRESULT Map(ID3D11Buffer*, UINT, D3D11_MAP mode, UINT, D3D11_MAPPED_SUBRESOURCE* out) {
        if (fail) return E_FAIL;
        assert(mode == (maps % 16 ? D3D11_MAP_WRITE_NO_OVERWRITE : D3D11_MAP_WRITE_DISCARD));
        if (mode == D3D11_MAP_WRITE_DISCARD) { ++discards; memset(bytes, 255, sizeof bytes); }
        ++maps;
        out->pData = bytes;
        return S_OK;
    }
    void Unmap(ID3D11Buffer*, UINT) { ++unmaps; }
};
int main() {
    assert(ConstantRanges::capacity(32769) == 0);
    assert(ConstantRanges::capacity(0) == 0);
    assert(ConstantRanges::capacity(272) == 8192);
    assert(ConstantRanges::capacity(32768) == 65536);
    ConstantRanges ranges;
    ranges.enable(272);
    Context ctx;
    unsigned char shadow[272]{};
    shadow[271] = 42;
    for (unsigned i = 0; i < 3039; ++i) {
        shadow[0] = static_cast<unsigned char>(i);
        unsigned old = ranges.first;
        ctx.fail = true;
        assert(FAILED(ranges.upload(ctx, nullptr, shadow, sizeof shadow)));
        assert(old == ranges.first && ctx.unmaps == i);
        ctx.fail = false;
        assert(SUCCEEDED(ranges.upload(ctx, nullptr, shadow, sizeof shadow)));
        assert(ranges.first == (i % 16) * 32 && ranges.count == 32);
        for (unsigned j = 0; j <= i % 16; ++j) {
            auto data = ctx.bytes + j * 512;
            assert(data[0] == static_cast<unsigned char>(i - i % 16 + j));
            assert(data[271] == 42 && data[272] == 0 && data[511] == 0);
        }
    }
    assert(ctx.discards == 190 && ctx.unmaps == 3039);
}
""", encoding="ascii")
            exe = work / "ranges.exe"
            build(work, "cl /nologo /EHsc /std:c++17", [source], exe, [include])
            subprocess.run([exe], check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()
