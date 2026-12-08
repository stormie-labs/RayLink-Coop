"""Compile the shared scene traversal probe for main and shadow views."""
from pathlib import Path

from native_slice import ROOT, build, definition, scratch


def compile_probe(work: Path) -> Path:
    src = ROOT / "engine/src"
    render = src / "Layers/xrRender"
    graph = render / "r__dsgraph_build.cpp"
    unit = Path(__file__).with_name("static_visibility.cpp").read_text(encoding="utf-8")
    unit = unit.replace("// OVERLAP", definition(src / "xrCDB/Frustum.h", "ICF EFC_Visible AABB_OverlapPlane"))
    unit = unit.replace("// CLASSIFY", definition(src / "xrCDB/Frustum.cpp", "EFC_Visible CFrustum::testSAABB"))
    methods = ["add_Static(", "add_StaticNode(", "add_leaf_Static(", "add_leafs_Static(xr_vector<IRenderVisual*>"]
    unit = unit.replace("// TRAVERSAL", "\n".join(
        definition(graph, "void CDSGraphManager::" + name)
        for name in methods))
    source = work / "probe.cpp"
    source.write_text(unit, encoding="utf-8")
    return build(work, "cl /nologo /EHsc /std:c++17 /O2 /W4 /WX /wd4457", [source],
                 work / "probe.exe", [src / "Layers/xrRenderDX12"])
