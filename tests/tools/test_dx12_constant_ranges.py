"""Exercise the renderer upload path for immutable, generation-scoped snapshots."""
import re
import subprocess
import unittest
from native_slice import ROOT, TOKENS, build, scratch


def code_only(source):
    def keep_code(match):
        token = match.group()
        if token.startswith(("//", "/*")):
            return " "
        return token if token in ("{", "}") else "literal"

    return TOKENS.sub(keep_code, source)


CALL = re.compile(r"\bHW\s*\.\s*pContext\s*->\s*(DrawIndexed|Draw|Dispatch)\s*\(")
FLUSH = re.compile(r"(?:^|[;{}])\s*constants\s*\.\s*flush\s*\(\s*\)\s*;\s*\Z")


class ConstantUploads(unittest.TestCase):
    def check_draws(self, source):
        code = code_only(source)
        calls = list(CALL.finditer(code))
        self.assertEqual({call[1] for call in calls}, {"Draw", "DrawIndexed", "Dispatch"})
        for call in calls:
            self.assertIsNotNone(FLUSH.search(code, 0, call.start()),
                                 f"Missing immediate flush before {call[1]} at offset {call.start()}")

    def test_all_binding_paths_restore_the_range(self):
        layers = ROOT / "engine/src/Layers"
        dx = layers / "xrRenderDX10"
        module = code_only((layers / "xrRenderDX12/ConstantBindings.h").read_text(encoding="latin1"))
        cache = code_only((dx / "dx10r_constants_cache.cpp").read_text(encoding="latin1"))
        self.assertIn("dx12::BindAll(RCache, HW.pContext)", cache)
        for stage, name in zip(("VS", "PS", "GS", "HS", "DS", "CS"),
                               ("Vertex", "Pixel", "Geometry", "Hull", "Domain", "Compute")):
            methods = f"&ID3D11DeviceContext1::{stage}SetConstantBuffers1, &ID3D11DeviceContext::{stage}SetConstantBuffers"
            self.assertIn(f"add(cache.m_a{name}Constants, i, context, {methods})", module)
        runtime = (dx / "dx10R_Backend_Runtime.h").read_text(encoding="latin1")
        self.assertNotIn("BindRange(", code_only(runtime))
        self.check_draws(runtime)
        dispatch = code_only((layers / "xrRenderPC_R4/ComputeShader.cpp").read_text(encoding="latin1"))
        restore = dispatch.index("dx12::BindCompute(")
        self.assertLess(dispatch.index("handler->setup"), restore)
        calls = list(CALL.finditer(dispatch))
        self.assertEqual([call[1] for call in calls], ["Dispatch"])
        self.assertLess(restore, calls[0].start())
        ui = code_only((layers / "xrRender/dxImGuiRender.cpp").read_text(encoding="latin1"))
        self.assertLess(ui.index("dx12::ScopedVertexConstants"), ui.index("ImGui_ImplDX11_RenderDrawData"))
        self.assertIn("VSGetConstantBuffers1", module)
        self.assertIn("VSSetConstantBuffers1", module)

    def test_rejects_missing_calls_and_stale_flushes(self):
        valid = " ".join(f"constants.flush(); /* marker */ HW.pContext->{op}();"
                         for op in ("Draw", "DrawIndexed", "Dispatch"))
        self.check_draws(valid)
        for invalid in (
            valid.replace("HW.pContext->Draw();", "// HW.pContext->Draw();\n"),
            valid + " HW . pContext -> Draw ( );",
            valid.replace("constants.flush();", "/* constants.flush(); */", 1),
            valid.replace("constants.flush();", '"constants.flush();"', 1),
            valid.replace("constants.flush();", "constants.flush(); change_state();", 1),
            valid.replace("constants.flush();", "if (dirty) constants.flush();", 1),
        ):
            with self.subTest(source=invalid), self.assertRaises(AssertionError):
                self.check_draws(invalid)

    def test_stage_batches(self):
        include = ROOT / "engine/src/Layers/xrRenderDX12"
        with scratch("constant_batches") as work:
            source = work / "batches.cpp"
            source.write_text(r"""
#include <cassert>
#include "ConstantBindings.h"
struct Slot {
    dx12::ConstantRange value{};
    unsigned flushes = 0;
    void Flush() { ++flushes; }
    dx12::ConstantRange Binding() const { return value; }
};
template<bool Batch = true, class SlotType, size_t N, class ContextType, class Ranges, class Whole>
void applyStage(SlotType (&slots)[N], ContextType* ctx, Ranges ranges, Whole whole) {
    dx12::StageBatch<Batch> batch;
    for (UINT i = 0; i < N; ++i)
        batch.add(slots, i, ctx, ranges, whole);
}
// Also instantiate against the actual SDK member signatures.
void sdk(Slot* (&slots)[14], ID3D11DeviceContext1* ctx) {
    applyStage(slots, ctx, &ID3D11DeviceContext1::VSSetConstantBuffers1,
        &ID3D11DeviceContext::VSSetConstantBuffers);
}
struct Context {
    unsigned calls = 0;
    ID3D11Buffer* buffers[8]{};
    UINT first[8]{}, count[8]{};
    void ranges(UINT start, UINT n, ID3D11Buffer* const* b, const UINT* f, const UINT* c) {
        ++calls;
        for (UINT i = 0; i < n; ++i) {
            buffers[start+i] = b[i];
            first[start+i] = f[i];
            count[start+i] = c[i];
        }
    }
    void whole(UINT start, UINT n, ID3D11Buffer* const* b) {
        UINT zero[8]{};
        ranges(start, n, b, zero, zero);
    }
};
int main() {
    int identities[5]{};
    auto* p = reinterpret_cast<ID3D11Buffer*>(&identities[0]);
    auto* q = reinterpret_cast<ID3D11Buffer*>(&identities[1]);
    auto* external = reinterpret_cast<ID3D11Buffer*>(&identities[2]);
    Slot a{{p, 1, 16, 32}}, b{{p, 1, 64, 16}}, fallback{{q, 1, 0, 0}};
    Slot* slots[8] = {nullptr, &a, &b, nullptr, &b, &fallback, &fallback, &a};
    Context ctx;
    ctx.buffers[0] = ctx.buffers[3] = external;
    auto apply = [&] { applyStage(slots, &ctx, &Context::ranges, &Context::whole); };
    apply();
    assert(ctx.calls == 4 && a.flushes == 2 && b.flushes == 2 && fallback.flushes == 2);
    assert(ctx.buffers[0] == external && ctx.buffers[3] == external);
    assert(ctx.first[1] == 16 && ctx.count[1] == 32 && ctx.first[2] == 64 && ctx.count[2] == 16);
    assert(ctx.buffers[4] == p && ctx.buffers[5] == q && ctx.buffers[6] == q && ctx.first[7] == 16);
    ctx.buffers[1] = external;
    ctx.first[2] = 0;
    ctx.buffers[7] = nullptr;
    a.value = {q, 2, 128, 16};
    apply();
    assert(ctx.calls == 8 && ctx.buffers[1] == q && ctx.first[1] == 128);
    assert(ctx.first[2] == 64 && ctx.buffers[7] == q && ctx.first[7] == 128);
    Slot* full[8] = {&a, &b, &a, &b, &a, &b, &a, &b};
    applyStage(full, &ctx, &Context::ranges, &Context::whole);
    assert(ctx.calls == 9 && ctx.first[0] == 128 && ctx.first[7] == 64);
    Slot* empty[8]{};
    applyStage(empty, &ctx, &Context::ranges, &Context::whole);
    assert(ctx.calls == 9);
    Context single;
    applyStage<false>(full, &single, &Context::ranges, &Context::whole);
    assert(single.calls == 8);
    for (unsigned i = 0; i < 8; ++i) {
        assert(single.buffers[i] == ctx.buffers[i]);
        assert(single.first[i] == ctx.first[i] && single.count[i] == ctx.count[i]);
    }
}
""", encoding="ascii")
            exe = work / "batches.exe"
            build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [source], exe, [include])
            subprocess.run([exe], check=True, timeout=30)


    def test_ranges(self):
        include = ROOT / "engine/src/Layers/xrRenderDX12"
        with scratch("constant_ranges") as work:
            source = work / "ranges.cpp"
            source.write_text(r"""
#include <d3d11_1.h>
#include <cassert>
#include <cstring>
#include "ConstantBindings.h"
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
