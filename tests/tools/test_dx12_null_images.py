"""A scratch slot may skip a write only while its exact null view is still present."""
import subprocess

from native_slice import ROOT, build


def test_null_image_slot_tracks_shape_and_heap_lifetime(work):
    scene = ROOT / "engine/src/Layers/xrRenderDX12/Scene"
    unit = work / "null.cpp"
    unit.write_text(PROBE, encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX /DNOMINMAX",
                [unit], work / "null.exe", [scene])
    subprocess.run([exe], cwd=work, check=True, timeout=15)


PROBE = r"""
#include "NullImageSlot.h"
#include <cassert>
int main()
{
    using namespace dx12;
    scene::NullImageSlot slots[2]{};
    native::Register r{};
    r.dimension = D3D_SRV_DIMENSION_TEXTURE2D;
    r.returnType = D3D_RETURN_TYPE_FLOAT;
    r.input = D3D_SIT_TEXTURE;
    unsigned writes = 0;
    auto bind = [&](unsigned i, HRESULT result = S_OK) {
        return slots[i].Ensure(r, [&] { ++writes; return result; });
    };
    assert(bind(0) == S_OK && writes == 1);
    r.index = 7; // Register number does not change the descriptor.
    assert(bind(0) == S_OK && writes == 1);
    assert(bind(1) == S_OK && writes == 2);
    r.returnType = D3D_RETURN_TYPE_UINT;
    assert(bind(0) == S_OK && writes == 3);
    r.dimension = D3D_SRV_DIMENSION_BUFFER;
    assert(bind(0) == S_OK && writes == 4);
    r.input = D3D_SIT_STRUCTURED;
    assert(bind(0) == S_OK && writes == 5);
    r.structureStride = 16;
    assert(bind(0) == S_OK && writes == 6);
    r.structureStride = 32;
    assert(bind(0, E_INVALIDARG) == E_INVALIDARG && writes == 7);
    assert(bind(0) == S_OK && writes == 8);
    assert(bind(0) == S_OK && writes == 8);
    r.structureStride = 16;
    assert(bind(0, E_INVALIDARG) == E_INVALIDARG && writes == 9);
    r.structureStride = 32; // A failed write invalidates even the old shape.
    assert(bind(0) == S_OK && writes == 10);
    slots[0] = {}; // New scratch heap, even if the allocator reused its address.
    assert(bind(0) == S_OK && writes == 11);
}
"""
