"""Exercise the actual root and table emission paths with a counting command list."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_graphics_table_calls():
    scene = ROOT / "engine/src/Layers/xrRenderDX12/Scene"
    material = (scene / "Material.cpp").read_text(encoding="utf-8-sig")
    bindings = (scene / "MaterialBindings.cpp").read_text(encoding="utf-8-sig")
    root_start = material.index("if (bound.root !=")
    access_start = material.rindex("auto& bound =", 0, root_start)
    root = material[access_start:material.index("if (bound.pipeline !=", access_start)]
    root += definition(scene / "Material.cpp", "if (bound.root !=")
    emit = bindings[bindings.rindex("auto& bound =", 0, bindings.index("if (bound.boundHeaps !=")):]
    emit = emit[:emit.index("return S_OK;")]
    recorder = scene / "Recorder.h"
    external = definition(recorder, "class ExternalGraphics") + ";"
    access = definition(recorder, "GraphicsState& GraphicsForDraw()")
    begin = definition(scene / "Recorder.cpp", "HRESULT Recorder::Begin()")
    reset = begin[begin.index("graphics = {};"):begin.index("auto& slot")]
    code = PROBE.replace("@EXTERNAL@", external).replace("@ACCESS@", access).replace("@RESET@", reset)
    with scratch("graphics_tables") as work:
        unit = work / "tables.cpp"
        unit.write_text(code.replace("@ROOT@", root).replace("@EMIT@", emit), encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17", [unit], work / "tables.exe", [scene])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


PROBE = r"""
#include "GraphicsState.h"
#include "../ComparisonSwitch.h"
#include <array>
using dx12::scene::GraphicsState;
namespace compare = dx12::compare;
struct Recorder {
    GraphicsState graphics;
    unsigned externalWriters{};
    @EXTERNAL@
    @ACCESS@
    void begin() { @RESET@ }
};
struct List : Recorder {
    unsigned graphics[64]{}, compute{}, roots{}, heaps{};
    void SetGraphicsRootSignature(ID3D12RootSignature*) { ++roots; }
    void SetGraphicsRootDescriptorTable(UINT i, D3D12_GPU_DESCRIPTOR_HANDLE) { ++graphics[i]; }
    unsigned direct{}, lastIndex{};
    UINT64 lastAddress{};
    void SetGraphicsRootConstantBufferView(UINT i, UINT64 address) {
        ++direct;
        lastIndex = i;
        lastAddress = address;
    }
    void SetComputeRootDescriptorTable(UINT, D3D12_GPU_DESCRIPTOR_HANDLE) { ++compute; }
    List& Bindings() { return *this; }
    void Bind(List*) { ++heaps; }
};
struct Layout {
    ID3D12RootSignature* root;
    bool compute{};
    struct Table { UINT directBytes{}; };
    std::array<Table,64> descriptions{};
    const auto& Tables() const { return descriptions; }
    bool IsCompute() const { return compute; }
    auto Root() const { return root; }
};
#define BIND_TRY(x) x
int main() {
    List rec;
    auto* list = &rec;
    int identities[2];
    Layout layout{reinterpret_cast<ID3D12RootSignature*>(&identities[0])};
    struct { Layout& layout; } material{layout};
    std::array<D3D12_GPU_DESCRIPTOR_HANDLE,64> tables{};
    UINT64 generation = 1;
    // The earlier binding pass supplies these two independent inputs to emission.
    auto draw = [&](bool observeReuse = false, bool reused = false) {
        if (!layout.compute) { @ROOT@ }
        @EMIT@
    };
    compare::watching = compare::Draw;
    draw(false, false);
    draw(true, false);
    draw(false, true);
    if (compare::observed.load()) return 13;
    draw(true, true);
    if (!compare::observed.load()) return 14;
    if (rec.roots != 1 || rec.heaps != 1) return 9;
    for (auto count : rec.graphics) if (count != 1) return 1;
    tables[63].ptr = 12;
    draw();
    if (rec.graphics[63] != 2 || rec.graphics[0] != 1) return 2;
    layout.root = reinterpret_cast<ID3D12RootSignature*>(&identities[1]);
    draw();
    if (rec.graphics[0] != 2 || rec.roots != 2 || rec.heaps != 1) return 3;
    layout.compute = true;
    draw(); draw();
    layout.compute = false;
    draw();
    if (rec.compute != 128 || rec.graphics[0] != 2) return 4;
    ++generation;
    layout.compute = true;
    draw();
    layout.compute = false;
    draw();
    if (rec.graphics[0] != 3 || rec.roots != 2 || rec.heaps != 2) return 5;
    rec.begin();
    draw();
    if (rec.graphics[0] != 4 || rec.roots != 3 || rec.heaps != 3) return 6;
    {
        Recorder::ExternalGraphics external(rec);
        draw(); draw();
        if (rec.graphics[0] != 6) return 7;
    }
    draw(); draw();
    if (rec.graphics[0] != 7 || rec.direct) return 8;
    layout.root = reinterpret_cast<ID3D12RootSignature*>(&identities[0]);
    layout.descriptions[63].directBytes = 256;
    tables[63].ptr = 256;
    const unsigned prior = rec.graphics[63];
    draw(); draw();
    if (rec.direct != 1 || rec.lastIndex != 63 || rec.lastAddress != 256) return 10;
    tables[63].ptr = 512;
    draw();
    if (rec.direct != 2 || rec.lastAddress != 512 || rec.graphics[63] != prior) return 11;
    rec.begin();
    draw();
    return rec.direct == 3 && rec.lastAddress == 512 ? 0 : 12;
}
"""
