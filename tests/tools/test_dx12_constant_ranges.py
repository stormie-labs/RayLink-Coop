"""Exercise the renderer upload path for immutable, generation-scoped snapshots."""
import re
import subprocess
import unittest
from native_slice import ROOT, TOKENS, build, definition, scratch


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
        # A shared flush must immediately precede the draw in both builds.
        # Only expand simple alternatives. A more complex directive between
        # flush and draw stays visible to the strict adjacency check below.
        alternatives = re.compile(
            r"^[ \t]*#ifdef RAYLINK_DX12[ \t]*\n([^\n]*)\n"
            r"[ \t]*#else[ \t]*\n([^\n]*)\n[ \t]*#endif[ \t]*$", re.M)
        code = code_only(source)
        if alternatives.search(code):
            for arm in (1, 2):
                self.check_draw_code(alternatives.sub(lambda match: match[arm], code))
        else:
            self.check_draw_code(code)

    def check_draw_code(self, code):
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
            self.assertIn(f"BindStage(cache.m_a{name}Constants, active.{name.lower()}, context, "
                          f"&Context::{stage}SetConstantBuffers)", module)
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
        # DX12 records on its own list. A legacy UI draw here would overwrite VS b0 offsets.
        render = ui.split("void dxImGuiRender::Render(", 1)[1].split("void dxImGuiRender::OnDeviceCreate", 1)[0]
        native, legacy = render.split("#elif defined(USE_DX11)", 1)
        self.assertIn("#if defined(RAYLINK_DX12)", native)
        self.assertIn("dx12::RenderOverlay(data)", native)
        self.assertNotIn("HW.pContext", native)
        self.assertIn("ImGui_ImplDX11_RenderDrawData(data)", legacy)


    def test_conditional_draw_checks_both_arms(self):
        source = """constants.flush();
#ifdef RAYLINK_DX12
HW.pContext->DrawIndexed(1, 0, 0, instances);
#else
HW.pContext->DrawIndexed(1, 0, 0);
#endif
constants.flush(); HW.pContext->Draw();
constants.flush(); HW.pContext->Dispatch();"""
        self.check_draws(source)
        for args in ("1, 0, 0, instances", "1, 0, 0"):
            call = f"HW.pContext->DrawIndexed({args});"
            for replacement in ("", "change_state(); " + call):
                with self.assertRaises(AssertionError):
                    self.check_draws(source.replace(call, replacement))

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

    def test_sparse_register_and_direct_rebind(self):
        layers = ROOT / "engine/src/Layers"
        parse = definition(layers / "xrRenderDX10/dx10r_constants.cpp",
                           "BOOL R_constant_table::parse(void* _desc, u32 destination)")
        equal = definition(layers / "xrRender/r_constants.cpp", "BOOL R_constant_table::equal(R_constant_table& C)")
        source = r"""
#include "ConstantBindings.h"
#include <d3d12shader.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <algorithm>
#include <cassert>
#include <vector>
using u32 = unsigned;
using u16 = unsigned short;
using ID3DShaderReflection = ID3D12ShaderReflection;
using ID3DShaderReflectionConstantBuffer = ID3D12ShaderReflectionConstantBuffer;
using D3D_SHADER_DESC = D3D12_SHADER_DESC;
using D3D_SHADER_BUFFER_DESC = D3D12_SHADER_BUFFER_DESC;
using D3D_SHADER_INPUT_BIND_DESC = D3D12_SHADER_INPUT_BIND_DESC;
using Microsoft::WRL::ComPtr;
namespace dx12 { void Require(HRESULT hr, const char*) { assert(SUCCEEDED(hr)); } }
struct CBackend { static constexpr unsigned MaxCBuffers = 14; };
struct Slot {
    int data = 0;
    void Flush() { ++data; }
    int* GetBuffer() { return &data; }
    bool equal(Slot*) { return true; }
};
struct Context {
    int* slots[14]{};
    void CSSetConstantBuffers(unsigned index, unsigned count, int* const* values) {
        assert(index < 14 && count == 1);
        slots[index] = *values;
    }
};
using ref_cbuffer = Slot*;
struct dxRenderDeviceRender {
    Slot item;
    dxRenderDeviceRender* Resources = this;
    static dxRenderDeviceRender& Instance() { static dxRenderDeviceRender obj; return obj; }
    Slot* _CreateConstantBuffer(ID3D12ShaderReflectionConstantBuffer*) { return &item; }
};
unsigned dest_to_shift_value(unsigned) { return 28; }
unsigned dest_to_cbuf_type(unsigned) { return 0x50; }
bool p_sort(Slot* a, Slot* b) { return a < b; }
struct R_constant_table {
    using cb_table_record = std::pair<u32, Slot*>;
    std::vector<cb_table_record> m_CBTable;
    std::vector<Slot*> table;
    unsigned destinationSeen{};
    void parseConstants(ID3D12ShaderReflectionConstantBuffer*, unsigned dest) { destinationSeen = dest; }
    void parseResources(ID3DShaderReflection*, UINT, unsigned) {}
    BOOL parse(void*, u32);
    BOOL equal(R_constant_table&);
};
""" + parse + "\n" + equal + r"""
int main() {
    const char code[] = "cbuffer Sparse : register(b7) { float4 value; };"
        "float4 main() : SV_Target { return value; }";
    ComPtr<ID3DBlob> blob;
    assert(SUCCEEDED(D3DCompile(code, sizeof(code)-1, nullptr, nullptr, nullptr, "main", "ps_5_0",
        0, 0, &blob, nullptr)));
    ComPtr<ID3DShaderReflection> info;
    assert(SUCCEEDED(D3DReflect(blob->GetBufferPointer(), blob->GetBufferSize(), IID_PPV_ARGS(&info))));
    R_constant_table table;
    assert(table.parse(info.Get(), 1));
    assert(table.destinationSeen == 0x70000001 && table.m_CBTable.at(0).first == 0x57);
    auto other = table;
    assert(other.equal(table));
    Slot direct;
    other.m_CBTable[0].second = &direct;
    assert(!other.equal(table));
    Context ctx;
    ctx.slots[3] = &direct.data;
    dx12::BindCompute(&ctx, table.m_CBTable, 15);
    Slot* slot = table.m_CBTable[0].second;
    assert(ctx.slots[7] == &slot->data && slot->data == 1);
    ctx.slots[7] = &direct.data;
    Slot* slots[14]{};
    slots[7] = slot;
    dx12::BindStage(slots, 1u << 7, &ctx, &Context::CSSetConstantBuffers);
    assert(ctx.slots[7] == &slot->data && slot->data == 2 && ctx.slots[3] == &direct.data);
}
"""
        with scratch("sparse_constants") as work:
            unit = work / "sparse.cpp"
            unit.write_text(source, encoding="utf-8")
            exe = work / "sparse.exe"
            build(work, "cl /nologo /EHsc /std:c++17 /DRAYLINK_DX12", [unit], exe,
                  [layers / "xrRenderDX12"], ["d3dcompiler.lib"])
            subprocess.run([exe], cwd=work, check=True, timeout=30)

    def test_native_snapshots(self):
        dx = ROOT / "engine/src/Layers/xrRenderDX12"
        native, scene = dx / "Native", dx / "Scene"
        units = [ROOT / "tests/tools/test_dx12_upload_native.cpp"]
        units.extend(native / f"{name}.cpp" for name in ("Frames", "Bindings", "Pipelines", "Texture", "Dds"))
        units.extend(scene / f"{name}.cpp" for name in ("Recorder", "Resources", "Transfers", "Constants"))
        with scratch("constant_ranges") as work:
            exe = work / "ranges.exe"
            build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", units, exe, [scene, native],
                  ["d3d12.lib", "dxgi.lib", "d3dcompiler.lib", "user32.lib"])
            subprocess.run([exe], cwd=work, check=True, timeout=120)


if __name__ == "__main__":
    unittest.main()
